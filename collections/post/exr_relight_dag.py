"""CPU relighting of scene-linear Rec.709 EXRs, with a cached preview graph.

    graph = build_relight_dag(work, plate, {"Shore": -1.0})
    report = incremental.execute_plan(graph, incremental.plan_revision(graph))

The source stage imports an externally rendered plate. The composite is a raw
light sum, so compare it to the noisy reference before judging a revision.
"""
import hashlib
import json
import math
from numbers import Real
from pathlib import Path
import shutil
import struct
import sys
import zlib

import numpy as np

if __package__:
    from . import color_audit, color_script
else:
    import color_audit
    import color_script

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools import incremental


_CODECS = {"NONE": 0, "ZIPS": 2, "ZIP": 3}
_PREFIX = "Combined_"
_REFERENCES = ("Combined", "Noisy Image")


def _read(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("Truncated EXR")
    return data


def _chunk_tables(stream, header):
    """Locate the offset tables and check details omitted by inspect_exr_header."""
    stream.seek(8)
    limit = 255 if header["flags"] & 0x400 else 31
    counts = []
    decoded = 0
    for part in header["parts"]:
        codec = part["compression"]
        if codec not in _CODECS or part["tiled"]:
            raise ValueError(f"Expected NONE/ZIPS/ZIP scanlines, got {codec} {part['type']}")
        if any(t != "FLOAT" for t in part["channels"].values()):
            raise ValueError("Unsupported EXR channel type, expected FLOAT32")
        if part.get("colorInteropID", "lin_rec709_scene") != "lin_rec709_scene":
            raise ValueError("Expected a linear Rec.709 EXR")
        x0, y0, x1, y1 = part["dataWindow"]
        lines = 16 if codec == "ZIP" else 1
        count = (y1 - y0) // lines + 1
        decoded += (x1 - x0 + 1) * (y1 - y0 + 1) * len(part["channels"]) * 4
        if decoded > 2**31:
            raise ValueError("EXR exceeds the 2 GiB decoded plate limit")
        declared = None
        while True:
            name = color_audit._cstring(stream, limit)
            if not name:
                break
            kind = color_audit._cstring(stream, limit)
            size, = struct.unpack("<i", color_audit._read(stream, 4))
            data = color_audit._read(stream, size)
            if name == "channels":
                pos = 0
                for channel in part["channels"]:
                    pos += len(channel.encode()) + 1
                    if struct.unpack_from("<ii", data, pos + 8) != (1, 1):
                        raise ValueError("Subsampled EXR channels are unsupported")
                    pos += 16
            elif name == "chunkCount":
                if kind != "int" or size != 4:
                    raise ValueError("Malformed EXR chunkCount")
                declared, = struct.unpack("<i", data)
        if (header["multipart"] or declared is not None) and declared != count:
            raise ValueError("Incorrect EXR chunkCount")
        counts.append(count)
    if header["multipart"] and _read(stream, 1) != b"\0":
        raise ValueError("Missing EXR multipart terminator")
    return [np.frombuffer(_read(stream, n * 8), dtype="<u8") for n in counts]


def _unzip(payload, expected):
    try:
        inflater = zlib.decompressobj()
        data = inflater.decompress(payload, expected + 1)
    except zlib.error as error:
        raise ValueError("Corrupt EXR ZIP data") from error
    if len(data) != expected or not inflater.eof or inflater.unused_data:
        raise ValueError("Invalid EXR ZIP block size or stream")
    # Predictor runs across the entire shuffled block, including row boundaries.
    delta = np.frombuffer(data, np.uint8).copy()
    delta[1:] -= np.uint8(128)
    np.cumsum(delta, dtype=np.uint8, out=delta)
    raw = np.empty_like(delta)
    half = expected // 2
    raw[::2], raw[1::2] = delta[:half], delta[half:]
    return raw


def _rgb_channels(part):
    """Map planar channel indices to pass names, including RGB-only named parts."""
    passes = {}
    for index, name in enumerate(sorted(part["channels"])):
        layer, _, component = name.rpartition(".")
        if component not in ("R", "G", "B"):
            continue
        layer = layer or part.get("name") or "Combined"
        # Blender can suffix a light name with .001. Keep everything after
        # the pass marker, even when a view layer also contains dots.
        if not layer.startswith(_PREFIX):
            _, marker, suffix = layer.partition("." + _PREFIX)
            if marker:
                layer = _PREFIX + suffix
            elif layer.rsplit(".", 1)[-1] in _REFERENCES:
                layer = layer.rsplit(".", 1)[-1]
        rgb = passes.setdefault(layer, {})
        if component in rgb:
            raise ValueError(f"Ambiguous EXR pass {layer!r}")
        rgb[component] = index
    if not passes or any(len(rgb) != 3 for rgb in passes.values()):
        raise ValueError("Expected complete EXR RGB passes")
    return passes


def read_exr_lightgroups(path):
    """Read aligned FLOAT scanline parts as {pass: HxWx3 float32 RGB}.

    Blender pass keys retain Combined_, e.g. Combined_Shore. Untagged samples
    are assumed linear Rec.709. No transfer function or denoising is applied.
    """
    header = color_audit.inspect_exr_header(path)
    result = {}
    with Path(path).open("rb") as stream:
        tables = _chunk_tables(stream, header)
        start = stream.tell()
        end = stream.seek(0, 2)
        for number, (part, offsets) in enumerate(zip(header["parts"], tables)):
            if part["dataWindow"] != header["parts"][0]["dataWindow"]:
                raise ValueError("Mismatched EXR pass data windows")
            x0, y0, x1, y1 = part["dataWindow"]
            h, w = y1 - y0 + 1, x1 - x0 + 1
            channels = len(part["channels"])
            lines = 16 if part["compression"] == "ZIP" else 1
            passes = _rgb_channels(part)
            for name in passes:
                if name in result:
                    raise ValueError(f"Duplicate EXR pass {name!r}")
                result[name] = np.empty((h, w, 3), np.float32)
            for block, offset in enumerate(offsets):
                if not start <= int(offset) < end:
                    raise ValueError("Invalid EXR chunk offset")
                stream.seek(int(offset))
                if header["multipart"] and struct.unpack("<i", _read(stream, 4))[0] != number:
                    raise ValueError("Incorrect EXR chunk part number")
                y, size = struct.unpack("<ii", _read(stream, 8))
                row = block * lines
                n = min(lines, h - row)
                expected = n * channels * w * 4
                if y != y0 + row or not 0 < size <= expected:
                    raise ValueError("Invalid EXR scanline block")
                data = _read(stream, size)
                # OpenEXR stores incompressible blocks verbatim, even for ZIP.
                if size < expected:
                    if part["compression"] == "NONE":
                        raise ValueError("Short uncompressed EXR block")
                    data = _unzip(data, expected)
                planes = np.frombuffer(data, "<f4").reshape(n, channels, w)
                for name, rgb in passes.items():
                    for c, component in enumerate("RGB"):
                        result[name][row:row + n, :, c] = planes[:, rgb[component], :]
    return result


def _zip(raw):
    data = np.frombuffer(raw, np.uint8)
    shuffled = np.concatenate((data[::2], data[1::2]))
    shuffled[1:] = shuffled[1:] - shuffled[:-1] + np.uint8(128)
    packed = zlib.compress(shuffled)
    return packed if len(packed) < len(raw) else raw


def _image(value, shape=None):
    rgb = np.asarray(value)
    if (rgb.ndim != 3 or rgb.shape[2] != 3 or not rgb.size or rgb.dtype.kind not in "fiu"
            or (shape is not None and rgb.shape != shape) or not np.isfinite(rgb).all()):
        raise ValueError("Expected matching, finite HxWx3 RGB arrays")
    return rgb


def write_exr_groups(path, groups_dict, compression="NONE"):
    """Write a deterministic single-part FLOAT RGB fixture with named passes."""
    if not groups_dict or compression not in _CODECS:
        raise ValueError("Expected at least one pass and NONE, ZIPS or ZIP compression")
    shape = None
    planes = {}
    for name, image in groups_dict.items():
        if not isinstance(name, str) or not name or "\0" in name or len(name.encode()) > 253:
            raise ValueError("Invalid EXR pass name")
        rgb = _image(image, shape).astype("<f4", copy=False)
        shape = rgb.shape
        for c, component in enumerate("RGB"):
            planes[f"{name}.{component}".encode()] = rgb[:, :, c]
    h, w, _ = shape
    keys = sorted(planes)
    flags = 0x400 if any(len(k) > 31 for k in keys) else 0
    channels = b"".join(k + b"\0" + struct.pack("<i4xii", 2, 1, 1) for k in keys) + b"\0"
    box = struct.pack("<4i", 0, 0, w - 1, h - 1)

    def attr(name, kind, data):
        return name + b"\0" + kind + b"\0" + struct.pack("<i", len(data)) + data

    header = b"".join((
        struct.pack("<II", 20000630, 2 | flags),
        attr(b"channels", b"chlist", channels),
        attr(b"compression", b"compression", bytes([_CODECS[compression]])),
        attr(b"dataWindow", b"box2i", box), attr(b"displayWindow", b"box2i", box),
        attr(b"lineOrder", b"lineOrder", b"\0"),
        attr(b"pixelAspectRatio", b"float", struct.pack("<f", 1)),
        attr(b"screenWindowCenter", b"v2f", struct.pack("<ff", 0, 0)),
        attr(b"screenWindowWidth", b"float", struct.pack("<f", 1)), b"\0",
    ))
    rows = 16 if compression == "ZIP" else 1
    with Path(path).open("wb") as stream:
        stream.write(header)
        stream.write(bytes(8 * ((h + rows - 1) // rows)))
        offsets = []
        for y in range(0, h, rows):
            offsets.append(stream.tell())
            data = np.stack([planes[k][y:y + rows] for k in keys], axis=1)
            raw = data.astype("<f4", copy=False).tobytes()
            payload = raw if compression == "NONE" else _zip(raw)
            stream.write(struct.pack("<ii", y, len(payload)))
            stream.write(payload)
        stream.seek(len(header))
        stream.write(np.asarray(offsets, dtype="<u8").tobytes())


def _ev(ev):
    if not isinstance(ev, Real) or isinstance(ev, bool) or not -1075 < ev < 1024:
        raise ValueError("Expected finite EV with a representable positive gain")
    return float(ev)


def relight_lightgroups(groups, ev_adjustments):
    """Sum in float64, accepting either an EXR pass map or bare light names.

    For multilayer plates select only Combined_* passes. Combined and Noisy
    Image are always references. EVs may use either Shore or Combined_Shore.
    """
    lights = {k[len(_PREFIX):]: v for k, v in groups.items() if k.startswith(_PREFIX)}
    if not lights:
        lights = {k: v for k, v in groups.items() if k not in _REFERENCES}
    if not lights or "" in lights:
        raise ValueError("Expected named lightgroups")
    gains = {}
    for key, ev in ev_adjustments.items():
        name = key.removeprefix(_PREFIX)
        if name not in lights:
            raise ValueError(f"Unknown lightgroup {key!r}")
        if name in gains:
            raise ValueError(f"Duplicate lightgroup adjustment {key!r}")
        gains[name] = 2.0 ** _ev(ev)
    total = None
    for name in sorted(lights):
        rgb = _image(lights[name], None if total is None else total.shape)
        if total is None:
            total = np.zeros(rgb.shape, dtype=np.float64)
        total += np.multiply(rgb, gains.get(name, 1.0), dtype=np.float64)
    if not np.isfinite(total).all():
        raise ValueError("Nonfinite relit composite")
    return total


def verify_lightgroup_additivity(combined, groups):
    """Measure sum(groups) - reference. Nonzero error vs black has infinite relative L2."""
    total = relight_lightgroups(groups, {})
    target = _image(combined, total.shape).astype(np.float64, copy=False)
    residual = total - target
    error = math.sqrt(np.sum(residual ** 2))
    norm = math.sqrt(np.sum(target ** 2))
    relative = error / norm if norm else (math.inf if error else 0.0)
    return dict(relative_l2=relative, max_abs_error=float(np.max(np.abs(residual))))


def linear_to_display_srgb(linear_rgb, *, exposure_ev=0.0, view="srgb_clamp"):
    """Return normalized float sRGB. Quantize only at the PNG boundary.

    agx_inset is a preview approximation, independent of Blender's OCIO look.
    Mix 15% Rec.709 luminance into RGB, then roll highlights above k=0.18
    toward white with unit slope at the join. Before gamut clipping the
    inverse shoulder is x=k+(y-k)*(1-k)/(1-y). The inset preserves luminance,
    so undo it by subtracting 0.15*Y and dividing by 0.85.
    """
    x = np.multiply(_image(linear_rgb), 2.0 ** _ev(exposure_ev), dtype=np.float64)
    if view == "agx_inset":
        y = np.einsum("...c,c->...", x, [.2126, .7152, .0722])
        x = .85 * x + .15 * y[..., None]
        k = .18
        bright = x > k
        x[bright] = 1 - (1 - k) ** 2 / (1 - k + x[bright] - k)
    elif view != "srgb_clamp":
        raise ValueError(f"Unknown display view {view!r}")
    return color_script.linear_to_srgb(np.clip(x, 0, 1))


def _composite(inputs, out):
    groups = read_exr_lightgroups(inputs.upstream["render_exr_plate"])
    linear = relight_lightgroups(groups, inputs.params["ev_adjustments"])
    with out.open("wb") as stream:
        np.save(stream, linear, allow_pickle=False)


def _preview(inputs, out):
    linear = np.load(inputs.upstream["relight_composite"], allow_pickle=False)
    display = linear_to_display_srgb(linear, **inputs.params)
    color_script.write_png_rgb(out, np.rint(255 * display).astype(np.uint8))


def _sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _grade(inputs, out):
    # Audit the actual quantized preview. Keep paths and build history out of the deliverable.
    path = inputs.upstream["encode_preview_png"]
    rgb = color_script.read_png_rgb(path)
    linear = color_script.srgb_to_linear(rgb / 255.0)
    y = np.einsum("...c,c->...", linear, [.2126, .7152, .0722])
    report = dict(png_sha256=_sha256(path), width=rgb.shape[1], height=rgb.shape[0],
                  mean_display_luma=round(float(y.mean()), 10),
                  peak_display_luma=round(float(y.max()), 10),
                  pixels_at_255=int(np.any(rgb == 255, axis=2).sum()),
                  black_pixels=int(np.all(rgb == 0, axis=2).sum()))
    out.write_text(json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n",
                   encoding="utf-8")


def build_relight_dag(root, exr_path, ev_adjustments, *, materials=None, geometry=None,
                      view="agx_inset", exposure_ev=0.0):
    """Build a ProductionGraph for an existing plate, without launching a renderer.

    Pass material and geometry dependencies as {name: file} mappings. They
    share the graph's indirect lighting invalidation mechanism. After a scene
    change a new external plate must be supplied before work can be published.
    Paths to source files are relative to the working directory at construction.
    """
    source = str(Path(exr_path).resolve())
    deps = {key: str(Path(p).resolve()) for key, p in (materials or {}).items()}
    for key, p in (geometry or {}).items():
        name = "geometry/" + key
        if name in deps:
            raise ValueError(f"Duplicate scene dependency {name}")
        deps[name] = str(Path(p).resolve())
    cache = Path(root).resolve() / incremental.CACHE
    edits = {name: _ev(ev) for name, ev in ev_adjustments.items()}

    def import_plate(inputs, out):
        plate = inputs.files[source]
        # A stale plate must never certify a material change as rendered.
        # The published manifest is used only for admission, never as pixel input.
        if cache.exists():
            old = json.loads(cache.read_bytes())["stages"].get("render_exr_plate")
            if old and (inputs.materials or old["material_deps"]):
                before = {m: old["files"][p] for m, p in old["material_deps"].items()}
                after = {m: _sha256(p) for m, p in inputs.materials.items()}
                if before != after and old["output_sha256"] == _sha256(plate):
                    raise ValueError("shot_full_rerender required: supply a new EXR plate")
        shutil.copyfile(plate, out)

    return incremental.ProductionGraph(root, [
        incremental.Stage("render_exr_plate", "plate.exr", import_plate,
                          input_files=(source,), material_deps=tuple(sorted(deps))),
        incremental.Stage("relight_composite", "relight.npy", _composite,
                          deps=("render_exr_plate",),
                          params={"ev_adjustments": edits}),
        incremental.Stage("encode_preview_png", "preview.png", _preview,
                          deps=("relight_composite",),
                          params={"view": view, "exposure_ev": _ev(exposure_ev)}),
        incremental.Stage("grade_audit", "grade.json", _grade, deps=("encode_preview_png",)),
    ], materials=deps)
