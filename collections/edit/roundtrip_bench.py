"""Verify the Studio Lab 24 fps straight-cut interchange subset and revision contracts.

Run with --test. Existing exports are read in place. All writes go to a disposable
directory. Times are zero-based and half-open. CMX carries reel numbers and
basenames, FCPXML/OTIO add media references and handles, and only the project
JSON preserves the cue table. Third-party NLE playback is outside this test.
"""
import argparse
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import NamedTuple
from unittest.mock import patch
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "collections"))
from edit.timeline import Segment, Timeline, _plan, _probe_source, analyze, snapshot


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def rejects(call, label):
    try:
        call()
    except ValueError:
        return
    raise AssertionError(f"{label} accepted an invalid time")


class Event(NamedTuple):
    """An independently decoded edit. CMX identity is a reel, otherwise a use ID."""
    start: int
    end: int
    at: int
    stop: int
    filename: str
    identity: str
    uri: str = None
    available: tuple = None


def absolute_sources(project, root):
    for row in project["tracks"].values():
        for segment in row:
            segment["source"] = str((root / segment["source"]).resolve())
    return project


def parse_project(path):
    project = json.loads(path.read_text(encoding="utf-8-sig"))
    tl = Timeline.load(path)
    portable = project.pop("media_base", None) == "."
    actual = tl.project()
    if portable:
        project.pop("source_root", None)
        check(all(not Path(s["source"]).is_absolute() for row in project["tracks"].values() for s in row),
              f"{path}: absolute media path")
        absolute_sources(project, path.parent)
        absolute_sources(actual, Path.cwd())
    check(actual == project, f"{path}: JSON fields lost or changed")
    check(tl.fps == 24 and tl.rate == 48000, f"{path}: expected 24 fps / 48 kHz")
    return tl, portable


def timecode(value):
    if re.fullmatch(r"[0-9]{2}(?::[0-9]{2}){3}", value):
        h, m, s, f = map(int, value.split(":"))
        if h < 24 and m < 60 and s < 60 and f < 24:
            return ((h * 60 + m) * 60 + s) * 24 + f
    raise ValueError(f"Invalid 24 fps non-drop timecode {value!r}")


def parse_edl(path, lane):
    lines = [line for line in path.read_text(encoding="utf8").splitlines() if line.strip()]
    check(lines[:2] == [f"TITLE: STUDIO LAB {lane}", "FCM: NON-DROP FRAME"], f"{path}: header")
    check(len(lines) % 2 == 0, f"{path}: incomplete event/comment pair")
    tag = "V" if lane == "V1" else "AA"
    events = []
    for i in range(2, len(lines), 2):
        fields = lines[i].split()
        check(len(fields) == 8 and fields[0] == f"{i // 2:03d}" and
              re.fullmatch(r"R[0-9]{7}", fields[1]) and fields[2:4] == [tag, "C"],
              f"{path}: malformed edit {lines[i]}")
        comment = re.fullmatch(r"\* FROM CLIP NAME: (.+)", lines[i + 1])
        check(comment, f"{path}: missing clip name for edit {fields[0]}")
        events.append(Event(*map(timecode, fields[4:]), comment[1], fields[1]))
    return events


def xml_frames(value):
    # The exporter reduces N/24s, including to whole seconds. Never round a tick.
    if re.fullmatch(r"[0-9]+(?:/[1-9][0-9]*)?s", value):
        frames = Fraction(value[:-1]) * 24
        if frames.denominator == 1:
            return int(frames)
    raise ValueError(f"Invalid or sub-frame FCPXML time {value!r}")


def one(parent, tag):
    nodes = parent.findall(tag)
    check(len(nodes) == 1, f"{parent.tag}: expected one {tag}, got {len(nodes)}")
    return nodes[0]


