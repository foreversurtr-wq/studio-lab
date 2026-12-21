"""Track 2C integration bench. No project assets or network required."""
import argparse
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urljoin
from xml.etree import ElementTree as ET

import numpy as np

COLLECTIONS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(COLLECTIONS))
from edit.timeline import Timeline, Segment, _probe_source, analyze, snapshot
from review import qc, windows

WORK = Path(os.environ.get("EDIT_REVIEW_WORK", COLLECTIONS.parent/".work/edit-review-bench")).resolve()
FF = os.environ.get("FFMPEG_BIN", "ffmpeg")
RATE = 48000


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def rejects(call, error=ValueError):
    try:
        call()
    except error:
        return
    raise AssertionError("Expected rejection")


def ff(*args):
    return subprocess.check_output([FF, "-v", "error", "-nostdin", "-y", *map(str, args)])


def source(path, spec, count=None, codec="libx264"):
    args = ["-frames:v", count, "-fps_mode", "passthrough", "-c:v", codec] if count else []
    if count and codec == "libx264":
        args.extend(["-crf", "0"])
    ff("-f", "lavfi", "-i", spec, *args, path)
    return path


def pcm(path):
    return np.frombuffer(ff("-i", path, "-map", "0:a:0", "-f", "s16le", "-"), "<i2").reshape(-1, 2)


def fixture(folder, fps, sounds):
    # A per-frame binary slate survives 4:2:0 encoding. Lower field identifies the camera.
    def tagged(key, value):
        return source(folder/(key+".mp4"), f"color=size=128x80:rate={fps},"
                      "geq=lum='if(lt(Y,16),if(bitand(N,pow(2,floor(X/16))),200,35),"
                      f"{value})':cb=128:cr=128", 96)
    video = [Segment("S01", tagged("cam W", 45), (0, 96), 8, 53, 0),
             Segment("S02", tagged("cam R", 180), (0, 96), 12, 87, 45)]
    main = [Segment("voice_1", sounds[0], (0, 96), 8, 53, 0),
            Segment("voice_2", sounds[1], (0, 96), 12, 87, 45)]
    fx = Segment("wheel_pre", sounds[2], (1, 96), 3, 8, 43)
    cues = [dict(id="wheel_pre", domain="audio", shot="S01", frame=43),
            dict(id="cut", domain="edit", shot="S02", frame=45),
            dict(id="reveal", domain="visual", shot="S02", frame=105)]
    if fps == "24":
        cues[0].update(beat=3, offset=-2)
    return Timeline(video, [main, [fx]], fps, RATE, cues, {"bpm": 96, "origin": 0},
                    128, 80, "Track 2C & 反应镜")


