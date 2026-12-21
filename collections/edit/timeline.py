"""Frame-based, straight-cut editing. All source and record ranges are [first, end)."""
from copy import deepcopy
from dataclasses import dataclass, replace
from fractions import Fraction
from graphlib import TopologicalSorter
import json
import logging
import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import quote
from xml.etree import ElementTree as ET

if __package__:
    from .cuts import Clip, boundary, roll
else:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from edit.cuts import Clip, boundary, roll
from review.windows import revision


@dataclass(frozen=True)
class Segment(Clip):
    """A use of a source. 'at' is its absolute record in-point."""
    at: int

    def __post_init__(self):
        super().__post_init__()
        if type(self.at) is not int or self.at < 0 or self.available[0] < 0:
            raise ValueError("Expected nonnegative frame positions")
        if self.use_id == "@final" or not isinstance(self.use_id, str):
            raise ValueError("Invalid use ID")
        object.__setattr__(self, "available", tuple(self.available))
        object.__setattr__(self, "source", os.fspath(self.source))

    @property
    def stop(self):
        return self.at + self.end - self.start

    def record(self):
        return {"id": self.use_id, "source": self.source, "available": list(self.available),
                "in": self.start, "out": self.end, "at": self.at}


def _owner(shots, frame):
    if type(frame) is int:
        for shot in shots:
            if shot["in"] <= frame < shot["out"]:
                return shot["id"]
    raise ValueError(f"No shot at frame {frame}")


def _check_plan(plan):
    shots = plan["shots"]
    graph = {}
    pos = 0
    for s in shots:
        key = s["id"]
        if not key or key in graph or key == "@final" or type(s["in"]) is not int or s["in"] != pos or \
                type(s["out"]) is not int or s["out"] <= pos:
            raise ValueError("Need a gapless, uniquely named sequence from F0")
        if type(s.get("audio", False)) is not bool:
            raise ValueError("Expected a boolean shot audio flag")
        pos = s["out"]
        graph[key] = s.get("needs", [])
    if not graph or pos != plan.get("frames", pos):
        raise ValueError("Plan length mismatch")
    if type(plan.get("audio", False)) is not bool:
        raise ValueError("Expected a boolean final audio flag")
    def targets(ids):
        if not isinstance(ids, list) or len(set(ids)) != len(ids) or set(ids) - graph.keys():
            raise ValueError(f"Invalid shot dependencies {ids}")
    for deps in graph.values():
        targets(deps)
    seen = set()
    for c in plan.get("cues", []):
        if not c["id"] or c["id"] in seen or c.get("domain", "visual") not in (
                "audio", "music", "edit", "visual", "av"):
            raise ValueError(f"Invalid cue {c}")
        seen.add(c["id"])
        targets(c.get("drives", []))
        domain = c.get("domain", "visual")
        owner = _owner(shots, c["frame"])
        if c.get("shot", owner) != owner:
            raise ValueError(f"Cue {c['id']} belongs to {owner}")
        if "offset" in c and ("beat" not in c or type(c["offset"]) is not int):
            raise ValueError("Cue offset requires a beat and an integer frame count")
        if "offset_samples" in c:
            if domain not in ("audio", "music") or type(c["offset_samples"]) is not int:
                raise ValueError("offset_samples must be an integer on an audio/music cue")
        if "beat" in c:
            grid = plan.get("grid")
            if not grid or Fraction(str(grid.get("bpm", 0))) <= 0:
                raise ValueError("Beat requires a positive grid tempo")
            beat = Fraction(str(c["beat"])) * 60 * Fraction(plan["fps"]) / Fraction(str(grid["bpm"]))
            if grid.get("origin", 0) + round(beat) + c.get("offset", 0) != c["frame"]:
                raise ValueError("Cue disagrees with beat + offset")
    return {key: graph[key] for key in TopologicalSorter(graph).static_order()}


