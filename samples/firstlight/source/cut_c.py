"""《启明》C「藏因」. Hold on the dial through the latch. Reveal the shutter at F76.

Run from the Lab root with python3 -B samples/firstlight/source/cut_c.py.
Only the edit changes. Both 120-frame rolls and the F46 mix come from the A/B shoot.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess as sp
import sys

import assemble as first
from assemble import A, B, DIAL, MECH, require, save
from directing.staging import compare_cut_rhythm
from edit.timeline import Segment, Timeline
from runtime import add_flow_options, resolve_flow, VALID_CYCLES_DEVICES
from review import qc
from tools.job_guard import job_guard


C = "CutC_WithheldCause"
MOVIE = Path(C + ".mp4")
RECEIPT = Path(C + ".receipt.json")


def read(path):
    return Path(path).read_text(encoding="utf8")


def baseline(edits):
    """Verify the current A/B media and the actual master name in the F46 mix."""
    index = edits / "verification.json"
    previous = json.loads(read(index))
    require(not previous["placeholder"], "A/B must be the full conform")
    session = edits / "sound/F46/mix_manifest.json"
    mix = json.loads(read(session))
    require(mix["extra"]["latch_frame"] == 46 and mix["extra"]["latch_sample"] == 92000,
            "Wrong latch mix")
    # sound.py ships this master as FirstLight.wav. Never render or rename it.
    master = session.with_name("Master_F46.wav")
    if not master.exists():
        master = session.with_name("FirstLight.wav")
    require(qc.sha256(master) == mix["files"].get(master.name), "F46 master mismatch")
    shared = [session, master, edits / "render-manifest.json"]
    deps = [index, *shared]
    for name in (A, B):
        movie = edits / (name + ".mp4")
        proof = edits / (name + ".receipt.json")
        # This is a media conform. Historical build tools (e.g. job_guard)
        # may have moved on. Bind every input we use from those receipts.
        expected = previous["results"][name]
        require(qc.sha256(proof) == expected["receipt_sha256"], f"Changed receipt: {name}")
        record = json.loads(read(proof))
        require(record["result"] == "pass" and record["metadata"]["latch"] == 46 and
                qc.sha256(movie) == record["candidate_sha256"] == expected["candidate_sha256"],
                f"Changed comparison cut: {name}")
        evidence = [edits / (name + ".qc.json"), edits / "timelines" / (name + ".json")]
        for path in shared + evidence:
            require(qc.sha256(path) == record["files"][path.relative_to(edits).as_posix()],
                    f"Changed {name} input: {path}")
        deps.extend([movie, proof, *evidence])
    return master, deps


def timeline(master):
    video = [Segment("Dial", "media/Cam_Dial.mp4", (0, 120), 0, 76, 0),
             Segment("Reveal", "media/Cam_Mech.mp4", (0, 120), 76, 120, 76)]
    audio = [[Segment("Master_F46", os.path.relpath(master), (0, 120), 0, 120, 0)]]
    cues = [dict(id="strain", domain="audio", frame=6),
            dict(id="latch_hit", domain="audio", frame=46, beat=3, offset=1),
            dict(id="part", domain="visual", frame=54),
            dict(id="reveal", domain="edit", frame=76)]
    return Timeline(video, audio, "24", 48000, cues, dict(bpm=96, origin=0), 1280, 720, C)


def check_media(tl, movies, master):
    plates = {s.source: first.thumbnail_stream(s.source) for s in tl.video}
    # Shared A/B gates run qc.scan, qc.av_report, all 120 PTS and a frame-wise conform.
    report = first.review(MOVIE, tl, plates, dry=False)
    require(report["decoded"]["cuts"] == [76], report["decoded"])
    stream = json.loads(sp.check_output([
        os.environ.get("FFPROBE_BIN", "ffprobe"), "-v", "error", "-select_streams", "v:0",
        "-show_streams", "-of", "json", MOVIE]))["streams"][0]
    expected = dict(codec_name="h264", profile="High", level=41, pix_fmt="yuv420p",
                    width=1280, height=720, color_range="tv", color_primaries="bt709",
                    color_transfer="iec61966-2-1", color_space="bt709")
    require(all(stream[k] == v for k, v in expected.items()), stream)
    reference = first.samples(master).astype("<f4").tobytes()
    for path in movies:
        pcm = sp.check_output(first.CMD + ["-i", path, "-map", "0:a:0", "-f", "f32le", "-"])
        require(pcm == reference, f"Decoded PCM differs from F46 mix in {path}")
    report.update(stream=expected, video_sha256=first.video_hash(MOVIE), latch_frame=46,
                  master_sha256=qc.sha256(master), identical_pcm=[p.name for p in movies])
    return save(C + ".qc.json", report)


def rhythm(edits, report):
    # All timelines use ../media/<camera>.mp4 and the same frame origin.
    a, b = [edits / (name + ".qc.json") for name in (A, B)]
    pairs = {}
    for key, left, right, spans in (
        ("AB", a, b, [[0, 34], [54, 62]]),
        ("AC", a, report, [[0, 54], [76, 120]]),
        ("BC", b, report, [[34, 62], [76, 120]]),
    ):
        stats = compare_cut_rhythm(left, right)
        require(stats["interval_basis"] == "source_frame" and stats["differing_intervals"] == spans, stats)
        pairs[key] = stats
    return save("rhythm_ABC.json", pairs)


# Pillow lives in a separate interpreter on the original editing host.
SHEET = r"""
from PIL import Image, ImageDraw, ImageFont
import subprocess, sys

