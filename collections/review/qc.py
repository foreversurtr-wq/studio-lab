"""Continuous decoded-frame checks, sound measurements and flow.py evidence receipts."""
from collections import Counter
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess
from tempfile import TemporaryFile

import numpy as np

if __package__:
    from . import region, spill
else:
    import region, spill


def rhythm(frames, cuts):
    """Keep order as well as marginal duration counts. Durations are frames."""
    edges = [0, *cuts, frames]
    lengths = [b-a for a, b in zip(edges, edges[1:])]
    if any(type(n) is not int or n <= 0 for n in lengths):
        raise ValueError("Cuts must increase strictly inside the film")
    steps = [b-a for a, b in zip(lengths, lengths[1:])]
    return dict(lengths=lengths, mean=frames/len(lengths), histogram=dict(Counter(lengths)),
                steps=steps, mean_abs_step=sum(map(abs, steps))/max(1, len(steps)))


def compare_cuts(actual, planned, tolerance=0):
    """Ordered one-to-one matching, inclusive tolerance in frames."""
    if type(tolerance) is not int or tolerance < 0:
        raise ValueError("Invalid frame tolerance")
    if hasattr(planned, "cuts"):
        planned = planned.cuts
    elif isinstance(planned, dict):
        planned = [s["in"] for s in planned["shots"][1:]]
    for cuts in (actual, planned):
        if any(type(n) is not int or n <= 0 for n in cuts) or list(cuts) != sorted(set(cuts)):
            raise ValueError("Expected ordered, unique, positive frame numbers")
    return _match_anchors(actual, planned, tolerance)


def _match_anchors(actual, planned, tolerance):
    matches, extra, missing = [], [], []
    i = 0
    for f in planned:
        while i < len(actual) and actual[i] < f-tolerance:
            extra.append(actual[i])
            i += 1
        if i < len(actual) and actual[i] <= f+tolerance:
            matches.append(dict(planned=f, actual=actual[i], delta=actual[i]-f))
            i += 1
        else:
            missing.append(f)
    extra.extend(actual[i:])
    return dict(ok=not extra and not missing, matches=matches, missing=missing, extra=extra)


def _mae(a, b):
    return float(np.abs(a.astype(np.int16)-b).mean())


def _binary(name):
    from runtime import find_tool
    return find_tool(name)


def _local_peak(before, middle, after, width, block, jump):
    """Strongest signed one-frame RGB excursion, averaged over a sliding square."""
    # Count only overshoots beyond BOTH neighbours at each pixel. A moving
    # edge that changes monotonically contributes zero, even at a hard cut.
    a, m, b = (frame.sum(axis=1, dtype=np.int16) for frame in (before, middle, after))
    excursion = m - np.clip(m, np.minimum(a, b), np.maximum(a, b))
    if np.abs(excursion).max() < 3*jump:
        return None
    # Integral image covers every offset, including defects across tile seams.
    sums = np.pad(excursion.reshape(-1, width), ((1, 0), (1, 0))).cumsum(axis=0)
    sums.cumsum(axis=1, out=sums)
    rows = sums[block:] - sums[:-block]
    windows = rows[:, block:] - rows[:, :-block]
    y, x = divmod(int(np.abs(windows).argmax()), windows.shape[1])
    delta = float(windows[y, x]) / (3 * block * block)
    if abs(delta) >= jump:
        return dict(box=[x, y, block, block], delta=delta)