@dataclass(frozen=True)
class Timeline:
    video: tuple
    audio: tuple = ()  # one sequence of segments per lane
    fps: Fraction = Fraction(24)
    rate: int = 48000
    cues: tuple = ()
    grid: dict = None
    width: int = 1920
    height: int = 1080
    name: str = "Studio Lab"

    def __post_init__(self):
        object.__setattr__(self, "fps", Fraction(self.fps))
        object.__setattr__(self, "video", tuple(self.video))
        object.__setattr__(self, "audio", tuple(tuple(t) for t in self.audio))
        object.__setattr__(self, "cues", tuple(deepcopy(self.cues)))
        object.__setattr__(self, "grid", deepcopy(self.grid))
        if not self.video or self.fps <= 0 or any(type(x) is not int or x <= 0
                                                 for x in (self.width, self.height, self.rate)):
            raise ValueError("Check dimensions, clock and V1")
        seen = set()
        by_id = {c["id"]: c for c in self.cues}
        for name, track in self.tracks.items():
            cursor = 0
            for seg in track:
                if seg.use_id in seen or seg.at < cursor or seg.stop > self.frames:
                    raise ValueError(f"{name}: duplicate ID, overlap or out of bounds: {seg.use_id}")
                if name != "V1" and seg.use_id in by_id:
                    cue = by_id[seg.use_id]
                    if cue.get("domain") not in ("audio", "music") or cue["frame"] != seg.at:
                        raise ValueError(f"{seg.use_id}: inconsistent sound anchor")
                cursor = seg.stop
                seen.add(seg.use_id)
        _check_plan(self._plan_dict(include_sample_offsets=True))

    @property
    def tracks(self):
        return {"V1": self.video, **{f"A{i}": t for i, t in enumerate(self.audio, 1)}}

    @property
    def frames(self):
        return self.video[-1].stop

    @property
    def cuts(self):
        return [s.at for s in self.video[1:]]

    def sample(self, frame):
        return boundary(frame, self.fps, self.rate)

    def frame(self, sample):
        return Fraction(sample) * self.fps / self.rate

    def _plan_dict(self, *, include_sample_offsets=False):
        shots = [{"id": s.use_id, "in": s.at, "out": s.stop, "source": s.source,
                  "source_frames": [s.start, s.end], "available": list(s.available)}
                 for s in self.video]
        cues = deepcopy(list(self.cues))
        if not include_sample_offsets:
            cues = [{k: v for k, v in c.items() if k != "offset_samples"} for c in cues]
        return dict(fps=str(self.fps), frames=self.frames, width=self.width, height=self.height,
                    rate=self.rate, audio=bool(self.audio), shots=shots, grid=deepcopy(self.grid),
                    cues=cues,
                    mix=[[s.record() for s in track] for track in self.audio])

    def plan(self):
        # Keep plan.json strictly integer-frame compliant with Video Studio `timeline.validate`
        # (handoff L328: "计划只传递整帧锚点"; sub-frame offset_samples stays on audio_anchors).
        return self._plan_dict(include_sample_offsets=False)

    def audio_anchors(self):
        """Export the single authoritative audio/music anchor table for sample-accurate mixers (R09 L11).

        Plan cues keep integer `frame` and `offset` (Video Studio compatible), while sub-frame
        audio precision is carried in integer `offset_samples` (e.g., frame 38 + -1000 samples
        for -7.5 frames = -15,000 samples at 96 BPM / 24 fps).
        """
        anchors = {}
        shots = self.plan()["shots"]
        for c in self.cues:
            if c.get("domain") in ("audio", "music"):
                sub = int(c.get("offset_samples", 0))
                anchors[c["id"]] = {
                    "id": c["id"],
                    "anchor": c.get("anchor", c["id"]),
                    "domain": c["domain"],
                    "frame": int(c["frame"]),
                    "offset_samples": sub,
                    "sample": self.sample(c["frame"]) + sub,
                    "shot": c.get("shot", _owner(shots, c["frame"])),
                    "drives": list(c.get("drives", [])),
                }
        return anchors

    def _edit(self, tracks, moves, sample_offsets=None):
        shots = [{"id": s.use_id, "in": s.at, "out": s.stop} for s in tracks["V1"]]
        so = sample_offsets or {}
        cues = []
        for original in self.cues:
            c = dict(original)
            frame = moves.get(c["id"], c["frame"])
            if "beat" in c and frame != c["frame"]:
                c["offset"] = c.get("offset", 0) + frame - c["frame"]
            if "shot" in c:
                c["shot"] = _owner(shots, frame)
            c["frame"] = frame
            if c["id"] in so:
                if so[c["id"]]:
                    c["offset_samples"] = int(so[c["id"]])
                else:
                    c.pop("offset_samples", None)
            cues.append(c)
        return replace(self, video=tracks.pop("V1"), audio=tuple(tracks.values()), cues=cues)

    def roll_cut(self, right_id, delta, track="V1", *, before=0, after=0):
        """Roll to a later (+) or earlier (-) record frame on just one track."""
        tracks = self.tracks
        row = list(tracks[track])
        i = next((j for j, s in enumerate(row) if s.use_id == right_id), None)
        if not i or row[i-1].stop != row[i].at:
            raise ValueError("Need a cut between adjacent clips")
        old = row[i].at
        left, right = roll(row[i-1], row[i], delta, before, after)
        row[i-1], row[i] = left, replace(right, at=old+delta)
        tracks[track] = row
        moves = {c["id"]: old+delta for c in self.cues
                 if c.get("domain") == "edit" and c["frame"] == old} if track == "V1" else {right_id: old+delta}
        return self._edit(tracks, moves)

    def move_audio(self, event_id, frame, *, offset_samples=0):
        """Move an audio/music cue (integer `frame` + optional sub-frame `offset_samples`) and/or clip."""
        if type(frame) is not int or type(offset_samples) is not int:
            raise ValueError("move_audio requires integer frame and integer offset_samples")
        tracks = self.tracks
        cue = next((c for c in self.cues if c["id"] == event_id), None)
        if cue and cue.get("domain") not in ("audio", "music"):
            raise ValueError("Expected an audio/music anchor")
        found = False
        for name, row in tracks.items():
            if name != "V1" and any(s.use_id == event_id for s in row):
                if offset_samples:
                    raise ValueError(f"Audio clip {event_id} on {name} requires offset_samples=0; use cue anchor for sub-frame precision")
                moved = [replace(s, at=frame) if s.use_id == event_id else s for s in row]
                tracks[name] = sorted(moved, key=lambda s: s.at)
                found = True
        if not found and not cue:
            raise ValueError(f"Unknown audio event {event_id}")
        return self._edit(tracks, {event_id: frame}, {event_id: offset_samples})

    def project(self):
        return dict(name=self.name, width=self.width, height=self.height, fps=str(self.fps),
                    rate=self.rate, grid=deepcopy(self.grid), cues=deepcopy(list(self.cues)),
                    tracks={k: [s.record() for s in row] for k, row in self.tracks.items()})

    @classmethod
    def from_project(cls, data, *, directory=None):
        opts = dict(data)
        tracks = opts.pop("tracks")
        # Older projects (e.g. First Light) use the caller's working directory.
        # Only explicitly marked projects are relative to the JSON file.
        base, relative = None, False
        if "media_base" in opts:
            if opts.pop("media_base") != ".":
                raise ValueError("Unknown project media base")
            origin = opts.pop("source_root", None)
            if directory is not None:
                base = Path(directory).resolve()
                relative = origin is not None and (base / origin).resolve() == Path.cwd().resolve()
        def source(path):
            if base is None or Path(path).is_absolute():
                return path
            absolute = (base / path).resolve()
            # Preserve a relative-input project's declarations when reopened
            # in its original working directory (also after moving the bundle).
            return os.path.relpath(absolute) if relative else absolute
        def lane(key):
            return tuple(Segment(s["id"], source(s["source"]), s["available"], s["in"], s["out"], s["at"])
                         for s in tracks[key])
        return cls(lane("V1"), tuple(lane(f"A{i}") for i in range(1, len(tracks))), **opts)

    @classmethod
    def load(cls, path):
        path = Path(path)
        return cls.from_project(json.loads(path.read_text(encoding="utf-8-sig")), directory=path.parent)

    def export(self, prefix, *, portable=True):
        """Write JSON, CMX cut lists, FCPXML and OTIO. Keep media relative to
        the export directory on the same drive unless portable=False.
        """
        base = Path(prefix)
        base.parent.mkdir(parents=True, exist_ok=True)
        directory = base.parent.resolve()
        project = self.project()
        urls, reels, identities = {}, {}, {}
        for row in project["tracks"].values():
            for segment in row:
                source = segment["source"]
                path = Path(source).resolve()
                # Number canonical sources once across all CMX lists, even
                # for matching clip names on different camera/audio rolls.
                reels[source] = identities.setdefault(path, f"R{len(identities)+1:07d}")
                if portable and path.drive == directory.drive:
                    path = Path(os.path.relpath(path, directory))
                segment["source"] = path.as_posix()
                urls[source] = path.as_uri() if path.is_absolute() else quote(path.as_posix())
        if portable:
            project["media_base"] = "."
            cwd = Path.cwd().resolve()
            if directory.drive == cwd.drive and all(not Path(s).is_absolute() for s in urls):
                project["source_root"] = Path(os.path.relpath(cwd, directory)).as_posix()
        content = {"json": _json(project), "fcpxml": _fcpxml(self, urls),
                   "otio": _json(_otio(self, urls)), "edl": _edl(self, "V1", reels)}
        for key in self.tracks:
            if key != "V1":
                content[key+".edl"] = _edl(self, key, reels)
        paths = {k: Path(str(base)+"."+k) for k in content}
        for k, path in paths.items():
            path.write_text(content[k], encoding="utf8")
        return paths

    def render(self, path, *, crf=16):
        """Render an SDR viewing copy. Explicit crf=0 is for software-decoded archives."""
        return _render(self, Path(path), crf=crf)


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n"