def parse_fcpxml(path, tl):
    root = ET.parse(path).getroot()
    check(root.tag == "fcpxml" and root.get("version") == "1.9", f"{path}: FCPXML version")
    resources = one(root, "resources")
    fmt = one(resources, "format").attrib
    assets = {a.attrib["id"]: a for a in resources.findall("asset")}
    check(len(assets) + 1 == len(resources) and fmt["id"] not in assets,
          f"{path}: duplicate or unknown resources")
    project = one(root, "library/event/project")
    seq = one(project, "sequence")
    check(project.get("name") == tl.name and seq.get("format") == fmt["id"] and
          xml_frames(fmt["frameDuration"]) == 1 and
          (int(fmt["width"]), int(fmt["height"])) == (tl.width, tl.height) and
          seq.get("tcFormat") == "NDF" and xml_frames(seq.attrib["tcStart"]) == 0 and
          xml_frames(seq.attrib["duration"]) == tl.frames, f"{path}: sequence or clock")
    tracks = {"V1": []}

    def clip(node, parent=None):
        c = node.attrib
        audio = parent is not None
        check(node.tag == "asset-clip" and c.get("enabled", "1") == "1" and
              c["srcEnable"] == ("audio" if audio else "video"),
              f"{path}: unexpected spine item {c}")
        asset = assets.pop(c["ref"])  # one resource per use in this dialect
        a = asset.attrib
        rep = one(asset, "media-rep").attrib
        check(rep["kind"] == "original-media", f"{path}: media representation")
        first = xml_frames(a["start"])
        available = (first, first + xml_frames(a["duration"]))
        start, duration, at = (xml_frames(c[k]) for k in ("start", "duration", "offset"))
        if audio:
            check(a.get("hasAudio") == "1" and re.fullmatch(r"-[1-9][0-9]*", c["lane"])
                  and len(node) == 0, f"{path}: connected audio {c}")
            lane = "A" + c["lane"][1:]
            # A connected offset is in the parent's source coordinate system.
            at += parent.at - parent.start
            check(parent.at <= at < parent.stop, f"{path}: wrong parent for {c['name']}")
        else:
            check("lane" not in c and a.get("hasVideo") == "1" and a.get("format") == fmt["id"],
                  f"{path}: primary video {c}")
            lane = "V1"
        event = Event(start, start + duration, at, at + duration, a["name"], c["name"],
                      rep["src"], available)
        tracks.setdefault(lane, []).append(event)
        for child in node:
            clip(child, event)

    for node in one(seq, "spine"):
        clip(node)
    check(not assets, f"{path}: unreferenced assets {list(assets)}")
    return tracks


def otio_time(time):
    if (time["OTIO_SCHEMA"] == "RationalTime.1" and time["rate"] == 24 and
            type(time["value"]) is int and time["value"] >= 0):
        return time["value"]
    raise ValueError(f"Invalid OTIO time {time}")


def otio_span(span):
    check(span["OTIO_SCHEMA"] == "TimeRange.1", f"Invalid OTIO range {span}")
    start, length = otio_time(span["start_time"]), otio_time(span["duration"])
    check(length > 0, f"Empty OTIO range {span}")
    return start, start + length


def parse_otio(path, tl):
    data = json.loads(path.read_text(encoding="utf8"))
    stack = data["tracks"]
    check(data["OTIO_SCHEMA"] == "Timeline.1" and data["name"] == tl.name and
          otio_time(data["global_start_time"]) == 0 and data["metadata"]["fps"] == "24" and
          data["metadata"]["sample_rate"] == tl.rate and stack["OTIO_SCHEMA"] == "Stack.1" and
          stack["source_range"] is None and not stack["effects"] and
          stack.get("enabled", True) is True, f"{path}: timeline or stack")
    tracks = {}
    for index, track in enumerate(stack["children"]):
        lane = "V1" if index == 0 else f"A{index}"
        check(track["OTIO_SCHEMA"] == "Track.1" and track["name"] == lane and
              track["kind"] == ("Video" if index == 0 else "Audio") and
              track["source_range"] is None and not track["effects"] and
              track.get("enabled", True) is True, f"{path}: track {lane}")
        events = tracks[lane] = []
        cursor = 0
        for item in track["children"]:
            start, end = otio_span(item["source_range"])
            stop = cursor + end - start
            check(not item["effects"] and item.get("enabled", True) is True,
                  f"{path}: disabled item or unexpected effect on {lane}")
            if item["OTIO_SCHEMA"] == "Gap.1":
                check(index and start == 0, f"{path}: invalid gap on {lane}")
            else:
                check(item["OTIO_SCHEMA"] == "Clip.1", f"{path}: expected clip on {lane}")
                ref = item["media_reference"]
                check(ref["OTIO_SCHEMA"] == "ExternalReference.1", f"{path}: media reference")
                events.append(Event(start, end, cursor, stop, ref["name"], item["name"],
                                    ref["target_url"], otio_span(ref["available_range"])))
            cursor = stop
        check(cursor == tl.frames, f"{path}: {lane} ends at F{cursor}, expected F{tl.frames}")
    return tracks