def verify_exports(tl, prefix):
    out = tl.export(prefix)
    check(Timeline.load(out["json"]) == tl, "project round trip")
    # Read EDL as NDF, independently of the exporter.
    def number(tc):
        check(re.fullmatch(r"\d\d:\d\d:\d\d:\d\d", tc), tc)
        h, m, s, f = map(int, tc.split(":"))
        rate = 30 if tl.fps == 30 else 24
        check(h < 24 and m < 60 and s < 60 and f < rate, tc)
        return ((h*60+m)*60+s)*rate+f
    for name, track in tl.tracks.items():
        lines = out["edl" if name == "V1" else name+".edl"].read_text(encoding="utf-8").splitlines()
        check(lines[0].startswith("TITLE:") and lines[1] == "FCM: NON-DROP FRAME", lines[:2])
        edits = [line.split() for line in lines if line and line[0].isdigit()]
        check(len(edits) == len(track), edits)
        for i, (event, seg) in enumerate(zip(edits, track), 1):
            want_ch = "V" if name == "V1" else "AA"
            check(event[0] == f"{i:03}" and re.fullmatch("[A-Z0-9]{1,8}", event[1]) and
                  event[2:4] == [want_ch, "C"] and list(map(number, event[4:])) ==
                  [seg.start, seg.end, seg.at, seg.stop], event)

    root = ET.parse(out["fcpxml"]).getroot()
    check(root.tag == "fcpxml" and root.get("version") == "1.9", "FCPXML 1.9")
    def frames(e, key):
        val = e.attrib[key]
        check(val.endswith("s"), val)
        return Fraction(val[:-1])*tl.fps
    resources = {e.attrib["id"]: e for e in root.find("resources")}
    seq = root.find("library/event/project/sequence")
    check(frames(resources[seq.get("format")], "frameDuration") == 1 and
          frames(seq, "duration") == tl.frames, "sequence clock")
    imported = {}
    def read_clip(e, origin, lane):
        asset = resources[e.get("ref")]
        at = frames(e, "offset")+origin
        pos = frames(e, "start")
        check(e.get("srcEnable") == ("audio" if lane else "video"), "component enabled")
        imported[e.get("name")] = (lane, at, pos, frames(e, "duration"), frames(asset, "start"),
                                   frames(asset, "duration"),
                                   urljoin(out["fcpxml"].as_uri(), asset.find("media-rep").get("src")))
        for child in e.findall("asset-clip"):
            read_clip(child, at-pos, -int(child.get("lane")))
    for e in seq.findall("spine/asset-clip"):
        read_clip(e, 0, 0)
    expected = {s.use_id: (i, s.at, s.start, s.end-s.start, s.available[0],
                           s.available[1]-s.available[0], Path(s.source).as_uri())
                for i, row in enumerate(tl.tracks.values()) for s in row}
    check(imported == expected, "FCPXML round trip")

    otio = json.loads(out["otio"].read_text(encoding="utf-8"))
    tracks = otio["tracks"]["children"]
    check(otio["OTIO_SCHEMA"] == "Timeline.1" and otio["tracks"]["OTIO_SCHEMA"] == "Stack.1"
          and len(tracks) == len(tl.tracks), "OTIO root")
    def span(obj):
        check(obj["OTIO_SCHEMA"] == "TimeRange.1", "OTIO span")
        vals = [obj[k] for k in ("start_time", "duration")]
        check(all(v["OTIO_SCHEMA"] == "RationalTime.1" and v["rate"] == float(tl.fps)
                  for v in vals), "OTIO clock")
        return tuple(v["value"] for v in vals)
    imported = {}
    for lane, track in enumerate(tracks):
        check(track["OTIO_SCHEMA"] == "Track.1" and track["kind"] == ("Audio" if lane else "Video")
              and track["name"] == list(tl.tracks)[lane], "OTIO lane")
        cursor = 0
        for item in track["children"]:
            pos, duration = span(item["source_range"])
            if item["OTIO_SCHEMA"] == "Clip.1":
                ref = item["media_reference"]
                check(ref["OTIO_SCHEMA"] == "ExternalReference.1", "OTIO asset")
                imported[item["name"]] = (lane, cursor, pos, duration, *span(ref["available_range"]),
                                          urljoin(out["otio"].as_uri(), ref["target_url"]))
            else:
                check(item["OTIO_SCHEMA"] == "Gap.1", "OTIO gap")
            cursor += duration
        check(cursor == tl.frames, "OTIO duration")
    check(imported == expected, "OTIO round trip")
    return len(imported)


def assemble(tl, folder, name, expected_cut, samples, sources):
    path = tl.render(folder/(name+".mp4"))
    scan = qc.scan(path, tl)
    check(scan["frames"] == scan["scanned"] == 120 and scan["cuts"] == [expected_cut]
          and scan["comparison"]["ok"], scan["comparison"])
    raw = ff("-i", path, "-pix_fmt", "yuv420p", "-fps_mode", "passthrough", "-f", "rawvideo", "-")
    decoded = np.frombuffer(raw, np.uint8).reshape(120, 120, 128)
    slate = (decoded[:, 8, 8::16] > 110) @ (2**np.arange(8))
    expect = np.r_[np.arange(expected_cut)+8, np.arange(expected_cut, 120)-45+12]
    check(np.array_equal(slate, expect), f"{name} source frame mismatch")
    check(np.array_equal(decoded[:, 40, 64] > 100, np.arange(120) >= expected_cut), "wrong camera")
    info = qc.av_report(path)
    check(info["sync"] and not info["silent"] and not info["clipped_samples"]
          and info["samples"] == info["video_samples"] == info["declared_samples"] == samples, info)
    # Independently mix original stereo WAV blocks in integer PCM space.
    mix = np.zeros((samples, 2), dtype=np.int32)
    per_frame = samples//120
    for row in tl.audio:
        for s in row:
            mix[s.at*per_frame:s.stop*per_frame] += sources[s.source][s.start*per_frame:s.end*per_frame]
    actual = pcm(path)
    error = int(np.max(np.abs(actual-mix)))
    check(error == 0, (name, error))
    count = verify_exports(tl, folder/name)
    return dict(fps=str(tl.fps), version=name, frames=scan["frames"], cut=scan["cuts"][0],
                voice_cut=tl.audio[0][1].at, fx=tl.audio[1][0].at, samples=info["samples"],
                pcm_max_error=error, slate_matches=len(slate), lufs=info["integrated_lufs"],
                peak_dbfs=info["true_peak_dbfs"], export_clips=count), actual


