"""CPU-only picture, music and interchange checks. Run with --test."""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import csv
import hashlib
import json
import math
import struct
import unittest
import wave

import numpy as np

from adaptive_score import generate_variation, render_adaptive_score, solve_hit_point_tempo
from arc import BreathWindow
from foley_lib import decode_wav

SR = 48000
FILM = (0, 144, 252, 288, 432, 576)
NTSC = (0, 73, 191, 317)
VIDEO = (0, 55, 103, 160, 212)
NAMES = ("theme", "fragile_inversion", "tension_ostinato", "warm_resolution")
SEED = ((0, .75, 62, 84), (1, .45, 69, 75), (1.5, .9, 65, 82),
        (2.5, .5, 64, 70), (3, 1, 62, 76))


def _hits(frames):
    return [(f"cut_{f}", f) for f in frames]


def _rms(x):
    return math.sqrt(np.mean(x * x))


def _centroid(stereo):
    mono = stereo.mean(axis=1)
    mag = np.abs(np.fft.rfft(mono * np.hanning(len(mono))))
    return np.sum(mag * np.fft.rfftfreq(len(mono), 1 / SR)) / np.sum(mag)


def _events(track):
    """Read delta times and payloads independently of the production writer."""
    data = iter(track)

    def variable():
        value = 0
        for _ in range(4):
            byte = next(data)
            value = value * 128 + (byte & 127)
            if byte < 128:
                return value
        raise ValueError("Invalid MIDI delta/length")

    tick = 0
    while True:
        tick += variable()
        status = next(data)
        if status == 255:
            kind = next(data)
            payload = bytes(next(data) for _ in range(variable()))
            if kind == 0x2f:
                if payload or bytes(data):
                    raise ValueError("Invalid end of track")
                return
            yield tick, kind, payload
        elif status >> 4 in (8, 9):
            yield tick, status, bytes((next(data), next(data)))
        else:
            raise ValueError(f"Unexpected MIDI event {status}")