def cmx_reels(tl, media_root, *, per_lane=False):
    """Expected reel order for the entire project, or for historical per-list EDLs."""
    sources, reels = [], {}
    for lane, row in tl.tracks.items():
        if per_lane:
            sources.clear()
        reels[lane] = []
        for seg in row:
            source = (media_root / seg.source).resolve()
            if source not in sources:
                sources.append(source)
            reels[lane].append(f"R{sources.index(source)+1:07d}")
    return reels


def compare_tracks(path, tracks, tl, media_root, *, portable, reels=None):
    """Check both ends of every source and record interval, including audio gaps."""
    check(tracks.keys() == tl.tracks.keys(), f"{path}: unexpected lanes {list(tracks)}")
    peak = 0
    for lane, row in tl.tracks.items():
        actual = tracks[lane]
        check(len(actual) == len(row), f"{path} {lane}: got {len(actual)} of {len(row)} edits")
        for i, (s, event) in enumerate(zip(row, actual)):
            source = (media_root / s.source).resolve()
            stop = s.at + (s.end - s.start)
            if reels is not None:
                identity = (reels[lane][i],)
            else:
                if portable:
                    check(not urlsplit(event.uri).scheme and not event.uri.startswith("/"),
                          f"{path}: absolute media URI {event.uri}")
                    event = event._replace(uri=urljoin(path.as_uri(), event.uri))
                identity = (s.use_id, source.as_uri(), s.available)
            want = Event(s.start, s.end, s.at, stop, source.name, *identity)
            drift = max(abs(x-y) for x, y in zip(event[:4], want[:4]))
            peak = max(peak, drift)
            check(event == want, f"{path} {lane}/{s.use_id}: drift {drift}f\n"
                  f"  got {event}\n  expected {want}")
    return peak


def verify_bundle(prefix, media_root, expected=None, *, portable=True):
    tl, relative = parse_project(prefix.with_suffix(".json"))
    if expected is not None:
        check(relative == portable, f"{prefix}: expected portable={portable}")
        if not portable:
            check(all(Path(s.source).is_absolute() for row in tl.tracks.values() for s in row),
                  f"{prefix}: expected absolute source paths")
        check(absolute_sources(tl.project(), media_root) == absolute_sources(expected.project(), media_root),
              f"{prefix}: project round trip")
    files = {lane: prefix.with_suffix(".edl" if lane == "V1" else f".{lane}.edl")
             for lane in tl.tracks}
    check(set(prefix.parent.glob(prefix.name + ".*.edl")) == set(files.values()) - {files["V1"]},
          f"{prefix}: missing or extra audio EDL")
    lists = {lane: parse_edl(path, lane) for lane, path in files.items()}
    reels = cmx_reels(tl, media_root)
    # Unmarked projects on disk may be legacy edits or new portable=False exports.
    # Accept the old convention only as a complete set, never lane by lane.
    if expected is None and not relative:
        actual = {lane: [e.identity for e in row] for lane, row in lists.items()}
        if actual != reels:
            reels = cmx_reels(tl, media_root, per_lane=True)
    xml = parse_fcpxml(prefix.with_suffix(".fcpxml"), tl)
    otio = parse_otio(prefix.with_suffix(".otio"), tl)
    drift = max(compare_tracks(files["V1"], lists, tl, media_root, portable=relative, reels=reels),
                compare_tracks(prefix.with_suffix(".fcpxml"), xml, tl, media_root, portable=relative),
                compare_tracks(prefix.with_suffix(".otio"), otio, tl, media_root, portable=relative))
    return tl, drift


def roundtrip(prefix, tl, media_root):
    # Firstlight stores paths relative to edits/, one level above its JSON.
    # Reproduce that URI base for the exporter, always writing to an absolute
    # scratch prefix. Keep callers' working directory intact even on failure.
    previous = Path.cwd()
    try:
        os.chdir(media_root)
        tl.export(prefix)
    finally:
        os.chdir(previous)
    loaded, drift = verify_bundle(prefix, media_root, tl)
    count = sum(map(len, tl.tracks.values()))
    print(f"{prefix.name}: {tl.frames}f cuts={tl.cuts} lanes={len(tl.tracks)} "
          f"clips={count} max_drift={drift}f")
    return loaded