def dependencies(tl):
    base = tl.plan()
    moved = tl.move_audio("wheel_pre", 46).plan()
    anchor = moved["cues"][0]
    check(anchor["shot"] == "S02" and anchor["offset"] == 1 and anchor["beat"] == 3, anchor)
    driven = deepcopy(moved)
    driven["cues"][0]["drives"] = ["S02"]

    def states(old, new, want):
        report = analyze(old, new, history=4)
        got = [report[k]["state"] for k in ("S01", "S02", "@final")]
        check(got == want.split(), report)
        return got

    rows = [states(base, base, "valid valid valid"), states(base, moved, "valid valid stale"),
            states(moved, driven, "valid stale blocked")]
    states(base, driven, "valid stale blocked")
    states(base, dict(base, notes="take B"), "valid valid valid")
    check(analyze(moved, driven, history=4)["S02"]["write"] == [[46, 51]], "driver history")
    states(driven, moved, "valid stale blocked")
    states(tl, tl.roll_cut("S02", 4), "stale stale blocked")
    states(tl.project(), tl.move_audio("wheel_pre", 46).project(), "valid valid stale")
    for domain, audible, want in [("visual", False, "stale stale blocked"),
                                   (None, False, "stale stale blocked"),
                                   ("av", False, "stale stale blocked"),
                                   ("edit", True, "valid valid stale"),
                                   ("audio", True, "stale stale blocked"),
                                   ("music", False, "valid valid stale"),
                                   ("music", True, "stale stale blocked")]:
        a, b = deepcopy(base), deepcopy(moved)
        for plan in (a, b):
            cue = plan["cues"][0]
            if domain:
                cue["domain"] = domain
            else:
                del cue["domain"]
            for s in plan["shots"]:
                s["audio"] = audible
        states(a, b, want)
    graph = deepcopy(base)
    graph["shots"][0]["needs"] = ["S02"]
    target = deepcopy(graph)
    target["shots"][1]["source"] = "new_revision"
    states(graph, target, "blocked stale blocked")
    target["shots"][1]["needs"] = ["S01"]
    rejects(lambda: analyze(graph, target))
    bad = deepcopy(moved)
    bad["cues"][0]["drives"] = ["unknown"]
    rejects(lambda: analyze(base, bad))

    shared = WORK/"shared.txt"
    shared.write_text("A", encoding="utf-8")
    for node, expect in [(None, "valid valid stale"), (0, "stale valid blocked")]:
        spec = deepcopy(base)
        (spec if node is None else spec["shots"][node])["inputs"] = [shared.name]
        before = snapshot(spec, WORK)
        shared.write_text(shared.read_text(encoding="utf-8")+"B", encoding="utf-8")
        states(before, snapshot(spec, WORK), expect)
    missing = deepcopy(base)
    missing["shots"][1]["inputs"] = ["missing.input"]
    states(base, snapshot(missing, WORK), "valid blocked blocked")

    local = analyze(base, base, changed={"S02": [(60, 61)]}, history=4)["S02"]
    check(local["read"] == [[56, 65]] and local["write"] == [[60, 65]], local)
    signal = [0]*120
    signal[60] = 250
    full = windows.average(signal[45:], 5)[15:20]
    cold = windows.average(signal[60:65], 5)
    warm = windows.average(signal[56:65], 5)[4:]
    check(full == warm == bytes([50]*5) and cold != full, "temporal warm-up")
    bounds = analyze(base, base, changed={"S02": [(45, 46), (118, 119)]}, history=4, future=2)["S02"]
    check(bounds["read"] == [[45, 52], [112, 120]] and
          bounds["write"] == [[45, 50], [116, 120]], bounds)
    return dict(matrix=rows, read=local["read"], write=local["write"],
                cold=list(cold), warm=list(warm), full=list(full), edge_windows=bounds)