out = Image.new("RGB", (1640, 900), "#0f171d")
draw = ImageDraw.Draw(out)
def label(x, y, text, size, color="#f7ead3"):
    for face in ('/System/Library/Fonts/Supplemental/Arial Bold.ttf', 'DejaVuSans.ttf', 'arial.ttf'):
        try:
            font = ImageFont.truetype(face, size)
            break
        except OSError:
            continue
    else:
        font = ImageFont.load_default()
    draw.text((x, y), text, font=font, fill=color)

label(28, 23, "FIRST LIGHT    /    ONE LATCH, THREE CUTS", 26)
label(1318, 27, "24 FPS     /     F46 AUDIO", 19, "#deb171")
frames = [20, 46, 68, 92]
select = "+".join(r"eq(n\,%d)" % f for f in frames)
for row, movie in enumerate(sys.argv[2:]):
    y = 80 + 270 * row
    label(28, y, ["A    MECHANISM     /     54", "B    MORNING LIGHT     /     34 + 62",
                  "C    WITHHELD CAUSE     /     76"][row], 17, "#97ccc8")
    data = subprocess.check_output([sys.argv[1], "-v", "error", "-i", movie, "-an",
        "-vf", "select=" + select + ",scale=384:216:flags=lanczos", "-fps_mode", "passthrough",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
    strip = Image.frombytes("RGB", (384, 216 * len(frames)), data)
    for col, frame in enumerate(frames):
        x = 28 + 400 * col
        out.paste(strip.crop((0, 216 * col, 384, 216 * (col + 1))), (x, y + 30))
        label(x + 337, y, "F%d" % frame, 17, "#f6bb66" if frame == 46 else "#f7ead3")
out.save("comparison_ABC.jpg", quality=95, subsampling=0)
"""


def conform(root, out, flow):
    edits = root / "edits"
    master, deps = baseline(edits)
    out.mkdir(parents=True, exist_ok=True)
    if any(p.name != ".previous" for p in out.iterdir()):
        raise FileExistsError(f"Preserve the previous cut and pass --out with an empty directory: {out}")
    os.chdir(out)
    res, inputs = first.sources(root, dry=False)
    manifest = Path("render-manifest.json")
    info = json.loads(read(manifest))
    require(res == [1280, 720] and len(info["devices"]) == 1
            and info["devices"][0] in VALID_CYCLES_DEVICES and len(info["inputs"]) == 240
            and info["inputs"] == json.loads(read(edits / manifest))["inputs"], "Changed A/B negatives")
    print("Verified 240 Cycles PNGs with matching A/B provenance. Master", master, flush=True)
    tl = timeline(master)
    files = tl.export(Path("timelines") / C)
    require(Timeline.load(files["json"]).project() == tl.project(), "Timeline round trip")
    tl.render(MOVIE)
    movies = [edits / (A + ".mp4"), edits / (B + ".mp4"), MOVIE]
    report = check_media(tl, movies, master)
    pairs = rhythm(edits, report)
    py = os.getenv("STUDIO_LAB_PYTHON") or sys.executable
    sp.run([py, "-B", "-c", SHEET, first.FF, *movies], check=True)

    shot = dict(id="EDIT", check="When did you identify the cause of the light? What did you see?",
                require_evidence=True, **{"in": 0, "out": tl.frames})
    plan = save(C + ".flow.json", dict(intent="First Light / Withheld Cause", width=tl.width,
                height=tl.height, fps=str(tl.fps), frames=tl.frames, audio=True, cfr=True, rotation=0,
                grid=tl.grid, cues=list(tl.cues), shots=[shot]))
    deps.extend([*inputs, manifest, *files.values(), *[s.source for s in tl.video],
                 plan, report, pairs, "comparison_ABC.jpg", __file__, first.__file__, qc.__file__,
                 sys.modules[Timeline.__module__].__file__, sys.modules[compare_cut_rhythm.__module__].__file__])
    qc.write_receipt(RECEIPT, MOVIE, [os.path.relpath(p) for p in deps],
                     tester="First Light / Withheld Cause 1.0",
                     metadata=dict(frames=[0, 120], fps="24", cuts=tl.cuts, latch=46, rate=tl.rate,
                                   master=os.path.relpath(master), source_frames=240, placeholder=False))
    digest = qc.sha256(RECEIPT)
    qc.verify_receipt(RECEIPT, MOVIE, receipt_sha256=digest)
    state = "skipped"
    if flow:
        sp.run([sys.executable, "-B", flow, plan, "check", "EDIT", MOVIE, "--evidence", RECEIPT], check=True)
        event = json.loads(read(next((Path(".video-studio") / plan.name).glob("event-*.json"))))
        require(event["job"] == "EDIT" and event["state"] == "watch"
                and event["proof"][RECEIPT.name] == digest, "Missing Flow proof")
        state = event["state"]
    result = dict(candidate_sha256=qc.sha256(MOVIE), receipt_sha256=digest, flow=state)
    save("verification.json", dict(placeholder=False, results={C: result}))
    print("PASS", out / MOVIE, tl.cuts, json.loads(read(report))["av"], result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=first.LAB / ".work/firstlight")
    parser.add_argument("--out", type=Path)
    add_flow_options(parser)
    args = parser.parse_args()
    flow = resolve_flow(args)
    dest = (args.out or args.root / "edits/cut_c").resolve()
    with job_guard(work_dir=dest):
        conform(args.root.resolve(), dest, flow)
