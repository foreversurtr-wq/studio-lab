"""Beat-based, editable musical arcs with picture-time breath automation.

render_arc_stems(EmotionalArc(breaths=(BreathWindow(10.4, 11.1),)), out_dir)
prints four same-origin PCM24 tracks, a type-1 score with CC11 expression, a
beat cue sheet and mixer triggers. Sum the stems once as Music when keying
from Foley. Space is already a wet return. All audio buffers are float64.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import math
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent / "audio"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
import motif
import mixer
import phrase
from foley import RATE, smooth_ramp
from foley_lib import write_pcm24

VOICES = ("Bass/Pad", "Motif", "Texture")
# Section-local quarter-note onset, duration, MIDI pitch and velocity.
Note = tuple[float, float, int, int]


@dataclass(frozen=True)
class ArcSection:
    """Concatenate at the previous section's end. Ride each fader over the first beat."""
    name: str
    beats: int
    bass_pad: tuple[Note, ...] = ()
    melody: tuple[Note, ...] = ()
    texture: tuple[Note, ...] = ()
    levels_db: tuple[float, float, float] = (0., 0., 0.)


@dataclass(frozen=True)
class BreathWindow:
    """Full reduction on [start_s, end_s), with ramps outside. None means silence."""
    start_s: float
    end_s: float
    depth_db: float | None = None
    fade_s: float = .18
    cue: str = "Foley"


# Two bars each at 80 BPM. A high A-E-D figure predicts the lower plucked
# answer, then the third drops away to leave a suspended fifth and ninth.
_DEFAULT = (
    ArcSection("sparse_rain", 8, ((0., 4.5, 38, 44), (6., 1.75, 45, 34)),
               texture=((3.5, 1., 76, 27),), levels_db=(-6., -7., -9.)),
    ArcSection("anticipation", 8, ((0., 3.75, 38, 44), (4., 3.75, 45, 45)),
               texture=((0., .75, 81, 39), (2., .5, 76, 43), (3.5, .5, 74, 37),
                        (4., .75, 81, 45), (5.5, .5, 76, 46), (7., .5, 74, 40)),
               levels_db=(-4., -3., -4.)),
    ArcSection("warm_bloom", 8,
               ((0., 3.75, 43, 55), (0., 3.5, 50, 50), (.5, 3., 59, 46), (1., 2.5, 64, 43),
                (4., 3.75, 38, 58), (4., 3.5, 45, 50), (4.5, 3., 54, 44), (5., 2.75, 64, 43)),
               ((0., 1., 69, 68), (1.5, .75, 64, 61), (2.5, 1.25, 62, 59),
                (4., 1., 66, 65), (5.5, .5, 69, 58), (6., 1.75, 76, 54)),
               ((1., 1., 81, 40), (3., .75, 86, 39), (6.5, 1., 81, 40)),
               (-1., -1., -5.)),
    ArcSection("open_resolve", 8, ((0., 5.5, 38, 46), (.5, 3.25, 45, 41)),
               ((0., 1., 69, 48), (2., 2., 64, 46)), ((4., 1.5, 76, 29),),
               (-4., -3., -8.)),
)


@dataclass(frozen=True)
class EmotionalArc:
    sections: tuple[ArcSection, ...] = _DEFAULT
    breaths: tuple[BreathWindow, ...] = ()
    tempo_map: motif.TempoMap = motif.TempoMap(((0., 80.),))

    def score(self) -> motif.Motif:
        voices = {name: [] for name in VOICES}
        beat = 0
        for section in self.sections:
            if (not section.name.strip() or type(section.beats) is not int or section.beats < 1
                    or len(section.levels_db) != 3 or any(not -120 <= db <= 0 for db in section.levels_db)):
                raise ValueError("Expected named sections with positive beats and three faders in [-120, 0] dB")
            for name, notes in zip(VOICES, (section.bass_pad, section.melody, section.texture)):
                for start, length, pitch, velocity in notes:
                    if (not 0 <= start < start + length <= section.beats
                            or type(pitch) is not int or not 0 <= pitch <= 127
                            or type(velocity) is not int or not 1 <= velocity <= 127):
                        raise ValueError(f"Invalid note in {section.name}")
                    voices[name].append((beat + start, length, pitch, velocity))
            beat += section.beats
        return motif.Motif(voices, total_beats=beat, melody_voices=("Motif",))


