"""CPU-only acoustic controls. Run python3 -B spatial_ir_bench.py --test."""
from __future__ import annotations

import argparse
from dataclasses import replace
import math

import numpy as np

import foley_lib
import mixer
from spatial_ir import (
    ROOM_PRESETS, RoomSpec, eyring_rt60, measure_drr_db, measure_iacc,
    measure_rt60_schroeder, render_spatial_ir,
)


RATE = foley_lib.RATE
SHOP = "umbrella_wood_shop"
STORE = "konbini_tiled_interior"
ALLEY = "rainy_alley_courtyard"
ATRIUM = "glass_megastructure_atrium"
HALL = "stone_pavilion_hall"


def _flat(alpha):
    return dict.fromkeys(("low", "mid", "high"), alpha)


def test_diagnostics():
    # Antiphase channels would disappear in a mono downmix.
    t = np.arange(round(1.6 * RATE)) / RATE
    p = 10 ** (-3 * t / .8)
    rt = measure_rt60_schroeder(np.column_stack((p, -p)))
    assert abs(rt - .8) < .001, rt
    taps = np.zeros((RATE, 2))
    taps[480] = 1
    taps[4800] = .5
    assert abs(measure_drr_db(taps, .01) - 6.02059991328) < 1e-9
    noise = np.random.default_rng(17).standard_normal(8192)
    pair = np.column_stack((np.pad(noise, (0, 27)), np.pad(-noise, (27, 0))))
    assert measure_iacc(pair, start_s=0) > .999999
    assert measure_iacc(pair, start_s=0, max_lag_ms=.25) < .08
    print(f"PASS estimator controls  RT60={rt:.4f}s  DRR=6.02dB  inverted lag=27 samples")


def test_images():
    # Flat pressure factors of .9 (walls), .7 (ceiling), .8 (floor).
    room = RoomSpec("probe", (24, 15, 6), _flat(.19), _flat(.51), _flat(.36),
                    air_absorption_per_m=.003, diffusion=0)
    assert room.V == 2160 and room.S == 1188
    mean = (468 * .19 + 360 * (.51 + .36)) / 1188
    theory = .161 * 2160 / (-1188 * math.log(1 - mean) + 4 * .003 * 2160)
    assert abs(room.mean_absorption["mid"] - mean) < 1e-14
    assert abs(eyring_rt60(room)["mid"] - theory) < 1e-14
    # Side walls are far enough away to exclude earlier head-shadow FIRs.
    args = (room, (12, 3.3, 1.5), (12, 1.3, 1.5))
    result = render_spatial_ir(*args)
    h = result["ir"]
    assert result["early_reflections_count"] == 6 + 18 + 38
    assert abs(result["direct_delay_s"] - 2 / 343) < 1e-14
    # No lateral offset or head shadow. Two second-order vertical paths
    # coincide at the same time, one via each surface first.
    paths = (
        ("direct", 2., 1.),
        ("floor", math.sqrt(13), .8),
        ("rear wall", 4.6, .9),
        ("ceiling", math.sqrt(85), .7),
        ("floor/ceiling", math.sqrt(148), 2 * .8 * .7),
        ("floor/ceiling/floor", math.sqrt(229), .8 * .7 * .8),
    )
    errors = []
    for label, distance, reflection in paths:
        expected = distance / 343 * RATE
        k = round(expected)
        pulse = h[k - 5:k + 6]
        peak = np.argmax(np.abs(pulse), axis=0) + k - 5
        assert np.max(abs(peak - k)) <= (1 if label == "direct" else 2), (label, peak)
        pressure = reflection * math.exp(-.0015 * distance) / distance
        np.testing.assert_allclose(pulse.sum(axis=0), pressure, rtol=1e-10, err_msg=label)
        centroid = np.arange(k - 5, k + 6) @ pulse / pulse.sum(axis=0)
        errors.append(float(np.max(abs(centroid - expected))))
    assert max(errors) < 1e-8, errors
    wet = render_spatial_ir(*args, include_direct=False)["ir"]
    # Send mode shifts by direct_delay_s = 2/343 s; floor bounce ((sqrt(13)-2)/343 = 4.68 ms)
    # falls inside the 5 ms anti-comb guard, while the rear wall lands at (4.6 - 2)/343 s.
    assert not np.any(wet[:round(.005 * RATE)])
    rear_rel = round((4.6 - 2.0) / 343 * RATE)
    rear_abs = round(4.6 / 343 * RATE)
    assert abs(np.argmax(np.abs(wet[rear_rel - 8:rear_rel + 9, 0])) - 8) <= 1
    np.testing.assert_allclose(wet[rear_rel - 5:rear_rel + 6].sum(axis=0),
                               h[rear_abs - 5:rear_abs + 6].sum(axis=0), rtol=1e-6)
    print(f"PASS images  62 reflections  max centroid error={max(errors):.2g} samples")