def anomalies():
    spec = "color=s=96x64:r=24:c=gray,drawbox=x=0:y=0:w=iw:h=ih:color="
    flash = source(WORK/"flash.mp4", spec+"white:t=fill:enable='eq(n,17)'", 36)
    dense = qc.scan(flash)
    sparse = qc.scan(flash, stride=5)
    def jumps(data):
        return [e for e in data["events"] if e["kind"] == "double_jump"]
    hit = jumps(dense)
    check(len(hit) == 1 and hit[0]["frame"] == 17 and hit[0]["review"] == [15, 20] and not hit[0]["intentional"], hit)
    planned_g = jumps(qc.scan(flash, intentional_flashes={17}))
    check(len(planned_g) == 1 and planned_g[0]["intentional"] is True, planned_g)
    check(not jumps(sparse) and not any(e["kind"] == "white" for e in sparse["events"]), sparse)
    check(dense["cuts"] == [] and dense["raw_cuts"] == [17, 18], dense)
    check([e["frame"] for e in dense["events"] if e["kind"] == "luma_jump"] == [17, 18], dense)
    check([e["frame"] for e in dense["events"] if e["kind"] == "white"] == [17], dense)
    frozen = source(WORK/"freeze.mp4", spec+"black:t=fill:enable='eq(n,14)'", 31)
    events = qc.scan(frozen)["events"]
    holds = [e["review"] for e in events if e["kind"] == "freeze"]
    check(holds == [[0, 14], [15, 31]] and any(e["kind"] == "black" and e["frame"] == 14
                                               for e in events), events)
    rhythms = []
    for n, lengths in enumerate(([1, 1, 7, 7], [1, 7, 1, 7])):
        cuts = np.cumsum(lengths).tolist()[:-1]
        expr = "180"
        for edge, y in zip(reversed(cuts), (45, 180, 45)):
            expr = f"if(lt(N,{edge}),{y},{expr})"
        video = source(WORK/f"rhythm{n}.mp4", f"color=s=96x64:r=24,geq=lum='{expr}':cb=128:cr=128", 16)
        result = qc.scan(video, cuts)
        check(result["comparison"]["ok"] and result["rhythm"]["lengths"] == lengths, result)
        rhythms.append(result["rhythm"])
    check(rhythms[0]["mean"] == rhythms[1]["mean"] == 4 and
          [r["mean_abs_step"] for r in rhythms] == [2, 6], rhythms)
    check(qc.compare_cuts([46], [45], 1)["ok"] and not qc.compare_cuts([46], [45])["ok"]
          and qc.compare_cuts([46], [45, 47], 1)["missing"] == [47], "cut tolerance")
    return dict(flash=hit, continuous=dense["scanned"], stride5=sparse["scanned"],
                stride5_hits=len(jumps(sparse)), black=14, freezes=holds, rhythms=rhythms)


def views():
    def still(name, patch):
        return source(WORK/(name+".png"), "color=s=64x64:c=gray,format=rgb24"+patch, 1, "png")
    clean = still("plain", "")
    ornament = still("back", ",drawbox=x=24:y=24:w=14:h=14:c=red:t=fill")
    changed = still("spill", ",drawbox=x=8:y=8:w=48:h=48:c=blue:t=fill")
    rect = (24, 24, 14, 14)
    report = qc.check_views(dict(front=(clean, clean, rect), back=(ornament, clean, rect),
                                 control=(clean, changed, rect)))
    check(report["different"] == ["back", "control"] and report["spill"] == ["control"]
          and [v["changed"] for v in report["views"].values()] == [0, 196, 2304]
          and report["views"]["control"]["outside"] == 2108, report)
    return report["views"]