def _edl(tl, key, reels):
    # Separate reels/lists keep overlapping, arbitrary audio lanes representable in CMX.
    nominal = round(tl.fps)
    if tl.fps not in (24, Fraction(24000, 1001), 30) or len(tl.tracks[key]) > 999:
        raise ValueError("CMX supports 24/23.976/30 NDF and up to 999 edits per list here")

    def tc(f):
        h, rem = divmod(f, nominal*3600)
        m, rem = divmod(rem, nominal*60)
        s, ff = divmod(rem, nominal)
        if h >= 24:
            raise ValueError("NDF timecode would wrap")
        return f"{h:02}:{m:02}:{s:02}:{ff:02}"

    rows = [f"TITLE: STUDIO LAB {key}", "FCM: NON-DROP FRAME", ""]
    channel = "V" if key == "V1" else "AA"
    for i, seg in enumerate(tl.tracks[key], 1):
        reel = reels[seg.source]
        times = " ".join(map(tc, (seg.start, seg.end, seg.at, seg.stop)))
        rows.extend([f"{i:03}  {reel} {channel:<5} C        {times}",
                     "* FROM CLIP NAME: " + " ".join(Path(seg.source).name.splitlines()), ""])
    return "\n".join(rows)


def _fcpxml(tl, urls):
    def t(frame):
        return str(frame/tl.fps)+"s"
    root = ET.Element("fcpxml", version="1.9")
    res = ET.SubElement(root, "resources")
    ET.SubElement(res, "format", id="r1", frameDuration=t(1),
                  width=str(tl.width), height=str(tl.height))
    event = ET.SubElement(ET.SubElement(root, "library"), "event", name=tl.name)
    project = ET.SubElement(event, "project", name=tl.name)
    seq = ET.SubElement(project, "sequence", format="r1", duration=t(tl.frames),
                        tcStart="0s", tcFormat="NDF")
    spine = ET.SubElement(seq, "spine")
    parents = {}
    for lane, row in enumerate(tl.tracks.values()):
        for s in row:
            rid = "r"+str(len(res)+1)
            a, b = s.available
            attrs = dict(hasAudio="1") if lane else dict(hasVideo="1", format="r1")
            asset = ET.SubElement(res, "asset", id=rid, name=Path(s.source).name,
                                  start=t(a), duration=t(b-a), **attrs)
            ET.SubElement(asset, "media-rep", kind="original-media", src=urls[s.source])
            attrs = dict(name=s.use_id, ref=rid, start=t(s.start), duration=t(s.end-s.start))
            if lane:
                # Connected clips are positioned in the parent clip's source coordinates.
                anchor = next(v for v in tl.video if v.at <= s.at < v.stop)
                ET.SubElement(parents[anchor.use_id], "asset-clip", **attrs, lane=str(-lane),
                              offset=t(anchor.start+s.at-anchor.at), srcEnable="audio")
            else:
                parents[s.use_id] = ET.SubElement(spine, "asset-clip", **attrs,
                                                   offset=t(s.at), srcEnable="video")
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + ET.tostring(root, encoding="unicode")+"\n"


