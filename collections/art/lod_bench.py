#!/usr/bin/env python3
"""CPU-only mesh, optical and budget regressions. Run with --test."""
import argparse
from collections import Counter
from dataclasses import replace
from math import hypot
from pathlib import Path
import sys
import unittest

import numpy as np

if __package__:
    from . import lod
else:
    import lod

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'camera'))
from cine import Key, Pinhole


ORIGIN = (0., 0., 0.)
PROPS = {
    'lantern': (.17, .48),
    'column': (.15, 2.8),
    'can': (.034, .125),
    'pavilion_rib': (1.3, .65),
}


def camera(depth, frame=0, optics=Pinhole()):
    """Look along world +Y, with the origin at signed depth in metres."""
    return Key(frame, (0, -depth, 0), (0, 1 - depth, 0), optics, 1.)


def courtyard():
    """Eight rows of paired arcades and a 12 m tracking shot."""
    kits = {k: lod.generate_prop_lods(k, radius_m=r, height_m=h)
            for k, (r, h) in PROPS.items()}
    objects = []
    for y in range(0, 32, 4):
        for x in (-5.6, -2.8, 2.8, 5.6):
            for kind, point in [('column', (x, y, 1.4)), ('pavilion_rib', (x, y, 3.1)),
                                ('lantern', (x, y + .48, 2.4)), ('can', (x + .38, y, .8))]:
                objects.append(lod.SceneInstance(len(objects), kind, point, lods=kits[kind]))
    lens = Pinhole(size=(1280, 720), lens=24)
    keys = [Key(i, (0, -7 + i * .25, 1.6), (0, 20, 1.6), lens, 12.) for i in range(49)]
    return kits, objects, keys