def test_surface_spectrum():
    # Isolate one floor reflection well before the other five surfaces.
    # Dividing two measured spectra cancels spreading and fractional delay.
    room = RoomSpec("floor", (24, 25, 12), _flat(.36), _flat(.36), _flat(.36))
    coloured = replace(room, floor_absorption=dict(low=.19, mid=.51, high=.91))
    spectra = []
    for spec in (room, coloured):
        h = render_spatial_ir(spec, (12, 14, 1.5), (12, 12, 1.5), max_order=1)["ir"]
        spectra.append(np.abs(np.fft.rfft(h[500:1524, 0], RATE))[[125, 1000, 6000]])
    gains = .8 * spectra[1] / spectra[0]
    np.testing.assert_allclose(gains, [.9, .7, .3], atol=.001)
    print(f"PASS floor pressure at 125/1000/6000 Hz  {gains.round(4)}")


def test_stereo():
    listener = (12, 8, 6.5)

    def render(source, yaw=0):
        return render_spatial_ir(ATRIUM, source, listener, listener_yaw_deg=yaw)["ir"]

    left = render((11, 8, 6.5))
    right = render((13, 8, 6.5))
    # Only the direct field is expected to mirror exactly. The two late
    # fields are independent random processes in each channel.
    np.testing.assert_array_equal(left[:480], right[:480, ::-1])
    np.testing.assert_allclose(render((12, 9, 6.5), 90)[:480], left[:480], atol=1e-12)
    for h, sign in ((left, 1), (right, -1)):
        peaks = np.argmax(abs(h[:480]), axis=0)
        lag = sign * int(peaks[1] - peaks[0])
        assert abs(lag - .00065 * RATE) <= 1, peaks
        first = np.argmax(h != 0, axis=0)
        assert sign * int(first[1] - first[0]) >= 30, first
        l, r = np.sum(h * h, axis=0)
        assert sign * (l - r) > 0, (l, r)
    levels = np.sum(left[:480] ** 2, axis=0)
    ild = 10 * math.log10(levels[0] / levels[1])
    assert 6 < ild < 16, ild
    print(f"PASS stereo  mirrored ITD=±{lag} samples  direct ILD={ild:.2f}dB  yaw=90°")


def test_distance():
    ratios = []
    for distance in (.8, 4.):
        # All first reflections fall outside the direct window in both cases.
        res = render_spatial_ir(STORE, (5.5, 2 + distance, 1.8), (5.5, 2, 1.8))
        ratios.append(measure_drr_db(res["ir"], distance / 343))
    drop = ratios[0] - ratios[1]
    assert np.isfinite(ratios).all() and drop >= 6, ratios
    print(f"PASS distance  DRR 0.8m={ratios[0]:.2f}dB  4m={ratios[1]:.2f}dB  drop={drop:.2f}dB")