def scan(path, planned=None, *, tolerance=0, stride=1, jump=45, cut=32, black=5,
         white=250, freeze=12, still=0.15, return_mae=12, coverage=0.25, intentional_flashes=None,
         local_block=None, local_jump=120):
    """Locate candidates using display RGB24. stride > 1 is a sparse control only.

    Set local_block=16 for a reference-free one-frame test. A local_glitch
    gives the strongest [x,y,w,h] box with a signed mean RGB excursion of at
    least local_jump codes (positive bright, negative dark). Review candidates
    for intentional highlights and motion. The first and last frames lack
    two neighbours and are excluded from this optional test.
    """
    if type(stride) is not int or stride < 1 or type(freeze) is not int or freeze < 2:
        raise ValueError("Check stride and minimum freeze length")
    if (min(cut, jump) <= 0 or not 0 <= black < white <= 255
            or min(still, return_mae) < 0 or not 0 <= coverage <= 1):
        raise ValueError("Check detection thresholds")
    planned_flashes = set(intentional_flashes or ())
    width, height, pts = region.probe(path)
    if local_block is not None and (stride != 1 or type(local_block) is not int
                                    or not 1 <= local_block <= min(width, height)
                                    or not 0 < local_jump <= 255):
        raise ValueError("Local detection needs stride=1, a fitting square and a jump in (0,255]")
    size = width*height*3
    events, cuts, flashes = [], [], set()
    prev = older = last = first = None
    run = 0

    def emit(kind, a, b, **detail):
        events.append(dict(kind=kind, review=[a, b], **detail))

    def finish_run(end):
        if stride == 1 and end-run >= freeze:
            emit("freeze", run, end)

    with region.decoded(path, (0, 0, width, height)) as stream:
        for i in range(len(pts)):
            raw = stream.read(size)
            if len(raw) != size:
                raise EOFError(f"Short frame F{i}")
            if i % stride:
                continue
            rgb = np.frombuffer(raw, np.uint8).reshape(-1, 3)
            luma = float(rgb.mean(axis=0) @ [0.2126, 0.7152, 0.0722])
            if luma <= black or luma >= white:
                emit("black" if luma <= black else "white", i, i+1, frame=i, luma=luma)
            if prev is not None:
                diff = np.abs(rgb.astype(np.int16)-prev)
                d = float(diff.mean())
                if d >= cut and np.count_nonzero(diff.max(axis=1) >= cut) >= coverage*width*height:
                    cuts.append(i)
                if local_block is not None and older is not None and diff.max() >= local_jump:
                    hit = _local_peak(older, prev, rgb, width, local_block, local_jump)
                    if hit:
                        emit("local_glitch", max(0, i-3), min(len(pts), i+2), frame=i-1,
                             intentional=i-1 in planned_flashes, **hit)
                del diff
                if d > still:
                    finish_run(i)
                    run = i
                if abs(luma-last) >= jump:
                    emit("luma_jump", i-stride, i+1, frame=i, delta=luma-last)
                    if older is not None and abs(last-first) >= jump and (last-first)*(luma-last) < 0 \
                            and _mae(rgb, older) <= return_mae:
                        f_hit = i - stride
                        # Align review window with Video Studio review.py: [f-2, f+3) -> [15, 20) for F17.
                        win_a = max(0, f_hit - 2 * stride)
                        win_b = min(len(pts), f_hit + 3 * stride)
                        emit("double_jump", win_a, win_b, frame=f_hit, luma=last,
                             intentional=f_hit in planned_flashes)
                        # Suppress an isolated blown/black frame as a pair of editorial cuts.
                        if last >= white or last <= black:
                            flashes.update((i-stride, i))
            older, prev = prev, rgb
            first, last = last, luma
        if stream.read(1):
            raise ValueError("Unexpected extra frames")
    finish_run(len(pts))
    actual = [i for i in cuts if i not in flashes]
    result = dict(frames=len(pts), scanned=len(pts[::stride]), events=events,
                  raw_cuts=cuts, cuts=actual, rhythm=rhythm(len(pts), actual))
    if planned is not None:
        result["comparison"] = compare_cuts(actual, planned, tolerance)
    return result


def check_views(views, *, threshold=4):
    """Map each required viewpoint to (reference, candidate, (x,y,w,h))."""
    if not views:
        raise ValueError("No registered views")
    out = {}
    for name, (ref, actual, box) in views.items():
        base = spill.rgb(ref)
        pair = spill.changes(base, spill.rgb(actual), box)
        total, outside = spill.above(pair, threshold)
        out[name] = dict(changed=total, inside=total-outside, outside=outside,
                         fraction=total/(base[0]*base[1]))
    return dict(views=out, different=[k for k, v in out.items() if v["changed"]],
                spill=[k for k, v in out.items() if v["outside"]])


