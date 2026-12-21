"""P05 diagnostics for scene-linear data, EXR handoff and playback boundaries."""

from fractions import Fraction
from io import BytesIO
import math
from pathlib import Path
import shutil
import struct
import subprocess

import numpy as np


def srgb_decode_error(roughness_linear):
    """Return the erroneous value when a linear [0, 1] data sample is decoded as sRGB."""
    value = float(roughness_linear)
    if not 0 <= value <= 1:
        raise ValueError("Roughness must be in [0, 1]")
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def premult_over_check(fg_rgb, fg_alpha, bg_rgb, *, premultiplied=False):
    """Compare linear over with a second application of alpha. Input is straight by default."""
    fg, bg = (np.asarray(c, dtype=np.float64) for c in (fg_rgb, bg_rgb))
    alpha = float(fg_alpha)
    if not 0 <= alpha <= 1 or fg.shape != bg.shape or fg.shape not in ((), (3,)):
        raise ValueError("Expected matching scalar or RGB samples and an alpha in [0, 1]")
    if not (np.isfinite(fg).all() and np.isfinite(bg).all()):
        raise ValueError("Nonfinite RGB sample")
    if not premultiplied:
        fg = fg * alpha
    correct = fg + bg * (1 - alpha)
    wrong = fg * alpha + bg * (1 - alpha)
    return dict(correct=correct.tolist(), double_premultiplied=wrong.tolist(),
                dark_edge=bool(np.any(wrong < correct)))


def spatial_aliasing_rms(freq_cpp=0.8, speed_px=0.5, frames=120):
    """RMS of successive differences at one screen point, with and without a unit box."""
    if type(frames) is not int or frames < 2 or not all(map(math.isfinite, (freq_cpp, speed_px))):
        raise ValueError("Expected finite frequency and speed, and at least two frames")
    wave = 0.45 * np.sin(2 * np.pi * freq_cpp * speed_px * np.arange(frames))

    def rms(signal):
        return float(np.sqrt(np.mean(np.diff(signal) ** 2)))

    # The analytic integral over [x - 0.5, x + 0.5] scales the sine by sinc(f).
    return dict(point_rms=rms(0.5 + wave), box_rms=rms(0.5 + wave * np.sinc(freq_cpp)))


def validate_crypto_channels(channels, *, layer_names=(), part_name=""):
    """Check a mapping of EXR channel names to pixel types. Return identified channels."""
    layer_names = tuple(layer_names)

    def is_crypto(layer):
        if "crypto" in layer.casefold():
            return True
        # A declared layer 'IDs' can appear as IDs00.R or as the name of a multipart part.
        return any(
            candidate == base or (candidate.startswith(base) and candidate[len(base):].isdigit())
            for base in layer_names
            for candidate in (layer, layer.rsplit(".", 1)[-1])
        )

    crypto_part = is_crypto(part_name)
    crypto = []
    for name, pixel_type in channels.items():
        layer = name.rsplit(".", 1)[0]
        # Some multipart writers split a declared ViewLayer.IDs across part and layer.
        if (crypto_part or "crypto" in name.casefold() or is_crypto(layer)
                or (part_name and is_crypto(f"{part_name}.{layer}"))):
            if pixel_type != "FLOAT":
                raise ValueError(f"Cryptomatte requires FLOAT for {name}, found {pixel_type}")
            crypto.append(name)
    return crypto


def crypto_half_truncation_audit(id_bits=0x3F812345, *, channels=None):
    """Simulate a known ID round trip and optionally gate a channel inventory."""
    if type(id_bits) is not int or not 0 <= id_bits <= 0xFFFFFFFF:
        raise ValueError("Expected an unsigned 32-bit ID")
    original = np.array([id_bits], dtype=np.uint32).view(np.float32)
    with np.errstate(over="ignore", invalid="ignore"):
        restored = original.astype(np.float16).astype(np.float32)
    bits = int(restored.view(np.uint32)[0])
    return dict(original_bits=id_bits, roundtrip_bits=bits, corrupted=bits != id_bits,
                crypto_channels=validate_crypto_channels(channels) if channels is not None else None)


