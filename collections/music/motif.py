"""R02, R05. Editable tempo map, rational frame/sample cue alignment, MIDI export,
same-origin per-voice stems, no-melody bed, isolated music return, and lock-anchor causality.

Builds directly on collections/music/phrase.py without breaking its existing CLI/MIDI output.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
import csv
import math
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
AUDIO_DIR = HERE.parent / "audio"
for d in (HERE, AUDIO_DIR):
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))
import phrase as phrase_mod  # noqa: E402

PPQ = phrase_mod.PPQ
TAU = 2.0 * math.pi


def midi_to_hz(note: float) -> float:
    return 440.0 * (2.0 ** ((float(note) - 69.0) / 12.0))


@dataclass(frozen=True)
class TempoMap:
    """Piecewise-constant BPM map specified as (beat_index, bpm) breakpoints."""

    segments: tuple[tuple[float, float], ...]

    def __post_init__(self):
        if not self.segments or self.segments[0][0] != 0:
            raise ValueError("TempoMap must start at beat 0")
        prev_b = -1.0
        for b, bpm in self.segments:
            if b <= prev_b or bpm <= 0:
                raise ValueError("Beats must strictly increase and BPM must be positive")
            prev_b = b

    def midi_tempo_table(self) -> list[tuple[int, int]]:
        return [(round(b * PPQ), round(60_000_000 / bpm)) for b, bpm in self.segments]

    def beat_to_seconds(self, beat: float | Fraction) -> Fraction:
        # Keep sub-tick note positions for PCM. Only the MIDI file needs whole ticks
        # (at 96 BPM and 48 kHz one tick spans 62.5 samples).
        tick = Fraction(str(beat)) * PPQ
        return phrase_mod.seconds(tick, self.midi_tempo_table())

    def beat_to_sample(self, beat: float | Fraction, rate: int = 48000) -> int:
        return round(self.beat_to_seconds(beat) * rate)

    def beat_to_frame(self, beat: float | Fraction, fps: str | int | Fraction = "24") -> int:
        return round(self.beat_to_seconds(beat) * Fraction(str(fps)))

    def cue_table(self, beats: list[float], fps: str | int | Fraction = "24", rate: int = 48000) -> list[dict]:
        fps_f = Fraction(str(fps))
        rows = []
        for b in beats:
            sec = self.beat_to_seconds(b)
            samp = round(sec * rate)
            frame = round(sec * fps_f)
            frame_samp = round(Fraction(frame) * rate / fps_f)
            rows.append(
                {
                    "beat": float(b),
                    "tick": round(Fraction(str(b)) * PPQ),
                    "seconds": float(sec),
                    "sample": samp,
                    "nearest_frame": frame,
                    "frame_minus_audio_samples": frame_samp - samp,
                }
            )
        return rows


class Motif:
    """Editable multi-voice score whose ending cadence can be swapped without altering earlier beats."""

    def __init__(
        self,
        voices: dict[str, list[tuple[float, float, int, int]]],
        total_beats: float,
        *,
        melody_voices: tuple[str, ...] | None = None,
        lock_type: str = "grid",
        release_window_beats: tuple[float, float] = (0.0, 0.0),
    ):
        if total_beats <= 0:
            raise ValueError("total_beats must be positive")
        self.voices = {k: [tuple(n) for n in v] for k, v in voices.items()}
        self.total_beats = float(total_beats)
        self.melody_voices = tuple(melody_voices) if melody_voices is not None else (next(iter(self.voices)),)
        self.lock_type = lock_type
        self.release_window_beats = (float(release_window_beats[0]), float(release_window_beats[1]))

    def replace_cadence(self, voice: str, from_beat: float, new_notes: list[tuple[float, float, int, int]]) -> "Motif":
        """Return a new Motif keeping all notes starting before `from_beat` untouched."""
        if voice not in self.voices:
            raise KeyError(f"Unknown voice {voice!r}")
        updated = {k: list(v) for k, v in self.voices.items()}
        kept = [n for n in updated[voice] if n[0] < from_beat]
        for start, dur, pitch, vel in new_notes:
            if start < from_beat or dur <= 0:
                raise ValueError("Replacement cadence notes must start at or after from_beat with positive duration")
        updated[voice] = kept + [tuple(n) for n in new_notes]
        return Motif(
            updated,
            self.total_beats,
            melody_voices=self.melody_voices,
            lock_type=self.lock_type,
            release_window_beats=self.release_window_beats,
        )

    def to_midi_bytes(self, tempo_map: TempoMap) -> bytes:
        return phrase_mod.midi(tempo_map.midi_tempo_table(), self.voices, round(self.total_beats * PPQ))

    def export_score(self, out_dir: Path, tempo_map: TempoMap, name: str = "Motif", fps: str = "24", rate: int = 48000) -> dict[str, Path]:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        mid_path = out_dir / f"{name}.mid"
        csv_path = out_dir / f"{name}_cues.csv"
        mid_path.write_bytes(self.to_midi_bytes(tempo_map))
        beats = [float(i) for i in range(int(math.ceil(self.total_beats)) + 1)]
        rows = tempo_map.cue_table(beats, fps=fps, rate=rate)
        with csv_path.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        return {"midi": mid_path, "cues": csv_path}


def _ramp(x: np.ndarray) -> np.ndarray:
    u = np.clip(x, 0.0, 1.0)
    return u * u * (3.0 - 2.0 * u)


def _synth_note(freq: float, dur_s: float, vel: int, timbre: str, rate: int) -> np.ndarray:
    tail_s = 0.85 if timbre == "bronze_harmonic" else (0.55 if timbre == "plucked_guqin" else 0.45)
    total_s = max(0.05, dur_s + tail_s)
    n = round(total_s * rate)
    t = np.arange(n, dtype=np.float64) / rate
    amp = (vel / 127.0) ** 1.45

    if timbre == "bronze_harmonic":
        sig = (
            1.00 * np.sin(TAU * freq * t) * np.exp(-t / (dur_s * 0.95 + 0.45))
            + 0.42 * np.sin(TAU * freq * 2.0015 * t + 0.2) * np.exp(-t / (dur_s * 0.72 + 0.30))
            + 0.18 * np.sin(TAU * freq * 3.003 * t + 0.5) * np.exp(-t / (dur_s * 0.48 + 0.18))
            + 0.09 * np.sin(TAU * freq * 4.006 * t + 0.8) * np.exp(-t / (dur_s * 0.30 + 0.10))
        )
        env = _ramp(t / min(0.055, dur_s * 0.35)) * _ramp((total_s - t) / 0.18)
    elif timbre == "plucked_guqin":
        vib = 1.0 + 0.0028 * np.sin(TAU * 4.6 * t) * _ramp((t - 0.12) / 0.25)
        phase = TAU * freq * np.cumsum(vib) / rate
        sig = (
            0.92 * np.sin(phase) * np.exp(-t / (dur_s * 0.85 + 0.25))
            + 0.36 * np.sin(2.0 * phase + 0.15) * np.exp(-t / (dur_s * 0.45 + 0.12))
            + 0.15 * np.sin(3.0 * phase + 0.4) * np.exp(-t / (dur_s * 0.25 + 0.07))
        )
        env = _ramp(t / 0.0045) * _ramp((total_s - t) / 0.14)
    else:  # bowed_string
        vib = 1.0 + 0.0035 * np.sin(TAU * 5.1 * t) * _ramp((t - 0.18) / 0.30)
        phase = TAU * freq * np.cumsum(vib) / rate
        sig = (
            0.85 * np.sin(phase)
            + 0.34 * np.sin(2.0 * phase + 0.2)
            + 0.14 * np.sin(3.0 * phase + 0.5)
        )
        release = _ramp((dur_s + tail_s - t) / tail_s)
        env = _ramp(t / min(0.28, dur_s * 0.45)) * release
    return amp * sig * env * 0.26


def render_motif_stems(
    motif: Motif,
    tempo_map: TempoMap,
    duration_s: float,
    rate: int = 48000,
    voice_timbres: dict[str, str] | None = None,
    voice_pans: dict[str, float] | None = None,
    *,
    reject_before_sample: int | None = None,
    music_ir: np.ndarray | None = None,
    music_send_gain: float = 0.42,
) -> dict:
    """Render same-origin per-voice stereo stems, no-melody bed, isolated music return & metadata (R02).

    Never silently shifts notes: if `reject_before_sample` is supplied and any note begins
    earlier than that sample, raises `ValueError` so timing conflicts are explicit.
    """
    import mixer as mixer_mod  # local import

    n = round(float(duration_s) * rate)
    timbres = voice_timbres or {}
    pans = voice_pans or {}
    voice_stems: dict[str, np.ndarray] = {}
    earliest_sample = n

    for idx, (vname, notes) in enumerate(motif.voices.items()):
        buf = np.zeros((n, 2), dtype=np.float64)
        timbre = timbres.get(vname, "bronze_harmonic" if idx == 0 else "bowed_string")
        pan = float(np.clip(pans.get(vname, -0.22 if idx % 2 == 0 else 0.24), -1.0, 1.0))
        theta = (pan + 1.0) * (math.pi * 0.25)
        wl, wr = math.cos(theta), math.sin(theta)
        for start_b, dur_b, pitch, vel in notes:
            s0 = tempo_map.beat_to_sample(start_b, rate)
            if reject_before_sample is not None and s0 < int(reject_before_sample):
                raise ValueError(
                    f"Voice {vname!r} note at beat {start_b} (sample {s0}) precedes anchor sample {reject_before_sample}"
                )
            s1 = max(s0 + round(0.03 * rate), tempo_map.beat_to_sample(start_b + dur_b, rate))
            dur_s = max(0.03, (s1 - s0) / rate)
            wave = _synth_note(midi_to_hz(pitch), dur_s, vel, timbre, rate)
            count = min(len(wave), n - s0)
            if count > 0 and s0 >= 0:
                buf[s0 : s0 + count, 0] += wl * wave[:count]
                buf[s0 : s0 + count, 1] += wr * wave[:count]
                earliest_sample = min(earliest_sample, s0)
        voice_stems[vname] = buf

    combined = sum(voice_stems.values(), np.zeros((n, 2), dtype=np.float64))
    no_melody = sum(
        (arr for name, arr in voice_stems.items() if name not in motif.melody_voices),
        np.zeros((n, 2), dtype=np.float64),
    )
    ir = music_ir if music_ir is not None else mixer_mod.room_ir(duration_s=1.8, rate=rate, rt60_mid=0.95, rt60_low=1.30, predelay_ms=18.0, seed=5201)
    music_return = mixer_mod.convolve_stereo(combined * float(music_send_gain), ir)

    return {
        "voices": voice_stems,
        "no_melody": no_melody,
        "combined": combined,
        "music_return": music_return,
        "lock_meta": {
            "lock_type": motif.lock_type,
            "release_window_beats": list(motif.release_window_beats),
            "melody_voices": list(motif.melody_voices),
            "reject_before_sample": reject_before_sample,
            "first_note_sample": int(earliest_sample),
        },
    }


def render_motif_stem(
    motif: Motif,
    tempo_map: TempoMap,
    duration_s: float,
    rate: int = 48000,
    voice_timbres: dict[str, str] | None = None,
    voice_pans: dict[str, float] | None = None,
    reject_before_sample: int | None = None,
) -> np.ndarray:
    """Backward-compatible helper returning the summed stereo motif stem."""
    return render_motif_stems(
        motif,
        tempo_map,
        duration_s,
        rate=rate,
        voice_timbres=voice_timbres,
        voice_pans=voice_pans,
        reject_before_sample=reject_before_sample,
    )["combined"]


def firstlight_motif(
    cadence: str = "resolve",
    *,
    lock_type: str = "absolute",
    anchor_frame: float | Fraction = 46,
    fps: str = "24",
    offset_samples: int = 0,
    rate: int = 48000,
) -> tuple[TempoMap, Motif]:
    """96 BPM, 5.0 s (8-beat) motif for 《启明》 First Light.

    `lock_type`:
    - `'absolute'` (default, Handoff L66 / R02 L38): locked musical phrase starts at beat 4.5
      (2.8125 s = sample 135,000, strictly after both F46=92,000 and F53=106,000) so moving
      only the latch by +7 frames leaves all locked music stems bit-for-bit identical.
    - `'follow'` (director opt-in, R01 L36): shifts the D4 chime bloom to `anchor_beat + 0.25`
      including the signed sample offset. The ending cadence stays on the grid.
    """
    if lock_type not in ("absolute", "follow"):
        raise ValueError("lock_type must be 'absolute' or 'follow'")
    tmap = TempoMap(((0.0, 96.0),))
    if lock_type == "absolute":
        bloom_beat = 4.5
        fifth_beat = 5.25
        drone_start = 4.5
    else:
        from foley import event_sample

        anchor_sample = event_sample(anchor_frame, fps, rate) + offset_samples
        if anchor_sample < 0:
            raise ValueError("Negative beat/time after offset_samples")
        # Preserve the score's JSON-compatible float tuples without snapping
        # beats to a decimal grid or imposing an earliest bloom at beat 3.25.
        anchor_beat = float(Fraction(anchor_sample * 96, rate * 60))
        bloom_beat = anchor_beat + 0.25
        fifth_beat = min(5.5, bloom_beat + 1.0)
        drone_start = bloom_beat + 0.25

    base_chime = [
        (bloom_beat, 0.75, 62, 72),   # D4: blooms out of the bronze D4 overtone
        (fifth_beat, 0.75, 69, 68),   # A4: fifth opens with morning beam
    ]
    if cadence == "resolve":
        ending = [(6.0, 0.75, 76, 66), (6.75, 1.25, 74, 78)]  # E5 -> D5 resolution on sun dial
    elif cadence == "open":
        ending = [(6.0, 0.75, 74, 62), (6.75, 1.25, 76, 68)]  # Suspended E5 ending
    else:
        raise ValueError("cadence must be 'resolve' or 'open'")
    drone = [
        (drone_start, max(1.0, 7.75 - drone_start), 50, 54),  # D3 harmonic bed
        (5.5, 2.25, 57, 48),  # A3 warm fifth bloom
    ]
    motif = Motif(
        {"Chime": base_chime + ending, "Drone": drone},
        total_beats=8.0,
        melody_voices=("Chime",),
        lock_type=lock_type,
        release_window_beats=(bloom_beat, 7.75),
    )
    return tmap, motif