class LodBench(unittest.TestCase):
    def test_meshes(self):
        for kind, (radius, height) in PROPS.items():
            meshes = lod.generate_prop_lods(kind, radius_m=radius, height_m=height)
            self.assertEqual([m.level for m in meshes], [0, 1, 2])
            counts = [len(m.triangles) for m in meshes]
            self.assertGreater(counts[0], counts[1])
            self.assertGreater(counts[1], counts[2])
            self.assertGreaterEqual(counts[0], 4 * counts[2])
            sizes = []
            for mesh in meshes:
                with self.subTest(mesh=mesh.name):
                    v, t = mesh.vertices, mesh.triangles
                    self.assertTrue(np.isfinite(v).all())
                    self.assertFalse(v.flags.writeable or t.flags.writeable)
                    self.assertTrue(np.issubdtype(t.dtype, np.integer))
                    self.assertTrue(0 <= t.min() and t.max() < len(v))
                    # Independent directed-edge census, Euler characteristic
                    # and signed tetrahedron volumes for the closed shell.
                    edges = Counter((a, b) for tri in t.tolist()
                                    for a, b in zip(tri, tri[1:] + tri[:1]))
                    self.assertTrue(all(n == 1 and edges[b, a] == 1
                                        for (a, b), n in edges.items()))
                    self.assertEqual(len(v) - len(edges) // 2 + len(t), 2)
                    a, b, c = v[t.T]
                    areas = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
                    self.assertGreater(areas.min(), 1e-14)
                    self.assertGreater(np.linalg.det(v[t]).sum() / 6, 0.)
                    np.testing.assert_array_equal(mesh.bbox_min, v.min(axis=0))
                    np.testing.assert_array_equal(mesh.bbox_max, v.max(axis=0))
                    self.assertLessEqual(np.linalg.norm(v, axis=1).max(), mesh.radius_m + 1e-12)
                    sizes.append(np.ptp(v, axis=0))
            np.testing.assert_allclose(sizes[0][[0, 2]], [2 * radius, height], atol=1e-12)
            deviation = np.max(np.ptp(sizes, axis=0) / sizes[0])
            self.assertLessEqual(deviation, .02)
            print(f'{kind} tris {counts}, reduction {counts[0]/counts[2]:g}x, '
                  f'max bbox deviation {deviation:.3%}')

    def test_projection(self):
        # Anamorphic pixels, lens shift and an off-axis point distinguish fy
        # from fx, and axial depth from distance to the camera.
        lens = Pinhole(size=(1440, 900), lens=30, shift=(.1, -.06), pixel_aspect=(1, 1.25))
        fy = 30 * 1440 / 36 / 1.25
        key = Key(1, (3, -4, 1), (0, 0, 1), lens, 5)
        errors = []
        for depth, expected in [(2, 0), (6, 1), (24, 2)]:
            point = np.array(key.eye) + depth * np.array([-.6 + .3 * .8, .8 + .3 * .6, .1])
            self.assertAlmostEqual(lens.project(point, key.world)[2], depth)
            pixels = lod.projected_diameter_px(point, .16, key)
            errors.append(abs(pixels - 2 * fy * .16 / depth))
            result = lod.select_lod(point, .16, key)
            self.assertEqual(result['diameter_px'], pixels)
            self.assertEqual(result['lod'], expected)
        self.assertLess(max(errors), 1e-9)
        print(f'Projection max error {max(errors):.3g} px at 2/6/24 m')

    def test_frustum(self):
        lens = Pinhole(shift=(.2, .1), pixel_aspect=(1, 1.2))
        key = camera(0, optics=lens)
        for point in [(0, -1, 0), ORIGIN, (100, 4, 0)]:
            self.assertIsNone(lod.select_lod(point, .2, key)['lod'])
            self.assertEqual(lod.projected_diameter_px(point, .2, key), 0.)
        # Place the centre just outside each edge at depth 4. The signed
        # perpendicular distance, not the centre pixel, decides visibility.
        fx, fy, cx, cy = lens.intrinsics()
        w, h = lens.size
        for axis, slope in [(0, -cx / fx), (0, (w - cx) / fx),
                            (2, cy / fy), (2, (cy - h) / fy)]:
            for gap, culled in [(.1999, False), (.2001, True)]:
                point = [0, 4, 0]
                point[axis] = 4 * slope + np.copysign(gap * hypot(1, slope), slope)
                result = lod.select_lod(point, .2, key)
                self.assertEqual(result['culled'], culled)
                self.assertEqual(result['lod'] is None, culled)

    def test_hysteresis_and_seek(self):
        # With fy=1920 and r=.125, the hero boundary is exactly 4 metres.
        keys = [camera(4 / (1.03 if i % 2 == 0 else .97), i) for i in range(48)]
        obj = lod.SceneInstance(0, 'can', ORIGIN, radius_m=.125,
                                lods=lod.generate_prop_lods('can', radius_m=.034, height_m=.125))
        for band, expected in [(0., 47), (.12, 0)]:
            previous = None
            sequence = []
            for key in keys:
                previous = lod.select_lod(ORIGIN, .125, key, prev_lod=previous,
                                          hysteresis=band)['lod']
                sequence.append(previous)
            self.assertEqual(sequence, [0, 1] * 24 if band == 0 else [0] * 48)
            report = lod.audit_scene_budget([obj], keys, hysteresis=band)
            self.assertEqual(report['pops'], expected)
            self.assertEqual(report['pop_rate'], expected / 47)
        for level, threshold in enumerate((120, 28)):
            for ratio, before, after in [(.89, level, level), (.87, level, level + 1),
                                         (1.11, level + 1, level + 1), (1.13, level + 1, level)]:
                key = camera(480 / (threshold * ratio))
                self.assertEqual(lod.select_lod(ORIGIN, .125, key, prev_lod=before)['lod'], after)
        reference = [lod.select_lod(ORIGIN, .125, k) for k in keys]
        drift = 0.
        for i in np.random.default_rng(6).permutation(len(keys)):
            actual = lod.select_lod(ORIGIN, .125, keys[i], prev_lod=None)
            self.assertEqual(actual['lod'], i % 2)
            drift = max(drift, abs(actual['diameter_px'] - reference[i]['diameter_px']))
        self.assertEqual(drift, 0.)
        print(f'Pops 47/47 without band, 0/47 with 12% band, seek drift {drift} px')

    def test_frame_accounting(self):
        # Same geometry at two scales. Diameters are 240/96, 80/32, 20/8,
        # then culled, then 123/49 after a cut. Stale LOD2 history would
        # prevent the larger instance from returning to hero at 123 px.
        meshes = lod.generate_prop_lods('can', radius_m=.075, height_m=.2)
        objects = [lod.SceneInstance(i, 'can', ORIGIN, scale, lods=meshes)
                   for i, scale in enumerate((1., .4))]
        keys = [camera(d, 10 + i) for i, d in enumerate((2, 6, 24, -2, 3.9))]
        report = lod.audit_scene_budget(objects, keys)
        expected = [(0, 1), (1, 1), (2, 2), (), (0, 1)]
        sizes = [m.vertices.nbytes + m.triangles.nbytes for m in meshes]
        for row, levels in zip(report['frames'], expected):
            self.assertEqual(row['visible_tris'], sum(len(meshes[i].triangles) for i in levels))
            self.assertEqual(row['all_lod0_tris'], len(levels) * len(meshes[0].triangles))
            self.assertEqual(row['visible_unique_mesh_bytes'], sum(sizes[i] for i in set(levels)))
            self.assertEqual(row['visible_copy_bytes'], sum(sizes[i] for i in levels))
        self.assertEqual(report['peak_frame'], 10)
        self.assertEqual(report['lod_counts'], {'LOD0': 2, 'LOD1': 4, 'LOD2': 2, 'culled': 2})
        self.assertEqual(report['pop_rate'], 3 / 4)
        self.assertEqual(report['unique_mesh_bytes'], sum(sizes))
        self.assertEqual(report['naive_copy_bytes'], 2 * sum(sizes))

    def test_courtyard(self):
        kits, objects, keys = courtyard()
        self.assertEqual(len(objects), 128)
        report = lod.audit_scene_budget(objects, keys)
        self.assertTrue(report['passed'])
        self.assertEqual(len(report['frames']), len(keys))
        self.assertTrue(all(n > 0 for n in report['lod_counts'].values()))
        for row in report['frames']:
            self.assertEqual(sum(row['lod_counts'].values()), 128)
        total = report['visible_tris']
        baseline = report['all_lod0_tris']
        self.assertLessEqual(2 * total, baseline)
        resident = sum(m.vertices.nbytes + m.triangles.nbytes for kit in kits.values() for m in kit)
        self.assertEqual(report['unique_mesh_bytes'], resident)
        self.assertEqual(report['naive_copy_bytes'], 32 * resident)
        self.assertGreaterEqual(report['naive_copy_bytes'], 20 * resident)
        peak = max(row['visible_tris'] for row in report['frames'])
        self.assertEqual(report['peak_visible_tris'], peak)
        self.assertEqual(report['frames'][report['peak_frame']]['visible_tris'], peak)
        for tri, mem in [(peak, resident), (peak - 1, resident), (peak, resident - 1)]:
            check = lod.audit_scene_budget(objects, keys, max_visible_tris=tri,
                                           max_unique_mesh_bytes=mem)
            self.assertEqual(check['passed'], tri == peak and mem == resident)
            self.assertEqual(check['tri_budget_ok'], tri == peak)
            self.assertEqual(check['memory_budget_ok'], mem == resident)
        print(f"Courtyard {total:,}/{baseline:,} tris ({1-total/baseline:.2%} saved), "
              f"peak {peak:,} at frame {report['peak_frame']}, {report['lod_counts']}")
        print(f"Mesh bytes {resident:,}/{report['naive_copy_bytes']:,} (32x), "
              f"pops {report['pops']}/{report['visible_pairs']} ({report['pop_rate']:.3%})")

    def test_bad_mesh(self):
        mesh = lod.generate_prop_lods('can')[2]
        t = mesh.triangles
        for index in [-1, len(mesh.vertices), t[0, 1]]:
            bad = t.copy()
            bad[0, 0] = index
            self.assertRaises(ValueError, replace, mesh, triangles=bad)
        for bad in (t[:-1], t[:, ::-1], t.astype(float)):
            self.assertRaises(ValueError, replace, mesh, triangles=bad)
        v = mesh.vertices.copy()
        v[0, 1] = np.nan
        self.assertRaises(ValueError, replace, mesh, vertices=v)
        self.assertRaises(ValueError, replace, mesh, bbox_min=ORIGIN)
        self.assertRaises(ValueError, replace, mesh, radius_m=.001)

    def test_bad_inputs(self):
        key = camera(4)
        self.assertRaises(ValueError, lod.generate_prop_lods, 'unknown')
        self.assertRaises(ValueError, lod.generate_prop_lods, radius_m=-.1)
        self.assertRaises(ValueError, lod.generate_prop_lods, height_m=0.)
        self.assertRaises(ValueError, lod.projected_diameter_px, ORIGIN, -1, key)
        for thresholds in [(-1, -2), (120, 0), (28, 28), (28, 120), (np.nan, 28)]:
            self.assertRaises(ValueError, lod.select_lod, ORIGIN, 1, key, thresholds_px=thresholds)
        for band in (-.1, 1., np.nan):
            self.assertRaises(ValueError, lod.select_lod, ORIGIN, 1, key, hysteresis=band)
        self.assertRaises(ValueError, lod.select_lod, ORIGIN, 1, key, prev_lod=3)
        invalid = (0, np.nan, 0)
        self.assertRaises(ValueError, lod.select_lod, invalid, 1, key)
        self.assertRaises(ValueError, lod.SceneInstance, 1, 'can', invalid)
        self.assertRaises(ValueError, lod.SceneInstance, 1, 'can', ORIGIN, scale=-1)
        self.assertRaises(ValueError, lod.audit_scene_budget, [], [key, key])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true', required=True)
    parser.parse_args()
    unittest.main(argv=[sys.argv[0]], verbosity=2)
