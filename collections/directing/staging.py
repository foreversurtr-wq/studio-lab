"""D01/D03/R07. Measured sightlines, annotated dialogue and decoded cut timing."""
from bisect import bisect_right
from fractions import Fraction
from itertools import zip_longest
import json
import math
from pathlib import Path


def _point(xyz):
    point = tuple(xyz)
    if len(point) != 3 or not all(math.isfinite(v) for v in point):
        raise ValueError("Expected three finite coordinates")
    return point


def _hits_box(origin, direction, box):
    """Clip the segment parameter [0,1] against each pair of parallel planes."""
    lower, upper = _point(box["min"]), _point(box["max"])
    if any(lo > hi for lo, hi in zip(lower, upper)):
        raise ValueError("Reversed AABB bounds")
    enter, leave = 0.0, 1.0
    for p, d, lo, hi in zip(origin, direction, lower, upper):
        if d == 0:
            if not lo <= p <= hi:
                return False
            continue
        t0, t1 = (lo - p) / d, (hi - p) / d
        enter = max(enter, min(t0, t1))
        leave = min(leave, max(t0, t1))
        if enter > leave:
            return False
    return True


def _hits_sphere(origin, direction, sphere):
    center, radius = _point(sphere["center"]), sphere["radius"]
    if not math.isfinite(radius) or radius < 0:
        raise ValueError("Expected a finite, nonnegative radius")
    dot = sum((c - p) * d for c, p, d in zip(center, origin, direction))
    t = min(1.0, max(0.0, dot / sum(d * d for d in direction)))
    nearest = tuple(p + t * d for p, d in zip(origin, direction))
    return math.dist(center, nearest) <= radius


def sightline_visibility(observer_pos, target_pos, occluders):
    """Z up, azimuth from +X toward +Y. Tangency and endpoint contact block."""
    origin, target = _point(observer_pos), _point(target_pos)
    if target == origin:
        raise ValueError("Coincident endpoints have no gaze direction")
    direction = tuple(b - a for a, b in zip(origin, target))
    dx, dy, dz = direction
    horizontal = math.hypot(dx, dy)
    blockers = []
    tests = {"aabb": _hits_box, "sphere": _hits_sphere}
    for index, obj in enumerate(occluders):
        test = tests.get(obj["type"])
        if test is None:
            raise ValueError("Expected an aabb or sphere")
        if test(origin, direction, obj):
            blockers.append(obj.get("id", index))
    return dict(visible=not blockers, blockers=blockers, distance=math.dist(origin, target),
                horizontal_deg=math.degrees(math.atan2(dy, dx)) if horizontal else None,
                vertical_deg=math.degrees(math.atan2(dz, horizontal)))


def _spans(rows, label, total):
    for row in rows:
        if isinstance(row, dict):
            start, end, name = row["start"], row["end"], row[label]
        else:
            start, end, name = row
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= total:
            raise ValueError("Expected a nonempty integer frame interval inside the film")
        if not (label == "subject" and name is None) and not (isinstance(name, str) and name.strip()):
            raise ValueError("Expected a person ID or a null picture subject for a cutaway")
        yield start, end, name


def _voice_runs(intervals):
    """Join overlapping or abutting annotations for the same voice."""
    runs = []
    for start, end, who in sorted(intervals, key=lambda span: (span[2], span[0])):
        if runs and who == runs[-1][2] and start <= runs[-1][1]:
            first, last, _ = runs[-1]
            runs[-1] = (first, max(last, end), who)
        else:
            runs.append((start, end, who))
    return sorted(runs)


def listener_hold_metrics(timeline_cuts, speaker_intervals, total_frames):
    """Intersect contiguous subject shots with possibly overlapping voice intervals.

    A pictured talker counts once, even during crosstalk. A named non-talker
    counts as listener during speech. Mark silent reaction shots explicitly
    with reaction=True. A null subject is an insert or unassigned wide.
    """
    if type(total_frames) is not int or total_frames <= 0:
        raise ValueError("Expected a positive frame count")
    rows = list(timeline_cuts)
    shots = list(_spans(rows, "subject", total_frames))
    voices = _voice_runs(_spans(speaker_intervals, "speaker", total_frames))
    counts = dict(speaker=0, listener=0, silent=0, other=0)
    holds, offsets = [], []
    cursor, previous = 0, None
    for row, (start, end, subject) in zip(rows, shots):
        if start != cursor:
            raise ValueError("Shots must tile [0,total_frames) in order")
        reaction = isinstance(row, dict) and row.get("reaction", False)
        if type(reaction) is not bool or (reaction and subject is None):
            raise ValueError("A reaction needs a named subject and a boolean flag")
        # Match the sound source to the incoming/outgoing person, never
        # to the nearest cut alone. Both split edits may occur at one cut.
        if start and previous != subject:
            for a, b, person in voices:
                if a < start < b and person in (previous, subject):
                    incoming = person == subject
                    offsets.append(dict(cut=start, speaker=person, kind="J" if incoming else "L",
                                        offset_frames=(a if incoming else b) - start))
        spans = [(a, b, who) for a, b, who in voices if a < end and b > start]
        edges = sorted({start, end} | {t for a, b, _ in spans for t in (a, b) if start < t < end})
        hold = 0
        for left, right in zip(edges, edges[1:]):
            speaking = {who for a, b, who in spans if a <= left < b}
            if subject is None:
                role = "other"
            elif subject in speaking:
                role = "speaker"
            elif speaking or reaction:
                role = "listener"
            else:
                role = "silent"
            counts[role] += right - left
            if role == "listener":
                hold += right - left
            elif hold:
                holds.append(hold)
                hold = 0
        if hold:
            holds.append(hold)
        cursor, previous = end, subject
    if cursor != total_frames:
        raise ValueError("Incomplete picture coverage")
    return dict(frames=counts, listener_share=counts["listener"] / total_frames,
                speaker_share=counts["speaker"] / total_frames,
                reaction_holds=holds, audio_offsets=offsets)