class AdaptiveScoreTests(unittest.TestCase):
    def check_attack(self, x, sample):
        # Catch even a one-sample shift. The first step must survive PCM24
        # but be tiny relative to the ensuing musical attack, never an impulse.
        if sample:
            self.assertEqual(np.max(np.abs(x[sample - 1])), 0)
        first = np.max(np.abs(x[sample]))
        before = _rms(x[sample - 48:sample]) if sample else 0.
        after = _rms(x[sample:sample + 240])
        self.assertGreater(first, 2 ** -23)
        self.assertLess(first, .01 * after)
        self.assertGreater(after, max(.01, 20 * before))

    def test_picture_and_audio(self):
        for fps, frames in ((24, FILM), ("24000/1001", NTSC), (30, VIDEO), ("30000/1001", NTSC)):
            rate = Fraction(fps)
            plan = solve_hit_point_tempo(_hits(frames), fps)
            self.assertLess(plan.max_error_ms, 1.)
            self.assertEqual([a.frame for a in plan.hit_alignments], list(frames))
            segments = plan.tempo_map.segments
            bpms = np.array([b for _, b in segments])
            self.assertTrue(np.all((64 < bpms) & (bpms < 108)))
            self.assertEqual(plan.bpm_range, (min(bpms), max(bpms)))
            names = NAMES + ("warm_resolution",) * (len(frames) - len(NAMES))
            mix = render_adaptive_score(plan, names)
            self.assertEqual(mix["combined"].shape, (round(plan.duration_s * SR), 2))
            errors = []
            for f, h, name in zip(frames, plan.hit_alignments, names):
                # Integrate the public BPMs, independently of beat_to_sample.
                sec = sum((min(h.beat, end) - start) * 60 / bpm
                          for (start, bpm), (end, _) in zip(segments, segments[1:] + ((h.beat, 0),))
                          if start < h.beat)
                target = f / rate
                self.assertAlmostEqual(sec, float(target), places=10)
                self.assertTrue((4 * h.beat).is_integer())
                sample = round(target * SR)
                self.assertEqual(h.sample, sample)
                self.assertEqual(plan.tempo_map.beat_to_sample(h.beat), sample)
                errors.append(float(abs(Fraction(h.sample, SR) - target) * 1000))
                self.check_attack(mix["stems"]["Melody"], sample)
                if name == "tension_ostinato":
                    self.check_attack(mix["stems"]["Ostinato"], sample)
            self.assertLess(max(errors), 1.)
            self.assertAlmostEqual(max(errors), plan.max_error_ms)
            if fps == 24:
                np.testing.assert_allclose(bpms, 80, rtol=0, atol=1e-10)
            elif fps == 30:
                # Compare to rounding each interval independently at 80 BPM.
                dt = np.diff(frames) / 30
                greedy = np.rint(dt * 80 / 15) * 15 / dt
                self.assertLess(sum(np.diff(bpms) ** 2), .5 * sum(np.diff(greedy) ** 2))
            print(f"{fps} fps  {len(errors)} attacks  max {max(errors):.6f} ms  "
                  f"{min(bpms):.3f}–{max(bpms):.3f} BPM")

    def test_variations(self):
        theme, fragile, tense, warm = [generate_variation(SEED, name) for name in NAMES]
        melody = [v.voices["Melody"] for v in (theme, fragile, tense, warm)]
        pitches = [np.array([p for _, _, p, _ in part]) for part in melody]
        self.assertEqual(list(pitches[0]), [n[2] for n in SEED])
        d, inv = np.diff(pitches[0]), np.diff(pitches[1])
        np.testing.assert_array_equal(inv, -d)
        self.assertLess(d @ inv, 0)
        self.assertGreater(np.mean(pitches[1]), np.mean(pitches[0]))
        self.assertGreater(fragile.total_beats, theme.total_beats)
        density = (len(melody[2]) / tense.total_beats) / (len(melody[0]) / theme.total_beats)
        self.assertGreaterEqual(density, 1.8)
        self.assertGreaterEqual(len(tense.voices["Ostinato"]), 4)
        self.assertEqual([n[2] for n in warm.voices["Harmony"]], [38, 45, 52])
        lengths = [np.mean([n[1] for n in part]) for part in melody]
        self.assertGreater(lengths[3], max(lengths[:3]))
        self.assertEqual(generate_variation(SEED, NAMES[2]).voices, tense.voices)
        plan = solve_hit_point_tempo(_hits((0, 144)), 24)
        # Equal picture duration, excluding the final restart.
        audio = [render_adaptive_score(plan, name, SEED)["combined"][:6 * SR] for name in NAMES]
        softer = 20 * math.log10(_rms(audio[1]) / _rms(audio[0]))
        self.assertLess(softer, -3)
        build, resolve = map(_centroid, audio[2:])
        self.assertLess(resolve, build)
        print(f"inversion dot {d @ inv}, {softer:.2f} dB  density {density:.2f}x  "
              f"build/resolve mean {lengths[2]:.3f}/{lengths[3]:.3f} beats, "
              f"centroids {build:.1f}/{resolve:.1f} Hz")

    def test_nyquist_guard(self):
        # MIDI 127 has no legal second partial at 48 kHz. A naive oscillator
        # bank folds it back to about 22.9 kHz.
        plan = solve_hit_point_tempo(_hits((0, 48)), 24)
        x = render_adaptive_score(plan, "theme", [(0., 3., 127, 100)])["stems"]["Melody"][:SR, 0]
        power = abs(np.fft.rfft(x * np.hanning(SR))) ** 2
        self.assertEqual(np.argmax(power), 12544)
        self.assertLess(np.sum(power[22900:22925]) / np.sum(power), 1e-10)

    def check_midi(self, midi, plan):
        header, size, kind, count, ppq = struct.unpack(">4sIHHH", midi[:14])
        self.assertEqual((header, size, kind, count, ppq), (b"MThd", 6, 1, 4, 480))
        self.assertIn(b"\xff\x51\x03", midi)
        tracks = []
        pos = 14
        for _ in range(count):
            tag, length = struct.unpack_from(">4sI", midi, pos)
            self.assertEqual(tag, b"MTrk")
            pos += 8
            tracks.append(list(_events(midi[pos:pos + length])))
            pos += length
        self.assertEqual(pos, len(midi))
        tempos = [(t, int.from_bytes(v, "big")) for t, k, v in tracks[0] if k == 0x51]
        self.assertGreater(len(set(us for _, us in tempos)), 1)
        self.assertEqual(tempos[0][0], 0)
        onsets = {t for t, k, v in tracks[1] if k == 0x90 and v[1]}
        for h in plan.hit_alignments:
            tick = round(h.beat * ppq)
            self.assertIn(tick, onsets)
            elapsed = 0
            for i, (start, us) in enumerate(tempos):
                stop = tempos[i + 1][0] if i + 1 < len(tempos) else tick
                elapsed += max(0, min(tick, stop) - start) * us
            self.assertLess(abs(elapsed / (ppq * 1e6) - float(h.frame / plan.fps)), .001)

    def test_breath_and_export(self):
        plan = solve_hit_point_tempo(_hits(NTSC), "24000/1001")
        windows = (BreathWindow(8.2, 9.5, 20., cue="latch"), BreathWindow(11., 11.5))
        a, b = round(8.2 * SR), round(9.5 * SR)
        reference = render_adaptive_score(plan, NAMES)["combined"]
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            mix = render_adaptive_score(plan, NAMES, breaths=windows, export_dir=folder)
            master, stems = mix["combined"], mix["stems"]
            self.assertTrue(np.array_equal(reference[:a], master[:a]))
            self.assertGreater(_rms(reference[a:b]), .01)
            reduction = 20 * math.log10(_rms(reference[a:b]) / _rms(master[a:b]))
            self.assertGreaterEqual(reduction, 14.)
            self.assertFalse(np.any(master[11 * SR + 480:round(11.5 * SR)]))
            self.assertEqual(set(stems), {"Melody", "Harmony", "Ostinato", "Space"})
            err = np.max(np.abs(sum(stems.values()) - master))
            self.assertLess(err, 1e-13)
            manifest = json.loads((folder / "score_manifest.json").read_text(encoding="utf-8"))
            hashes = manifest["sha256"]
            wavs = {**stems, "master": master}
            self.assertEqual(set(hashes), {name + ".wav" for name in wavs} | {"score.mid", "score_hits.csv"})
            for name, digest in hashes.items():
                self.assertEqual(digest, hashlib.sha256((folder / name).read_bytes()).hexdigest())
            disk_sum = np.zeros_like(master)
            clipped = 0
            for name, signal in wavs.items():
                self.assertEqual(signal.dtype, np.float64)
                self.assertEqual(signal.shape, (mix["samples"], 2))
                self.assertTrue(np.isfinite(signal).all())
                self.assertGreater(_rms(signal), .001)
                self.assertFalse(np.any(signal[-1]))
                path = folder / (name + ".wav")
                with wave.open(str(path), "rb") as w:
                    self.assertEqual(w.getparams()[:4], (2, 3, SR, len(master)))
                decoded = decode_wav(path.read_bytes())
                clipped += np.count_nonzero(np.abs(decoded) >= 1 - 2 ** -23)
                self.assertLessEqual(np.max(np.abs(decoded - signal)), 2 ** -24)
                if name == "master":
                    disk_master = decoded
                else:
                    disk_sum += decoded
            disk_err = np.max(np.abs(disk_sum - disk_master))
            self.assertEqual(clipped, 0)
            self.assertLess(disk_err, 5e-7)
            self.check_midi((folder / "score.mid").read_bytes(), plan)
            with (folder / "score_hits.csv").open(encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([int(r["sample"]) for r in rows], [f * 2002 for f in NTSC])
            self.assertEqual(tuple(r["variation"] for r in rows), NAMES)
            print(f"breath {reduction:.2f} dB  sum error float {err:.2e}, PCM24 {disk_err:.2e}  "
                  f"{clipped} clipped  type-1 MIDI and {len(hashes)} hashes verified")

    def test_leader_and_close_cuts(self):
        plan = solve_hit_point_tempo(_hits((30, 31, 60)), 30, beats_per_bar=3)
        mix = render_adaptive_score(plan)
        self.assertFalse(np.any(mix["combined"][:SR]))
        self.assertIn(b"\xff\x58\x04\x03\x02\x18\x08", mix["midi"])
        for frame in (30, 31, 60):
            self.check_attack(mix["stems"]["Melody"], 1600 * frame)

    def test_repeated_pitch(self):
        # MIDI note-offs must precede retriggers at each shared boundary.
        plan = solve_hit_point_tempo(_hits((0, 96)), "32000/1001")
        seed = [(i, 1., 62, 90) for i in range(4)]
        mix = render_adaptive_score(plan, "theme", seed)
        notes = mix["score"].voices["Melody"]
        self.assertEqual(len(notes), 5)
        for (b, d, _, _), (start, _, _, _) in zip(notes, notes[1:]):
            self.assertEqual(round(b * 480) + round(d * 480), round(start * 480))
            sample = round(Fraction(round(start * 480), 4 * 480) * 96 * SR * 1001 / 32000)
            self.check_attack(mix["stems"]["Melody"], sample)

    def test_headroom_before_ducking(self):
        # Muting the loudest chord must not increase the preceding solo.
        plan = solve_hit_point_tempo(_hits((0, 48)))
        chord = [(1., 1., p, 127) for p in (48, 50, 52, 55, 60, 62, 64, 67, 72)]
        seed = [(0., .4, 57, 60)] + chord
        plain = render_adaptive_score(plan, "theme", seed)
        ducked = render_adaptive_score(plan, "theme", seed, breaths=(BreathWindow(.65, 1.75),))
        self.assertAlmostEqual(np.max(np.abs(plain["combined"])), .88)
        self.assertLess(np.max(np.abs(ducked["combined"])), .2)
        for name, signal in plain["stems"].items():
            self.assertLess(np.max(np.abs(signal)), 1.)
            end = round(.65 * SR)
            self.assertTrue(np.array_equal(signal[:end], ducked["stems"][name][:end]))

    def test_rejections(self):
        for frames in ((0, 20, 18), (0, 18, 18), (-1, 0), (), (0,)):
            self.assertRaises(ValueError, solve_hit_point_tempo, _hits(frames))
        hits = _hits((0, 48))
        for bounds in ((90, 80), (80, 80), (0, 90), (-12, 100), (1, float("inf"))):
            self.assertRaises(ValueError, solve_hit_point_tempo, hits, bpm_bounds=bounds)
        self.assertRaises(ValueError, solve_hit_point_tempo, _hits((0, 1)), bpm_bounds=(80., 80.001))
        for fps in (0, -30, "1/0", "invalid", float("nan"), float("inf")):
            self.assertRaises(ValueError, solve_hit_point_tempo, hits, fps)
        self.assertRaises(ValueError, generate_variation, SEED, "missing")
        self.assertRaises(ValueError, generate_variation, [(0, -.1, 64, 72)], "theme")
        plan = solve_hit_point_tempo(hits)
        self.assertRaises(ValueError, render_adaptive_score, plan, breaths=(BreathWindow(1., .5),))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True)
    parser.parse_args()
    unittest.main(argv=[__file__])
