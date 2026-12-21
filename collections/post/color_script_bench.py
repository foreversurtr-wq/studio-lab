"""Run the offline color-script checks with python3 -B color_script_bench.py --test."""
import argparse
import base64
from dataclasses import replace
from html import escape
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np

if __package__:
    from . import color_script as cs
else:
    import color_script as cs


SCRIPT = cs.KONBINI_COLOR_SCRIPT


def _sequence():
    # Independently specified RGB8 set pieces and widths in pixels. A small
    # lighting gradient runs across each field. No targets are read here.
    def scene(colors, widths):
        strip = np.repeat(colors, widths, axis=0)
        ramp = np.arange(-3, 4)[:, None, None]
        return np.clip(strip + ramp, 0, 255).astype(np.uint8)

    rain, pane, lamp = (24, 44, 61), (66, 111, 134), (255, 181, 97)
    wood, gold = (160, 106, 41), (223, 153, 81)
    return {
        'alley': scene([rain, (41, 77, 104), pane, (110, 139, 166), gold], [20, 55, 14, 5, 6]),
        'window': scene([rain, pane, (96, 135, 158), wood, lamp], [15, 41, 9, 14, 21]),
        'interior': scene([(101, 63, 25), wood, gold, (246, 205, 134), pane], [12, 19, 43, 15, 11]),
        'beacon': scene([rain, (51, 82, 108), pane, wood, lamp], [27, 51, 10, 5, 7]),
    }


def _gradient():
    y, x = np.indices((257, 513))
    return np.stack((x, y, x * 13 + y * 71), axis=-1).astype(np.uint8)


class Colorimetry(unittest.TestCase):
    def test_transfer_breakpoints_and_round_trip(self):
        np.testing.assert_allclose(cs.srgb_to_linear([.04045, .04046, .5]),
                                   [.0031308049535603713, .003131594552688991, .21404114048223255],
                                   atol=1e-15, rtol=0)
        np.testing.assert_allclose(cs.linear_to_srgb([.0031308, .003131, .18]),
                                   [.040449936, .04045244805083865, .46135612950044164],
                                   atol=1e-15, rtol=0)
        ramp = np.arange(65536) / 65535
        error = np.max(np.abs(cs.linear_to_srgb(cs.srgb_to_linear(ramp)) - ramp))
        reverse = np.max(np.abs(cs.srgb_to_linear(cs.linear_to_srgb(ramp)) - ramp))
        self.assertLess(max(error, reverse), 1e-12)
        print(f"sRGB 65536 codes: max error {error:.3g}, reverse {reverse:.3g}")

    def test_oklab_references_and_cube(self):
        primaries = cs.linear_rec709_to_oklab([[1, 1, 1], [1, 0, 0], [0, 0, 1]])
        reference = [[1., 0., 0.], [.627955, .224863, .125846], [.452014, -.032457, -.311528]]
        ref_error = np.max(np.abs(primaries - reference))
        self.assertLess(ref_error, 1e-5)
        np.testing.assert_allclose(cs.oklch(primaries[1]), [.627955, .257683, 29.233885],
                                   atol=1e-5, rtol=0)
        self.assertAlmostEqual(cs.oklab_delta_e([.5, .2, .1], [.5, -.1, -.3]), .5)
        cube = np.indices((6, 6, 6)).reshape(3, -1).T / 5
        error = np.max(np.abs(cs.oklab_to_linear_rec709(cs.linear_rec709_to_oklab(cube)) - cube))
        self.assertLess(error, 1e-6)
        print(f"OKLab 216 points: max error {error:.3g}, published references {ref_error:.3g}")

    def test_temperature_sectors_wrap_and_chroma_floor(self):
        # Red, 347° pink, blue, cyan, near-white pink, yellow, magenta, black.
        rgb = [[1, 0, 0], [1, 0, .7], [0, 0, 1], [0, 1, 1],
               [.99, .98, .98], [1, 1, 0], [1, 0, 1], [0, 0, 0]]
        self.assertEqual(cs.warm_cool_balance(rgb), dict(warm_fraction=.25, cool_fraction=.25))

    def test_exact_temperature_boundaries(self):
        def color(hue, chroma):
            angle = np.radians(hue)
            lab = [.61, chroma * np.cos(angle), chroma * np.sin(angle)]
            return cs.linear_to_srgb(cs.oklab_to_linear_rec709(lab))

        for hue, outside, warm, cool in [(-15, -15.00001, 1, 0), (95, 95.00001, 1, 0),
                                         (180, 179.99999, 0, 1), (285, 285.00001, 0, 1)]:
            with self.subTest(hue=hue):
                samples = [color(hue, .1), color(hue, .03), color(outside, .1)]
                self.assertEqual(cs.warm_cool_balance(samples),
                                 dict(warm_fraction=warm / 3, cool_fraction=cool / 3))

    def test_analytic_frame_metrics(self):
        rgb = np.repeat([[0, 0, 0], [1, 0, 0], [0, 0, 1], [1, 1, 1]],
                        [20, 40, 30, 10], axis=0).reshape(10, 10, 3)
        m = cs.analyze_frame(rgb)
        self.assertEqual(m['luma_p05'], 0)
        # Sorted samples 50 and 51 are blue and red respectively.
        self.assertAlmostEqual(m['luma_median'], (.0722 + .2126) / 2)
        self.assertAlmostEqual(m['luma_p95'], 1)
        self.assertAlmostEqual(m['contrast_ratio'], 1000)
        self.assertAlmostEqual(m['chroma_p95'], .31321437, places=7)
        self.assertEqual((m['warm_fraction'], m['cool_fraction']), (.4, .3))
        np.testing.assert_allclose(m['mean_oklab'], [.486786, .080208, -.043120], atol=1e-6)
        self.assertEqual([(s['hex'], s['weight']) for s in m['dominant_swatches']],
                         [('#FF0000', .4), ('#0000FF', .3), ('#000000', .2), ('#FFFFFF', .1)])

    def test_weighted_palette_determinism_across_blocks(self):
        frame = _gradient()
        swatches = cs.analyze_frame(frame)['dominant_swatches']
        self.assertEqual(len(swatches), 5)
        self.assertEqual(swatches, cs.analyze_frame(frame.copy())['dominant_swatches'])
        weights = [s['weight'] for s in swatches]
        self.assertAlmostEqual(sum(weights), 1.)
        self.assertEqual(weights, sorted(weights, reverse=True))
        self.assertGreater(weights[-1], 0.)