def _otio(tl, urls):
    def time(f):
        return dict(OTIO_SCHEMA="RationalTime.1", rate=float(tl.fps), value=f)
    def span(start, stop):
        return dict(OTIO_SCHEMA="TimeRange.1", start_time=time(start), duration=time(stop-start))
    def item(schema, name, **kw):
        return dict(OTIO_SCHEMA=schema+".1", name=name, effects=[], markers=[], metadata={}, **kw)
    tracks = []
    for key, row in tl.tracks.items():
        children = []
        cursor = 0
        for s in row:
            if cursor < s.at:
                children.append(item("Gap", "", source_range=span(0, s.at-cursor)))
            ref = dict(OTIO_SCHEMA="ExternalReference.1", metadata={}, name=Path(s.source).name,
                       target_url=urls[s.source], available_range=span(*s.available))
            children.append(item("Clip", s.use_id, media_reference=ref, source_range=span(s.start, s.end)))
            cursor = s.stop
        if cursor < tl.frames:
            children.append(item("Gap", "", source_range=span(0, tl.frames-cursor)))
        tracks.append(item("Track", key, kind="Video" if key == "V1" else "Audio",
                           source_range=None, children=children))
    return dict(OTIO_SCHEMA="Timeline.1", name=tl.name, global_start_time=time(0),
                metadata=dict(fps=str(tl.fps), sample_rate=tl.rate),
                tracks=item("Stack", "tracks", source_range=None, children=tracks))