def synthetic(work):
    # Reuse a reel, cross an hour boundary and give parents nonzero source
    # origins so reading a connected offset as absolute time cannot pass.
    video = (Segment("A", "主机 & wide.mov", (86360, 86600), 86390, 86430, 0),
             Segment("B", "close.mov", (2, 120), 7, 47, 40),
             Segment("C", "主机 & wide.mov", (86360, 86600), 86480, 86520, 80))
    voice = (Segment("A_sync", "wide.wav", (0, 200), 10, 46, 0),
             Segment("B_sync", "close.wav", (0, 120), 3, 52, 36),
             Segment("C_sync", "wide.wav", (0, 200), 105, 140, 85))
    fx = (Segment("tap", "fx.wav", (1, 100), 4, 10, 13),
          Segment("echo", "fx.wav", (1, 100), 21, 45, 71))
    base = Timeline(video, (voice, fx), name="J/L & 变奏", grid={"bpm": 96, "origin": 0},
                    cues=({"id": "cut", "domain": "edit", "frame": 40},
                          {"id": "accent", "domain": "audio", "frame": 46, "beat": 3, "offset": 1}))
    rolled = base.roll_cut("B", 3)
    check(rolled.cuts == [43, 80] and rolled.audio == base.audio and
          (rolled.video[0].end, rolled.video[1].start, rolled.cues[0]["frame"]) == (86433, 10, 43),
          "roll_cut changed the wrong boundary")
    tl = rolled.move_audio("accent", 53, offset_samples=720)
    loaded = roundtrip(work / "Synthetic", tl, work)
    raw = json.loads((work / "Synthetic.json").read_text(encoding="utf-8"))
    unresolved = _plan(raw)
    check(unresolved.get("media_base") == "." and unresolved.get("source_root") == raw["source_root"]
          and unresolved["shots"][0]["source"] == video[0].source,
          "Unbound portable plan lost its media base or changed a relative path")
    check(snapshot(raw, work) == snapshot(loaded), "Portable snapshot lost paths or sample offsets")
    middle = loaded.audio[0][1]
    offsets = (middle.at - loaded.video[1].at, middle.stop - loaded.video[1].stop)
    check(offsets == (-7, 5), f"J/L offsets {offsets}")
    plan = loaded.plan()
    check(plan["cues"][1] == {"id": "accent", "domain": "audio", "frame": 53,
                              "beat": 3, "offset": 8}, "Frame plan leaked or changed sample data")
    anchor = loaded.audio_anchors()["accent"]
    check((anchor["frame"], anchor["offset_samples"], anchor["sample"]) == (53, 720, 106720)
          and loaded.sample(53) - loaded.sample(46) == 14000, f"Clock mismatch {anchor}")
    other = loaded.move_audio("accent", 53, offset_samples=-1000)
    check(other.plan() == plan and other.audio_anchors()["accent"]["sample"] == 105000,
          "A sample-only change moved the frame anchor")
    for before, after in ((loaded, other), (loaded.project(), other.project())):
        a, b = snapshot(before), snapshot(after)
        check((a["cues"][1]["offset_samples"], b["cues"][1]["offset_samples"]) == (720, -1000),
              "Snapshot lost the sample offset")
        for old, new in ((before, after), (a, b)):
            check_states(old, new, {"A": "valid", "B": "valid", "C": "valid", "@final": "stale"})
    print(f"  roll=+3f J={offsets[0]}f L=+{offsets[1]}f "
          f"F53+720={anchor['sample']} samples, sample-only change invalidates @final")


