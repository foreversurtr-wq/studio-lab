"""Score director's hits on a quarter-note clock, with a one-beat final ring-out.

    plan = solve_hit_point_tempo([("open", 0), ("turn", 73), ("door", 191)], "24000/1001")
    mix = render_adaptive_score(plan, ("fragile_inversion", "warm_resolution"))

Each hit restarts the phrase. A late first hit leaves silent leader. The final
hit takes the last treatment unless given its own. PCM follows rational picture
time. Only the MIDI conductor rounds tempos to integer microseconds per beat.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path
from typing import Sequence
import csv
import hashlib
import json
import math
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import motif
from arc import BreathWindow, Note
from foley import smooth_ramp
from foley_lib import RATE, write_pcm24

PPQ = motif.PPQ
VOICES = ("Melody", "Harmony", "Ostinato")
TREATMENTS = ("theme", "fragile_inversion", "tension_ostinato", "warm_resolution")
SEED = ((0., .85, 62, 82), (1., .4, 65, 70), (1.5, .85, 69, 80),
        (2.5, .4, 64, 68), (3., 1., 62, 74))


@dataclass(frozen=True)
class HitAlignment:
    name: str
    frame: int
    beat: float
    sample: int
    error_ms: float


@dataclass(frozen=True)
class HitPointPlan:
    tempo_map: motif.TempoMap
    hit_alignments: tuple[HitAlignment, ...]
    max_error_ms: float
    bpm_range: tuple[float, float]
    total_beats: float
    duration_s: float
    fps: Fraction
    beats_per_bar: int


@dataclass(frozen=True)
class _PictureTempoMap(motif.TempoMap):
    """Keep the exact endpoints behind TempoMap's editable BPM breakpoints."""
    ticks: tuple[int, ...]
    times: tuple[Fraction, ...]

    def beat_to_seconds(self, beat):
        if beat < 0:
            raise ValueError("Negative beat")
        # Recover the exact tick even for a float triplet. Preserve sub-ticks.
        nearest = round(beat * PPQ)
        tick = nearest if nearest / PPQ == beat else Fraction(str(beat)) * PPQ
        i = min(bisect_right(self.ticks, tick) - 1, len(self.ticks) - 2)
        span = self.times[i + 1] - self.times[i]
        return self.times[i] + span * (tick - self.ticks[i]) / (self.ticks[i + 1] - self.ticks[i])