def _plan(value, *, directory=None, include_sample_offsets=False):
    if isinstance(value, Timeline):
        return value._plan_dict(include_sample_offsets=include_sample_offsets)
    if "tracks" in value:
        tl = Timeline.from_project(value, directory=directory)
        plan = tl._plan_dict(include_sample_offsets=include_sample_offsets)
        # A bare dict has no file location. Preserve the relative path contract
        # for comparisons until the caller supplies the JSON's directory.
        if directory is None and "media_base" in value:
            plan["media_base"] = value["media_base"]
            if "source_root" in value:
                plan["source_root"] = value["source_root"]
        return plan
    return deepcopy(value)


def snapshot(value, root=None):
    """Capture input revisions before edits. For portable projects root is the JSON directory."""
    from review.qc import sha256
    plan = _plan(value, directory=root, include_sample_offsets=True)
    root = Path("." if root is None else root)
    for node in [*plan["shots"], plan]:
        hashes = {}
        for name in node.get("inputs", []):
            try:
                hashes[name] = sha256(root/name)
            except OSError:
                hashes[name] = None
        if hashes:
            node["input_hashes"] = hashes
        else:
            node.pop("input_hashes", None)
    return plan


def _contracts(plan):
    order = _check_plan(plan)
    shots = {s["id"]: s for s in plan["shots"]}
    multi = len(shots) > 1
    common = {k: plan[k] for k in ("width", "height", "fps", "rotation", "cfr") if k in plan}
    nodes = {}
    for key, deps in order.items():
        s = shots[key]
        audible = s.get("audio", False if multi else plan.get("audio", False))
        spec = dict(common, audio=audible)
        if audible:
            spec["rate"] = plan.get("rate", 48000)
        for k in ("alpha", "loop", "qc_profile", "qc_family"):
            if k in s or (k in plan and (k == "alpha" or not multi)):
                spec[k] = s.get(k, plan.get(k))
        used = {}
        for c in plan.get("cues", []):
            domain = c.get("domain", "visual")
            local = s["in"] <= c["frame"] < s["out"]
            consumes = audible if domain in ("audio", "music") else domain != "edit"
            if key in c.get("drives", []) or (local and consumes):
                used[c["id"]] = c
        nodes[key] = (s, spec, used, deps)
    return nodes


def _material(value):
    """Ignore the same nonbinding production notes and retry limits as flow.py."""
    plan = _plan(value, include_sample_offsets=True)
    for node in [plan, *plan["shots"]]:
        node.pop("max_attempts", None)
        for key in ("notes", "comment"):
            if isinstance(node.get(key), str):
                node.pop(key)
        if isinstance(node.get("purpose"), str):
            node["purpose"] = node["purpose"].strip().rstrip("。.").rstrip()
    return plan


