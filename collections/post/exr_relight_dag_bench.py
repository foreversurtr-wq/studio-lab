"""Offline regression checks. Run with python3 -B exr_relight_dag_bench.py --test."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
import zlib

import numpy as np

if __package__:
    from . import exr_relight_dag as relight
else:
    import exr_relight_dag as relight

from tools.incremental import execute_plan, plan_revision


LOTUS = relight.ROOT / "samples/lotus/plates/0128.exr"
# Pinned independently by shot_audit.py alongside the OIIO relative L2 measurement.
LOTUS_SHA256 = "7a6a980b7483e4c5a5d94375425310f371fa09708e38e5476dc413bbc0c2394c"
LIGHTS = ("Dusk", "Blade", "Drift", "Silk", "Ember", "Shore")
STAGES = ["render_exr_plate", "relight_composite", "encode_preview_png", "grade_audit"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def multipart_fixture():
    """Independently pack two named RGB parts, reverse physical order, origin (-2, 7)."""
    def attr(key, kind, value):
        return key + b"\0" + kind + b"\0" + struct.pack("<I", len(value)) + value

    box = struct.pack("<4i", -2, 7, 5, 8)
    channels = b"".join(k + b"\0" + struct.pack("<4i", 2, 0, 1, 1)
                        for k in (b"B", b"G", b"R")) + b"\0"

    def part(name, codec, count):
        return b"".join((
            attr(b"name", b"string", name), attr(b"type", b"string", b"scanlineimage"),
            attr(b"chunkCount", b"int", struct.pack("<i", count)),
            attr(b"channels", b"chlist", channels),
            attr(b"compression", b"compression", bytes([codec])),
            attr(b"dataWindow", b"box2i", box), attr(b"displayWindow", b"box2i", box),
            attr(b"lineOrder", b"lineOrder", b"\1"),
            attr(b"pixelAspectRatio", b"float", struct.pack("<f", 1)),
            attr(b"screenWindowCenter", b"v2f", bytes(8)),
            attr(b"screenWindowWidth", b"float", struct.pack("<f", 1)), b"\0",
        ))

    header = (struct.pack("<II", 20000630, 0x1002) + part(b"ViewLayer.Combined_Shore.001", 3, 1)
              + part(b"Combined_Ember", 2, 2) + b"\0")

    def row(r, g, b):
        return struct.pack("<24f", *([b] * 8 + [g] * 8 + [r] * 8))

    def chunk(index, y, payload):
        return struct.pack("<iii", index, y, len(payload)) + payload

    raw = row(1, 2, -3) + row(.125, 0, 12)
    s = raw[::2] + raw[1::2]
    predicted = s[:1] + bytes((b - a + 128) % 256 for a, b in zip(s, s[1:]))
    shore = chunk(0, 7, zlib.compress(predicted))
    # Verbatim fallback blocks under a ZIPS header.
    first = chunk(1, 7, row(.25, .5, .75))
    last = chunk(1, 8, row(4, 5, 6))
    start = len(header) + 24
    table = struct.pack("<3Q", start + len(last), start + len(last) + len(shore), start)
    return header + table + last + shore + first


class RelightBench(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="exr-relight-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_float_bits(self):
        y, x = np.indices((19, 37), dtype=np.float32)
        rgb = np.stack([x / 37, y * 2, (x - y) / 7], axis=-1)
        rgb[0, 0] = [-0.0, np.nextafter(np.float32(0), np.float32(1)), -123.75]
        expected = {"Combined_Shore": rgb, "Ember": rgb[::-1, ::-1] * .25,
                    "Combined_A_Very_Long_Fixture_Light_Name": rgb[..., ::-1] * 3}
        sizes = {}
        for codec in ("NONE", "ZIPS", "ZIP"):
            with self.subTest(codec=codec):
                path = self.root / (codec + ".exr")
                relight.write_exr_groups(path, expected, compression=codec)
                sizes[codec] = path.stat().st_size
                header = relight.color_audit.inspect_exr_header(path)
                self.assertEqual(header["compression"], codec)
                self.assertEqual(header["dataWindow"], (0, 0, 36, 18))
                actual = relight.read_exr_lightgroups(path)
                self.assertEqual(actual.keys(), expected.keys())
                for name, image in actual.items():
                    self.assertEqual(image.dtype, np.float32)
                    self.assertEqual(float(np.max(np.abs(image - expected[name]))), 0.0)
                    self.assertEqual(image.tobytes(), expected[name].tobytes())
        for codec in ("ZIPS", "ZIP"):
            self.assertLess(sizes[codec], sizes["NONE"])
        print(f"FLOAT32 bit-exact, max_abs_err=0, bytes={sizes}")

    def test_multipart(self):
        path = self.root / "multipart.exr"
        path.write_bytes(multipart_fixture())
        passes = relight.read_exr_lightgroups(path)
        self.assertEqual(set(passes), {"Combined_Shore.001", "Combined_Ember"})
        for name, rows in [("Shore.001", [[1, 2, -3], [.125, 0, 12]]),
                           ("Ember", [[.25, .5, .75], [4, 5, 6]])]:
            expected = np.repeat(np.array(rows)[:, None, :], 8, axis=1)
            np.testing.assert_array_equal(passes["Combined_" + name], expected)
        dim = relight.relight_lightgroups(passes, {"Shore.001": -1})
        np.testing.assert_array_equal(dim[:, 0], [[.75, 1.5, -.75], [4.0625, 5, 12]])

    def test_dag_distinguishes_prefixed_names(self):
        path = self.root / "names.exr"
        work = self.root / "build"
        base = np.ones((1, 1, 3), dtype=np.float32)
        relight.write_exr_groups(path, {"Combined_Shore": base, "Combined_Combined_Shore": base * 4})
        graph = relight.build_relight_dag(work, path, {"Combined_Combined_Shore": -1})
        execute_plan(graph, plan_revision(graph))
        np.testing.assert_array_equal(np.load(work / "relight.npy"), base * 3)

    def test_invalid_exr(self):
        path = self.root / "invalid.exr"
        data = multipart_fixture()
        codec = data.index(b"compression\0compression\0") + len(b"compression\0compression\0") + 4
        channel = data.index(b"B\0", data.index(b"chlist\0")) + 2
        table = data.index(b"screenWindowWidth\0", data.index(b"Combined_Ember"))
        table += len(b"screenWindowWidth\0float\0") + 8 + 2
        block, = struct.unpack_from("<Q", data, table)
        for reason, index, value in [
            ("magic", 0, 0), ("unsupported compression PIZ", codec, 4),
            ("HALF", channel, 1), ("UINT", channel, 0), ("subsampling", channel + 8, 2),
            ("wrong part", block, 1), ("wrong scanline", block + 4, 8),
            ("corrupt zlib", block + 12, 0),
        ]:
            with self.subTest(reason=reason):
                mutated = bytearray(data)
                mutated[index] = value
                path.write_bytes(mutated)
                with self.assertRaises(ValueError):
                    relight.read_exr_lightgroups(path)
        path.write_bytes(data[:-1])
        with self.assertRaises(ValueError):
            relight.read_exr_lightgroups(path)

    def test_linear_math(self):
        shore = np.array([[[1, 2, 3]]], dtype=np.float32)
        ember = np.array([[[0, 3, 4]]], dtype=np.float32)
        result = relight.relight_lightgroups({"Shore": shore, "Ember": ember},
                                             {"Shore": -1, "Ember": .5})
        self.assertEqual(result.dtype, np.float64)
        np.testing.assert_allclose(result, [[[.5, 1 + 3 * math.sqrt(2), 1.5 + 4 * math.sqrt(2)]]],
                                   atol=1e-14, rtol=0)
        missing = relight.verify_lightgroup_additivity(shore + ember, {"Shore": shore})
        self.assertEqual(missing["max_abs_error"], 4)
        self.assertAlmostEqual(missing["relative_l2"], 5 / math.sqrt(75))
        for ev in ({"Fog": -1}, {"Ember": math.nan}, {"Shore": math.inf},
                   {"Ember": -math.inf}, {"Shore": 0, "Combined_Shore": 1}):
            with self.subTest(ev=ev), self.assertRaises(ValueError):
                relight.relight_lightgroups({"Shore": shore, "Ember": ember}, ev)
        with self.assertRaises(ValueError):
            relight.relight_lightgroups({"Shore": shore, "Ember": np.ones((2, 1, 3))}, {})

    def test_display(self):
        simple = np.array([[[-1., .09, 2.]]])
        srgb = relight.linear_to_display_srgb(simple, exposure_ev=1, view="srgb_clamp")
        np.testing.assert_allclose(srgb, [[[0., .46135612950044164, 1.]]], atol=1e-14, rtol=0)
        hdr = np.array([[[.01, .18, 1], [4, 8, 16], [.18, .18, .18]]])
        display = relight.linear_to_display_srgb(hdr, view="agx_inset")
        self.assertLess(display.max(), 1.)
        self.assertTrue(np.all(np.diff(display[0, 1]) > 0))
        x = relight.color_script.srgb_to_linear(display)
        bright = x > .18
        x[bright] = .18 + (x[bright] - .18) * .82 / (1 - x[bright])
        luma = np.sum(x * [.2126, .7152, .0722], axis=-1, keepdims=True)
        np.testing.assert_allclose((x - .15 * luma) / .85, hdr, atol=1e-12, rtol=0)
        with self.assertRaises(ValueError):
            relight.linear_to_display_srgb(simple, view="unknown")

    def test_lotus(self):
        self.assertEqual(sha(LOTUS), LOTUS_SHA256)
        passes = relight.read_exr_lightgroups(LOTUS)
        self.assertEqual(set(passes), {"Combined", "Noisy Image"} |
                         {"Combined_" + k for k in LIGHTS})
        for group in passes.values():
            self.assertEqual(group.shape, (560, 1120, 3))
            self.assertEqual(group.dtype, np.float32)
            self.assertTrue(np.isfinite(group).all())
        raw = relight.verify_lightgroup_additivity(passes["Noisy Image"], passes)
        denoised = relight.verify_lightgroup_additivity(passes["Combined"], passes)
        self.assertLess(raw["relative_l2"], 1e-5)
        self.assertAlmostEqual(raw["relative_l2"], 1.44e-7, delta=5e-10)
        self.assertGreater(denoised["relative_l2"], .01)
        base = sum(passes["Combined_" + k].astype(np.float64) for k in LIGHTS)
        dim = relight.relight_lightgroups(passes, {"Shore": -1.})
        shore = passes["Combined_Shore"].astype(np.float64)
        error = float(np.max(np.abs((dim - base) + .5 * shore)))
        self.assertLess(error, 1e-6)
        self.assertLess(dim.sum(), base.sum())
        print(f"Lotus 8x560x1120x3 finite, Noisy Image L2={raw['relative_l2']:.9g} "
              f"max_abs={raw['max_abs_error']:.9g}, Combined L2={denoised['relative_l2']:.6g}, "
              f"Shore -1 EV max_delta_err={error:.3g}")

    def test_director_revision(self):
        work, clean = self.root / "incremental", self.root / "clean"
        cold = relight.build_relight_dag(work, LOTUS, {"Shore": 0.})
        first = execute_plan(cold, plan_revision(cold))
        self.assertEqual(first["recomputed"], STAGES)
        self.assertEqual(first["skipped"], [])
        self.assertEqual(sha(work / "plate.exr"), LOTUS_SHA256)
        plate = (work / "plate.exr").stat()
        initial = json.loads((work / "grade.json").read_bytes())
        dim = relight.build_relight_dag(work, LOTUS, {"Shore": -1.})
        plan = plan_revision(dim)
        self.assertEqual(plan["stages"]["relight_composite"]["reasons"],
                         {"changed_params": ["ev_adjustments"]})
        change = execute_plan(dim, plan)
        self.assertEqual(change["skipped"], STAGES[:1])
        self.assertEqual(change["recomputed"], STAGES[1:])
        self.assertEqual((work / "plate.exr").stat().st_ino, plate.st_ino)
        self.assertEqual((work / "plate.exr").stat().st_mtime_ns, plate.st_mtime_ns)
        self.assertEqual(plan_revision(dim)["skipped"], STAGES)

        fresh = relight.build_relight_dag(clean, LOTUS, {"Shore": -1.})
        full = execute_plan(fresh, plan_revision(fresh))
        self.assertEqual(full["recomputed"], STAGES)
        for file in ("relight.npy", "preview.png", "grade.json"):
            self.assertEqual(sha(work / file), sha(clean / file))
        grade = json.loads((work / "grade.json").read_bytes())
        self.assertNotEqual(grade["png_sha256"], initial["png_sha256"])
        self.assertEqual(grade["png_sha256"], sha(work / "preview.png"))
        self.assertLess(grade["mean_display_luma"], initial["mean_display_luma"])
        self.assertEqual([grade["height"], grade["width"]], [560, 1120])
        print(f"Cold=4, Shore revision=3, render_exr_plate=0, fresh=4, identical SHA-256 "
              f"PNG={grade['png_sha256']} JSON={sha(work / 'grade.json')}")
        view = relight.build_relight_dag(work, LOTUS, {"Shore": -1.}, view="srgb_clamp")
        self.assertEqual(execute_plan(view, plan_revision(view))["recomputed"], STAGES[2:])
        self.assertEqual(sha(LOTUS), LOTUS_SHA256)

    def test_scene_revision(self):
        work = self.root / "build"
        source = self.root / "fixture.exr"
        shader, mesh = self.root / "water.shader", self.root / "water.mesh"
        shader.write_bytes(b"roughness=0.08")
        mesh.write_bytes(b"wave_height=0.2")
        sample = np.full((3, 4, 3), .25, dtype=np.float32)
        relight.write_exr_groups(source, {"Combined_Shore": sample})
        graph = relight.build_relight_dag(work, source, {"Shore": -1.},
                                          materials={"water": shader}, geometry={"bed": mesh})
        execute_plan(graph, plan_revision(graph))
        for file, key, factor in [(shader, "water", 2), (mesh, "geometry/bed", 3)]:
            file.write_bytes(file.read_bytes() + b"5")
            before = sha(work / "plate.exr")
            plan = plan_revision(graph)
            self.assertEqual(plan["recomputed"], STAGES)
            self.assertEqual(plan["indirect_lighting_scope"], "shot_full_rerender")
            self.assertEqual(plan["stages"][STAGES[0]]["reasons"]["changed_materials"], [key])
            with self.assertRaisesRegex(ValueError, "shot_full_rerender"):
                execute_plan(graph, plan)
            self.assertEqual(sha(work / "plate.exr"), before)
            # Stand in for the external artist supplying an updated plate.
            relight.write_exr_groups(source, {"Combined_Shore": sample * factor})
            report = execute_plan(graph, plan_revision(graph))
            self.assertEqual(report["recomputed"], STAGES)
            self.assertEqual(sha(work / "plate.exr"), sha(source))
            np.testing.assert_array_equal(np.load(work / "relight.npy"), sample * factor * .5)
        print("Material + geometry revisions: shot_full_rerender, stale plate refused")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True)
    parser.parse_args()
    unittest.main(argv=[__file__], verbosity=2)