def test_rooms():
    mid = {}
    dc = []
    ranges = {SHOP: (.38, .50), STORE: (.55, .75), ALLEY: (.35, .75),
              ATRIUM: (1.6, 2.3), HALL: (2.2, 3.2)}
    for name, (lower, upper) in ranges.items():
        spec = ROOM_PRESETS[name]
        x, y, _ = spec.dims_m
        positions = ((x / 2 - .7, y / 2 + 1.3, 1.2), (x / 2, y / 2, 1.5))
        result = render_spatial_ir(name, *positions)
        h = result["ir"]
        assert result["rate"] == RATE and h.shape == (len(h), 2)
        assert h.dtype == np.float64 and np.isfinite(h).all()
        assert h.tobytes() == render_spatial_ir(spec, *positions)["ir"].tobytes()
        other = render_spatial_ir(name, *positions, seed=511)["ir"]
        assert not np.array_equal(h[RATE // 10:], other[RATE // 10:])
        dc.append(float(np.max(np.abs(h.mean(axis=0)))))
        theory = eyring_rt60(spec)
        assert lower <= theory["mid"] <= upper, (name, theory)
        for band in ("low", "mid", "high"):
            rt = measure_rt60_schroeder(h, band=band)
            assert abs(rt / theory[band] - 1) <= .25, (name, band, rt, theory)
            if band == "mid":
                mid[name] = rt
        iacc = measure_iacc(h)
        assert iacc < .30, (name, iacc)
        print(f"PASS {name:28}  mid={mid[name]:.3f}s  Eyring={theory['mid']:.3f}s  IACC={iacc:.3f}")
    assert mid[SHOP] < mid[STORE] < mid[ATRIUM] < mid[HALL]
    assert max(dc) < 1e-5, dc
    print(f"PASS all presets  bit-exact repeats  nonfinite=0  max DC={max(dc):.2g}")


def test_send():
    # Both direct and floor paths are inside the guard. A later wall
    # reflection and the late field must still survive the actual send.
    args = (ATRIUM, (12, 8.6, .35), (12, 8, .35))
    wet = render_spatial_ir(*args, include_direct=False)["ir"]
    assert not np.any(wet[:round(.005 * RATE)])
    dry = foley_lib.materialize_contact("glass_over_wood", .7)
    stem = np.pad(dry, (0, RATE))
    mix = mixer.mix_session({"Foley": stem}, {"Foley": .25}, ir=wet, fade_in_s=0)
    master = mix["master"]
    assert master.shape == (len(stem), 2) and np.isfinite(master).all()
    assert mix["ir_meta"]["direct_peak_removed"] and mix["ir_meta"]["reject_direct_spike"]
    space = mix["stems"]["Space"]
    error = np.max(abs(master - (mix["stems"]["Foley"] + space)))
    assert error < 1e-12, error
    tail = master[len(dry):len(dry) + RATE // 4]
    tail_power = np.mean(tail * tail)
    assert tail_power > 1e-8, tail_power  # above -80 dBFS RMS, beyond dry support
    # Verify send-mode relative timing: first reflection lands at (r - d)/c after dry,
    # NOT delayed by direct_delay_s = d/c. Test both 4 m and 10 m separations.
    for dist_m in (4.0, 10.0):
        src, lis = (12.0, 4.0 + dist_m, 4.0), (12.0, 4.0, 4.0)
        wet_r = render_spatial_ir(ATRIUM, src, lis, include_direct=False, max_order=1)
        assert wet_r["meta"]["time_origin"] == "direct_arrival"
        r_floor = math.dist((12.0, 4.0 + dist_m, -4.0), lis)
        expected_rel = round(((r_floor - dist_m) / 343.0) * RATE)
        assert expected_rel > round(.005 * RATE)
        win = wet_r["ir"][expected_rel - 48:expected_rel + 48]
        peak_sample = expected_rel - 48 + int(np.argmax(np.sum(win * win, axis=1)))
        assert abs(peak_sample - expected_rel) <= 2, (dist_m, peak_sample, expected_rel)
        # Ensure nothing fired prematurely before the true relative floor bounce.
        early_pre = wet_r["ir"][:expected_rel - 16]
        assert np.max(np.abs(early_pre)) < 0.05 * np.max(np.abs(win)), dist_m
    # Sideways grazing reflections where (r - d)/c - itd/2 < 0 must never crash send mode.
    for src, lis in (
        ((12.0, .3, 1.5), (15.0, .3, 1.5)),
        ((12.0, 8.0, .3), (15.0, 8.0, .3)),
        ((12.0, 8.0, .1), (13.0, 8.0, .1)),
    ):
        grazing = render_spatial_ir(ATRIUM, src, lis, include_direct=False)["ir"]
        assert np.isfinite(grazing).all() and not np.any(grazing[:round(.005 * RATE)])
    # Send-mode diffuse tail RMS must match full IR at the same absolute emission time.
    for room_name, src, lis in (
        (SHOP, (1.0, 1.0, 1.5), (5.0, 1.0, 1.5)),
        (ATRIUM, (12.0, 14.0, 4.0), (12.0, 4.0, 4.0)),
    ):
        full_r = render_spatial_ir(room_name, src, lis, include_direct=True)
        wet_r = render_spatial_ir(room_name, src, lis, include_direct=False)
        shift_n = round(full_r["direct_delay_s"] * RATE)
        t0, t1 = round(.15 * RATE), round(.45 * RATE)
        full_e = float(np.mean(full_r["ir"][t0 + shift_n:t1 + shift_n] ** 2))
        wet_e = float(np.mean(wet_r["ir"][t0:t1] ** 2))
        diff_db = abs(10 * math.log10(wet_e / full_e))
        assert diff_db < .35, (room_name, diff_db)
    print(f"PASS mixer + glass_over_wood  stem error={error:.2g}  tail={10*math.log10(tail_power):.2f}dBFS RMS  send_rel_timing=OK")


def test_invalid():
    room = ROOM_PRESETS[SHOP]
    p = (2, 2, 1)
    limit = render_spatial_ir(room, p, (2, 2, 1.2), rate=44100, duration_s=.1, max_order=1)
    assert limit["ir"].shape == (4410, 2) and limit["early_reflections_count"] == 6
    invalid = [
        lambda: render_spatial_ir(room, (-1, 2, 1), p),
        lambda: render_spatial_ir(room, p, (2, 6, 1)),
        lambda: render_spatial_ir(room, p, (.05, 1, 1)),
        lambda: render_spatial_ir(room, p, p),
        lambda: render_spatial_ir(room, p, (2, 2, 1.19)),
        lambda: render_spatial_ir(room, p, (2, 2, np.nan)),
        lambda: render_spatial_ir("unknown", p, (2, 2, 2)),
        lambda: replace(room, wall_absorption=_flat(0)),
        lambda: replace(room, floor_absorption=_flat(1)),
        lambda: replace(room, ceiling_absorption=dict(low=.2, mid=1.1, high=.2)),
        lambda: replace(room, wall_absorption=dict(low=.2, high=.4)),
        lambda: render_spatial_ir(room, p, (2, 2, 2), max_order=True),
        lambda: render_spatial_ir(room, p, (2, 2, 2), seed=False),
        lambda: render_spatial_ir(room, p, (2, 2, 2), listener_yaw_deg="90"),
    ]
    for i, operation in enumerate(invalid):
        try:
            operation()
        except ValueError:
            continue
        raise AssertionError(f"Invalid case {i} accepted")
    print(f"PASS invalid inputs  {len(invalid)} rejected")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True)
    parser.parse_args()
    tests = (test_diagnostics, test_images, test_surface_spectrum, test_stereo,
             test_distance, test_rooms, test_send, test_invalid)
    for test in tests:
        test()
    print(f"{len(tests)} groups passed, 0 skipped")