def relocation(work):
    """Move a real two-camera bundle out of reach of the original files."""
    original = work / "original bundle"
    relocated = work / "other" / "新位置"
    folders = [Path("媒体 #100%") / camera / "clip.mp4" for camera in ("camA", "camB")]
    homebrew = Path("/opt/homebrew/bin/ffmpeg")
    ff = os.getenv("FFMPEG_BIN", str(homebrew) if homebrew.is_file() else "ffmpeg")
    for source, color in zip(folders, ("black", "white")):
        path = original / source
        path.parent.mkdir(parents=True)
        subprocess.run([ff, "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                        f"color=c={color}:s=32x32:r=24:d=0.25", "-f", "lavfi", "-i",
                        "sine=sample_rate=48000:duration=0.25", "-c:v", "libx264",
                        "-c:a", "alac", "-ac", "2", path], check=True)

    def timeline(root):
        a, b = (root / source for source in folders)
        return Timeline((Segment("wide", a, (0, 6), 0, 2, 0),
                         Segment("close", b, (0, 6), 2, 4, 2),
                         Segment("return", a, (0, 6), 4, 6, 4)),
                        audio=((Segment("sound", b, (0, 6), 0, 6, 0),),),
                        width=32, height=32)

    prefix = Path("edits/take")
    timeline(original).export(original / prefix)
    shutil.copytree(original, relocated)
    original.rename(work / "offline")
    prefix = relocated / prefix
    loaded, drift = verify_bundle(prefix, relocated, timeline(relocated))
    project = json.loads(prefix.with_suffix(".json").read_text(encoding="utf-8"))
    check(_plan(project, directory=prefix.parent) == timeline(relocated).plan(),
          "Portable project dict resolved video or audio outside the relocated bundle")
    check(_plan(project).get("media_base") == "." and project["media_base"] == ".",
          "Portable project lost its base without a directory")
    reels = [event.identity for event in parse_edl(prefix.with_suffix(".edl"), "V1")]
    sound = parse_edl(prefix.with_suffix(".A1.edl"), "A1")[0].identity
    check(reels[0] != reels[1] == sound and reels[0] == reels[2],
          f"CMX same-basename collision or inconsistent reuse: {reels} / {sound}")
    movie = loaded.render(relocated / "check.mp4")
    pixels = subprocess.check_output([ff, "-v", "error", "-i", movie, "-vf", "scale=1:1",
                                      "-pix_fmt", "gray", "-f", "rawvideo", "-"])
    check([v > 127 for v in pixels] == [False, False, True, True, False, False],
          f"Incorrect cameras after relocation: {list(pixels)}")
    absolute = work / "absolute"
    loaded.export(absolute, portable=False)
    verify_bundle(absolute, relocated, loaded, portable=False)
    verify_bundle(absolute, relocated)  # reopen without the in-memory timeline
    print(f"Relocated: V1 reels={reels} A1={sound} decoded={len(pixels)}f max_drift={drift}f, "
          "absolute re-export verified")


def bwf_tags():
    stream = dict(codec_type="audio", start_pts=2400, time_base="1/48000")
    for tag in ("not-a-sample", ["invalid"], "123456789"):
        data = dict(streams=[stream], format={"tags": {"time_reference": tag}})
        with patch("edit.timeline.subprocess.check_output", return_value=json.dumps(data)):
            starts, _ = _probe_source("bwf.wav")
        expected = {"audio": Fraction(1, 20)}
        if tag == "123456789":
            expected["time_reference"] = 123456789
        check(starts == expected, f"BWF tag {tag!r} changed the source clock or metadata: {starts}")
    print("BWF: malformed tags ignored, valid sample reference and stream PTS preserved")


def has_exports(prefix):
    return (any(prefix.with_suffix(ext).exists() for ext in (".json", ".edl", ".fcpxml", ".otio"))
            or any(prefix.parent.glob(prefix.name + ".*.edl")))


def real_exports(work):
    firstlight = ROOT / ".work/firstlight/edits"
    key = ROOT / ".work/key"
    groups = [(firstlight / "timelines", firstlight,
               ("CutA_Mechanism", "CutB_MorningLight", "CutB_LateLock7f"))]
    for name in ("CutA_Linger", "CutB_Business"):
        folder = key / "final" if has_exports(key / "final" / name) else key / "dry-run"
        groups.append((folder, folder, (name,)))
    verified = 0
    for folder, media_root, names in groups:
        for name in names:
            prefix = folder / name
            if not has_exports(prefix):
                print(f"SKIP {name}: exports absent")
                continue
            tl, _ = verify_bundle(prefix, media_root)  # audit disk exports before regeneration
            print(f"  Verified {prefix.relative_to(ROOT)}")
            roundtrip(work / name, tl, media_root)
            verified += 1
    print(f"Verified {verified} real projects in place and after re-export")


def check_states(before, after, expected):
    result = analyze(before, after)
    states = {k: v["state"] for k, v in result.items()}
    check(states == expected, f"Expected {expected}, got {result}")
    if expected["@final"] == "blocked":
        needs = [k for k, state in expected.items() if state == "stale"]
        check(result["@final"]["needs"] == needs, f"Wrong dependencies {result}")
    return states