def _automation(arc, n, rate):
    sample = arc.tempo_map.beat_to_sample
    rides = np.empty((n, 3))
    beat = 0
    sections = []
    for section in arc.sections:
        start, stop = sample(beat, rate), sample(beat + section.beats, rate)
        end_ramp = sample(beat + 1, rate)
        if end_ramp <= start:
            raise ValueError("Beat shorter than one sample")
        levels = 10 ** (np.asarray(section.levels_db) / 20)
        rides[start:stop] = levels
        if start:
            blend = smooth_ramp(np.arange(end_ramp - start) / (end_ramp - start))
            prev = rides[start - 1]
            rides[start:end_ramp] = prev + blend[:, None] * (levels - prev)
        sections.append(dict(name=section.name, start_beat=beat, start_sample=start,
                             end_sample=stop, levels_db=section.levels_db))
        beat += section.beats

    breath = np.ones(n)
    triggers = []
    for window in arc.breaths:
        left, right = round(window.start_s * rate), round(window.end_s * rate)
        fade = round(window.fade_s * rate)
        depth = window.depth_db
        if (not 0 <= left < right <= n or fade < 2 or not window.cue.strip()
                or (depth is not None and (not math.isfinite(depth) or depth < 0))):
            raise ValueError("Invalid breath timing, depth or cue")
        floor = 0. if depth is None else 10 ** (-depth / 20)
        a, b = max(0, left - fade), min(n, right + fade)
        distance = np.maximum(left - np.arange(a, b), np.arange(a, b) - (right - 1))
        # Overlapping windows take the quieter ride, never compound attenuations.
        breath[a:b] = np.minimum(breath[a:b], floor + (1 - floor) * smooth_ramp(distance / fade))
        triggers.append(dict(start_sample=left, end_sample=right, fade_samples=fade, depth_db=depth,
                             sidechain=dict(bed="Music", key=window.cue, key_role="sfx",
                                            threshold=.045, ratio=4., attack=8., release=220.)))
    # Fade even if a custom score sustains to the very last tick.
    tail = min(n, round(.18 * rate))
    breath[-tail:] *= smooth_ramp(np.linspace(1, 0, tail))
    return rides, breath, sections, triggers


def _expression(score, tempo, rides, rate):
    """Add a synchronous expression track to motif's conductor and note tracks."""
    midi = score.to_midi_bytes(tempo)
    events = []
    last = [None] * len(VOICES)
    end = round(score.total_beats * motif.PPQ)
    for tick in range(0, end, motif.PPQ // 32):
        i = min(len(rides) - 1, tempo.beat_to_sample(tick / motif.PPQ, rate))
        for channel, gain in enumerate(rides[i]):
            value = round(127 * float(gain))
            if last[channel] != value:
                events.append((tick, bytes((0xB0 + channel, 11, value))))
                last[channel] = value
    count = int.from_bytes(midi[10:12], "big") + 1
    return midi[:10] + count.to_bytes(2, "big") + midi[12:] + phrase.track("Expression", events, end)


def render_arc_stems(arc: EmotionalArc, out_dir: Path | None = None, *, rate=RATE, fps="24"):
    """Return same-origin music tracks, editable score, MIDI and mixer-compatible cue data."""
    score = arc.score()
    tempo = arc.tempo_map
    n = tempo.beat_to_sample(score.total_beats, rate)
    rides, breath, sections, triggers = _automation(arc, n, rate)
    stems = motif.render_motif_stems(
        score, tempo, n / rate, rate=rate,
        voice_timbres=dict(zip(VOICES, ("bowed_string", "plucked_guqin", "bronze_harmonic"))),
        voice_pans=dict(zip(VOICES, (-.08, .16, -.37))), music_send_gain=0.,
    )["voices"]
    for i, name in enumerate(VOICES):
        stems[name] *= rides[:, i, None]
    # Post-fader sends preserve the balance of the arrangement. Apply the
    # breath once across the entire music group, including ringing tails.
    ir = mixer.room_ir(duration_s=1.8, rate=rate, rt60_mid=.95, rt60_low=1.30,
                       predelay_ms=18., seed=5201)
    stems["Space"] = mixer.convolve_stereo(.32 * sum(stems.values()), ir)
    for track in stems.values():
        track *= breath[:, None]
    rides *= breath[:, None]
    midi = _expression(score, tempo, rides, rate)
    metadata = dict(rate=rate, samples=n, sections=sections, ducking_triggers=triggers,
                    files={name: name.replace("/", "_") + ".wav" for name in stems})
    if out_dir is not None:
        out_dir = Path(out_dir)
        paths = score.export_score(out_dir, tempo, name="Arc", fps=fps, rate=rate)
        paths["midi"].write_bytes(midi)
        for name, track in stems.items():
            write_pcm24(out_dir / metadata["files"][name], track, rate)
        (out_dir / "automation.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return dict(stems=stems, score=score, midi=midi, combined=sum(stems.values()), **metadata)