def _pcm_blocks(path, channels, log, *filters):
    """Yield decoded absolute channel maxima in native-rate sample frames."""
    cmd = [_binary("ffmpeg"), "-hide_banner", "-nostats", "-nostdin",
           "-xerror", "-i", str(path), "-map", "0:a:0", *filters, "-f", "f32le", "pipe:1"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=log) as proc:
        while True:
            raw = proc.stdout.read(16384*channels*4)
            if not raw:
                break
            block = np.abs(np.frombuffer(raw, dtype="<f4").reshape(-1, channels)).max(axis=1)
            if not np.isfinite(block).all():
                raise ValueError("Nonfinite audio")
            yield block
        if proc.wait():
            log.seek(0)
            raise RuntimeError("Audio decode failed: "+log.read().decode(errors="replace")[-800:])


def _pcm(path, channels, silence, clip):
    """Stream PCM and collect the summary from the same FFmpeg ebur128 pass."""
    count = clipped = quiet = tail = longest = 0
    peak = 0.0
    with TemporaryFile() as log:
        for block in _pcm_blocks(path, channels, log, "-af", "ebur128=peak=true:framelog=verbose"):
            count += block.size
            peak = max(peak, float(block.max()))
            clipped += int((block >= clip).sum())
            sound = np.flatnonzero(block > silence)
            quiet += block.size-len(sound)
            if sound.size:
                gaps = np.diff(np.r_[-tail-1, sound])-1
                longest = max(longest, int(gaps.max()))
                tail = int(block.size-1-sound[-1])
            else:
                tail += block.size
        log.seek(0)
        summary = log.read().decode(errors="replace").rsplit("Summary:", 1)[-1]
        if not count:
            raise RuntimeError("Audio decode failed: "+summary[-800:])
    def metric(label, units):
        match = re.search(r"\b"+label+r":\s+(-?inf|[+-]?[\d.]+)\s+"+units, summary)
        if not match:
            raise ValueError(f"Missing ebur128 {label} summary")
        return None if "inf" in match[1] else float(match[1])
    return dict(samples=count, silent_samples=quiet, silent=quiet == count,
                longest_silence=max(longest, tail), peak=peak, clipped_samples=clipped,
                integrated_lufs=metric("I", "LUFS"), true_peak_dbfs=metric("Peak", "dBFS"))


def av_report(path, *, tolerance_samples=0, silence=1e-5, clip=0.999):
    """Check presentation start, declared duration and actual decoded sample frames.

    The sync flag checks only stream boundaries. Audio events can shift by
    400 ms inside matching boundaries. Use av_event_sync_check for cue timing.
    """
    if type(tolerance_samples) is not int or tolerance_samples < 0 or not 0 <= silence < clip:
        raise ValueError("Invalid audio thresholds")
    cmd = [_binary("ffprobe"), "-v", "error", "-show_entries",
           "stream=codec_type,sample_rate,channels,time_base,start_pts,duration_ts", "-of", "json", str(path)]
    streams = json.loads(subprocess.check_output(cmd))["streams"]
    v = next((s for s in streams if s["codec_type"] == "video"), None)
    a = next((s for s in streams if s["codec_type"] == "audio"), None)
    if v is None or a is None:
        return dict(sync=False, has_audio=a is not None, has_video=v is not None)
    rate = int(a["sample_rate"])
    def ticks(s, field):
        if field not in s:
            raise ValueError(f"Cannot prove synchronization without {field}")
        return int(s[field])*Fraction(s["time_base"])*rate
    start = round(ticks(a, "start_pts")-ticks(v, "start_pts"))
    expected = round(ticks(v, "duration_ts"))
    declared = round(ticks(a, "duration_ts"))
    info = _pcm(path, a["channels"], silence, clip)
    diff = info["samples"]-expected
    return dict(sync=max(abs(start), abs(diff), abs(declared-expected),
                         abs(start+diff), abs(start+declared-expected)) <= tolerance_samples,
                rate=rate, video_samples=expected, declared_samples=declared, start_delta=start,
                sample_delta=diff, **info)


