#!/usr/bin/env python3
"""Read-only P05 shot audit. Run with --test for controls, --json for measurements.

The technical check covers sidecars, available plates, decode, timing, display
sanity and graphic contrast. Strict viewing copies must preserve the approved
sRGB display image in limited-range 1-13-1 H.264. Check decoded tone against
the source PNG and bound compression excursions on every frame.
"""

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if not __package__:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "collections"))
from runtime import find_blender_colormanagement, find_tool
from post import color_audit
from review import qc


EDITS = ROOT / ".work/firstlight/edits"
FFMPEG = find_tool("ffmpeg")
FFPROBE = find_tool("ffprobe")
CUTS = {"CutA_Mechanism": "Cam_Mech", "CutB_MorningLight": "Cam_Dial", "CutB_LateLock7f": "Cam_Dial"}
# Receipt-backed deliveries, with each cut's approved F0 relative to frames/.
SCALE_VARIANTS = ("LowPullback", "PolePass", "BayAscend")
OPTIONAL_SAMPLES = ("konbini", "scale_reveal")
RECEIPT_GROUPS = {
    "key": ("final", {"CutA_Linger": ("Cam_Wide/0000.png", 216),
                      "CutB_Business": ("Cam_Wide/0000.png", 216)}),
    "firstlight": ("edits/cut_c", {"CutC_WithheldCause": ("Cam_Dial/0000.png", 120)}),
    "tear": ("edits", {"CutA_LingerBubble": ("0000.png", 96), "CutB_CutFlat": ("0000.png", 72)}),
    "konbini": ("edits", {"Konbini": ("0000.png", 576)}),
    "scale_reveal": ("edits", {f"ScaleReveal_{v}": (f"Cam_{v}/0000.png", 72) for v in SCALE_VARIANTS}),
}
# The fixed inventory also catches a deleted sidecar. Only Lotus is a tracked plate.
PLATES = {
    "lotus": "samples/lotus/plates/0128.exr",
    "slit": "samples/slit/candidates/1B-r2/exr/Early/0048.exr",
    "shaft": "samples/shaft/candidates/02/exr/0040.exr",
    "halo": "samples/halo/candidates/03/exr/0003.exr",
    "glint": "samples/glint/candidates/04/Filtered/0024.png",
    "caustic": "samples/caustic/candidates/05/Caustics/0024.png",
    "firstlight": ".work/firstlight/frames/Cam_Dial/0092.png",
    "key": ".work/key/smoke/Cam_Hands/0096.png",
    "tear": ".work/tear/frames/0090.png",
    "konbini": ".work/konbini/frames/0408.png",
    "scale_reveal": ".work/scale_reveal/frames/Cam_LowPullback/0071.png",
}
# Reference plate decoded with OIIO: all finite, six groups vs Noisy Image relative L2 1.44e-7.
LOTUS_SHA256 = "7a6a980b7483e4c5a5d94375425310f371fa09708e38e5476dc413bbc0c2394c"
OCIO = find_blender_colormanagement() or Path("/Applications/Blender.app/Contents/Resources/5.2/datafiles/colormanagement")
LUMA = np.array([.2126, .7152, .0722])
DISPLAY_TAGS = dict(color_primaries="bt709", color_space="bt709",
                    color_transfer="iec61966-2-1", color_range="tv")
REVIEW_PROFILES = ("Baseline", "Constrained Baseline", "Main", "High")
MAX_BRNG = .01  # EBU R103 1% area limit for compressed 8-bit SDR ringing on the worst decoded frame.
MAX_Y_ERROR = 2.0


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run(*args):
    p = subprocess.run(args, capture_output=True, timeout=90)
    # Both tools run at loglevel error. A decoder can log errors and still exit zero.
    if p.returncode or p.stderr.strip():
        raise ValueError(f"{Path(args[0]).name} exited {p.returncode} {p.stderr.decode(errors='replace')[-600:]}")
    return p.stdout


def ffmpeg(path, *args):
    return run(FFMPEG, "-v", "error", "-nostdin", "-xerror", "-err_detect", "explode",
               "-i", path, "-map", "0:v:0", "-an", *args)


def probe(path, entries):
    return json.loads(run(FFPROBE, "-v", "error", "-select_streams", "v", "-show_entries",
                          entries, "-of", "json", path))