_EXR_MAGIC = 0x01312F76
_TILED, _LONG_NAMES, _DEEP, _MULTIPART = 0x200, 0x400, 0x800, 0x1000
_PIXEL_TYPES = ("UINT", "HALF", "FLOAT")
_COMPRESSION = ("NONE", "RLE", "ZIPS", "ZIP", "PIZ", "PXR24", "B44", "B44A", "DWAA", "DWAB")
_HEADER_LIMIT = 64 * 1024 * 1024


def _read(stream, count):
    if count < 0 or stream.tell() + count > _HEADER_LIMIT:
        raise ValueError("Invalid or oversized EXR header")
    data = stream.read(count)
    if len(data) != count:
        raise ValueError("Truncated EXR header")
    return data


def _cstring(stream, limit):
    value = bytearray()
    while len(value) <= limit:
        byte = _read(stream, 1)
        if byte == b"\0":
            return value.decode("utf-8")
        value.extend(byte)
    raise ValueError("EXR name exceeds version limit")


def _channels(data, limit):
    stream = BytesIO(data)
    channels = {}
    while True:
        name = _cstring(stream, limit)
        if not name:
            break
        kind, xs, ys = struct.unpack("<i4xii", _read(stream, 16))
        if name in channels or not 0 <= kind < len(_PIXEL_TYPES) or min(xs, ys) < 1:
            raise ValueError(f"Invalid EXR channel entry {name!r}")
        channels[name] = _PIXEL_TYPES[kind]
    if not channels or stream.tell() != len(data):
        raise ValueError("Empty or malformed EXR channel list")
    return channels


def _part(stream, flags, layer_names):
    """Read one attribute list. A separate empty list terminates multipart headers."""
    limit = 255 if flags & _LONG_NAMES else 31
    seen = set()
    part = {}
    while True:
        name = _cstring(stream, limit)
        if not name:
            break
        kind = _cstring(stream, limit)
        if name in seen or not kind:
            raise ValueError(f"Duplicate EXR attribute or missing type for {name}")
        seen.add(name)
        size, = struct.unpack("<i", _read(stream, 4))
        data = _read(stream, size)
        if name == "channels" and kind == "chlist":
            part[name] = _channels(data, limit)
        elif name in ("dataWindow", "displayWindow") and kind == "box2i" and size == 16:
            window = struct.unpack("<4i", data)
            if window[0] > window[2] or window[1] > window[3]:
                raise ValueError(f"Invalid EXR {name}")
            part[name] = window
        elif name == "compression" and kind == "compression" and size == 1:
            if data[0] >= len(_COMPRESSION):
                raise ValueError(f"Unsupported EXR compression {data[0]}")
            part[name] = _COMPRESSION[data[0]]
        elif name in ("type", "name", "colorInteropID"):
            if kind != "string" or b"\0" in data:
                raise ValueError(f"Invalid EXR string attribute {name}")
            part[name] = data.decode("utf-8")
        elif name.startswith("cryptomatte/") and name.endswith("/name"):
            if kind != "string" or not data or b"\0" in data:
                raise ValueError("Invalid Cryptomatte layer name")
            layer_names.add(data.decode("utf-8"))
    if not seen:
        return None

    if part.get("type", "").startswith("deep"):
        raise ValueError("Deep EXR requires a variable-sample reader")
    required = {"channels", "dataWindow", "displayWindow", "compression"}
    if flags & _MULTIPART:
        required.update(("name", "type"))
    if not required.issubset(part):
        raise ValueError(f"Missing or malformed EXR attributes {sorted(required - part.keys())}")
    part.setdefault("type", "tiledimage" if flags & _TILED else "scanlineimage")
    if part["type"] not in ("scanlineimage", "tiledimage"):
        raise ValueError(f"Unsupported EXR part type {part['type']!r}")
    part["tiled"] = part["type"] == "tiledimage"
    if not flags & _MULTIPART and part["tiled"] != bool(flags & _TILED):
        raise ValueError("Conflicting EXR tiled flag and part type")
    return part