def _union(intervals):
    out = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _windows(shot, changes, history, future):
    windows = [revision(shot, span, history, future) for span in changes]
    return dict(read=_union(w.read for w in windows), write=_union(w.replace for w in windows))


def analyze(previous, current, *, changed=None, history=0, future=0):
    """Diff against a valid baseline. 'changed' supplies known raw damage per shot, absolute [a,b)."""
    old, new = _material(previous), _material(current)
    before, after = _contracts(old), _contracts(new)
    changed = changed or {}
    if changed.keys() - after.keys():
        raise ValueError("Damage refers to an unknown shot")
    result = {}
    for key, (s, spec, cues, deps) in after.items():
        needs = [d for d in deps if result[d]["state"] != "valid"]
        missing = [p for p, h in s.get("input_hashes", {}).items() if h is None]
        if needs or missing:
            result[key] = dict(state="blocked", needs=needs, missing=missing)
            continue
        span = s["in"], s["out"]
        prior = before.get(key)
        contract = not prior or (s, spec) != prior[:2]
        was = prior[2] if prior else {}
        diff = sorted(k for k in cues.keys() | was.keys() if cues.get(k) != was.get(k))
        if not contract and not diff and key not in changed:
            result[key] = dict(state="valid")
            continue
        # A point cue damages its old and new frame. With no local bound on an
        # external driver or a shot contract, the safe bound is the whole shot.
        damage = changed.get(key)
        if damage is None:
            frames = {v[k]["frame"] for v in (was, cues) for k in diff if k in v}
            damage = [span] if contract or any(not span[0] <= f < span[1] for f in frames) else [
                (f, f+1) for f in frames]
        if not damage:
            raise ValueError("Expected at least one damage interval")
        result[key] = dict(state="stale", cues=diff, contract=bool(contract),
                           **_windows(span, damage, history, future))
    needs = [k for k, v in result.items() if v["state"] != "valid"]
    missing = [p for p, h in new.get("input_hashes", {}).items() if h is None]
    if needs or missing:
        result["@final"] = dict(state="blocked", needs=needs, missing=missing)
    else:
        result["@final"] = dict(state="valid" if old == new else "stale")
    return result


def _binary(name):
    from runtime import find_tool
    return find_tool(name)


def _probe(path, stream, fields):
    cmd = [_binary("ffprobe"), "-v", "error", "-select_streams", stream,
           "-show_entries", fields, "-of", "json", str(path)]
    return json.loads(subprocess.check_output(cmd))


def _verify_video(tl, path, required, *, exact=False):
    info = _probe(path, "v:0", "stream=width,height,time_base,start_pts,duration_ts:frame=best_effort_timestamp")
    frames = info.get("frames", [])
    if len(frames) < required or (exact and len(frames) != required):
        raise ValueError(f"{path}: expected {required} frames, got {len(frames)}")
    s = info["streams"][0]
    base = Fraction(s["time_base"])
    pts = [int(f["best_effort_timestamp"]) for f in frames]
    if (s["width"], s["height"]) != (tl.width, tl.height) or any(
            abs((t-pts[0])*base - i/tl.fps) > base/2 for i, t in enumerate(pts)):
        raise ValueError(f"{path}: expected {tl.width}x{tl.height} CFR {tl.fps}")
    if exact and (pts[0] or int(s["duration_ts"])*base != required/tl.fps):
        raise ValueError(f"{path}: wrong video clock")
    return pts[0] * base


def _verify_audio(tl, path, required, *, exact=False):
    info = _probe(path, "a:0", "stream=sample_rate,start_pts,time_base,duration_ts:frame=nb_samples")
    if not info.get("streams"):
        raise ValueError(f"{path}: missing audio")
    s = info["streams"][0]
    samples = sum(f["nb_samples"] for f in info["frames"])
    if int(s["sample_rate"]) != tl.rate or samples < required:
        raise ValueError(f"{path}: need {required} samples at {tl.rate} Hz, got {samples} at {s['sample_rate']}")
    start_pts = int(s.get("start_pts", 0))
    if exact and (samples != required or start_pts or
                  int(s["duration_ts"])*Fraction(s["time_base"])*tl.rate != required):
        raise ValueError(f"{path}: mismatched audio clock or padding")
    return start_pts * Fraction(s["time_base"])