def ocio_reference():
    """Pin the local AgX/sRGB reference separately from historical render provenance."""
    expected = {
        "config.ocio": "f10891fc7d34e78e71b535e3f92b3c612177320f990641283247cb84bb8d62ad",
        "luts/AgX_Base_sRGB.cube": "e707a36f3e90ee79bc342332febf91334c02ce3974cac700ece00ca9d4507491",
        "luts/luminance_compensation_bt2020.cube": "e3f5adcd8c08f77a96be141e8d504d58125cc80216a7a641abc970c85840cfd2",
    }
    for filename, digest in expected.items():
        # Blender's Windows release ships identical text OCIO/LUT files with CRLF.
        data = (OCIO / filename).read_bytes().replace(b"\r\n", b"\n")
        actual = hashlib.sha256(data).hexdigest()
        require(actual == digest, f"Local OCIO reference changed {filename} ({actual})")
    return dict(sha256=expected, files=len(expected))


def sidecar(name):
    case = json.loads((ROOT / "samples" / name / "sidecar.json").read_text(encoding="utf-8"))
    color_audit.validate_shot_sidecar(case)
    require(case["shot"] == name, "Shot disagrees with sidecar directory")
    if name in PLATES:
        size = [1120, 560] if name == "lotus" else [1600, 800] if name in ("slit", "shaft") else [1280, 720]
        require(case["frame"] == int(Path(PLATES[name]).stem), "Frame disagrees with reference plate")
        fps = case["fps"] if name in OPTIONAL_SAMPLES else Fraction(case["fps"])
        require(case["resolution"] == size and fps == 24, "Wrong size or frame rate")
    if name in RECEIPT_GROUPS:
        target = case.get("viewing_target", {})
        expected = dict(codec_name="h264", profile="High", level=41, pix_fmt="yuv420p", **DISPLAY_TAGS)
        require(case["display"] == "sRGB" and isinstance(target, dict)
                and all(target.get(k) == v for k, v in expected.items()),
                f"{name} sidecar must specify sRGB H.264 High 4.1, 1-13-1, TV range")
    return {k: case[k] for k in ("shot", "frame", "fps", "resolution", "passes", "verification_state")}


def reference_plate(name):
    path = ROOT / PLATES[name]
    if name == "tear" or name in OPTIONAL_SAMPLES:
        # Any camera can supply Scale Reveal's common end mark. Prefer full plates.
        project = ROOT / ".work" / name
        cameras = [f"Cam_{v}" for v in SCALE_VARIANTS] if name == "scale_reveal" else [""]
        for folder in ("frames", "smoke"):
            for camera in cameras:
                candidate = project / folder / camera / path.name
                if candidate.exists():
                    return candidate
    return path