def _candidates(seconds, lo, hi):
    # Sixteenths first. For close cuts or narrow tempo bands, refine only
    # as far as necessary, on subdivisions that survive a 480 PPQ export.
    for divisions in (4, 6, 8, 12, 16, 24, 32, 48, 96, PPQ):
        low = math.floor(lo * seconds * divisions / 60) + 1
        high = math.ceil(hi * seconds * divisions / 60) - 1
        choices = []
        for units in range(low, high + 1):
            bpm = float(60 * units / (seconds * divisions))
            if float(lo) < bpm < float(hi) and 1 <= round(60_000_000 / bpm) <= 0xffffff:
                choices.append((units * (PPQ // divisions), bpm))
        if choices:
            return choices
    raise ValueError(f"No in-bounds MIDI subdivision for {float(seconds):.6g} s")


def _accent_cost(phase):
    if phase == 0:
        return 0.
    if phase % PPQ == 0:
        return .4
    return 1.5 if phase % (PPQ // 2) == 0 else 4.


def _solve_intervals(times, lo, hi, base, meter):
    """Shortest path. Future costs depend only on bar phase and last tempo."""
    bar = meter * PPQ
    options = [_candidates(b - a, lo, hi) for a, b in zip(times, times[1:])]

    def tempo_bias(bpm):
        return .15 * (bpm - base) ** 2

    def advance(phase, prev, cost, ticks, bpm, bias):
        pos = (phase + ticks) % bar
        jump = 0. if prev is None else (bpm - prev) ** 2
        return pos, cost + jump + bias + _accent_cost(pos)

    # A feasible greedy path bounds the optimum. With nonnegative edge
    # costs this prunes distant tempi on long holds without a beam cutoff.
    ceiling = 0.
    phase, prev = 0, None
    for choices in options:
        ticks, bpm = min(choices, key=lambda pair: abs(pair[1] - base))
        phase, ceiling = advance(phase, prev, ceiling, ticks, bpm, tempo_bias(bpm))
        prev = bpm

    paths = {(0, None): (0., ())}
    for choices in options:
        layer = {}
        for ticks, bpm in choices:
            bias = tempo_bias(bpm)
            if bias > ceiling:
                continue
            for (phase, prev), (cost, path) in paths.items():
                pos, value = advance(phase, prev, cost, ticks, bpm, bias)
                key = (pos, bpm)
                if value <= ceiling and (key not in layer or value < layer[key][0]):
                    layer[key] = (value, path + ((ticks, bpm),))
        paths = layer
    return min(paths.values())[1]


def solve_hit_point_tempo(hit_frames: Sequence[tuple[str, int]], fps=24, base_bpm=80.,
                          bpm_bounds=(64., 108.), beats_per_bar=4) -> HitPointPlan:
    """Minimize squared tempo jumps with a base-tempo and metric-strength bias.

    Bounds are open. Frames are absolute, strictly increasing, and must admit
    distinct sample positions and in-bounds MIDI ticks. Errors include rounding
    picture time to the nearest 48 kHz sample. The last tempo carries the tail.
    """
    try:
        fps = Fraction(str(fps))
        lo, hi = (Fraction(str(v)) for v in bpm_bounds)
        base = float(base_bpm)
    except (TypeError, ValueError, ZeroDivisionError, OverflowError) as exc:
        raise ValueError("Invalid fps or tempo") from exc
    if (fps <= 0 or not 0 < lo < hi or not 0 < base < math.inf
            or type(beats_per_bar) is not int or not 1 <= beats_per_bar <= 255):
        raise ValueError("Expected positive fps, tempo, ordered BPM bounds and valid meter")
    hits = tuple(hit_frames)
    if len(hits) < 2:
        raise ValueError("Need at least two picture hits")
    previous = -1
    for name, frame in hits:
        if (not isinstance(name, str) or not name.strip() or type(frame) is not int
                or frame <= previous):
            raise ValueError("Expected named, strictly increasing nonnegative integer frames")
        previous = frame

    times = tuple(frame / fps for _, frame in hits)
    if times[0]:
        times = (Fraction(0),) + times
    if any(round(a * RATE) >= round(b * RATE) for a, b in zip(times, times[1:])):
        raise ValueError("Hits coincide at 48 kHz")
    intervals = _solve_intervals(times, lo, hi, base, beats_per_bar)
    ticks = [0]
    segments = []
    for count, bpm in intervals:
        segments.append((ticks[-1] / PPQ, bpm))
        ticks.append(ticks[-1] + count)
    tempo = _PictureTempoMap(tuple(segments), tuple(ticks), times)
    alignments = []
    for (name, frame), tick in zip(hits, ticks[-len(hits):]):
        beat = tick / PPQ
        sample = tempo.beat_to_sample(beat, RATE)
        error = 1000 * abs(Fraction(sample, RATE) - frame / fps)
        alignments.append(HitAlignment(name, frame, beat, sample, float(error)))
    bpms = [bpm for _, bpm in segments]
    total = (ticks[-1] + PPQ) / PPQ
    return HitPointPlan(tempo, tuple(alignments), max(h.error_ms for h in alignments),
                        (min(bpms), max(bpms)), total, float(tempo.beat_to_seconds(total)),
                        fps, beats_per_bar)


def _velocity(v):
    return min(127, max(1, round(v)))


def generate_variation(seed_melody: Sequence[Note], variation: str, *,
                       pivot_pitch: int | None = None) -> motif.Motif:
    """Return an editable, repeatable phrase with the first onset at beat zero.

    The default inversion axis places the first answer an octave above the
    question when range permits. An explicit pivot is honored without folding.
    """
    if variation not in TREATMENTS:
        raise ValueError(f"Unknown variation {variation!r}")
    notes = tuple(seed_melody)
    if not notes:
        raise ValueError("Empty seed melody")
    prev = 0.
    for b, d, p, v in notes:
        if (not prev <= b < b + d < math.inf or type(p) is not int or not 0 <= p <= 127
                or type(v) is not int or not 1 <= v <= 127):
            raise ValueError("Expected ordered nonnegative onsets, positive durations and MIDI notes")
        prev = b
    first = notes[0][0]
    notes = [(float(b - first), float(d), p, v) for b, d, p, v in notes]
    span = max(b + d for b, d, _, _ in notes)
    root = notes[0][2]
    bass = 36 + root % 12
    voices = {name: [] for name in VOICES}
    melody = voices["Melody"]
    if variation == "theme":
        # Warp both endpoints together so repeated pitches meet cleanly.
        def rubato(t):
            return t + min(.018, span * .05) * math.sin(math.tau * t / span)

        for b, d, p, v in notes:
            start = rubato(b)
            swell = .95 + .12 * math.sin(math.pi * b / span)
            melody.append((start, rubato(b + d) - start, p, _velocity(v * swell)))
    elif variation == "fragile_inversion":
        pitches = [p for _, _, p, _ in notes]
        if pivot_pitch is None:
            pivot_pitch = min(max(root + 6, (max(pitches) + 1) // 2), (127 + min(pitches)) // 2)
        if (type(pivot_pitch) is not int
                or any(not 0 <= 2 * pivot_pitch - p <= 127 for p in pitches)):
            raise ValueError("Inversion crosses the MIDI pitch range")
        for b, d, p, v in notes:
            melody.append((1.5 * b, .8 * d, 2 * pivot_pitch - p, _velocity(.53 * v)))
        span *= 1.5
    elif variation == "tension_ostinato":
        for repeat in range(2):
            for b, d, p, v in notes:
                t = (b + repeat * span) / 2
                melody.append((t, .42 * d, p, _velocity(v * (.9 + .28 * t / span))))
        # A fixed pedal alternates with a line climbing from fifth to leading tone.
        for i in range(math.ceil(2 * span)):
            b = i / 2
            interval = (7, 9, 10, 11)[int(4 * b / span)] if i % 2 else 0
            voices["Ostinato"].append((b, min(.31, span - b), bass + interval,
                                       _velocity(69 + 24 * b / span)))
    else:
        for b, d, p, v in notes:
            melody.append((2 * b, 2 * d, p, _velocity(v * (.93 - .34 * b / span))))
        span *= 2
        voices["Harmony"] = [(0., span, bass + interval, vel)
                             for interval, vel in ((0, 63), (7, 47), (14, 37))]
    return motif.Motif(voices, span, melody_voices=("Melody",))


def _arrange(plan, variations, seed):
    hits = plan.hit_alignments
    if isinstance(variations, str):
        variations = (variations,) * len(hits)
    names = tuple(variations)
    if len(names) == len(hits) - 1:
        names += names[-1:]
    if len(names) != len(hits):
        raise ValueError("Provide one treatment per interval, optionally also one for the last hit")
    phrases = {name: generate_variation(seed, name) for name in dict.fromkeys(names)}
    voices = {name: [] for name in VOICES}
    bounds = [round(h.beat * PPQ) for h in hits] + [round(plan.total_beats * PPQ)]
    for name, left, right in zip(names, bounds, bounds[1:]):
        phrase = phrases[name]
        period = round(phrase.total_beats * PPQ)
        if period < 1:
            raise ValueError("Phrase shorter than one MIDI tick")
        # Round endpoints, not durations, so a note-off never spills past a cut.
        for repeat in range(left, right, period):
            for voice, notes in phrase.voices.items():
                for b, d, p, v in notes:
                    start = repeat + round(b * PPQ)
                    stop = repeat + round((b + d) * PPQ)
                    # An anticipated rubato onset just ahead of a cut can
                    # otherwise leave a few milliseconds of unintended grace note.
                    if start >= right or (start > left and stop > right and right - start < PPQ // 24):
                        continue
                    end = min(right, stop)
                    if start >= end:
                        raise ValueError("Note shorter than one MIDI tick")
                    voices[voice].append((start / PPQ, (end - start) / PPQ, p, v))
    return motif.Motif(voices, plan.total_beats, melody_voices=("Melody",)), names


# Attack, release, decay (s), sustain, gain, pan, and additive partial levels.
_PATCHES = {
    "Melody":   (.003, .060, .45, .55, .29,  .14, (1., .31, .15, .07, .035)),
    "Harmony":  (.095, .145, 1.8, .75, .21, -.31, (1., .11, .035)),
    "Ostinato": (.002, .040, .08, .14, .25, -.18, (1., .65, .49, .37, .28, .24, .18, .14)),
}


def _render_voice(notes, voice, plan, names, n):
    attack, release, decay, sustain, level, pan, partials = _PATCHES[voice]
    tempo = plan.tempo_map
    starts = [hit.beat for hit in plan.hit_alignments]
    mono = np.zeros(n)
    for beat, length, pitch, velocity in notes:
        a = tempo.beat_to_sample(beat, RATE)
        end_tick = round(beat * PPQ) + round(length * PPQ)
        b = tempo.beat_to_sample(end_tick / PPQ, RATE)
        size = b - a
        if size < 2:
            raise ValueError("Sample rate too low for note")
        i = np.arange(size, dtype=np.float64)
        # First sample is the first step of a smooth attack. Come all the
        # way back to zero before a retrigger, including at a picture cut.
        env = smooth_ramp((i + 1) / min(attack * RATE, size * .3))
        env *= smooth_ramp((size - 1 - i) / min(release * RATE, size * .4))
        env *= sustain + (1 - sustain) * np.exp(-i / (RATE * decay))
        hz = motif.midi_to_hz(pitch)
        phase = i * (math.tau * hz / RATE)
        signal = np.zeros(size)
        spectrum = partials
        if voice == "Melody":
            treatment = names[bisect_right(starts, beat) - 1]
            if treatment == "warm_resolution":
                spectrum = (1., .09, .025)
            elif treatment == "tension_ostinato":
                spectrum = (1., .47, .29, .16, .085)
        for harmonic, weight in enumerate(spectrum, 1):
            if hz * harmonic >= .42 * RATE:  # Leave a guard band for envelope sidebands.
                break
            signal += weight * np.sin(phase * harmonic + .45)
        mono[a:b] += signal * env * (level * (velocity / 127) ** 1.35)
    angle = math.pi * (1 + pan) / 4
    return mono[:, None] * np.array([math.cos(angle), math.sin(angle)])


def _space(dry):
    """Causal, decorrelated stereo reflections. Keep the wet return separate."""
    wet = np.zeros_like(dry)
    for left_ms, right_ms, gain in ((19, 23, .12), (37, 43, .09), (61, 53, .066),
                                    (89, 103, .055), (151, 137, .04), (223, 239, .025)):
        for ch, ms in enumerate((left_ms, right_ms)):
            delay = round(RATE * ms / 1000)
            wet[delay:, ch] += gain * dry[:-delay, 1 - ch]
    tail = min(len(wet), round(.09 * RATE))
    wet[-tail:] *= smooth_ramp(np.linspace(1., 0., tail))[:, None]
    return wet


def _breath_gain(breaths, n):
    """Causal variant of arc's ride. Enter just inside the window, recover over fade_s."""
    gain = np.ones(n)
    for w in breaths:
        if (not 0 <= w.start_s < w.end_s < math.inf or not 0 < w.fade_s < math.inf
                or (w.depth_db is not None and not 0 <= w.depth_db < math.inf)
                or not w.cue.strip()):
            raise ValueError("Invalid breath window, fade, depth or cue")
        a, b = round(w.start_s * RATE), round(w.end_s * RATE)
        fade = round(w.fade_s * RATE)
        if not 0 <= a < b <= n or fade < 2:
            raise ValueError("Breath must fit in score with at least two fade samples")
        floor = 0. if w.depth_db is None else 10 ** (-w.depth_db / 20)
        end = min(n, b + fade)
        attack = min(fade, round(.01 * RATE), max(2, (b - a) // 64))
        i = np.arange(a, end)
        distance = np.maximum(1 - (i - a + 1) / attack, (i - b + 1) / fade)
        ride = floor + (1 - floor) * smooth_ramp(distance)
        gain[a:end] = np.minimum(gain[a:end], ride)
    return gain


def _export(folder, plan, names, breaths, stems, master, midi):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for name, signal in {**stems, "master": master}.items():
        path = folder / (name + ".wav")
        write_pcm24(path, signal, RATE)
        files.append(path)
    mid = folder / "score.mid"
    mid.write_bytes(midi)
    cues = folder / "score_hits.csv"
    with cues.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(("name", "frame", "beat", "tick", "seconds", "sample", "error_ms", "variation"))
        for hit, name in zip(plan.hit_alignments, names):
            writer.writerow((hit.name, hit.frame, hit.beat, round(hit.beat * PPQ),
                             float(hit.frame / plan.fps), hit.sample, hit.error_ms, name))
    manifest = dict(rate=RATE, samples=len(master), channels=2, bits=24, fps=str(plan.fps),
                    beats_per_bar=plan.beats_per_bar, total_beats=plan.total_beats,
                    duration_s=plan.duration_s, max_error_ms=plan.max_error_ms,
                    tempo_map=plan.tempo_map.segments, bpm_range=plan.bpm_range,
                    breaths=[asdict(w) for w in breaths],
                    sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in files + [mid, cues]})
    (folder / "score_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def render_adaptive_score(plan: HitPointPlan, variations: Sequence[str] | str = "theme",
                          seed_melody: Sequence[Note] = SEED, breaths: Sequence[BreathWindow] = (),
                          export_dir: Path | None = None) -> dict:
    """Render an arc-style result with stems, combined, score and MIDI.

    Pass a treatment per inter-hit interval, one per hit, or a single name
    for the entire cue. Breath rides affect the audio group including Space.
    MIDI carries editable, unprocessed notes. Rides are logged in the manifest.
    """
    score, names = _arrange(plan, variations, tuple(seed_melody))
    breaths = tuple(breaths)
    tempo = plan.tempo_map
    n = tempo.beat_to_sample(plan.total_beats, RATE)
    gain = _breath_gain(breaths, n)
    stems = {v: _render_voice(notes, v, plan, names, n) for v, notes in score.voices.items()}
    dry = sum(stems.values())
    stems["Space"] = _space(dry)
    # One common trim, derived before automation. A later breath can never
    # change earlier samples, even when a dense chord sets the peak.
    peak = max(np.max(np.abs(x)) for x in (*stems.values(), dry + stems["Space"]))
    if peak > .88:
        gain *= .88 / peak
    for signal in stems.values():
        signal *= gain[:, None]
    combined = sum(stems.values())
    midi = score.to_midi_bytes(tempo)
    if plan.beats_per_bar != 4:
        # phrase.midi writes a single 4/4 signature on the conductor track.
        midi = midi.replace(b"\xff\x58\x04\x04\x02\x18\x08",
                            b"\xff\x58\x04" + bytes((plan.beats_per_bar, 2, 24, 8)), 1)
    if export_dir is not None:
        _export(export_dir, plan, names, breaths, stems, combined, midi)
    return dict(stems=stems, combined=combined, score=score, midi=midi, rate=RATE, samples=n)
