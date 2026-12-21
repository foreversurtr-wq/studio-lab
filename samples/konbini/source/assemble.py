"""Last Warm Light. Conform the four camera rolls and one locked, sample-exact master."""
from __future__ import annotations

import argparse
from colorsys import rgb_to_hsv
from fractions import Fraction
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess as sp
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
WORK = LAB / ".work/konbini"
SIDECAR = HERE.parent / "sidecar.json"
sys.path[:0] = [str(LAB), str(LAB / "collections")]
from runtime import add_flow_options, resolve_flow, find_tool, sheet_font, VALID_CYCLES_DEVICES
for binary in ("ffmpeg", "ffprobe"):
    os.environ.setdefault(binary.upper() + "_BIN", find_tool(binary))
FF = [os.environ["FFMPEG_BIN"], "-v", "error", "-xerror", "-nostdin"]
os.environ["PATH"] = str(Path(FF[0]).parent) + os.pathsep + os.environ["PATH"]

import numpy as np
from edit.timeline import Segment, Timeline, SRGB_TO_BT709, h264_args
from post.color_audit import validate_shot_sidecar
from review import qc
from tools.job_guard import job_guard

SIZE = (1280, 720)
FPS, RATE, LENGTH, SHOT = 24, 48000, 576, 144
CAMERAS = ("Cam_01_Approach", "Cam_02_RainWindow", "Cam_03_WarmCoffee", "Cam_04_BeaconPullback")
SMOKE = ((24, 120), (168, 264), (312, 408), (456, 552))
LABELS = ("Approach", "Rain Window", "Warm Coffee", "Beacon Pullback")
TAGS = dict(codec_name="h264", profile="High", level=41, pix_fmt="yuv420p",
            color_primaries="bt709", color_transfer="iec61966-2-1", color_space="bt709", color_range="tv")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf8")
    return path


def probe(path, select, entries):
    return json.loads(sp.check_output([os.environ["FFPROBE_BIN"], "-v", "error", "-select_streams",
                                      select, "-show_entries", entries, "-of", "json", path]))


def sources(root, dry):
    """Check every frame before starting FFmpeg. Different shots may be supersampled."""
    spec = json.loads(SIDECAR.read_bytes())
    validate_shot_sidecar(spec)
    require(spec["shot"] == "konbini" and spec["display"] == "sRGB" and spec["fps"] == FPS
            and tuple(spec["resolution"]) == SIZE and spec["viewing_target"]["crf"] == 16
            and all(spec["viewing_target"].get(k) == v for k, v in TAGS.items()), "P05 target mismatch")
    audio = root / "sound/master.wav"
    manifest = audio.with_name("mix_manifest.json")
    mix = json.loads(manifest.read_bytes())
    chimes = [(e["frame"], e["anchor_sample"]) for e in mix["events"] if e["event_id"] == "door_chime"]
    require(chimes == [(252, 504000)] and mix["rate"] == RATE and mix["samples"] == 1152000
            and mix["files"][audio.name] == qc.sha256(audio), "Wrong master, clock or door chime")
    stream, = probe(audio, "a", "stream=codec_name,channels,sample_rate")["streams"]
    require((stream["codec_name"], stream["channels"], int(stream["sample_rate"])) ==
            ("pcm_s24le", 2, RATE), stream)
    blend = root / "Konbini.blend"
    digest = qc.sha256(blend)
    renderer = HERE / "render.py"
    renderer_hash = qc.sha256(renderer)
    deps = [SIDECAR, Path(__file__).resolve(), HERE / "scene.py", renderer, HERE / "sound.py", blend, manifest]
    for name, checksum in mix["files"].items():
        path = audio.parent / name
        require(audio.parent in path.resolve().parents and qc.sha256(path) == checksum, f"Stale sound file {name}")
        deps.append(path)
    samples, plates = {}, {}
    for index, camera in enumerate(CAMERAS):
        frames = SMOKE[index] if dry else range(index*SHOT, (index+1)*SHOT)
        for f in frames:
            image = root / "frames" / f"{f:04}.png"
            meta = image.with_suffix(".json")
            info = json.loads(meta.read_bytes())
            if not plates:
                backend = info["device"]
            spp = info["samples"]
            require(info["frame"] == f and info["camera"] == camera and info["device"] in VALID_CYCLES_DEVICES
                    and info["device"] == backend
                    and info["renderer_sha256"] == renderer_hash
                    and info["blend_sha256"] == digest and type(spp) is int and spp >= 24
                    and (not dry or spp == 24) and samples.setdefault(camera, spp) == spp
                    and info["sha256"] == qc.sha256(image), f"Stale or inconsistent render at F{f}")
            with image.open("rb") as fp:
                head = fp.read(26)
            require(len(head) == 26 and head[:8] == b"\x89PNG\r\n\x1a\n"
                    and struct.unpack(">II", head[16:24]) == SIZE and head[24:26] == bytes([8, 2]),
                    f"Expected HD RGB PNG at F{f}")
            deps.extend((image, meta))
            plates[f] = info["sha256"]
    return audio, samples, deps, plates