# AgX PNGs already carry approved sRGB display values. Only change the matrix,
# range and chroma sampling. Retain the sRGB transfer in MP4 and H.264 (1-13-1).
SRGB_TO_BT709 = "scale=in_range=full:out_color_matrix=bt709:out_range=limited,format=yuv420p"
BT709_TAGS = ("-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "iec61966-2-1",
              "-color_range", "tv", "-movflags", "+faststart+write_colr")


def h264_args(crf=16, *, level="4.1"):
    """High 4.1 for playback. x264 lossless requires a different profile."""
    if type(crf) is not int or not 0 <= crf <= 51:
        raise ValueError("Expected an integer H.264 CRF from 0 to 51")
    profile = ("-profile:v", "high") if crf else ()
    limits = ("-level:v", level) if crf and level else ()
    return ("-c:v", "libx264", "-preset", "fast", *profile, *limits, "-crf", str(crf),
            "-pix_fmt", "yuv420p", *BT709_TAGS)


BT709_H264_ARGS = h264_args()


def _video_filter(stream):
    """Normalize before concat. Assume sRGB for untagged Lab display footage
    and swscale's default 601 matrix for legacy untagged YUV rolls."""
    def tag(key, default):
        value = stream.get(key)
        return default if value in (None, "unknown", "unspecified") else value

    fmt = stream["pix_fmt"]
    rgb = fmt.startswith(("rgb", "bgr", "gbr", "argb", "abgr"))
    primaries = tag("color_primaries", "bt709")
    transfer = tag("color_transfer", "iec61966-2-1")
    if transfer in ("smpte2084", "arib-std-b67") or primaries == "bt2020":
        raise ValueError("Grade HDR/wide-gamut footage to SDR before timeline assembly")
    if rgb and (primaries, transfer) == ("bt709", "iec61966-2-1"):
        return SRGB_TO_BT709
    matrix = tag("color_space", "smpte170m")
    levels = tag("color_range", "pc" if fmt.startswith("yuvj") else "tv")
    if (fmt, matrix, primaries, transfer, levels) == ("yuv420p", "bt709", "bt709", "iec61966-2-1", "tv"):
        return "format=yuv420p"
    # Other tagged SDR sources must reach the same display target before the cut.
    prefix = ""
    if rgb:
        prefix = "scale=in_range=full:out_color_matrix=bt709:out_range=tv,format=yuv444p12le,"
        matrix, levels = "bt709", "tv"
    return (f"{prefix}colorspace=ispace={matrix}:iprimaries={primaries}:itrc={transfer}:irange={levels}:"
            "space=bt709:primaries=bt709:trc=iec61966-2-1:range=tv:format=yuv420p")


def _probe_source(path):
    """Return stream PTS origins in seconds, optional BWF time_reference in
    samples, and first-video colorimetry. BWF time of day is independent of
    the local decode clock and must not trim or delay the PCM.
    """
    cmd = [_binary("ffprobe"), "-v", "error", "-show_entries",
           "stream=codec_type,start_pts,time_base,pix_fmt,color_range,color_space,color_transfer,color_primaries"
           ":format_tags=time_reference",
           "-of", "json", str(path)]
    info = json.loads(subprocess.check_output(cmd))
    streams = info.get("streams", [])
    starts = {}
    for st in streams:
        ct = st.get("codec_type")
        if ct in ("video", "audio") and ct not in starts:
            starts[ct] = int(st.get("start_pts", 0)) * Fraction(st["time_base"])
    reference = info.get("format", {}).get("tags", {}).get("time_reference")
    if reference is not None and "audio" in starts:
        try:
            starts["time_reference"] = int(reference)
        except (TypeError, ValueError):
            logging.getLogger(__name__).warning("Ignoring malformed BWF time_reference %r in %s", reference, path)
    return starts, next((s for s in streams if s.get("codec_type") == "video"), None)