def inspect_exr_header(path_or_bytes):
    """Read flat EXR headers only. Refuse deep data and unsafe Crypto handoffs."""
    binary = isinstance(path_or_bytes, (bytes, bytearray, memoryview))
    with (BytesIO(path_or_bytes) if binary else Path(path_or_bytes).open("rb")) as stream:
        magic, word = struct.unpack("<II", _read(stream, 8))
        version, flags = word & 0xFF, word & ~0xFF
        if magic != _EXR_MAGIC or version != 2 or flags & ~(_TILED | _LONG_NAMES | _DEEP | _MULTIPART):
            raise ValueError("Invalid EXR magic or unsupported version/flags")
        if flags & _DEEP:
            raise ValueError("Deep EXR requires a variable-sample reader")
        multipart = bool(flags & _MULTIPART)
        if multipart and flags & _TILED:
            raise ValueError("Multipart EXR uses per-part tile types")
        parts, names, layer_names = [], set(), set()
        while True:
            part = _part(stream, flags, layer_names)
            if part is None:
                if not parts:
                    raise ValueError("Missing EXR header")
                break
            parts.append(part)
            if not multipart:
                break
            if not part["name"] or part["name"] in names:
                raise ValueError("Missing or duplicate EXR part name")
            names.add(part["name"])

    # Inspect every part, even if the declarations live in another header.
    for part in parts:
        crypto = validate_crypto_channels(part["channels"], layer_names=layer_names,
                                          part_name=part.get("name", ""))
        if crypto and part["compression"] in ("PXR24", "B44", "B44A", "DWAA", "DWAB"):
            raise ValueError("Use lossless EXR compression for Cryptomatte")
        part["crypto_channels"] = crypto
    result = dict(magic=magic, version=version, flags=flags, multipart=multipart, deep=False,
                  tiled=any(p["tiled"] for p in parts), parts=parts)
    if not multipart:
        result.update(parts[0])
    return result


def _ffmpeg_program():
    brew = Path("/opt/homebrew/bin/ffmpeg")
    if brew.is_file():
        return str(brew)
    binary = shutil.which("ffmpeg")
    if not binary:
        raise FileNotFoundError("FFmpeg is required for the chroma probe")
    return binary