def _load_qc(qc):
    """Read First Light's wrapped QC or Key's flat QC and optional V1."""
    if isinstance(qc, dict):
        return qc, qc.get("timeline")
    path = Path(qc)
    data = json.loads(path.read_text(encoding="utf-8"))
    if path.name.endswith(".qc.json"):
        name = path.name.removesuffix(".qc.json") + ".json"
        for candidate in (path.parent / name, path.parent / "timelines" / name):
            if candidate.is_file():
                return data, json.loads(candidate.read_text(encoding="utf-8"))
    return data, data.get("timeline")


def _sources(timeline, edges):
    """A straight V1 clip maps timeline f to (source, f + in - at)."""
    clips = timeline["tracks"]["V1"]
    if len(clips) != len(edges) - 1:
        raise ValueError("V1 clip count disagrees with decoded cuts")
    keys = []
    for clip, left, right in zip(clips, edges, edges[1:]):
        at, first, last = clip["at"], clip["in"], clip["out"]
        if (any(type(n) is not int for n in (at, first, last))
                or at != left or first < 0 or last - first != right - left
                or not isinstance(clip["source"], str) or not clip["source"]):
            raise ValueError("Expected straight V1 clips aligned with decoded boundaries")
        keys.append((clip["source"], first - at))
    return keys


def _rhythm(qc):
    data, timeline = _load_qc(qc)
    decoded = data.get("decoded", data)
    frames, cuts = decoded["frames"], list(decoded["cuts"])
    edges = [0, *cuts, frames]
    if (any(type(f) is not int for f in edges) or decoded.get("scanned", frames) != frames
            or any(a >= b for a, b in zip(edges, edges[1:]))):
        raise ValueError("Expected a complete scan with strictly increasing interior cuts")
    lengths = [b - a for a, b in zip(edges, edges[1:])]
    steps = [b - a for a, b in zip(lengths, lengths[1:])]
    stats = dict(frames=frames, cuts=cuts, lengths=lengths, asl=frames / len(lengths),
                 steps=steps, mean_abs_step=sum(map(abs, steps)) / max(1, len(steps)))
    sources = _sources(timeline, edges) if timeline is not None else None
    rates = {Fraction(str(d["fps"])) for d in (data, decoded, timeline) if d and "fps" in d}
    if len(rates) > 1 or any(rate <= 0 for rate in rates):
        raise ValueError("Inconsistent frame rate")
    return stats, sources, rates


def compare_cut_rhythm(qc_a, qc_b):
    """Report B minus A in frames. Compare source selections when both V1s
    exist, else only shot indices. Neither comparison measures pixel equality.
    """
    a, keys_a, rates_a = _rhythm(qc_a)
    b, keys_b, rates_b = _rhythm(qc_b)
    if len(rates_a | rates_b) > 1:
        raise ValueError("Cuts must share a frame rate and origin")
    basis = "source_frame"
    if keys_a is None or keys_b is None:
        basis = "shot_index"
        keys_a, keys_b = range(len(a["lengths"])), range(len(b["lengths"]))

    def key_at(stats, keys, frame):
        if frame >= stats["frames"]:
            return None
        return keys[bisect_right(stats["cuts"], frame)]

    edges = sorted({0, *a["cuts"], *b["cuts"], a["frames"], b["frames"]})
    differences = []
    for left, right in zip(edges, edges[1:]):
        if key_at(a, keys_a, left) != key_at(b, keys_b, left):
            if differences and differences[-1][1] == left:
                differences[-1][1] = right
            else:
                differences.append([left, right])
    deltas = [y - x if x is not None and y is not None else None
              for x, y in zip_longest(a["steps"], b["steps"])]
    return dict(a=a, b=b, asl_delta=b["asl"] - a["asl"], step_deltas=deltas,
                mean_abs_step_delta=b["mean_abs_step"] - a["mean_abs_step"],
                interval_basis=basis, differing_intervals=differences)