def flow_oracle():
    """Optionally compare with a separate, explicitly configured baseline."""
    if not (baseline := os.getenv("VIDEO_STUDIO_BASELINE")):
        return None
    scripts = Path(baseline).expanduser().resolve()
    if not all((scripts / f).is_file() for f in ("flow.py", "timeline.py")):
        raise ValueError("VIDEO_STUDIO_BASELINE needs flow.py and timeline.py")
    sys.path.insert(0, str(scripts))
    try:
        import flow
        from timeline import validate
    finally:
        sys.path.pop(0)

    def contracts(snap):
        plan = deepcopy(snap)
        hashes = plan.pop("input_hashes")
        validate(plan)
        result = {}
        for name, node, deps, spec, cues in flow.jobs(plan):
            inputs = {path: hashes[path] for path in node.get("inputs", [])}
            # Keep accepted upstream versions fixed to isolate contract changes.
            upstream = {dep: 1 for dep in deps}
            result[name] = flow.contract_hash(node, spec, cues, inputs, upstream)
        return result
    return contracts


def experiment_one(work):
    """Compare every variant independently to F46, never to the preceding variant."""
    tl = Timeline((Segment("A", "a.mov", (0, 120), 0, 60, 0),
                   Segment("B", "b.mov", (0, 120), 10, 70, 60)),
                  audio=((Segment("mix", "master.pcm", (0, 120), 0, 120, 0),),),
                  cues=({"id": "hit", "domain": "visual", "frame": 46},),
                  grid={"bpm": 96})
    plan = tl.plan()
    plan["inputs"] = ["master.pcm"]
    for shot in plan["shots"]:
        shot["audio"] = False

    def with_mix(version, pcm):
        folder = work / version
        folder.mkdir()
        (folder / "master.pcm").write_bytes(pcm)
        snap = snapshot(plan, folder)
        check(snap["input_hashes"] == {"master.pcm": hashlib.sha256(pcm).hexdigest()},
              "Master input not tracked")
        return snap

    base = with_mix("original", b"\x00\x00")
    remixed = with_mix("remix", b"\x01\x00")
    slipped = deepcopy(base)
    slipped["shots"][1]["source_frames"] = [17, 77]

    def move(frame):
        return dict(base, cues=[dict(base["cues"][0], frame=frame)])

    cases = [
        ("unchanged", base, "valid valid valid"),
        ("F46 -> F53", move(53), "stale valid blocked"),
        ("F46 -> F61", move(61), "stale stale blocked"),
        ("master digest", remixed, "valid valid stale"),
        ("B source +7f", slipped, "valid stale blocked"),
    ]
    contracts = flow_oracle()
    baseline = contracts(base) if contracts else None
    for label, current, want in cases:
        expected = dict(zip(("A", "B", "@final"), want.split()))
        states = check_states(base, current, expected)
        if contracts:
            now = contracts(current)
            check(now.keys() == baseline.keys() == expected.keys(), f"{label}: job set")
            changed = {k for k in now if now[k] != baseline[k]}
            check(changed == {k for k, v in expected.items() if v != "valid"},
                  f"{label}: flow contracts changed for {changed}")
        print(f"  {label:<14} " + " ".join(f"{k}={v}" for k, v in states.items()))
    bad = move(46.5)
    rejects(lambda: replace(tl, cues=bad["cues"]), "Timeline")
    rejects(lambda: analyze(base, bad), "analyze")
    if contracts:
        rejects(lambda: contracts(bad), "baseline timeline.validate")
        print("  Baseline flow.jobs/contract_hash agree with analyze")
    print("  Fractional cue F46.5 rejected")


def snapshot_provider():
    # snapshot imports review.qc only for sha256. On a stdlib-only interpreter
    # qc's unrelated image scanner cannot import NumPy. Supply just that digest
    # function for this run, leaving snapshot and analyze themselves unchanged.
    try:
        from review.qc import sha256
    except ModuleNotFoundError as exc:
        if exc.name != "numpy":
            raise
        from types import SimpleNamespace
        print("NumPy absent, using hashlib for snapshot input digests")
        provider = SimpleNamespace(sha256=lambda path: hashlib.sha256(path.read_bytes()).hexdigest())
        return patch.dict(sys.modules, {"review.qc": provider})
    return nullcontext()


def run():
    rejects(lambda: timecode("00:00:00:24"), "CMX")
    rejects(lambda: xml_frames("1/48s"), "FCPXML")
    rejects(lambda: otio_time({"OTIO_SCHEMA": "RationalTime.1", "rate": 24, "value": 0.5}), "OTIO")
    bwf_tags()
    with TemporaryDirectory(prefix="roundtrip-") as directory, snapshot_provider():
        work = Path(directory).resolve()
        synthetic(work)
        relocation(work)
        real_exports(work)
        experiment_one(work)
    print("PASS JSON, CMX3600, FCPXML 1.9, OTIO and revision contracts")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True)
    parser.parse_args()
    run()
