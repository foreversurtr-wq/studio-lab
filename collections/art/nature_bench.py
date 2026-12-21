#!/usr/bin/env python3
"""CPU-only reference checks for natural motion and weather transitions."""
import argparse
from dataclasses import astuple, replace
from math import atan2, exp, hypot, pi
import unittest

import numpy as np

if __package__:
    from . import nature as n
else:
    import nature as n


class NatureBench(unittest.TestCase):
    def test_seek(self):
        base = (1.5, -.25, .3)
        wind = n.WindField(seed=98)
        rain = n.RainField(seed=45)
        grid = np.stack(np.meshgrid(np.linspace(-.2, .2, 23), np.linspace(-.1, .1, 17)), -1)
        impacts = [(0., .05, -.1), (.12, -.04, .45, .00025)]

        def water(f):
            h, dn = n.puddle_ripples(grid, f/24, impacts)
            return np.concatenate((h[..., None], dn), axis=-1)

        frames = np.arange(-12, 61) + .375
        shuffled = np.random.default_rng(21).permutation(frames)
        samplers = {
            'wind': lambda f: wind.sample(base, f/24),
            'sway': lambda f: n.sway_chain(base, f, wind=wind),
            'rain': lambda f: rain.sample_streaks(f, count=128),
            'ripples': water,
        }
        drift = {}
        for name, sample in samplers.items():
            reference = {f: sample(f).copy() for f in frames}
            for order in (frames[::-1], shuffled):
                for f in order:
                    error = np.max(np.abs(sample(f) - reference[f]))
                    self.assertEqual(error, 0., f"{name} drift at frame {f}")
                    drift[name] = max(drift.get(name, 0.), float(error))
        print("Max seek drift", drift)

    def test_turbulence(self):
        # An integer number of cycles of every mode makes RMS independent of phase.
        field = n.WindField((0., 0., 0.), gust_amplitude=0., turbulence=.6)
        xyz = (1., -2., 3.)
        v = np.array([field.sample(xyz, f/12) for f in range(1200)])
        self.assertAlmostEqual(np.sqrt(np.mean(np.sum(v*v, axis=1))), .6, places=10)
        peaks = np.linalg.norm(np.fft.rfft(v, axis=0), axis=1)
        self.assertGreaterEqual(np.count_nonzero(peaks > .01 * peaks.max()), 5)
        self.assertGreater(np.linalg.norm(v[0] - field.sample((0., 0., 0.), 0)), .05)
        self.assertGreater(np.linalg.norm(v[0] - replace(field, seed=5).sample(xyz, 0)), .05)

    def test_sway(self):
        wind = n.WindField((0., 0., 0.), gust_amplitude=1., gust_period_s=2., turbulence=0.)
        origin = (0., 0., 0.)
        frames = np.arange(96)
        vx = [wind.sample(origin, f/24)[0] for f in frames]
        np.testing.assert_allclose(vx, np.sin(pi*frames/24), atol=1e-14)

        def fundamental(stiffness):
            points = np.array([n.sway_chain(origin, f, stiffness=stiffness, wind=wind)
                               for f in frames])
            links = np.diff(points, axis=1, prepend=np.zeros_like(points[:, :1]))
            np.testing.assert_allclose(np.linalg.norm(links, axis=-1), .45, atol=1e-14, rtol=0)
            return np.fft.rfft(points[..., 0], axis=0)[2] * (2/len(frames))

        flexible = fundamental(1.)
        amplitude = np.abs(flexible)
        lag = -np.angle(flexible/flexible[0])/pi
        self.assertTrue(np.all(np.diff(amplitude) > 0))
        self.assertTrue(np.all(np.diff(lag) > 0))
        # Small-angle solution for this stem gives 0.247395 s and 11.234x.
        self.assertAlmostEqual(lag[-1], .247395, delta=.0002)
        self.assertAlmostEqual(amplitude[-1]/amplitude[0], 11.234, delta=.03)
        stiff_tip = abs(fundamental(4.)[-1])
        self.assertLess(stiff_tip, .35*amplitude[-1])
        # A steady 2 m/s wind produces a 0.16 tip slope at unit stiffness.
        steady = n.WindField((0., 2., 0.), gust_amplitude=0., turbulence=0.)
        for stiffness in (1., 4.):
            a, b = n.sway_chain(origin, 12, stiffness=stiffness, wind=steady)[-2:]
            self.assertAlmostEqual((b[1]-a[1])/(b[2]-a[2]), .16*.999/stiffness)
        print(f"Sway root/tip/stiff tip (mm) {amplitude[0]*1e3:.3f} / "
              f"{amplitude[-1]*1e3:.3f} / {stiff_tip*1e3:.3f}, lag {lag[-1]:.6f} s")

    def test_rain(self):
        rain = n.RainField(wind_xy=(-3., 4.))
        streaks = rain.sample_streaks(0)
        # 12 mm/h over 16 m², 2 mm drops, 5 m at 6.5 m/s, rounded to whole drops.
        self.assertEqual(streaks.shape, (9794, 2, 3))
        drizzle = replace(rain, intensity_mm_hr=3., wind_xy=(0., 0.))
        self.assertAlmostEqual(len(drizzle.sample_streaks(0)), len(streaks)/4, delta=.5)
        self.assertEqual(len(replace(rain, intensity_mm_hr=0).sample_streaks(0, count=5)), 0)
        start, end = streaks[:, 0], streaks[:, 1]
        dx, dy, dz = (end - start).T
        angle = np.arctan2(np.hypot(dx, dy), -dz)
        expected = atan2(hypot(*rain.wind_xy), rain.drop_speed_mps)
        error = np.max(np.abs(angle - expected))
        self.assertLess(error, 1e-6)
        self.assertGreaterEqual(end[:, 2].min(), 0.)
        exposure = np.minimum(1/48, start[:, 2]/6.5)
        np.testing.assert_allclose(end - start, exposure[:, None]*(-3., 4., -6.5), atol=1e-14)
        next_start = rain.sample_streaks(.5)[:, 0]
        interior = (np.abs(start[:, :2]) < 1.8).all(axis=1) & (start[:, 2] > .2)
        np.testing.assert_allclose(next_start[interior], end[interior], rtol=0, atol=1e-14)
        repeat = rain.sample_streaks(24*5/6.5)
        # Drop heights wrap on each fall cycle, while XY spawn coordinates re-randomize.
        np.testing.assert_allclose(repeat[:, :, 2], streaks[:, :, 2], atol=1e-14, rtol=0)
        self.assertGreater(np.max(np.abs(repeat[:, 0, :2] - streaks[:, 0, :2])), 1.0)
        print(f"Rain {len(streaks)} drops, max slant error {error:.3g} rad")

    def test_ripples(self):
        radii = np.linspace(0., .35, 3501)
        grid = np.column_stack((radii, np.zeros_like(radii)))
        impact = [(0., 0., 1.)]
        for field in n.puddle_ripples(grid, .999, impact):
            np.testing.assert_array_equal(field, 0.)
        ages = np.array([.08, .25, .55])
        waves = np.array([n.puddle_ripples(grid, 1+t, impact)[0] for t in ages])
        peaks = radii[waves.argmax(axis=1)]
        heights = waves.max(axis=1)
        self.assertLess(np.max(np.abs(peaks - .35*ages)), .06/4)
        np.testing.assert_allclose(np.diff(peaks)/np.diff(ages), .35, atol=.001)
        self.assertTrue(np.all(np.diff(heights) < 0))
        envelope = .00018 * np.exp(-ages/.45 - .35*ages/.35)
        np.testing.assert_allclose(heights, envelope, rtol=.001)
        print("Ripple peaks (m)", peaks, "heights (µm)", np.round(heights*1e6, 2))

    def test_normals(self):
        xy = np.array([[.025, .012], [-.018, .034], [.04, -.029]])
        impacts = [(0., 0., 0.), (.02, .01, .04, .0003)]
        _, perturbation = n.puddle_ripples(xy, .13, impacts)
        normal = perturbation + (0., 0., 1.)
        np.testing.assert_allclose(np.linalg.norm(normal, axis=-1), 1., atol=1e-14, rtol=0)
        for axis, step in enumerate(np.eye(2)*1e-6):
            high = n.puddle_ripples(xy+step, .13, impacts)[0]
            low = n.puddle_ripples(xy-step, .13, impacts)[0]
            np.testing.assert_allclose(-normal[:, axis]/normal[:, 2], (high-low)/2e-6,
                                       atol=2e-10, rtol=0)

    def test_weather(self):
        names = ('clear_night', 'light_mist', 'steady_rain', 'heavy_storm')
        states = [n.WEATHER_PRESETS[key] for key in names]
        for field in ('fog_density_ground', 'rain_intensity_mm_hr', 'surface_wetness',
                      'coat_weight', 'audio_rain_gain_db'):
            self.assertTrue(np.all(np.diff([getattr(s, field) for s in states]) > 0), field)
        for a, b in zip(names, states[1:]):
            start = n.WEATHER_PRESETS[a]
            self.assertEqual(n.interpolate_weather(a, b, 0.), start)
            self.assertEqual(n.interpolate_weather(a, b, 1.), b)
            half = n.interpolate_weather(a, b, .5)
            np.testing.assert_allclose(astuple(half), np.mean([astuple(start), astuple(b)], axis=0))
            self.assertAlmostEqual(half.coat_weight, half.surface_wetness)
            self.assertAlmostEqual(.62*half.roughness_scale, .62-.58*half.surface_wetness)
        self.assertEqual(states[2].skylight_kelvin, 6200.)
        self.assertAlmostEqual(.62*states[-1].roughness_scale, .04)
        # Preset builders link WeatherState directly into WindField and RainField.
        winds = [n.wind_from_weather(k) for k in names]
        rains = [n.rain_from_weather(k) for k in names]
        self.assertTrue(all(np.linalg.norm(a.base_velocity) < np.linalg.norm(b.base_velocity)
                            for a, b in zip(winds, winds[1:])))
        self.assertEqual(len(rains[0].sample_streaks(0)), 0)
        self.assertGreater(len(rains[3].sample_streaks(0)), len(rains[2].sample_streaks(0)))
        # Non-periodic rain across consecutive fall cycles while staying 100% seek-safe.
        r = n.RainField()
        period_frames = (r.height_m / r.drop_speed_mps) * 24.
        s0 = r.sample_streaks(0., count=1000)
        s1 = r.sample_streaks(period_frames, count=1000)
        s7 = r.sample_streaks(7. * period_frames, count=1000)
        self.assertGreater(np.mean(np.linalg.norm(s0[:, 0, :2] - s1[:, 0, :2], axis=1) > .01), .99)
        self.assertGreater(np.mean(np.linalg.norm(s0[:, 0, :2] - s7[:, 0, :2], axis=1) > .01), .99)
        np.testing.assert_array_equal(s1, r.sample_streaks(period_frames, count=1000))

    def test_fog(self):
        errors = []
        u = (np.arange(8192) + .5)/8192
        for s in n.WEATHER_PRESETS.values():
            self.assertGreater(n.fog_density_at(s, .5), n.fog_density_at(s, 15.))
            for z0, z1 in ((.5, 15.), (15., .5), (1., 1.+1e-12), (0., 40.)):
                depth = n.fog_optical_depth(s, z0, z1, 40.)
                z = z0 + u*(z1-z0)
                reference = 40*s.fog_density_ground*np.exp(-z/s.fog_scale_height_m).mean()
                errors.append(abs(depth-reference))
                self.assertTrue(0. < exp(-depth) <= 1.)
            ref = exp(-40*s.fog_density_ground*exp(-2/s.fog_scale_height_m))
            self.assertAlmostEqual(exp(-n.fog_optical_depth(s, 2., 2., 40.)), ref, places=14)
            self.assertEqual(n.fog_optical_depth(s, 2., 2., 0.), 0.)
        self.assertLess(max(errors), 1e-6)
        print(f"Max fog depth error vs midpoint quadrature {max(errors):.3g}")

    def test_validation(self):
        s = n.WEATHER_PRESETS['steady_rain']
        origin = (0., 0., 0.)
        cases = [
            (replace, (s,), dict(surface_wetness=-.1)),
            (replace, (s,), dict(surface_wetness=1.01)),
            (replace, (s,), dict(fog_scale_height_m=-2)),
            (replace, (s,), dict(rain_intensity_mm_hr=-1)),
            (n.WindField, (), dict(gust_period_s=0)),
            (n.WindField, (), dict(base_velocity=(1, float('nan'), 0))),
            (n.RainField, (), dict(intensity_mm_hr=-1)),
            (n.RainField, (), dict(intensity_mm_hr=1001)),
            (n.RainField, (), dict(height_m=-1)),
            (n.RainField, (), dict(drop_speed_mps=0)),
            (n.RainField().sample_streaks, (0,), dict(fps=0)),
            (n.RainField().sample_streaks, (0,), dict(count=-1)),
            (n.sway_chain, (origin, 0), dict(fps=-1)),
            (n.sway_chain, (origin, 0), dict(stiffness=-1)),
            (n.sway_chain, (origin, 0), dict(segments=2.5)),
            (n.puddle_ripples, ([(0, 0)], 0, []), dict(wave_speed_mps=-1)),
            (n.interpolate_weather, (s, s, -.1), {}),
            (n.interpolate_weather, (s, s, 1.1), {}),
            (n.interpolate_weather, ('unknown', s, 1.), {}),
            (n.fog_density_at, (s, -1.), {}),
            (n.fog_optical_depth, (s, 0., 10., 5.), {}),
        ]
        for fn, args, kwargs in cases:
            with self.subTest(fn=fn, args=args, kwargs=kwargs), self.assertRaises(ValueError):
                fn(*args, **kwargs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true', required=True)
    parser.parse_args()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(NatureBench)
    result = unittest.TextTestRunner().run(suite)
    if not result.wasSuccessful() or result.skipped:
        raise SystemExit(1)