def av_event_sync_check(path, expected_samples, *, tolerance_samples=240, threshold=0.05):
    """Match isolated transients to zero-based sample frames of the first audio stream.

    Use native-rate anchors relative to decoded audio start, checking stream
    alignment separately with av_report. An onset is the first sample reaching
    threshold on any channel after at least 5 ms below it (or at the head).
    This groups ringing and waveform zero crossings. Use isolated cues with
    quiet gaps, as continuous music can mask events. Missing or extra onsets
    and offsets beyond the inclusive tolerance fail the one-to-one check.
    """
    expected = list(expected_samples)
    if any(not isinstance(n, (int, np.integer)) or isinstance(n, bool) or n < 0 for n in expected):
        raise ValueError("Expected nonnegative integer sample anchors")
    expected = list(map(int, expected))
    if expected != sorted(set(expected)) or type(tolerance_samples) is not int or tolerance_samples < 0 \
            or not 0 < threshold <= 1:
        raise ValueError("Check anchor order, sample tolerance and amplitude threshold")
    cmd = [_binary("ffprobe"), "-v", "error", "-select_streams", "a:0",
           "-show_entries", "stream=sample_rate,channels", "-of", "json", str(path)]
    streams = json.loads(subprocess.check_output(cmd))["streams"]
    if not streams:
        return dict(ok=False, sync=False, has_audio=False, expected_samples=expected,
                    actual_samples=[], matches=[], missing=expected, extra=[])

    rate = int(streams[0]["sample_rate"])
    gap = (rate + 199) // 200
    actual = []
    count, last = 0, -gap-1
    with TemporaryFile() as log:
        for block in _pcm_blocks(path, streams[0]["channels"], log):
            above = np.flatnonzero(block >= threshold) + count
            if above.size:
                actual.extend(above[np.diff(above, prepend=last) > gap].tolist())
                last = int(above[-1])
            count += block.size
    if not count:
        raise ValueError("No decoded audio samples")
    result = _match_anchors(actual, expected, tolerance_samples)
    return dict(sync=result["ok"], has_audio=True, rate=rate, samples=count,
                expected_samples=expected, actual_samples=actual, **result)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _relative(name):
    if not isinstance(name, str) or not name.strip() or name.strip() != name or \
            Path(name).is_absolute() or PureWindowsPath(name).anchor:
        raise ValueError("Evidence paths must be relative to the receipt")
    return Path(name.replace("\\", "/"))


def write_receipt(path, candidate, files, *, tester, metadata=None, result="pass"):
    """Bind candidate and relative dependency paths. A receipt alone is not a signature."""
    path = Path(path)
    if not isinstance(tester, str) or not tester.strip() or result not in ("pass", "fail"):
        raise ValueError("Expected tester/version and pass or fail")
    if metadata is not None and not isinstance(metadata, dict):
        raise ValueError("metadata must be an object")
    if isinstance(files, (str, bytes)):
        raise ValueError("Expected a collection of paths")
    hashes = {}
    for file in files:
        name = os.fspath(file)
        dep = path.parent/_relative(name)
        if dep.resolve() == path.resolve() or name in hashes:
            raise ValueError("Duplicate or self-referencing receipt")
        hashes[name] = sha256(dep)
    if not hashes or path.resolve() == Path(candidate).resolve():
        raise ValueError("Receipt needs dependencies and a distinct candidate")
    data = dict(candidate_sha256=sha256(candidate), tester=tester, result=result,
                files=hashes, metadata=metadata or {})
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)+"\n", encoding="utf8")
    return data


def verify_receipt(path, candidate, *, receipt_sha256=None):
    """Return the verified record or raise on any failure, including missing files."""
    path = Path(path)
    raw = path.read_bytes()
    if receipt_sha256 is not None and hashlib.sha256(raw).hexdigest() != receipt_sha256:
        raise ValueError("Receipt changed")
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("Duplicate receipt field")
        return data
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(data, dict) or data.get("candidate_sha256") != sha256(candidate):
        raise ValueError("Candidate mismatch")
    if data.get("result") != "pass" or not isinstance(data.get("tester"), str) or not data["tester"].strip():
        raise ValueError("Unpassed or unnamed test")
    if not isinstance(data.get("files"), dict) or not data["files"] or not isinstance(data.get("metadata", {}), dict):
        raise ValueError("Malformed evidence")
    for name, digest in data["files"].items():
        if sha256(path.parent/_relative(name)) != digest:
            raise ValueError("Evidence changed: "+name)
    return data