class SequenceAudit(unittest.TestCase):
    def test_konbini(self):
        frames = _sequence()
        result = cs.audit_color_script(SCRIPT, dict(reversed(list(frames.items()))))
        self.assertTrue(result['passed'])
        self.assertEqual(result['unexpected_jumps'], 0)
        self.assertEqual([b['shot_id'] for b in result['beats']], list(frames))
        self.assertEqual([b['issues'] for b in result['beats']], [[], [], [], []])
        warm = [b['metrics']['warm_fraction'] for b in result['beats']]
        self.assertEqual(warm, [.06, .35, .89, .12])
        self.assertLess(warm[0], warm[2])
        self.assertEqual(len(result['cuts']), 3)
        print("Konbini: 4/4 passed, 0 unexpected jumps, warm " + " / ".join(f'{w:.0%}' for w in warm))

    def test_window_fault_is_localized(self):
        frames = _sequence()
        for fault in ([1., 0., 1.], [1., 1., 1.]):
            with self.subTest(fault=fault):
                frames['window'] = np.tile(fault, (7, 100, 1))
                result = cs.audit_color_script(SCRIPT, frames)
                self.assertFalse(result['passed'])
                self.assertEqual([b['shot_id'] for b in result['beats'] if not b['passed']], ['window'])
                self.assertIn('luma_median', result['beats'][1]['issues'])
                self.assertIn('accent_fraction', result['beats'][1]['issues'])

    def test_individual_target_gates(self):
        window = SCRIPT.beats[1]
        changes = {
            'luma_median': dict(target_luma_median=.09),
            'contrast_ratio': dict(target_contrast_ratio=8),
            'warm_fraction': dict(warm_ratio_range=(.1, .2)),
            'chroma_p95': dict(max_chroma_p95=.05),
            'accent_fraction': dict(accent_srgb=(1., 0., 0.)),
            'dominant_delta_e': dict(dominant_srgb=(0., 1., 0.)),
        }
        for issue, change in changes.items():
            with self.subTest(issue=issue):
                script = cs.ColorScript('Window', [replace(window, **change)])
                result = cs.audit_color_script(script, _sequence())
                self.assertFalse(result['passed'])
                self.assertEqual(result['beats'][0]['issues'], [issue])

    def test_cool_target_needs_cool_area(self):
        beat = cs.ColorBeat('room', 'Room', .366, 2.1, (1, .5, 0), (.38, .46, .52), (.7, .9))
        frame = np.array([[[1, .5, 0]] * 4 + [[.45, .45, .45]]])
        result = cs.audit_color_script(cs.ColorScript('Room', [beat]), {'room': frame})
        self.assertEqual(result['beats'][0]['issues'], ['cool_fraction'])

    def test_cut_intent_only_changes_warning(self):
        frames = _sequence()
        last = replace(SCRIPT.beats[-1], intended_shift_from_prev=False)
        script = replace(SCRIPT, beats=SCRIPT.beats[:-1] + (last,))
        unexpected = cs.audit_color_script(script, frames)
        self.assertTrue(all(b['passed'] for b in unexpected['beats']))
        self.assertFalse(unexpected['passed'])
        self.assertEqual(unexpected['unexpected_jumps'], 1)
        cut = unexpected['cuts'][-1]
        self.assertEqual((cut['from_shot'], cut['to_shot']), ('interior', 'beacon'))
        self.assertTrue(cut['warning'])
        self.assertAlmostEqual(cut['delta_e_ok'], .25907, places=5)
        self.assertAlmostEqual(cut['delta_luma'], -.30249, places=5)
        planned = cs.audit_color_script(SCRIPT, frames)
        self.assertTrue(planned['passed'])
        self.assertEqual(planned['cuts'][-1], dict(cut, intended_shift_from_prev=True, warning=False))
        self.assertTrue(cs.audit_color_script(script, frames, continuity_warn_de=.26)['passed'])

    def test_invalid_inputs(self):
        for change in (dict(target_luma_median=0), dict(target_luma_median=1),
                       dict(target_luma_median=np.nan), dict(target_contrast_ratio=.999),
                       dict(target_contrast_ratio=np.inf), dict(dominant_srgb=(-.01, 0, 1)),
                       dict(accent_srgb=(1, 0, 1.1)), dict(dominant_srgb=(0, np.nan, 0)),
                       dict(accent_srgb=(1, 1)), dict(warm_ratio_range=(.5, .1)),
                       dict(warm_ratio_range=(0, np.inf)), dict(max_chroma_p95=-.2),
                       dict(intended_shift_from_prev=1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                replace(SCRIPT.beats[0], **change)
        with self.assertRaises(ValueError):
            cs.ColorScript("Empty", [])
        with self.assertRaises(ValueError):
            cs.ColorScript("Duplicate", SCRIPT.beats * 2)
        frames = _sequence()
        del frames['window']
        with self.assertRaisesRegex(ValueError, 'window'):
            cs.audit_color_script(SCRIPT, frames)
        with self.assertRaises(ValueError):
            cs.analyze_frame([[[0, 1.01, 0]]])
        with self.assertRaises(ValueError):
            cs.srgb_to_linear([0, -.1, 1])
        with self.assertRaises(ValueError):
            cs.audit_color_script(SCRIPT, _sequence(), luma_tol=np.nan)


class PortableExports(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.png = self.root / 'strip.png'

    def test_gradient_lossless(self):
        error = 0
        gradient = _gradient()
        for image in (gradient, gradient[::-2, ::-3, ::-1]):
            cs.write_png_rgb(self.png, image)
            decoded = cs.read_png_rgb(self.png)
            self.assertEqual(decoded.dtype, np.uint8)
            error = max(error, int(np.abs(decoded.astype(int) - image).max()))
            np.testing.assert_array_equal(decoded, image)
        print(f"PNG multi-gradient: max error {error}")

    def test_all_png_filters(self):
        # Independent 2x5 PNGs with two IDAT chunks, one row per filter 0..4.
        # Includes wraparound, odd Average sums, Paeth ties and a corner win.
        fixtures = [
            ('>u2',
             'iVBORw0KGgoAAAANSUhEUgAAAAIAAAAFEAIAAACwQXaIAAAACUlEQVR4nAFBAL7/AACzIq4Z'
             'AAAAQ0lEQVT/AYD+A/0Ef8QNLwH6NwH7/P0JxcYFnT8CCcgEDxgh9wg2/mdEAx2fMHx28pz5'
             'pb7HEATsCvZ5BA/6+MwG+TB9Lxymf/KrfgAAAABJRU5ErkJggg==',
             '00ff0180fe03fd047fc40d2ffa3701fbfcfd03fcc700993c03ff050a141efa04fdfe0080'
             '1e1e32818001280a3c7d07500a2828fa84100402fe000080'),
            ('u1',
             'iVBORw0KGgoAAAANSUhEUgAAAAIAAAAFCAYAAABvsz2cAAAACUlEQVR4nAEtANL/AAC95CmD'
             'AAAAL0lEQVT/AYD9BH/EAfo3AfsJxcYFAgnIBA/3CDb+Ax2fMHyc+aW+BOwK9nn6+MwGoskU'
             'NUXaFsQAAAAASUVORK5CYII=',
             '00ff01fd047ffa370103fcc703ff05fa04fd1e1e32280a3c0a28280402fe'),
        ]
        for dtype, encoded, raw in fixtures:
            with self.subTest(dtype=dtype):
                self.png.write_bytes(base64.b64decode(encoded))
                expected = np.frombuffer(bytes.fromhex(raw), dtype=dtype).reshape(5, 2, 3)
                decoded = cs.read_png_rgb(self.png)
                self.assertEqual(decoded.dtype, np.dtype(dtype).newbyteorder('='))
                np.testing.assert_array_equal(decoded, expected)
                normalized = expected / np.iinfo(dtype).max
                self.assertEqual(cs.analyze_frame(self.png), cs.analyze_frame(normalized))

    def test_invalid_png(self):
        self.png.write_bytes(b'not a PNG')
        with self.assertRaisesRegex(ValueError, 'signature'):
            cs.read_png_rgb(self.png)
        cs.write_png_rgb(self.png, _gradient())
        damaged = bytearray(self.png.read_bytes())
        damaged[-18] ^= 1
        self.png.write_bytes(damaged)
        with self.assertRaisesRegex(ValueError, 'checksum'):
            cs.read_png_rgb(self.png)

    def test_interlaced_png(self):
        # An odd-sized Adam7 reference with Up filtering in every pass.
        self.png.write_bytes(base64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAkAAAAJCAIAAAEY9KHRAAAAfklEQVR4nGNi+B/K8T2WyWOH'
            'BxAxsfyOBDGZVG5Xalyv1bncyMT0N5ztZzSTyh0VIIJRQm/TRV5nir3MlnieK/U0HyoMR0yM'
            '/8KY/0Sw/opi/xHDJPROCI6I5XB+i+P6Gs/9JYHncyLvpyS+j8n8H1IE3qcKvktDUYiGyJUD'
            'ABqoYFAzwVVkAAAAAElFTkSuQmCC'))
        codes = np.arange(81).reshape(9, 9)
        expected = np.stack((codes, 255-codes, 85+codes), axis=-1)
        np.testing.assert_array_equal(cs.read_png_rgb(self.png), expected)

    def test_barcode_layout_and_bits(self):
        frames = _sequence()
        strip = cs.render_barcode_png(frames.values(), self.png)
        self.assertEqual(strip.shape, (160, 960, 3))
        np.testing.assert_array_equal(cs.read_png_rgb(self.png), strip)
        swatches = [b['metrics']['dominant_swatches']
                    for b in cs.audit_color_script(SCRIPT, frames)['beats']]
        np.testing.assert_array_equal(cs.render_barcode_png(swatches, self.png), strip)
        np.testing.assert_array_equal(strip[0, ::240], [[41, 77, 104], [66, 111, 134],
                                                        [223, 153, 81], [51, 82, 108]])
        palette = [{'hex': '#FF0000', 'weight': .75}, {'hex': '#0000FF', 'weight': .25}]
        cs.render_barcode_png([palette, '#00FF00'], self.png, width=7, height=4)
        expected = np.zeros((4, 7, 3), np.uint8)
        expected[:3, :3, 0] = expected[3:, :3, 2] = expected[:, 3:, 1] = 255
        np.testing.assert_array_equal(cs.read_png_rgb(self.png), expected)
        swatch_row = np.array([[255, 36, 0], [20, 100, 230]], np.uint8)
        cs.render_barcode_png(swatch_row, self.png, width=2, height=1)
        np.testing.assert_array_equal(cs.read_png_rgb(self.png)[0], swatch_row)

    def test_html_is_offline_and_escaped(self):
        hostile = '</script><img src=x onerror="alert(1)"> & \'雨夜\'\u2028'
        beat = replace(SCRIPT.beats[0], shot_id=hostile, label=hostile)
        frames = _sequence()
        frames[hostile] = frames.pop('alley')
        result = cs.audit_color_script(cs.ColorScript(hostile, (beat,) + SCRIPT.beats[1:]), frames)
        path = self.root / 'color.html'
        cs.render_barcode_html(result, path)
        html = path.read_text(encoding='utf-8')
        self.assertNotRegex(html.lower(), r'https?://|<img|<link|@import|url\(')
        self.assertIn(escape(hostile), html)
        self.assertEqual(html.count('<article>'), 4)
        self.assertEqual(html.count('</script>'), 1)
        payload = html.split('<script type="application/json" id="audit">')[1].split('</script>')[0]
        self.assertNotIn('<', payload)
        self.assertEqual(json.loads(payload), json.loads(json.dumps(result)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true', required=True, help="run all checks")
    parser.parse_args()
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() and result.testsRun and not result.skipped else 1


if __name__ == '__main__':
    raise SystemExit(main())