def _roundtrip(rgb, pixel_format, binary):
    """Force both swscale conversions inside one graph with an explicit 8-bit midpoint."""
    filters = (
        "scale=flags=bilinear:in_range=full:out_range=limited:out_color_matrix=bt709,"
        f"format={pixel_format},"
        "scale=flags=bilinear:in_range=limited:out_range=full:in_color_matrix=bt709,format=rgb24"
    )
    cmd = [
        binary, "-v", "error", "-nostdin", "-filter_threads", "1", "-f", "rawvideo",
        "-pixel_format", "rgb24", "-video_size", "128x64", "-i", "pipe:0",
        "-vf", filters, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    result = subprocess.run(cmd, input=rgb.tobytes(), stdout=subprocess.PIPE, check=True, timeout=15)
    if len(result.stdout) != rgb.nbytes:
        raise ValueError("FFmpeg did not return exactly one RGB24 frame")
    return np.frombuffer(result.stdout, dtype=np.uint8).reshape(rgb.shape)


def chroma_subsampling_probe(rgb_a=(224, 40, 40), rgb_b=(40, 73, 255),
                             stripe_width=1, ffmpeg_bin=None, *, phase=0):
    """Measure signed R−B contrast and RGB class means after live BT.709 round trips."""
    colors = np.asarray([rgb_a, rgb_b])
    if (colors.shape != (2, 3) or colors.dtype.kind not in "iu"
            or colors.min() < 0 or colors.max() > 255):
        raise ValueError("Expected two 8-bit RGB triplets")
    if type(stripe_width) is not int or not 1 <= stripe_width <= 64 or type(phase) is not int:
        raise ValueError("Expected integer phase and stripe width of 1..64 pixels")
    binary = _ffmpeg_program() if ffmpeg_bin is None else ffmpeg_bin

    classes = ((np.arange(128) + phase % (2 * stripe_width)) // stripe_width) % 2
    rgb = np.tile(colors.astype(np.uint8)[classes], (64, 1, 1))
    metrics = dict(stripe_width=stripe_width, phase=phase, ffmpeg_bin=str(binary),
                   luma=(colors @ np.array([0.2126, 0.7152, 0.0722])).tolist(), means={})

    def measure(label, frame):
        # The eight-pixel margins are outside the ROI. Average before subtracting uint8.
        roi = frame[:, 8:-8, :]
        pair = np.array([roi[:, classes[8:-8] == i].mean(axis=(0, 1)) for i in (0, 1)])
        delta = pair[0] - pair[1]
        metrics["means"][label] = pair.tolist()
        metrics[label] = float(delta[0] - delta[2])

    measure("original", rgb)
    for fmt in ("yuv444p", "yuv420p"):
        measure(fmt, _roundtrip(rgb, fmt, binary))
    return metrics


def check_thin_graphics_chroma_safety(rgb_a=(224, 40, 40), rgb_b=(40, 73, 255),
                                      stripe_width=1, ffmpeg_bin=None, *, phase=0, min_retention=0.0):
    """Test discrimination in this stripe case. Default gate only rejects complete collapse."""
    if not 0 <= min_retention <= 1:
        raise ValueError("Expected a retention threshold in [0, 1]")
    probe = chroma_subsampling_probe(rgb_a, rgb_b, stripe_width, ffmpeg_bin, phase=phase)

    def separation(key):
        a, b = probe["means"][key]
        return math.dist(a, b)

    # R−B alone would call a black/white pair invisible. Check full RGB separation too.
    reference = separation("yuv444p")
    decoded = separation("yuv420p")
    retention = decoded / reference if reference else None
    return dict(passes_probe=bool(retention and retention >= min_retention),
                collapsed=decoded == 0, retention=retention, probe=probe)


def validate_shot_sidecar(sidecar_dict):
    """Validate P05's minimal handoff fields. Return True or raise with all invalid keys."""
    if not isinstance(sidecar_dict, dict):
        raise ValueError("Expected a sidecar object")
    get = sidecar_dict.get

    def text(value):
        return isinstance(value, str) and bool(value.strip())

    strings = ("shot", "camera", "world_unit", "material_model", "alpha_mode",
               "color_space", "ocio_config", "display", "view", "verification_state")
    invalid = [key for key in strings if not text(get(key))]
    if type(get("frame")) is not int:
        invalid.append("frame")
    fps = get("fps")
    try:
        valid_fps = not isinstance(fps, bool) and Fraction(fps) > 0
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        valid_fps = False
    if not valid_fps:
        invalid.append("fps")
    size = get("resolution")
    if (not isinstance(size, (list, tuple)) or len(size) != 2
            or any(type(v) is not int or v <= 0 for v in size)):
        invalid.append("resolution")
    roles = get("texture_roles")
    if not isinstance(roles, dict) or not all(text(k) and text(v) for k, v in roles.items()):
        invalid.append("texture_roles")
    passes = get("passes")
    if (not isinstance(passes, (list, tuple)) or not passes
            or not all(map(text, passes)) or len(set(passes)) != len(passes)):
        invalid.append("passes")
    if invalid:
        raise ValueError("Missing or invalid sidecar fields: " + ", ".join(invalid))
    return True