def holds(folder, index, output):
    """Two static plates per roll, with eight blended frames between them and no extra cut."""
    from PIL import Image, ImageDraw

    font = sheet_font("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 16)

    def labeled(f):
        with Image.open(folder / f"{f:04}.png") as source:
            image = source.convert("RGB")
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((24, 24, 433, 62), radius=5, fill="#161e29")
        draw.rectangle((24, 24, 28, 62), fill="#ffb364")
        draw.text((42, 43), "SMOKE  /  HOLD", fill="#ffbd78", font=font, anchor="lm")
        draw.text((182, 43), f"{index+1:02}   {LABELS[index]}", fill="#f3ebe2", font=font, anchor="lm")
        draw.text((416, 43), f"F{f:03}", fill="#ffbd78", font=font, anchor="rm")
        return image

    first, last = map(labeled, SMOKE[index])
    args = ["-f", "rawvideo", "-video_size", "1280x720", "-pix_fmt", "rgb24",
            "-framerate", str(FPS), "-i", "pipe:0"]
    with sp.Popen([*FF, *args, *output], stdin=sp.PIPE) as ff:
        a, b = first.tobytes(), last.tobytes()
        for i in range(SHOT):
            frame = a if i < 68 else b if i >= 76 else Image.blend(first, last, (i-67)/9).tobytes()
            ff.stdin.write(frame)
        ff.stdin.close()
        require(ff.wait() == 0, "Still roll encode failed")


def previous_rolls(previous):
    """Only the unchanged portions of a prior full conform are eligible for reuse."""
    receipt = previous / "Konbini.receipt.json"
    try:
        result = json.loads((previous / "verification.json").read_bytes())["results"]["Konbini"]
        data = json.loads(receipt.read_bytes())
        files = data["files"]
        if (data["result"] == "pass" and data["metadata"]["placeholder"] is False
                and qc.sha256(receipt) == result["receipt_sha256"]
                and files[os.path.relpath(__file__, previous)] == qc.sha256(__file__)):
            return files
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def edit(root, out, dry, audio, plates):
    folder = root / "frames"
    (out / "rolls").mkdir()
    previous = root / "final"
    cached = {} if dry else previous_rolls(previous)
    video, reused = [], []
    for i, camera in enumerate(CAMERAS):
        dest = out / "rolls" / f"{i+1:02}.mp4"
        rel = dest.relative_to(out)
        old = previous / rel
        start = i * SHOT
        # Raw RGB plates carry no tags. Mark the display values before the matrix conversion.
        convert = "setparams=color_primaries=bt709:color_trc=iec61966-2-1," + SRGB_TO_BT709
        encode = ["-frames:v", str(SHOT), "-vf", convert, "-fps_mode", "passthrough",
                  "-an", *h264_args(crf=8), dest]
        if dry:
            holds(folder, i, encode)
        elif (old.is_file() and cached.get(str(rel)) == qc.sha256(old)
              and all(cached.get(f"../frames/{f:04}.png") == plates[f] for f in range(start, start + SHOT))):
            shutil.copyfile(old, dest)
            reused.append(camera)
        else:
            sp.run([*FF, "-framerate", str(FPS), "-start_number", str(start), "-start_number_range", "1",
                    "-i", folder / "%04d.png", *encode], check=True)
        video.append(Segment(camera, dest, (0, SHOT), 0, SHOT, start))
    master = Segment("master", audio, (0, LENGTH), 0, LENGTH, 0)
    cues = [dict(id="door_chime", frame=252, domain="audio"),
            dict(id="interior", frame=288, domain="edit"),
            dict(id="rack_focus", frame=330, domain="visual"),
            dict(id="match_cut", frame=432, domain="edit")]
    tl = Timeline(video, [(master,)], FPS, RATE, cues, width=SIZE[0], height=SIZE[1],
                  name="Last Warm Light" + (" / SMOKE HOLDS" if dry else ""))
    require(tl.cuts == [144, 288, 432] and tl.audio_anchors()["door_chime"]["sample"] == 504000,
            "Wrong edit or J-cut")
    exports = tl.export(out / "timeline")
    require(Timeline.load(exports["json"]) == tl, "Timeline round trip failed")
    return tl, [*exports.values(), *(Path(s.source) for s in video)], reused


def thumbnails(path):
    raw = sp.check_output([*FF, "-i", path, "-map", "0:v:0", "-vf", "scale=96:54:flags=area,format=rgb24",
                           "-fps_mode", "passthrough", "-f", "rawvideo", "-"])
    return np.frombuffer(raw, np.uint8).reshape(-1, 54, 96, 3).astype(np.int16)


def pcm(path):
    return sp.check_output([*FF, "-i", path, "-map", "0:a:0", "-f", "s24le", "-"])


def palette_check(movie):
    """Check fixed wall, window and reflection regions after 4:2:0 delivery.

    Coordinates are on the 640×360 blocking monitor. These three timeline
    frames carry the same source plate in the smoke edit and the full edit.
    """
    boxes = {
        24: ((310, 30, 550, 147), (300, 191, 449, 275), (295, 300, 444, 354)),
        120: ((141, 35, 481, 85), (120, 145, 248, 245), (140, 320, 230, 352)),
        552: ((270, 30, 444, 173), (255, 216, 424, 255), (265, 296, 418, 348)),
    }
    select = "+".join(f"eq(n\\,{n})" for n in boxes)
    raw = sp.check_output([*FF, "-i", movie, "-vf", f"select={select},format=rgb24",
                           "-fps_mode", "passthrough", "-f", "rawvideo", "-"])
    frames = np.frombuffer(raw, np.uint8).reshape(len(boxes), SIZE[1], SIZE[0], 3)
    metrics = {}
    for rgb, (n, regions) in zip(frames, boxes.items()):
        median = [np.median(rgb[2*y:2*v, 2*x:2*u], axis=(0, 1)) for x, y, u, v in regions]
        hue = [360*rgb_to_hsv(*m)[0] for m in median]
        split = abs((hue[0]-hue[1]+180) % 360-180)
        require(split > 120 and 165 < hue[0] < 235 and 5 < hue[1] < 52
                and abs(hue[1]-hue[2]) < 20 and all(np.ptp(m) > 20 for m in median),
                f"Lost warm/cool separation or road reflection at F{n}: {hue}")
        metrics[n] = dict(wall_window_spill_hsv_deg=hue, separation_deg=split,
                          median_rgb=[m.tolist() for m in median])
    return metrics


def review(movie, tl, dry, samples):
    common = ("width", "height", "pix_fmt", "color_space", "color_primaries", "color_transfer", "color_range")
    fields = ",".join(common)
    info = probe(movie, "v", f"stream={fields},codec_name,profile,level,time_base:frame={fields},pts,duration")
    stream, = info["streams"]
    require(all(stream.get(k) == v for k, v in TAGS.items()), stream)
    tick = Fraction(stream["time_base"])
    require(len(info["frames"]) == LENGTH and (stream["width"], stream["height"]) == SIZE, stream)
    for i, frame in enumerate(info["frames"]):
        require(frame["pts"] * tick * FPS == i and frame["duration"] * tick * FPS == 1
                and all(frame.get(k) == stream[k] for k in common), f"Frame clock or color at F{i}")
    av = qc.av_report(movie)
    require(av["sync"] and av["samples"] == 1152000 and av["rate"] == RATE and not av["clipped_samples"]
            and -19.5 <= av["integrated_lufs"] <= -16.5 and av["true_peak_dbfs"] <= -2, av)
    master = pcm(tl.audio[0][0].source)
    require(len(master) == 1152000*6 and pcm(movie) == master, "Decoded ALAC differs from locked master")
    reference = np.concatenate([thumbnails(s.source)[s.start:s.end] for s in tl.video])
    mae = np.abs(thumbnails(movie) - reference).mean(axis=(1, 2, 3))
    require(mae.max() < 3, f"Wrong picture at F{mae.argmax()} (thumbnail MAE {mae.max():.3f})")
    # Shot 4's rapid pullback across the dense backlit shelf facade peaks at MAD 34.69/255
    # (F450-460, dLuma <= 2.1/255), whereas all three real picture cuts exceed MAD 82/255.
    scan = qc.scan(movie, tl, cut=42)
    require(scan["frames"] == scan["scanned"] == LENGTH and scan["comparison"]["ok"], scan["comparison"])
    for e in scan["events"]:
        if e["kind"] == "luma_jump" and e["frame"] in tl.cuts:
            continue
        if dry and e["kind"] == "freeze":
            continue
        raise ValueError(f"Unexpected QC event {e}")
    return dict(placeholder=dry, plates=SMOKE if dry else None, samples_per_pixel=samples,
                tags=TAGS, decoded=scan, palette=palette_check(movie), av=av,
                max_thumbnail_mae=float(mae.max()), pcm_max_delta=0)


def check_flow(out, plan, movie, receipt, digest, flow):
    # A single review job covers the whole assembly. The four shot boundaries live on V1.
    p = sp.run([sys.executable, "-B", flow, plan, "check", "EDIT", movie, "--evidence", receipt],
               cwd=out, text=True, capture_output=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    require(p.returncode == 0, f"Video Studio check failed: {(p.stderr+p.stdout)[-1500:]}")
    event_path, = (out / ".video-studio" / plan.name).glob("event-*.json")
    event = json.loads(event_path.read_bytes())
    require(event["job"] == "EDIT" and event["state"] == "watch"
            and event["proof"][receipt.name] == digest
            and event["proof"][movie.name] == qc.sha256(movie), "Unverified flow event")
    return str(event_path.relative_to(out))


def assemble(root, out, dry, flow=None):
    audio, samples, files, plates = sources(root, dry)
    tl, edits, reused = edit(root, out, dry, audio, plates)
    movie = tl.render(out / "Konbini.mp4")
    stats = review(movie, tl, dry, samples)
    report = save(movie.with_suffix(".qc.json"), stats)
    plan = save(out / "plan.json", dict(intent=tl.name, fps=str(FPS), frames=LENGTH, audio=True,
                cfr=True, rotation=0, width=tl.width, height=tl.height, cues=tl.cues,
                shots=[{"id": "EDIT", "in": 0, "out": LENGTH, "audio": True, "require_evidence": True,
                        "check": "Listen for the door chime before the interior cut. Check the warm circle match."}]))
    receipt = movie.with_suffix(".receipt.json")
    rec = qc.write_receipt(receipt, movie, [os.path.relpath(p, out) for p in [*files, *edits, report, plan]],
                           tester="Studio Lab Konbini conform 0.2",
                           metadata=dict(placeholder=dry, frames=[0, LENGTH], cuts=tl.cuts, fps=FPS, rate=RATE,
                                         door_chime_sample=504000))
    digest = qc.sha256(receipt)
    qc.verify_receipt(receipt, movie, receipt_sha256=digest)
    event = check_flow(out, plan, movie, receipt, digest, flow) if flow else None
    result = dict(candidate_sha256=rec["candidate_sha256"], receipt_sha256=digest, files=len(rec["files"]),
                  reused_rolls=reused,
                  frames=LENGTH, cuts=stats["decoded"]["cuts"], flow="watch" if flow else "skipped", event=event,
                  max_thumbnail_mae=stats["max_thumbnail_mae"], pcm_max_delta=0, **stats["av"])
    save(out / "verification.json", dict(placeholder=dry, results={movie.stem: result}))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Conform only the eight labeled smoke holds")
    parser.add_argument("--root", type=Path, default=WORK, help="Work directory under .work/konbini")
    add_flow_options(parser)
    args = parser.parse_args()
    flow = resolve_flow(args)
    root = args.root.resolve(strict=True)
    require(root.is_relative_to(WORK), "Output must stay under .work/konbini")
    out = root / ("dry-run" if args.dry_run else "final")
    with job_guard(work_dir=root), TemporaryDirectory(dir=root, prefix=".conform-") as tmp:
        # Build one directory deep so all receipt and timeline paths survive the rename.
        result = assemble(root, Path(tmp), args.dry_run, flow)
        previous = out.with_suffix(".prev")
        require(not out.is_symlink() and not previous.is_symlink(), "Linked conform directory")
        with TemporaryDirectory(dir=root) as retired:
            if out.exists():
                if previous.exists():
                    previous.rename(Path(retired)/"older")
                out.rename(previous)
            try:
                Path(tmp).rename(out)
            except BaseException:
                if previous.exists() and not out.exists():
                    previous.rename(out)
                raise
    print("KONBINI", out, json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
