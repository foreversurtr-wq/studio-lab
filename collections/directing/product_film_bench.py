#!/usr/bin/env python3
"""Deterministic verification bench for T62 commercial mechanical product film utilities.

Usage:
  python3 -B collections/directing/product_film_bench.py --test
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "collections"))

from directing.product_film import (
    ShotSpan,
    evaluate_action_match_splice,
    normalize_stereo_peak,
    overlapped_stage_schedule,
    shot_handles,
    solve_reflection_sweep,
    synthesize_modal_impact,
    synthesize_spring_recoil,
    verify_stage_overlap,
    write_pcm24_wav,
)


class ProductFilmTests(unittest.TestCase):
    def test_25_percent_causally_overlapped_staging(self):
        names = [f"stage_{i:02d}" for i in range(13)]
        sched = overlapped_stage_schedule(names, start_frame=150.0, stage_duration=16.0, overlap=0.25)
        fracs = verify_stage_overlap(sched)
        self.assertEqual(len(fracs), 12)
        for f in fracs:
            self.assertAlmostEqual(f, 0.25, places=12)
        with self.assertRaises(ValueError):
            overlapped_stage_schedule(names, 0.0, 16.0, overlap=0.6)

    def test_cut_safe_centered_motion_blur_handles(self):
        shots = [
            ShotSpan("S01", 0, 74),
            ShotSpan("S02", 75, 179),
            ShotSpan("S03", 180, 284),
            ShotSpan("S04", 285, 899),
        ]
        handles = shot_handles(shots, total_frames=900, pad=1)
        self.assertEqual((handles["S01"].start, handles["S01"].stop - 1), (0, 75))
        self.assertEqual((handles["S02"].start, handles["S02"].stop - 1), (74, 180))
        self.assertEqual((handles["S04"].start, handles["S04"].stop - 1), (284, 899))
        # Reject gaps between shots.
        with self.assertRaises(ValueError):
            shot_handles([ShotSpan("A", 0, 10), ShotSpan("B", 12, 20)], total_frames=21)

    def test_reflection_solved_specular_sweep_angle_law(self):
        eye = np.array([-0.14, -0.26, 0.08])
        pt = np.array([0.01, -0.035, 0.023])
        n = np.array([0.0, -1.0, 0.0])
        pos, refl = solve_reflection_sweep(eye, pt, n, distance=0.115)
        self.assertAlmostEqual(float(np.linalg.norm(pos - pt)), 0.115, places=12)
        inc = (pt - eye) / np.linalg.norm(pt - eye)
        # Angle of incidence equals angle of reflection: dot(-inc, n) == dot(refl, n).
        self.assertAlmostEqual(float(np.dot(-inc, n)), float(np.dot(refl, n)), places=12)

    def test_action_match_splice_accepts_subpixel_and_rejects_axis_cross(self):
        good = evaluate_action_match_splice(
            np.array([960.0, 540.0]),
            np.array([962.245, 540.322]),
            np.array([962.246, 540.322]),
            np.array([965.515, 540.964]),
            cam_out_side=-0.22,
            cam_in_side=-0.16,
        )
        self.assertTrue(good["passed"])
        self.assertLess(good["splice_gap_px"], 0.01)
        self.assertLess(good["direction_deg"], 4.0)

        # Counterexample 1: 180-degree axis violation (opposite side of line).
        crossed = evaluate_action_match_splice(
            np.array([960.0, 540.0]),
            np.array([962.245, 540.322]),
            np.array([962.246, 540.322]),
            np.array([965.515, 540.964]),
            cam_out_side=-0.22,
            cam_in_side=+0.16,
        )
        self.assertFalse(crossed["passed"])
        self.assertFalse(crossed["same_side"])

        # Counterexample 2: abrupt screen-space jump at splice.
        jumped = evaluate_action_match_splice(
            np.array([960.0, 540.0]),
            np.array([962.245, 540.322]),
            np.array([990.0, 540.322]),
            np.array([993.2, 540.964]),
            cam_out_side=-0.22,
            cam_in_side=-0.16,
        )
        self.assertFalse(jumped["passed"])

    def test_modal_mechanical_foley_synthesis_and_pcm24_export(self):
        clack = synthesize_modal_impact(
            (410.0, 1180.0, 2640.0, 4820.0),
            (0.032, 0.019, 0.011, 0.006),
            (0.42, 0.34, 0.16, 0.08),
            pan=0.25,
            seed=904,
        )
        clack2 = synthesize_modal_impact(
            (410.0, 1180.0, 2640.0, 4820.0),
            (0.032, 0.019, 0.011, 0.006),
            (0.42, 0.34, 0.16, 0.08),
            pan=0.25,
            seed=904,
        )
        self.assertTrue(np.array_equal(clack, clack2))
        spring = synthesize_spring_recoil(base_hz=820.0, pan=-0.20)
        mix = np.zeros((max(len(clack), len(spring)), 2), dtype=np.float64)
        mix[:len(clack)] += 1.4 * clack
        mix[:len(spring)] += 0.9 * spring
        master = normalize_stereo_peak(mix, ceiling_dbfs=-1.5)
        peak_db = 20.0 * math.log10(float(np.max(np.abs(master))))
        self.assertLessEqual(peak_db, -1.49)
        with TemporaryDirectory(prefix="sl-prod-film-") as tmp:
            wav = Path(tmp) / "foley.wav"
            meta = write_pcm24_wav(wav, master, rate=48000)
            self.assertEqual(meta["samples"], len(master))
            self.assertLessEqual(meta["peak_dbfs"], -1.49)
            self.assertEqual(wav.stat().st_size, 44 + len(master) * 6)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--test", action="store_true", required=True)
    ap.parse_args()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ProductFilmTests)
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if not res.wasSuccessful():
        raise SystemExit(1)