def sound_checks():
    movie = WORK/"audio-check.mp4"
    for mode, wave, length in [("silence", "0", 48000), ("clip", "1", 48000), ("short", "0.2", 47999)]:
        ff("-f", "lavfi", "-i", "color=s=96x64:r=24:d=1", "-f", "lavfi", "-i",
           f"aevalsrc={wave}:s=48000:d=1", "-af", f"atrim=end_sample={length}",
           "-fps_mode", "passthrough", "-c:v", "libx264", "-c:a", "alac", "-movie_timescale", 48000, movie)
        info = qc.av_report(movie)
        if mode == "silence":
            quiet = info["longest_silence"]
            check(info["sync"] and info["silent"] and quiet == 48000, info)
        elif mode == "clip":
            clipped = info["clipped_samples"]
            check(info["sync"] and clipped == 48000, info)
        else:
            check(not info["sync"] and info["sample_delta"] == -1, info)
    return dict(silent_samples=quiet, clipped_samples=clipped, rejected_offset=info["sample_delta"])


def bwf_origins(tl, folder):
    """A BEXT start sample is a recording clock, independent of file-local PCM and PTS."""
    plain = Path(tl.audio[0][0].source)
    reference = pcm(plain)[:2 * RATE]
    starts, _ = _probe_source(plain)
    check(starts["audio"] == 0 and "time_reference" not in starts, starts)
    origins, errors = [], []
    for origin in (0, 96000):
        path = folder/f"origin_{origin}.wav"
        ff("-i", plain, "-t", 2, "-c:a", "pcm_s16le", "-write_bext", 1,
           "-metadata", f"time_reference={origin}", path)
        starts, _ = _probe_source(path)
        check(starts["audio"] == 0 and type(starts.get("time_reference")) is int
              and starts["time_reference"] == origin, starts)
        origins.append(starts["time_reference"])
        check(np.array_equal(pcm(path), reference), f"{path}: BEXT changed PCM")
        # Cut the middle second from both origins. A double-applied offset would
        # either request unavailable samples or replace the tone with silence.
        cut = replace(tl, video=(replace(tl.video[0], start=12, end=36),),
                      audio=((Segment("tone", path, (0, 48), 12, 36, 0),),), cues=())
        decoded = pcm(cut.render(path.with_suffix(".mp4")))
        check(decoded.shape == (RATE, 2), f"{path}: expected 1 s of stereo")
        errors.append(int(np.max(np.abs(decoded.astype(np.int32) - reference[RATE//2:3*RATE//2]))))
        check(errors[-1] == 0, f"{path}: shifted PCM, max error {errors[-1]}")
    return dict(origin_samples=origins, delta_seconds=(origins[1]-origins[0])/RATE,
                decoded_samples=len(decoded), pcm_max_error=max(errors))


def evidence(folder):
    candidate = folder/"J.mp4"
    path = folder/"receipt.json"
    deps = ["J.json", "J.fcpxml", "J.otio", "J.edl", "J.A1.edl", "J.A2.edl",
            "cam W.mp4", "cam R.mp4", "../433.wav", "../887.wav", "../1711.wav"]
    record = qc.write_receipt(path, candidate, deps, tester="Track 2C bench 1",
                              metadata={"cut": 49, "frames": 120, "fps": "24"})
    digest = qc.sha256(path)
    check(qc.verify_receipt(path, candidate) == record, "receipt")
    rejects(lambda: qc.verify_receipt(path, folder/"L.mp4"))
    for name in deps:
        dep = folder/name
        original = dep.read_bytes()
        try:
            dep.write_bytes(original+b"!")
            rejects(lambda: qc.verify_receipt(path, candidate))
            dep.unlink()
            rejects(lambda: qc.verify_receipt(path, candidate), FileNotFoundError)
        finally:
            dep.write_bytes(original)
    original = path.read_bytes()
    try:
        path.write_bytes(original+b" ")
        rejects(lambda: qc.verify_receipt(path, candidate, receipt_sha256=digest))
    finally:
        path.write_bytes(original)
    check(qc.verify_receipt(path, candidate, receipt_sha256=digest) == record, "restore receipt")
    return dict(valid=True, dependencies=len(deps), tampered_rejected=len(deps),
                missing_rejected=len(deps), wrong_candidate_rejected=True, receipt_change_rejected=True)


def edges(tl, folder):
    """Test repeated use of the same source, short material and fractional sample boundaries."""
    cam, reverse = tl.video
    short = replace(tl, video=[cam, replace(reverse, end=32),
                                replace(cam, use_id="S03", at=65, end=63)],
                    audio=[], cues=[])
    path = short.render(folder/"three.mp4")
    data = qc.scan(path, short)
    check(data["comparison"]["ok"] and data["cuts"] == [45, 65] and not qc.av_report(path)["has_audio"],
          "three cuts or missing audio")
    saved = qc.sha256(path)
    broken = replace(tl, video=[cam, replace(reverse, available=(0, 110), start=30, end=105)])
    rejects(lambda: broken.render(path))
    check(qc.sha256(path) == saved, "failed assembly overwrote a good result")
    odd = replace(tl, rate=44100)
    check(odd.sample(1) == 1838 and odd.sample(3) == 5512 and odd.sample(120) == 220500,
          "tie to even")
    exposure = qc.scan(folder/"base.mp4", coverage=0)
    check(97 in exposure["cuts"] and exposure["cuts"] != tl.cuts, "local graphic control")
    # M6 (R04 L24 four-clock guard): muxed A/V source with audio start_pts = +0.25 s (+12,000 samples).
    # Audio pulse placed at audio stream t=0.75 s -> media presentation time 1.00 s (F24).
    # Cutting [12, 48) (0.50..2.00 s) must land the pulse at output t=0.50 s (sample 24,000), NOT 12,000.
    offset_src = WORK/"offset_av.mp4"
    ff("-f", "lavfi", "-i", "color=s=128x80:r=24:d=3",
       "-itsoffset", "0.25", "-f", "lavfi", "-i",
       "aevalsrc='if(between(t,0.75,0.80),0.6*sin(2*PI*1000*t),0)|if(between(t,0.75,0.80),0.6*sin(2*PI*1000*t),0)':s=48000:d=3",
       "-c:v", "libx264", "-crf", "15", "-pix_fmt", "yuv420p", "-fps_mode", "passthrough",
       "-c:a", "alac", "-ar", "48000", "-shortest", offset_src)
    tl_off = Timeline(
        (Segment("S01", offset_src, (0, 72), 12, 48, 0),),
        audio=((Segment("A_sync", offset_src, (0, 72), 12, 48, 0),),),
        fps=Fraction(24), rate=48000, width=128, height=80,
    )
    out_off = tl_off.render(WORK/"offset_out.mp4")
    off_pcm = pcm(out_off)
    pulse_idx = int(np.flatnonzero(np.abs(off_pcm[:, 0]) > 0.25)[0])
    check(abs(pulse_idx - 24000) <= 32, f"M6 start_pts compensation failed: pulse at {pulse_idx} (expected ~24000)")
    # M4 + N2: integer plan cues + integer sub-frame offset_samples (-7f - 1000 samples = -15,000 samples = -0.5 beat).
    tl_cued = replace(tl, cues=(*tl.cues, {"id": "lock_confirmed", "anchor": "lock_confirmed",
                                           "domain": "audio", "frame": 45, "beat": 3, "offset": 0, "shot": "S02"}))
    tl_half = tl_cued.move_audio("lock_confirmed", 38, offset_samples=-1000)
    plan_half = tl_half.plan()
    check(all(type(c["frame"]) is int and type(c.get("offset", 0)) is int and "offset_samples" not in c
              for c in plan_half["cues"]), plan_half["cues"])
    anc_half = tl_half.audio_anchors()
    half_delta = tl_cued.audio_anchors()["lock_confirmed"]["sample"] - anc_half["lock_confirmed"]["sample"]
    check(half_delta == 15000 and anc_half["lock_confirmed"]["shot"] == "S01", anc_half)
    # Sub-frame-only move (same integer frame, changed offset_samples) MUST stale @final on Timeline, project AND snapshot paths.
    tl_sub_only = tl_cued.move_audio("lock_confirmed", 45, offset_samples=-1000)
    sub_diff = analyze(tl_cued, tl_sub_only)
    check(sub_diff["@final"]["state"] == "stale" and sub_diff["S01"]["state"] == "valid"
          and sub_diff["S02"]["state"] == "valid", sub_diff)
    from edit.timeline import snapshot as _snap
    snap_diff = analyze(_snap(tl_cued, WORK), _snap(tl_sub_only, WORK))
    check(snap_diff["@final"]["state"] == "stale" and snap_diff["S01"]["state"] == "valid"
          and snap_diff["S02"]["state"] == "valid", snap_diff)
    # Invalid offset_samples (on visual cue or non-int float) must be rejected immediately on Timeline construction.
    rejects(lambda: replace(tl, cues=(*tl.cues, {"id": "bad_v", "domain": "visual", "frame": 10, "offset_samples": 1.7})))
    rejects(lambda: replace(tl, cues=(*tl.cues, {"id": "bad_a", "domain": "audio", "frame": 10, "offset_samples": 1.5})))
    return dict(three_shot=data["cuts"], protected_output=True, nearest_even=[odd.sample(1), odd.sample(3)],
                cut_control=exposure["cuts"], m6_offset_pulse_sample=pulse_idx,
                m4_half_beat_samples=half_delta)


def run():
    global FF
    WORK.mkdir(parents=True, exist_ok=True)
    for env, name in (("FFMPEG_BIN", "ffmpeg"), ("FFPROBE_BIN", "ffprobe")):
        binary = Path("/opt/homebrew/bin")/name
        if binary.is_file():
            os.environ.setdefault(env, str(binary))
    FF = os.getenv("FFMPEG_BIN", "ffmpeg")
    if Path(FF).is_absolute():
        os.environ["PATH"] = str(Path(FF).parent)+os.pathsep+os.environ["PATH"]
    report = dict(engine=subprocess.check_output([FF, "-version"], text=True).splitlines()[0], movies=[])
    sounds = [source(WORK/f"{hz}.wav", f"aevalsrc=0.2*sin(2*PI*{hz}*t)|0.1*sin(2*PI*{hz}*t):s=48000:d=5")
              for hz in (433, 887, 1711)]
    sources = {str(path): pcm(path) for path in sounds}
    for fps, samples in [("24", 240000), ("24000/1001", 240240), ("30", 192000)]:
        folder = WORK/fps.replace("/", "-")
        folder.mkdir(exist_ok=True)
        tl = fixture(folder, fps, sounds)
        check(tl.sample(120) == samples and all(tl.frame(tl.sample(i)) == i for i in range(121)), fps)
        rejects(lambda: tl.roll_cut("S02", -13))
        rejects(lambda: tl.roll_cut("S02", 44))
        rejects(lambda: tl.roll_cut("S02", -4, before=9))
        rejects(lambda: tl.move_audio("wheel_pre", 116))
        rejects(lambda: tl.move_audio("voice_2", 42))
        variants = [("base", tl, 45), ("J", tl.roll_cut("S02", 4), 49), ("L", tl.roll_cut("S02", -4), 41)]
        if fps == "24":
            variants.extend([("voice", tl.roll_cut("voice_2", -3, track="A1"), 45),
                             ("fx", tl.move_audio("wheel_pre", 46), 45)])
            check(tl.sample(53)-tl.sample(46) == 14000, "lock sound")
            report["dependencies"] = dependencies(tl)
        for name, version, expected_cut in variants:
            metrics, audio = assemble(version, folder, name, expected_cut, samples, sources)
            report["movies"].append(metrics)
            print(metrics, flush=True)
            if name == "base":
                locked = audio
            elif name in ("J", "L"):
                check(version.audio == tl.audio and np.array_equal(locked, audio), "locked sound")
            else:
                delta = np.flatnonzero(np.any(audio != locked, axis=1))
                a, b = (42, 45) if name == "voice" else (43, 51)
                check(version.video == tl.video and delta.size and delta.min() >= tl.sample(a)
                      and delta.max() < tl.sample(b), "audio-only revision escaped its window")
        if fps == "24":
            report["edges"] = edges(tl, folder)
            report["bwf"] = bwf_origins(tl, folder)
    report["qc"] = anomalies()
    report["views"] = views()
    report["audio"] = sound_checks()
    report["receipt"] = evidence(WORK/"24")
    for key, value in report.items():
        if key != "movies":
            print(key, json.dumps(value, ensure_ascii=False))
    (WORK/"report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    print("PASS", WORK/"report.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True)
    parser.parse_args()
    run()