def _render(tl, path, *, crf=16):
    """Assemble MP4 honoring source A/V start_pts offsets (R04 L24) and exact sample boundaries."""
    if path.suffix.lower() != ".mp4" or tl.width % 2 or tl.height % 2:
        raise ValueError("Expected an MP4 destination and even 4:2:0 dimensions")
    inputs = {}
    for track in tl.tracks.values():
        for s in track:
            inputs.setdefault(s.source, len(inputs))
    if any(Path(src).resolve() == path.resolve() for src in inputs):
        raise ValueError("Cannot overwrite a source")
    sources = {src: _probe_source(src) for src in inputs}
    cmd = [_binary("ffmpeg"), "-hide_banner", "-v", "error", "-xerror", "-nostdin"]
    for source in inputs:
        cmd.extend(["-noautorotate", "-i", str(Path(source).resolve())])
    filters, video, audio = [], [], []
    v_required, a_required = {}, {}
    for i, s in enumerate(tl.video):
        v_required[s.source] = max(v_required.get(s.source, 0), s.end)
        stream = sources[s.source][1]
        if not stream:
            raise ValueError(f"{s.source}: missing video")
        filters.append(f"[{inputs[s.source]}:v:0]trim=start_frame={s.start}:end_frame={s.end},"
                       f"setpts=PTS-STARTPTS,setsar=1,{_video_filter(stream)}[v{i}]")
        video.append(f"[v{i}]")
    timebase = str(1/tl.fps)
    filters.append("".join(video)+f"concat=n={len(video)}:v=1:a=0,settb={timebase},setpts=N[v]")
    samples = tl.sample(tl.frames)
    for lane in tl.audio:
        for s in lane:
            req_start, at = tl.sample(s.start), tl.sample(s.at)
            dur = tl.sample(s.stop) - at
            # Compensate muxed A/V source start_pts mismatch (R04 L24):
            # audio sample index corresponding to video presentation time t is t + (v_start - a_start).
            st = sources[s.source][0]
            av_delta = round((st["video"] - st["audio"]) * tl.rate) if ("video" in st and "audio" in st) else 0
            a_start = req_start + av_delta
            a_end = a_start + dur
            lead_pad = 0
            if a_start < 0:
                lead_pad = -a_start
                a_start = 0
            if a_end <= 0:
                raise ValueError(f"{s.source}: audio stream starts too late ({st['audio']}s) for requested clip [{s.start},{s.end})")
            a_required[s.source] = max(a_required.get(s.source, 0), a_end)
            label = f"[a{len(audio)}]"
            delay_s = at + lead_pad
            filters.append(f"[{inputs[s.source]}:a:0]atrim=start_sample={a_start}:end_sample={a_end},"
                           f"asetpts=N/SR/TB,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                           f"adelay={delay_s}S:all=1{label}")
            audio.append(label)
    if audio:
        filters.append("".join(audio)+f"amix=inputs={len(audio)}:normalize=0:duration=longest,"
                       f"apad=whole_len={samples},atrim=end_sample={samples}[mix]")
    elif tl.audio:
        filters.append(f"anullsrc=r={tl.rate}:cl=stereo,atrim=end_sample={samples}[mix]")
    for src, n in v_required.items():
        _verify_video(tl, src, n)
    for src, n in a_required.items():
        _verify_audio(tl, src, n)
    # Let x264 select a higher level for timelines exceeding 4.1 frame/rate limits.
    blocks = math.ceil(tl.width / 16) * math.ceil(tl.height / 16)
    level = "4.1" if blocks <= 8192 and blocks * tl.fps <= 245760 else None
    cmd.extend(["-filter_complex", ";".join(filters), "-map", "[v]", *h264_args(crf, level=level),
                "-fps_mode", "passthrough",
                "-enc_time_base:v", timebase,
                "-video_track_timescale", str(tl.fps.numerator),
                "-movie_timescale", str(math.lcm(tl.fps.numerator, tl.rate))])
    if tl.audio:
        cmd.extend(["-map", "[mix]", "-ar", str(tl.rate), "-c:a", "alac"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as work:
        tmp = Path(work)/"assembly.mp4"
        subprocess.run(cmd+[str(tmp)], check=True)
        _verify_video(tl, tmp, tl.frames, exact=True)
        if tl.audio:
            _verify_audio(tl, tmp, samples, exact=True)
        tmp.replace(path)
    return path
