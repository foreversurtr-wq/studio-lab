"""ENGINEERING §03 experiments 2–3. Run with --test. All media stays in pipes."""
import argparse
import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime import find_tool


def compute_temporal_preroll(edit_start, edit_end, filter_window, total_frames):
    """Return [read_start, read_end) for requested *output* [edit_start, edit_end).

    A causal moving window includes the current frame, so read window - 1
    earlier frames and discard that many leading outputs (clamped at F0).
    Use coordinates within one continuous shot. Four frames applies only to
    this five-frame tmix. Determine history, lookahead and replacement extent
    per filter. If its state is unknown, process the whole shot or sound span.
    """
    if any(type(x) is not int for x in (edit_start, edit_end, filter_window, total_frames)):
        raise ValueError("Expected integer frame boundaries and window size")
    if not 0 <= edit_start < edit_end <= total_frames or filter_window < 1:
        raise ValueError("Expected a nonempty output interval and a positive filter window")
    return max(0, edit_start - filter_window + 1), edit_end


def _check(ok, message):
    if not ok:
        raise AssertionError(message)


def _filter(ffmpeg, data, *args):
    return subprocess.run(
        [ffmpeg, "-v", "error", "-nostdin", "-xerror", *args, "pipe:1"],
        input=data, stdout=subprocess.PIPE, check=True, timeout=30,
    ).stdout


def _tmix(ffmpeg, levels):
    """One level per uniform gray frame. Verify every output pixel."""
    size = 16 * 16
    raw = b"".join(bytes([value]) * size for value in levels)
    out = _filter(ffmpeg, raw, "-f", "rawvideo", "-pix_fmt", "gray",
                  "-video_size", "16x16", "-framerate", "24", "-i", "pipe:0",
                  "-vf", "tmix=frames=5:weights='1 1 1 1 1'",
                  "-pix_fmt", "gray", "-f", "rawvideo")
    _check(len(out) % size == 0, f"Partial tmix frame in {len(out)} bytes")
    values = list(out[::size])
    for i, level in enumerate(values):
        _check(out[i*size:(i+1)*size] == bytes([level]) * size, f"Nonuniform tmix frame {i}")
    return values


def test_temporal(ffmpeg):
    source = [0] * 120
    source[60] = 250
    start, end, window = 60, 65, 5
    first, stop = compute_temporal_preroll(start, end, window, len(source))
    _check((first, stop) == (56, 65), f"Unexpected read range [{first},{stop})")
    _check(compute_temporal_preroll(1, 4, 3, 4) == (0, 4), "Pre-roll exceeded shot head")
    _check(compute_temporal_preroll(7, 9, 3, 10) == (5, 9), "Wrong three-frame history")

    full = _tmix(ffmpeg, source)
    # Older FFmpeg builds emit only complete windows. In that case supply
    # the first-frame hold explicitly and report the different edge policy.
    pad = window - 1 if len(full) == len(source) - window + 1 else 0

    def partial(levels):
        result = _tmix(ffmpeg, levels[:1] * pad + levels)
        _check(len(result) == len(levels), f"tmix returned {len(result)} of {len(levels)} frames")
        return result

    if pad:
        full = partial(source)
    cold = partial(source[start:end])
    warm = partial(source[first:stop])[start-first:]
    reference = full[start:end]
    _check(full == [0]*60 + [50]*5 + [0]*55, f"Unexpected full impulse response {full}")
    _check(cold == [250, 200, 150, 100, 50], f"Unexpected cold response {cold}")
    _check(warm == reference, f"Pre-rolled {warm} differs from full {reference}")
    edge = "explicit first-frame hold" if pad else "native"
    print(f"tmix F60..64 ({edge}) full={reference} cold={cold} read=[{first},{stop}) warm={warm}")
    for label, result in (("cold", cold), ("warm", warm)):
        errors = [abs(x-y) for x, y in zip(result, reference)]
        print(f"  {label} abs_error={errors} max={max(errors)}")


RATE = 48000
KEY_IN, KEY_OUT = 48000, 57600


def _compress(ffmpeg, tone, key_level):
    # Stereo is only a transport for two independent mono inputs. The key
    # feeds the compressor detector and must never enter the audible sum.
    pcm = b"".join(struct.pack("<dd", sample, key_level if KEY_IN <= i < KEY_OUT else 0.0)
                   for i, sample in enumerate(tone))
    graph = ("[0:a]channelsplit=channel_layout=stereo[program][key];"
             "[program][key]sidechaincompress=threshold=0.125:ratio=4:attack=20:"
             "release=240:knee=1:detection=peak[out]")
    out = _filter(ffmpeg, pcm, "-f", "f64le", "-ar", str(RATE), "-ac", "2", "-i", "pipe:0",
                  "-filter_complex", graph, "-map", "[out]", "-f", "f64le")
    _check(len(out) == 8 * len(tone), f"Expected {len(tone)} mono doubles, got {len(out)} bytes")
    samples = struct.unpack(f"<{len(tone)}d", out)
    _check(all(map(math.isfinite, samples)), "Nonfinite compressor output")
    return samples


def _rms(samples):
    return math.sqrt(math.fsum(x*x for x in samples) / len(samples))


def test_sidechain(ffmpeg):
    tone = [0.2 * math.sin(2 * math.pi * 1000 * i / RATE) for i in range(2 * RATE)]
    active = _compress(ffmpeg, tone, 0.5)
    muted = _compress(ffmpeg, tone, 0.0)
    # Last 50 ms of the key (50 whole cycles), after the attack has settled.
    steady = slice(KEY_OUT - RATE // 20, KEY_OUT)
    dry = _rms(tone[steady])
    active_db = 20 * math.log10(_rms(active[steady]) / dry)
    muted_db = 20 * math.log10(_rms(muted[steady]) / dry)
    diff = [abs(a-b) for a, b in zip(active, muted)]
    peak, rms = max(diff), _rms(diff)  # Whole 2 s, including release.
    print(f"sidechaincompress steady=[{steady.start},{steady.stop}) active={active_db:.9f} dB "
          f"muted={muted_db:.9f} dB")
    print(f"  samples={len(diff)} max_abs_diff={peak:.9f} rms={rms:.9f}")
    _check(max(abs(x-y) for x, y in zip(muted, tone)) < 1e-10, "Muted key changed the dry signal")
    _check(max(diff[:KEY_IN]) < 1e-10, "Gain changed before the key")
    expected_db = -20 * math.log10(0.5 / 0.125) * (1 - 1/4)
    _check(abs(active_db - expected_db) < 0.01 and abs(muted_db) < 1e-8, "Incorrect steady gain")
    _check(peak > 0.10 and abs(peak - 0.129289) < 0.0001, "Unexpected peak difference")
    _check(rms > 0.02 and abs(rms - 0.030983) < 0.0001, "Unexpected residual RMS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True)
    parser.parse_args()
    binary = shutil.which(find_tool("ffmpeg"))
    if not binary:
        parser.error("Set FFMPEG_BIN or install FFmpeg on PATH")
    print(f"FFmpeg {binary}")
    test_temporal(binary)
    test_sidechain(binary)
    print("PASS: restore filter history and preserve the sidechain control bus in stem exports.")
