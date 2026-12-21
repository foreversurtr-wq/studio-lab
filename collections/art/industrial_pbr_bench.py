#!/usr/bin/env python3
"""Deterministic verification bench for T61 multi-scale industrial PBR & laser nameplate maps.

Usage:
  python3 -B collections/art/industrial_pbr_bench.py --test
  python3 -B collections/art/industrial_pbr_bench.py --blender
"""
from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys
import unittest
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "collections"))

from art.industrial_pbr import (
    INDUSTRIAL_PRESETS,
    IndustrialPreset,
    surface_nyquist_check,
    synthesize_brushed_laser_maps,
)
from runtime import find_blender


class IndustrialPBRTests(unittest.TestCase):
    def test_all_presets_pass_nyquist_and_ao_contracts(self):
        self.assertEqual(len(INDUSTRIAL_PRESETS), 10)
        for key, preset in INDUSTRIAL_PRESETS.items():
            report = surface_nyquist_check(preset)
            self.assertTrue(report["passed"], f"{key} failed Nyquist/AO check: {report}")
            self.assertGreaterEqual(report["hero_px"], 3.0, key)
            self.assertGreaterEqual(report["macro_px"], 10.0, key)
            self.assertGreaterEqual(report["effective_bump_um"], 8.0, key)
            self.assertFalse(preset.ao_only_local, key)
            self.assertLessEqual(preset.ao_samples, 4, key)

    def test_rejects_naive_subpixel_smooth_plastic_control(self):
        naive_smooth = IndustrialPreset(
            key="naive_smooth_control",
            label="Sub-pixel smooth control",
            base_rgb=(0.11, 0.12, 0.135),
            metallic=0.88,
            roughness_range=(0.29, 0.38),
            macro_scale_m=83.0,
            meso_scale_m=15500.0,
            bump_microns=40.0,
            bump_strength=0.08,
            ao_distance_mm=1.7,
            ao_samples=4,
            ao_only_local=True,
        )
        report = surface_nyquist_check(naive_smooth)
        self.assertFalse(report["passed"])
        self.assertLess(report["hero_px"], 1.0)
        self.assertLess(report["effective_bump_um"], 4.0)

    def test_cylinder_black_oxide_pointiness_strict_guard(self):
        cam = INDUSTRIAL_PRESETS["black_oxide_cam"]
        self.assertIsNotNone(cam.pointiness_lo)
        self.assertGreaterEqual(cam.pointiness_lo, 0.535)
        self.assertGreaterEqual(cam.pointiness_hi, 0.630)
        # Type-II crimson anodize must remain metallic, never painted plastic.
        self.assertGreaterEqual(INDUSTRIAL_PRESETS["satin_crimson_anodize"].metallic, 0.80)
        # Obsidian workbench must stay dark and low-specular so dark parts separate cleanly.
        stage = INDUSTRIAL_PRESETS["obsidian_slate_bench"]
        self.assertLess(max(stage.base_rgb), 0.02)
        self.assertLessEqual(stage.metallic, 0.08)

    def test_brushed_laser_nameplate_synthesis_determinism_and_contrast(self):
        mask = np.zeros((128, 512), dtype=np.float32)
        mask[42:86, 120:390] = 1.0
        a1, mr1, h1 = synthesize_brushed_laser_maps(mask, seed=260904)
        a2, mr2, h2 = synthesize_brushed_laser_maps(mask, seed=260904)
        self.assertTrue(np.array_equal(a1, a2))
        self.assertTrue(np.array_equal(mr1, mr2))
        self.assertTrue(np.array_equal(h1, h2))
        self.assertEqual(a1.shape, (128, 512, 3))
        self.assertEqual(mr1.shape, (128, 512, 3))
        self.assertEqual(h1.shape, (128, 512))

        sub = mask < 0.05
        etch = mask > 0.95
        # Etched frosted oxide must be dramatically brighter, less metallic, rougher, and recessed.
        self.assertGreater(a1[etch].mean() - a1[sub].mean(), 140.0)
        self.assertGreater(mr1[:, :, 0][sub].mean() - mr1[:, :, 0][etch].mean(), 90.0)
        self.assertGreater(mr1[:, :, 1][etch].mean() - mr1[:, :, 1][sub].mean(), 40.0)
        self.assertGreater(h1[sub].mean() - h1[etch].mean(), 85.0)
        # Horizontal brush anisotropy: variance across rows exceeds smooth run along X.
        sub_patch = a1[8:32, 64:448, 0].astype(np.float32)
        dx = np.abs(np.diff(sub_patch, axis=1)).mean()
        dy = np.abs(np.diff(sub_patch, axis=0)).mean()
        self.assertGreater(dy, dx * 1.35)


def run_blender_check() -> None:
    blender = find_blender()
    if not blender:
        raise SystemExit("Blender not found (set BLENDER_BIN)")
    script = f"""
import sys, bpy
sys.dont_write_bytecode = True
sys.path.insert(0, {str(ROOT / "collections")!r})
from art.industrial_pbr import INDUSTRIAL_PRESETS, build_industrial_material, apply_raking_studio_profile

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "CYCLES"
profile = apply_raking_studio_profile(sc)
assert profile["adaptive_threshold"] <= 0.0095, profile
assert profile["denoising_input_passes"] == "RGB_ALBEDO_NORMAL", profile
mats = []
for key in INDUSTRIAL_PRESETS:
    m = build_industrial_material(key, chamfer_attr="Chamfer" if key == "anodized_graphite" else None,
                                  fade=(key == "anodized_graphite"))
    nodes = m.node_tree.nodes
    assert not any(n.type == "SCRIPT" for n in nodes), f"OSL node in {{key}}"
    for n in nodes:
        if n.type == "AMBIENT_OCCLUSION":
            assert not n.only_local and n.samples == 2, (key, n.only_local, n.samples)
    mats.append(m.name)
print(f"PASS blender industrial_pbr: {{len(mats)}} native Cycles shaders, 0 OSL, AO=2 cross-object, OIDN=RGB_ALBEDO_NORMAL")
"""
    r = subprocess.run(
        [blender, "--background", "--factory-startup", "--disable-autoexec",
         "--python-exit-code", "1", "--python-expr", script],
        capture_output=True, text=True, check=False,
    )
    if r.returncode != 0:
        sys.stderr.write(r.stdout + r.stderr)
        raise SystemExit(r.returncode)
    for line in r.stdout.splitlines():
        if line.startswith("PASS "):
            print(line)
            return
    raise SystemExit("Missing PASS line from headless Blender check")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--test", action="store_true", help="Run CPU unit tests")
    ap.add_argument("--blender", action="store_true", help="Verify headless Blender 5.2 shader graphs")
    args = ap.parse_args()
    if not (args.test or args.blender):
        ap.error("Pass --test and/or --blender")
    if args.test:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(IndustrialPBRTests)
        res = unittest.TextTestRunner(verbosity=1).run(suite)
        if not res.wasSuccessful():
            raise SystemExit(1)
    if args.blender:
        run_blender_check()