def plate(name, path, case):
    w, h = case["resolution"]
    if path.suffix == ".png":
        stream, = probe(path, "stream=width,height,pix_fmt,color_primaries,color_transfer")["streams"]
        fmt = "rgb48be" if name in ("glint", "firstlight", "tear") else "rgb24"
        require((stream["width"], stream["height"], stream["pix_fmt"]) == (w, h, fmt), stream)
        require(stream.get("color_primaries") == "bt709" and
                stream.get("color_transfer") == "iec61966-2-1", stream)
        return stream

    header = color_audit.inspect_exr_header(path)
    channels = {}
    for part in header["parts"]:
        require(part["dataWindow"] == part["displayWindow"] == (0, 0, w - 1, h - 1),
                "Wrong EXR data or display window")
        require(not channels.keys() & part["channels"].keys(), "Duplicate EXR channel")
        channels.update(part["channels"])
    require(header["parts"][0].get("colorInteropID") == "lin_rec709_scene", "Unexpected EXR color tag")
    passes = {key.rsplit(".", 1)[0] for key in channels}
    require(passes == {"ViewLayer." + label for label in case["passes"]}, f"Pass mismatch {passes}")
    require(set(channels.values()) == {"FLOAT"}, f"Expected FLOAT channels, got {set(channels.values())}")
    result = dict(resolution=[w, h], channels=len(channels), FLOAT=list(channels.values()).count("FLOAT"),
                  HALF=list(channels.values()).count("HALF"), colorInteropID=header["parts"][0]["colorInteropID"],
                  compression=header["parts"][0]["compression"], parts=len(header["parts"]))
    if name == "lotus":
        rgb = {f"{p}.{component}" for p in passes for component in "RGB"}
        require(not header["multipart"] and len(channels) == 24 and channels.keys() == rgb,
                "Expected one RGB-only 24-channel Lotus plate")
        result["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        require(result["sha256"] == LOTUS_SHA256, "Lotus plate differs from the verified reference")
    return result


def signalstats(path, expected_frames):
    # FFmpeg 9.1 prints per-input decoder counts on stderr at verbose level.
    cmd = [FFMPEG, "-v", "level+verbose", "-nostdin", "-xerror", "-err_detect", "explode",
           "-i", path, "-map", "0:v:0", "-an", "-vf", "signalstats=stat=brng,metadata=mode=print:file=-",
           "-fps_mode", "passthrough", "-f", "null", "-"]
    proc = subprocess.run(cmd, capture_output=True, timeout=90, text=True)
    require(not proc.returncode and not re.search(r"\[(?:error|fatal|panic)\]", proc.stderr),
            proc.stderr[-900:])
    counts = re.search(r"\(video\): .*?(\d+) frames decoded; (\d+) decode errors", proc.stderr)
    require(counts, "Missing FFmpeg decoder counts")
    decoded, errors = map(int, counts.groups())
    require(errors == 0, f"{errors} video decode errors")
    rows = []
    for line in proc.stdout.splitlines():
        if line.startswith("frame:"):
            require(int(line.split()[0][6:]) == len(rows), "Nonsequential signalstats frames")
            rows.append({})
        elif line.startswith("lavfi.signalstats."):
            key, value = line.split("=", 1)
            rows[-1][key.rsplit(".", 1)[1]] = float(value)
    require(len(rows) == decoded == expected_frames,
            f"Expected {expected_frames} frames, decoded {decoded} with {len(rows)} stats rows")
    stats = dict(decode_errors=errors)
    for key in ("YMIN", "YMAX", "YLOW", "YHIGH", "UMIN", "UMAX", "VMIN", "VMAX", "SATMAX"):
        values = [r[key] for r in rows]
        require(all(v.is_integer() for v in values), f"Invalid {key}")
        stats[key] = int((min if key.endswith(("MIN", "LOW")) else max)(values))
    brng = [r["BRNG"] for r in rows]
    require(all(0 <= b <= 1 for b in brng), "Invalid BRNG fraction")
    stats.update(frames=len(rows), below_black_frames=sum(r["YMIN"] < 16 for r in rows),
                 above_white_frames=sum(r["YMAX"] > 235 for r in rows),
                 brng_frames=sum(b > 0 for b in brng), brng_f0=brng[0],
                 brng_peak=max(brng), brng_mean=math.fsum(brng)/len(rows))
    return stats


def delivery_issues(tags, stats, codec, profile, level, tone, *, high_41=False):
    issues = [f"{k}={tags[k]} (expected {v})" for k, v in DISPLAY_TAGS.items() if tags[k] != v]
    if codec != "h264" or profile not in REVIEW_PROFILES:
        issues.append(f"Unsupported viewing profile {codec} {profile}")
    elif not isinstance(level, int) or not 0 < level <= 41:
        issues.append(f"Unsupported H.264 viewing level {level} (up to 4.1)")
    elif high_41 and (profile, level) != ("High", 41):
        issues.append(f"Expected H.264 High 4.1, got {profile} level {level}")
    if abs(tone["mean_Y_diff"]) > MAX_Y_ERROR:
        issues.append(f'F0 mean Y shift {tone["mean_Y_diff"]:+.3f} exceeds ±{MAX_Y_ERROR}')
    if tone["mae"] > MAX_Y_ERROR:
        issues.append(f'F0 Y MAE {tone["mae"]:.3f} exceeds {MAX_Y_ERROR}')
    if stats["brng_peak"] > MAX_BRNG:
        issues.append(f'Peak BRNG {stats["brng_peak"]:.5%} exceeds {MAX_BRNG:.2%}')
    if not display_sane(stats):
        issues.append("Unsafe decoded levels or saturation")
    return issues


def display_sane(stats):
    # Local review criterion for compressed SDR. Keep the central 80% of Y
    # nominal, exclude reserved endpoints and limit excursions to <=1% per frame
    # (EBU R103 compressed-SDR area tolerance).
    # SATMAX is radial chroma distance, not an unsigned component code.
    return (0 < stats["YMIN"] < stats["YMAX"] < 255 and
            16 <= stats["YLOW"] <= stats["YHIGH"] <= 235 and
            16 <= min(stats["UMIN"], stats["VMIN"]) and max(stats["UMAX"], stats["VMAX"]) <= 240 and
            stats["SATMAX"] <= 112 * 2**.5 and stats["brng_peak"] <= MAX_BRNG)


def receipt_files(receipt):
    files = {k.replace("\\", "/"): v for k, v in receipt["files"].items()}
    require(len(files) == len(receipt["files"]), "Ambiguous receipt paths")
    return files


def verify_opening(path, key, frames_dir, expected_frames, results):
    """Bind the delivery and its exact opening image to the same passing receipt."""
    receipt_path = path.with_suffix(".receipt.json")
    png = frames_dir / key
    relative = Path(os.path.relpath(png, path.parent)).as_posix()
    if results is not None:
        entry = results[path.stem]
        require(entry["frames"] == expected_frames and isinstance(entry["receipt_sha256"], str),
                f"Invalid verification.json entry for {path.name}")
        receipt = qc.verify_receipt(receipt_path, path, receipt_sha256=entry["receipt_sha256"])
        require(receipt["metadata"]["placeholder"] is False
                and receipt["candidate_sha256"] == entry["candidate_sha256"],
                f"Placeholder or mismatched delivery in verification.json for {path.name}")
        # verify_receipt hashes every listed dependency. F0 must be one of them.
        require(relative in receipt_files(receipt), f"Missing opening reference {key} in {receipt_path.name}")
        return

    # Historical releases do not all have verification.json or a dependency manifest.
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    require(receipt["result"] == "pass" and
            hashlib.sha256(path.read_bytes()).hexdigest() == receipt["candidate_sha256"],
            f"Unverified delivery {path.name}")
    ver_path = path.parent / "verification.json"
    if ver_path.is_file():
        ver = json.loads(ver_path.read_text(encoding="utf-8"))
        require(isinstance(ver, dict), f"Invalid verification.json for {path.name}")
        results = ver.get("results")
        entry = results.get(path.stem) if isinstance(results, dict) else None
        if isinstance(entry, dict) and "receipt_sha256" in entry:
            require(hashlib.sha256(receipt_path.read_bytes()).hexdigest() == entry["receipt_sha256"],
                    f"Receipt mismatch in verification.json for {path.name}")
    digest = receipt_files(receipt)[relative]
    if path.stem in CUTS:
        manifest = json.loads((path.parent / "render-manifest.json").read_text(encoding="utf-8"))
        require(manifest["placeholder"] is False and manifest["inputs"][key]["sha256"] == digest,
                "Placeholder or mismatched render manifest")
    require(hashlib.sha256(png.read_bytes()).hexdigest() == digest, f"Unverified opening reference {key}")


def opening_luma(path, key, frames_dir):
    png = frames_dir / key

    def luma(source, filters=""):
        data = ffmpeg(source, "-vf", filters + "extractplanes=y", "-frames:v", "1",
                      "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1")
        require(len(data) == 1280 * 720, "Wrong F0 plane size")
        return np.frombuffer(data, np.uint8).astype(np.int16)

    # Independent of the encoder. The PNG is already display-referred, so change
    # only range and matrix. Keep the 601 comparison as a diagnostic.
    actual = luma(path)
    reference = luma(png, "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p,")
    diagnostic = luma(png, "scale=in_range=full:out_range=tv:out_color_matrix=bt601,format=yuv420p,")
    diff = actual - reference
    return dict(reference=key, reference_mean_Y=float(reference.mean()), decoded_mean_Y=float(actual.mean()),
                mean_Y_diff=float(diff.mean()), mae=float(np.abs(diff).mean()),
                mae_bt601=float(np.abs(actual - diagnostic).mean()))


def video(path, key, frames_dir, expected_frames, results=None):
    require(path.is_file(), f"Missing delivery {path.name}")
    verify_opening(path, key, frames_dir, expected_frames, results)
    fields = "width,height,pix_fmt," + ",".join(DISPLAY_TAGS)
    info = probe(path, f"stream={fields},codec_name,profile,level,time_base,r_frame_rate,avg_frame_rate,nb_frames:"
                 f"frame={fields},pts,duration:packet=flags")
    stream, = info["streams"]
    items = info["packets_and_frames"]
    frames = [e for e in items if e["type"] == "frame"]
    packets = [e for e in items if e["type"] == "packet"]
    require(len(packets) == len(frames) == int(stream["nb_frames"]) == expected_frames,
            f"Expected {expected_frames} frames, got {len(packets)} packets and {len(frames)} frames")
    corrupt = sum("C" in p["flags"] for p in packets)
    require(not corrupt, f"{corrupt} corrupt video packets")
    require(Fraction(stream["avg_frame_rate"]) == Fraction(stream["r_frame_rate"]) == 24,
            "Expected 24 fps")
    tick = Fraction(stream["time_base"])
    tags = {key: stream.get(key, "unknown") for key in DISPLAY_TAGS}
    for item in [stream] + frames:
        require((item["width"], item["height"], item["pix_fmt"]) == (1280, 720, "yuv420p"),
                "Expected 1280×720 yuv420p throughout")
        require(all(item.get(key, "unknown") == value for key, value in tags.items()), "Color tags changed")
    for i, frame in enumerate(frames):
        require(frame["pts"] * tick * 24 == i and frame["duration"] * tick * 24 == 1,
                f"Non-CFR timestamp at frame {i}")
    stats = signalstats(path, expected_frames)
    tone = opening_luma(path, key, frames_dir)
    codec, profile = stream.get("codec_name", "unknown"), stream.get("profile", "unknown")
    issues = delivery_issues(tags, stats, codec, profile, stream.get("level"), tone, high_41=True)
    # The Lab's display encodes normally preserve sRGB transfer. Never infer a
    # missing matrix from primaries. It is a delivery defect even on a clean decode.
    supported = (tags["color_primaries"] == "bt709" and tags["color_range"] == "tv"
                 and tags["color_transfer"] in ("bt709", "iec61966-2-1")
                 and tags["color_space"] in ("bt709", "unknown"))
    sane = display_sane(stats)
    status = "WARN" if issues else "PASS"
    if not supported or not sane:
        status = "FAIL"
    return dict(status=status, resolution=[stream["width"], stream["height"]],
                codec_name=codec, profile=profile, level=stream.get("level"),
                fps=stream["avg_frame_rate"], pix_fmt=stream["pix_fmt"], frames=len(frames),
                corrupt_packets=corrupt, corrupt_frames=stats["decode_errors"], **tags,
                signalstats=stats, display_sane=sane, strict_delivery="FAIL" if issues else "PASS",
                issues=issues, opening_tone=tone, opening_Y_MAE=dict(bt709=tone["mae"], bt601=tone["mae_bt601"]))


def comparison(path, size, regions):
    """Test the actual sheet geometry and a P05 one-pixel pattern of its sampled colors."""
    w, h = size
    stream, = probe(path, "stream=width,height")["streams"]
    require((stream["width"], stream["height"]) == size, "Comparison sheet layout changed")

    def sheet(fmt=None):
        filters = "format=rgb24"
        if fmt:
            filters += (",scale=flags=bilinear:in_range=full:out_range=limited:out_color_matrix=bt709,"
                        f"format={fmt},scale=flags=bilinear:in_range=limited:out_range=full:"
                        "in_color_matrix=bt709,format=rgb24")
        data = ffmpeg(path, "-filter_threads", "1", "-vf", filters, "-frames:v", "1",
                      "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1")
        return np.frombuffer(data, np.uint8).reshape(h, w, 3)

    pixels = sheet()
    rgb444, rgb420 = sheet("yuv444p"), sheet("yuv420p")
    results = {}
    for label, (x, y, right, bottom), ink, paper in regions:
        patch = pixels[y:bottom, x:right]
        # Text cores occupy the brightest 5% of these text-only rectangles.
        # For a one-row rule use the entire line. Sample the blank strip above.
        lum = (patch * LUMA).sum(axis=2)
        mask = lum >= np.quantile(lum, .95) if bottom - y > 1 else np.ones(lum.shape, bool)
        fg = np.rint(np.median(patch[mask], axis=0)).astype(int)
        bg = np.rint(np.median(pixels[y-8:y-4, x:right], axis=(0, 1))).astype(int)
        measured = color_audit.chroma_subsampling_probe(fg, bg, stripe_width=1, ffmpeg_bin=FFMPEG)

        def stripe_contrast(key):
            a, b = np.asarray(measured["means"][key])
            return float((a-b) @ LUMA)

        def sheet_contrast(frame):
            # Hold the original mask fixed so a vanished stroke cannot leave the measurement.
            a = frame[y:bottom, x:right][mask].mean(axis=0)
            b = frame[y-8:y-4, x:right].mean(axis=(0, 1))
            return float((a-b) @ LUMA)

        reference = float((np.array(ink) - paper) @ LUMA)
        source, full, sub = map(sheet_contrast, (pixels, rgb444, rgb420))
        stripes = {key: stripe_contrast(key) for key in ("original", "yuv444p", "yuv420p")}
        # Allow 8 luma codes for JPEG/rasterization and 4 for each 8-bit round trip.
        require(abs(source-reference) <= 8 and abs(full-source) <= 4 and abs(sub-source) <= 4,
                f"{label} contrast mismatch (design, JPEG, 444, 420) {reference, source, full, sub}")
        require(all(abs(v-stripes["original"]) <= 4 for v in stripes.values()),
                f"{label} one-pixel contrast mismatch {stripes}")
        results[label] = dict(roi=[x, y, right, bottom], foreground=fg.tolist(), background=bg.tolist(),
                              delta_Y=source, delta_Y_444=full, delta_Y_420=sub, retention=sub/full,
                              stripe_probe=dict(width=1, delta_Y=stripes, delta_RB_444=measured["yuv444p"],
                                                delta_RB_420=measured["yuv420p"]))
    return dict(regions=results)


def published_group(folder):
    """Only a non-placeholder verification record publishes a v0.2 group."""
    # The assemblers default to final/. Prefer an explicit edits/ release.
    for directory in (folder, folder.with_name("final")):
        marker = directory / "verification.json"
        if not marker.is_file():
            continue
        data = json.loads(marker.read_text(encoding="utf-8"))
        if data["placeholder"] is True:
            continue
        require(data["placeholder"] is False and isinstance(data["results"], dict),
                f"Invalid {marker}")
        return dict(directory=directory, results=data["results"])
    return dict(status="SKIP", reason="No finished verification.json")


def receipt_deliveries(sample, strict):
    project = ROOT / ".work" / sample
    folder, inventory = RECEIPT_GROUPS[sample]
    final = project / folder
    results = None
    if sample in OPTIONAL_SAMPLES:
        group = checked(published_group, final)
        if group["status"] != "PASS":
            return {cut: group for cut in inventory}
        final, results = group["directory"], group["results"]
        required = True
    elif sample in ("key", "tear"):
        required = final.exists() or (strict and any(
            p.is_file() for sub in ("frames", "smoke") for p in (project / sub).rglob("*.png")))
    else:
        required = strict and final.exists()
    cuts = {}
    for cut, (key, count) in inventory.items():
        path = final / (cut + ".mp4")
        cuts[cut] = checked(video, path, key, project / "frames", count, results,
                            optional=None if required else path)
    return cuts


def inventory_controls():
    """Simulate missing deliveries without renaming any real file or writing fixtures."""
    from io import BytesIO
    from unittest.mock import patch

    frame = ROOT / ".work/key/frames/Cam_Wide/0000.png"
    with patch.object(Path, "is_file", lambda p: p == frame):
        for final, frames, strict, expected in (
            (False, [], True, "SKIP"),
            (False, [frame], False, "SKIP"),
            (False, [frame], True, "FAIL"),
            (True, [], False, "FAIL"),
        ):
            with patch.object(Path, "exists", return_value=final), patch.object(Path, "rglob", return_value=frames):
                statuses = [v["status"] for v in receipt_deliveries("key", strict).values()]
                require(statuses == [expected, expected], f"Unexpected Key inventory {statuses}")

    for sample, count in (("firstlight", 1), ("tear", 2)):
        for present, expected in ((False, "SKIP"), (True, "FAIL")):
            with patch.object(Path, "exists", lambda p: present and not p.suffix), \
                    patch.object(Path, "is_file", return_value=False), \
                    patch.object(Path, "rglob", return_value=[]):
                statuses = [v["status"] for v in receipt_deliveries(sample, strict=True).values()]
                require(statuses == [expected]*count, f"Unexpected {sample} inventory {statuses}")
    tear_frame = ROOT / ".work/tear/frames/0000.png"
    with patch.object(Path, "exists", return_value=False), \
            patch.object(Path, "is_file", lambda p: p == tear_frame), \
            patch.object(Path, "rglob", return_value=[tear_frame]):
        statuses = [v["status"] for v in receipt_deliveries("tear", strict=True).values()]
        require(statuses == ["FAIL", "FAIL"], f"Unexpected Tear rendered-frames inventory {statuses}")

    # No live edit reads. Once published, every named movie must be present.
    for sample, count in (("konbini", 1), ("scale_reveal", 3)):
        for record, expected in ((None, "SKIP"), ({"placeholder": True}, "SKIP"), ({}, "FAIL"),
                                 ({"placeholder": False, "results": {}}, "FAIL")):
            with patch.object(Path, "is_file", lambda p: record is not None and p.name == "verification.json"), \
                    patch.object(Path, "read_text", return_value=json.dumps(record)):
                statuses = [v["status"] for v in receipt_deliveries(sample, strict=True).values()]
                require(statuses == [expected]*count, f"Unexpected {sample} inventory {statuses}")

    # Exercise the real receipt verifier even before a full camera roll is published.
    movie = Path("edits/ScaleReveal_PolePass.mp4")
    key, count = RECEIPT_GROUPS["scale_reveal"][1][movie.stem]
    candidate = hashlib.sha256(b"movie").hexdigest()
    receipt = json.dumps(dict(tester="control", result="pass", metadata=dict(placeholder=False),
                              candidate_sha256=candidate, files={
                                  "../frames/Cam_PolePass/0000.png": hashlib.sha256(b"png").hexdigest()
                              })).encode()
    payload = {movie.name: b"movie", movie.with_suffix(".receipt.json").name: receipt, "0000.png": b"png"}
    valid = dict(frames=72, candidate_sha256=candidate, receipt_sha256=hashlib.sha256(receipt).hexdigest())
    with patch.object(Path, "open", lambda p, *args, **kwargs: BytesIO(payload[p.name])):
        verify_opening(movie, key, Path("frames"), count, {movie.stem: valid})
        windows = receipt.replace(b"/", b"\\\\")
        with patch.dict(payload, {movie.with_suffix(".receipt.json").name: windows}):
            verify_opening(movie, key, Path("frames"), count,
                           {movie.stem: dict(valid, receipt_sha256=hashlib.sha256(windows).hexdigest())})
        for field in ("candidate_sha256", "receipt_sha256"):
            try:
                verify_opening(movie, key, Path("frames"), count, {movie.stem: {**valid, field: "0"*64}})
            except ValueError:
                continue
            raise ValueError(f"Accepted mismatched {field}")

    for sample in ("tear", *OPTIONAL_SAMPLES):
        fixture = json.loads((ROOT / "samples" / sample / "sidecar.json").read_text(encoding="utf-8"))
        for data, expected in ((fixture, "PASS"), ({}, "FAIL"), (dict(fixture, shot="key"), "FAIL"),
                               (dict(fixture, frame=fixture["frame"] - 1), "FAIL"),
                               (dict(fixture, fps=25), "FAIL"), (dict(fixture, resolution=[1920, 1080]), "FAIL")):
            with patch.object(Path, "read_text", return_value=json.dumps(data)):
                require(checked(sidecar, sample)["status"] == expected, f"Invalid {sample} sidecar handling")


def controls():
    inventory_controls()
    p = color_audit.chroma_subsampling_probe(ffmpeg_bin=FFMPEG)
    require(abs(p["yuv444p"]-400) <= 2 and p["yuv420p"] == 0, "Equal-luma control did not collapse")
    legal = dict(YMIN=16, YMAX=235, YLOW=24, YHIGH=220, UMIN=16, VMIN=16, UMAX=240, VMAX=240,
                 SATMAX=158, brng_peak=0, brng_frames=0)

    def defects(tags=DISPLAY_TAGS, stats=legal, codec="h264", profile="High", level=41, shift=0., mae=0.,
                high_41=False):
        return delivery_issues(tags, stats, codec, profile, level, dict(mean_Y_diff=shift, mae=mae),
                               high_41=high_41)

    for profile in REVIEW_PROFILES:
        require(not defects(profile=profile), f"Rejected {profile}")
    require(not defects(high_41=True) and defects(high_41=True, level=40)
            and defects(high_41=True, profile="Main"), "Receipt-backed cuts must match High 4.1 exactly")
    for field in DISPLAY_TAGS:
        require(defects(tags=dict(DISPLAY_TAGS, **{field: "unknown"})), f"Missed missing {field}")
    require(defects(tags=dict(DISPLAY_TAGS, color_transfer="bt709")), "Missed camera transfer tag")
    require(defects(profile="High 4:4:4 Predictive") and defects(codec="hevc") and defects(level=51),
            "Missed incompatible viewing profile or level")
    ringing = dict(legal, YMIN=5, YMAX=252, brng_frames=120, brng_peak=MAX_BRNG)
    require(not defects(stats=ringing, shift=-2., mae=2.), "Rejected inclusive delivery limits")
    for key, value in (("YMIN", 0), ("YMAX", 255), ("YLOW", 15), ("YHIGH", 236),
                       ("UMIN", 15), ("VMAX", 241), ("SATMAX", 160), ("brng_peak", MAX_BRNG + .00001)):
        require(defects(stats=dict(ringing, **{key: value})), f"Missed unsafe {key}")
    require(defects(shift=-9.265) and defects(shift=2.01) and defects(mae=2.01),
            "Missed shadow loss, lift or spatial tone change")
    return dict(equal_luma_RB_444=p["yuv444p"], equal_luma_RB_420=p["yuv420p"],
                max_brng=MAX_BRNG, max_F0_Y_error=MAX_Y_ERROR)


def checked(fn, *args, optional=None):
    if optional is not None and not optional.exists():
        path = optional.relative_to(ROOT) if optional.is_relative_to(ROOT) else optional
        return dict(status="SKIP", missing=str(path))
    try:
        return {"status": "PASS", **fn(*args)}
    except (ValueError, TypeError, KeyError, IndexError, OSError, ArithmeticError, subprocess.SubprocessError) as exc:
        return dict(status="FAIL", error=str(exc))


def audit(test=False, strict=False):
    references = {"local AgX/sRGB": checked(ocio_reference, optional=OCIO)}
    cases = {name: checked(sidecar, name) for name in PLATES}
    plates = {}
    for name in PLATES:
        path = reference_plate(name)
        if cases[name]["status"] == "PASS":
            plates[name] = checked(plate, name, path, cases[name], optional=None if name == "lotus" else path)
    cuts = {}
    for cut, camera in CUTS.items():
        path = EDITS / (cut + ".mp4")
        cuts[cut] = checked(video, path, f"{camera}/0000.png", EDITS.parent / "frames", 120, optional=path)
    for sample in RECEIPT_GROUPS:
        cuts.update(receipt_deliveries(sample, strict))

    # Regions and nominal RGB fills from firstlight/source/assemble.py (SHEET)
    # and glint/source/comparison.py. Both JPEGs are review sheets, not movie titles.
    light = EDITS / "comparison.jpg"
    glint = ROOT / "samples/glint/candidates/04/comparison.jpg"
    ink = (238, 220, 192)
    paper = (16, 25, 30)
    chroma = {
        "firstlight": checked(comparison, light, (1580, 770), [
            ("title", (30, 22, 415, 58), ink, paper),
            ("conform", (1020, 26, 1500, 58), (231, 174, 100), paper),
            ("mechanism", (30, 80, 293, 106), (156, 213, 211), paper),
            ("F20", (348, 82, 389, 105), ink, paper),
        ], optional=light),
        "glint": checked(comparison, glint, (1760, 1468), [
            ("rule", (68, 1250, 1680, 1251), (60, 83, 85), (17, 25, 29))
        ], optional=glint),
    }
    if test:
        chroma["controls"] = checked(controls)
    checks = [item for group in (cases, plates, cuts, chroma, references) for item in group.values()]
    failed = any(item["status"] == "FAIL" for item in checks)
    delivery = "PASS"
    if any(cuts[name]["status"] == "SKIP" for name in CUTS):
        delivery = "INCOMPLETE"
    if any(c["status"] == "FAIL" or c.get("strict_delivery") == "FAIL" for c in cuts.values()):
        delivery = "FAIL"
    return dict(technical="FAIL" if failed else "PASS", strict_delivery=delivery,
                sidecars=cases, plates=plates, mp4=cuts, chroma=chroma, references=references)


def print_report(report):
    for section in ("sidecars", "plates", "mp4", "chroma", "references"):
        for name, result in report[section].items():
            if "error" in result or result["status"] == "SKIP":
                detail = result.get("error") or result.get("missing") or result.get("reason")
            elif section == "sidecars":
                detail = f'F{result["frame"]} {result["resolution"]} @ {result["fps"]} fps'
            elif section == "mp4":
                stats = result["signalstats"]
                w, h = result["resolution"]
                detail = (f'{result["frames"]} frames, {w}×{h} {result["fps"]} fps {result["pix_fmt"]}, '
                          f'{result["codec_name"]} {result["profile"]} level {result["level"]}, '
                          f'{result["corrupt_frames"]} corrupt, '
                          f'primaries {result["color_primaries"]}, transfer {result["color_transfer"]}, '
                          f'matrix {result["color_space"]}, range {result["color_range"]}, '
                          f'Y {stats["YMIN"]}–{stats["YMAX"]}, SATMAX {stats["SATMAX"]}, '
                          f'peak BRNG {stats["brng_peak"]:.6%}, mean {stats["brng_mean"]:.6%}, '
                          f'strict {result["strict_delivery"]}')
                if result["issues"]:
                    detail += ", " + ", ".join(result["issues"])
                tone = result["opening_tone"]
                detail += (f', F0 Y PNG {tone["reference_mean_Y"]:.6f} → decoded {tone["decoded_mean_Y"]:.6f}'
                           f' (Δ {tone["mean_Y_diff"]:+.6f}, MAE {tone["mae"]:.6f}), '
                           f'F0 BRNG {stats["brng_f0"]:.6%}')
            elif "regions" in result:
                detail = ", ".join(f'{key} ΔY′ 444/420 {v["delta_Y_444"]:.2f}/{v["delta_Y_420"]:.2f}'
                                   for key, v in result["regions"].items())
            else:
                detail = " ".join(f"{k}={v}" for k, v in result.items() if k not in ("status", "sha256"))
            print(result["status"], section, name, detail)
    count = sum(case["status"] == "PASS" for case in report["sidecars"].values())
    videos = [v for v in report["mp4"].values() if v["status"] != "SKIP"]
    passed = sum(v.get("strict_delivery") == "PASS" for v in videos)
    print(f'Technical checks {report["technical"]}, {count}/{len(report["sidecars"])} sidecars, '
          f'{passed}/{len(videos)} HD MP4s, '
          f'strict sRGB 1-13-1 delivery {report["strict_delivery"]}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", help="also run negative and boundary controls")
    parser.add_argument("--json", action="store_true", help="emit a single JSON report")
    parser.add_argument("--strict", action="store_true",
                        help="require First Light A/B/LateLock, Key and Tear after renders, Cut C "
                             "when built, and published Konbini and Scale Reveal cuts")
    args = parser.parse_args()
    report = audit(args.test, args.strict)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    else:
        print_report(report)
    return int(report["technical"] != "PASS" or (args.strict and report["strict_delivery"] != "PASS"))


if __name__ == "__main__":
    sys.exit(main())
