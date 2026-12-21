"""Run with --test. CPU-only, no external meter or codec required."""
from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import wave

import numpy as np

import foley_lib
import mixer
import spatial_ir
from scene_mix import (RATE, AcousticBarrier, ShotAcousticSpace, SoundCue,
                       apply_barrier_occlusion, render_scene_mix)
import arc


SHOP = ShotAcousticSpace("shop", 0, 48, "umbrella_wood_shop", (3., 2., 1.5))
HALL = ShotAcousticSpace("hall", 48, 96, spatial_ir.ROOM_PRESETS["stone_pavilion_hall"],
                         SHOP.listener_xyz, 90., "glass_muffled_konbini_interior")
SOURCE = (4., 3., 2.)


def _db_ratio(a, b):
    return 10 * math.log10(np.mean(a**2) / np.mean(b**2))


def _hf(samples):
    freq = np.fft.rfftfreq(len(samples), 1 / RATE)
    spectrum = np.fft.rfft(samples * np.hanning(len(samples)))
    return 10 * math.log10(np.sum(abs(spectrum[(freq >= 4000) & (freq <= 16000)])**2))


def test_barrier():
    door = AcousticBarrier("glass_door", lambda f: 0.)
    # Repeat the very same excitation in each measurement window.
    noise = np.random.default_rng(7521).normal(0., .08, RATE // 5)
    x = np.tile(noise, 5)
    opened = apply_barrier_occlusion(x, 1., door)
    assert np.array_equal(x, opened)
    levels = [_hf(apply_barrier_occlusion(x, u, door)) for u in (0., .1, .25, .5, .75, 1.)]
    loss = levels[-1] - levels[0]
    assert loss >= 12 and min(np.diff(levels)) > 0, levels

    ramp = apply_barrier_occlusion(x, np.linspace(0, 1, len(x)), door)
    windows = [_hf(w) for w in np.split(ramp, 5)]
    assert np.isfinite(ramp).all() and min(np.diff(windows)) > 0, windows
    # A constant stereo pressure isolates control discontinuities from the
    # derivative of the source. Test a full step as well as the gradual ramp.
    dc = np.tile([1., -.5], (RATE, 1))
    u = np.zeros(RATE)
    u[RATE // 3:2 * RATE // 3] = 1.
    step = apply_barrier_occlusion(dc, u, door)
    max_step = np.max(np.abs(np.diff(step[1000:, 0])))
    assert max_step < .003 and np.array_equal(step[RATE // 2], dc[0]), max_step
    assert abs(step[-1, 0] - 10**(-9 / 20)) < 1e-10
    assert np.max(abs(step[:, 0] + 2 * step[:, 1])) < 1e-12
    pulse = np.zeros(4096)
    pulse[2048] = 1
    closed = apply_barrier_occlusion(pulse, 0., door)
    assert np.max(abs(closed[:2048])) < 1e-14 and np.argmax(closed) > 2048
    print(f"PASS barrier  HF loss={loss:.2f} dB  ramp rise={windows[-1]-windows[0]:.2f} dB"
          f"  max_step={max_step:.7f}")


def test_door_sync():
    # A known constant pressure starts five frames before contact. The
    # door moves in picture time, independent of the edit and take origins.
    door = AcousticBarrier("glass_door", lambda f: np.clip((f - 10) / 12, 0., 1.))
    cue = SoundCue("door", 12, (3., 3., 1.5), np.full(RATE, .05),
                   contact_offset_samples=10000, barrier=door)
    shots = [replace(SHOP, end_frame=16), replace(HALL, start_frame=16, end_frame=36)]
    mix = render_scene_mix(shots, [cue], 36)
    pressure = mix["stems"]["Foley"][:, 0] / (.05 * mix["master_gain"])
    closed = 10**(-9 / 20)
    # Each 240-sample moving average has group delay 119.5 samples.
    midpoint = pressure[16 * 2000 + 239]
    assert abs(midpoint - (1 + closed) / 2) < 2e-6
    assert abs(pressure[9 * 2000] - closed) < 1e-10 and abs(pressure[23 * 2000] - 1) < 1e-10
    steps = np.diff(pressure[9 * 2000:23 * 2000])
    assert steps.min() > -1e-10 and steps.max() <= (1 - closed) / 24000 + 1e-10
    print(f"PASS door sync  F16 midpoint={midpoint:.6f}  ramp max_step={steps.max():.8f}")


def _lag(stereo):
    left, right = stereo.T
    offsets = range(-40, 41)
    corr = [np.sum(left[40 + i:len(left) - 40 + i] * right[40:-40]) for i in offsets]
    return offsets[int(np.argmax(corr))]


def test_rooms():
    strike = foley_lib.materialize_contact("glass_over_wood", seed=7503)
    cues = [SoundCue(str(f), f, SOURCE, strike) for f in (12, 60)]
    mix = render_scene_mix([SHOP, HALL], cues, 96)
    direct = mix["stems"]["Foley"]
    wet = mix["stems"]["Space"]
    a, b = RATE // 2, 5 * RATE // 2
    late = _db_ratio(wet[b + RATE // 2:b + RATE], wet[a + RATE // 2:a + RATE])
    assert late >= 6, late
    # dx=dy=1 and dz=.5. Turning 90 degrees reverses lateral incidence
    # while leaving the 1.5 m radius and head-centre arrival unchanged.
    expected = RATE * .087 / 343 * (math.asin(2 / 3) + 2 / 3)
    first, second = (direct[i - 40:i + len(strike) + 40] for i in (a, b))
    lags = (_lag(first), _lag(second))
    assert lags == (round(expected), -round(expected)), lags
    assert np.max(abs(first - second[:, ::-1])) < 1e-12
    assert abs(_db_ratio(first[:, 1], first[:, 0]) - 4) < 1e-3
    for event, angle in zip(mix["events"], (45., -45.)):
        assert abs(event["azimuth_deg"] - angle) < 1e-10 and event["distance_m"] == 1.5
    print(f"PASS rooms  late hall/shop={late:+.2f} dB  L-R lags={lags} samples  azimuth=+45/-45 deg")


def test_timing():
    # Impulse in the last frame of a shot, with a stereo pre-roll. The
    # complete wet response must survive the next cut at its original time.
    take = np.zeros((98, 2))
    take[97] = (.2, -.1)
    source = (3., 4., 1.5)
    cue = SoundCue("pulse", 47, source, take, contact_offset_samples=97)
    mix = render_scene_mix([SHOP, HALL], [cue], 96)
    anchor = 47 * 2000
    direct = mix["stems"]["Foley"] / mix["master_gain"]
    wet = mix["stems"]["Space"] / mix["master_gain"]
    assert np.flatnonzero(direct[:, 0])[0] == anchor
    assert np.allclose(direct.sum(axis=0), [.1, -.05], rtol=0, atol=1e-12)
    ir = spatial_ir.render_spatial_ir(SHOP.room, source, SHOP.listener_xyz, include_direct=False)["ir"]
    # mixer.convolve_stereo blends 68% mid with 32% of each ear.
    reference = ir * (.68 * .05 + .32 * take[97]) * .16
    error = np.max(abs(wet[anchor:anchor + len(ir)] - reference))
    assert error < 1e-12 and np.max(abs(wet[anchor:anchor + 240])) < 1e-14, error
    assert np.max(abs(wet[48 * 2000:])) > 1e-5
    assert mix["peak_limited"] and mix["master_true_peak_dbtp"] <= -3.
    print(f"PASS timing  stereo contact={anchor}  cross-cut IR error={error:.2e}")


def test_edges():
    # Impulse at the very first sample. Both ears must retain their energy,
    # including the decay of the closed door and distance filters.
    door = AcousticBarrier("glass_door", lambda f: 0.)
    cue = SoundCue("start", 0, (4., 2., 1.5), np.ones(1), barrier=door)
    mix = render_scene_mix([replace(SHOP, end_frame=12)], [cue], 12)
    direct = mix["stems"]["Foley"] / mix["master_gain"]
    pressure = direct.sum(axis=0)
    loss = -10 * math.log10(np.mean(pressure**2))
    assert abs(loss - 9) < 1e-8 and abs(20 * math.log10(pressure[1] / pressure[0]) - 6) < 1e-8
    centres = (np.arange(len(direct)) @ direct) / pressure
    assert abs(centres[0] - centres[1] - .087 * RATE / 343 * (math.pi / 2 + 1)) < 1e-8
    print(f"PASS first sample  closed loss={loss:.2f} dB  L-R delay={centres[0]-centres[1]:.3f} samples")


def _meter(stereo):
    """Independent 48 kHz BS.1770 reference, time-domain direct form."""
    x = stereo.T.tolist()
    for b0, b1, b2, a1, a2 in (
        (1.53512485958697, -2.69169618940638, 1.19839281085285, -1.69065929318241, .73248077421585),
        (1., -2., 1., -1.99004745483398, .99007225036621),
    ):
        for channel in x:
            x1 = x2 = y1 = y2 = 0.
            for i, value in enumerate(channel):
                y = b0 * value + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
                x2, x1, y2, y1 = x1, value, y1, y
                channel[i] = y
    energy = np.sum(np.square(x), axis=0)
    blocks = np.array([energy[i:i + 19200].mean() for i in range(0, len(energy) - 19199, 4800)])
    absolute = blocks[blocks > 10**(-69.309 / 10)]
    return -.691 + 10 * math.log10(absolute[absolute > .1 * absolute.mean()].mean())


def _scene(directory, priority, export_dir=None):
    # Controlled PCM fixture exercises the recording path without bundling assets.
    fixture = directory / "fixture.wav"
    offset = 713
    dry = np.pad(foley_lib.materialize_contact("glass_over_wood"), (offset, 0))
    foley_lib.write_pcm24(fixture, dry)
    data = fixture.read_bytes()
    credit = dict(source_kind="recorded", license_id="ORIGINAL", provenance="Synthetic bench fixture",
                  sha256=hashlib.sha256(data).hexdigest(), verified=True, cleared=True)
    door = AcousticBarrier("glass_door", lambda f: min(1., max(0., (f - 11) / 6)))
    cues = [SoundCue("chime", 12, SOURCE, fixture, barrier=door, priority=priority,
                     contact_offset_samples=offset, credit=credit),
            SoundCue("key", 48, SOURCE, "brass_metal", gain_db=-2)]
    section = arc.ArcSection("held", 6, ((0., 5.8, 48, 80),), ((1., 4., 67, 65),))
    score = arc.EmotionalArc((section,), breaths=(arc.BreathWindow(3., 3.2, 6., cue="existing"),))
    return render_scene_mix([SHOP, HALL], cues, 96, fps="24000/1001", music_arc=score,
                            export_dir=export_dir)


def test_export():
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        output = directory / "print"
        mix = _scene(directory, True, output)
        control = _scene(directory, False)
        n = 96 * 2002
        stems = mix["stems"]
        assert set(stems) == {"Foley", "Space", "Music", "MusicSpace", "Ambience"}
        assert mix["master"].shape == (n, 2) and np.isfinite(mix["master"]).all()
        error = np.max(abs(sum(stems.values()) - mix["master"]))
        assert error < 1e-12
        window = slice(12 * 2002, 12 * 2002 + RATE // 4)
        for name in ("Music", "MusicSpace"):
            ducked = stems[name]
            plain = control["stems"][name]
            assert not np.any(ducked[-1])
            drop = _db_ratio(plain[window], ducked[window])
            assert drop >= 10, drop
            outside = slice(2 * RATE, 3 * RATE)
            assert abs(drop + _db_ratio(ducked[outside], plain[outside]) - 16) < 1e-8
        print(f"PASS priority  music drop={drop:.2f} dB  gain-matched drop=16.00 dB")

        # A single uninterrupted render is the control for both the bed's
        # random phase and its transition at the fractional-rate cut.
        zones = [foley_lib.AmbienceZone(s.ambience_zone, s.start_frame, .6) for s in (SHOP, HALL)]
        bed = foley_lib.render_ambience_bed(n / RATE, zones, fps="24000/1001")
        assert np.max(abs(stems["Ambience"] - bed * mix["master_gain"])) < 1e-12
        manifest = json.loads((output / "mix_manifest.json").read_text(encoding="utf-8"))
        chime, key = manifest["events"]
        assert chime["anchor_sample"] == 12 * 2002 and chime["placed_start_sample"] == 12 * 2002 - 713
        assert chime["barrier"]["first_frame"] == 11 and chime["barrier"]["frame_openness"][0] == 0.
        assert chime["credit"]["sha256"] == hashlib.sha256((directory / "fixture.wav").read_bytes()).hexdigest()
        assert foley_lib.recorded_credit(chime["credit"]) == chime["credit"]
        assert key["shot_id"] == "hall" and key["source_kind"] == "temp_sketch"
        assert len(manifest["music"]["ducking_triggers"]) == 2
        assert set(manifest["files"]) == {name + ".wav" for name in (*stems, "master")}
        decoded = {}
        for filename, digest in manifest["files"].items():
            path = output / filename
            with wave.open(str(path), "rb") as wav:
                assert (wav.getnframes(), wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (
                    n, 2, 3, RATE)
            data = path.read_bytes()
            assert hashlib.sha256(data).hexdigest() == digest
            decoded[path.stem] = foley_lib.decode_wav(data)
        master = decoded.pop("master")
        residual = np.max(abs(sum(decoded.values()) - master))
        assert residual == manifest["disk_stem_sum_max_error"] < 5e-7
        loudness = _meter(master)
        tp = mixer.true_peak_dbtp(master)
        clips = np.count_nonzero((master >= 1 - 2**-23) | (master <= -1))
        assert -19.5 <= loudness <= -16.5 and abs(loudness - manifest["integrated_lufs"]) < .02
        assert tp <= -3. and clips == manifest["clipped_samples"] == 0
        print(f"PASS export  samples={n}  LUFS={loudness:.3f}  dBTP={tp:.3f}  clips={clips}"
              f"  float error={error:.2e}  PCM24 error={residual:.9g}  SHA-256={len(decoded)+1}/6")


def test_invalid():
    door = AcousticBarrier("wood_door", lambda f: 1.)
    x = np.ones(16)
    short = replace(SHOP, end_frame=2)

    with TemporaryDirectory() as tmp:
        wav_path = Path(tmp) / "take.wav"
        foley_lib.write_pcm24(wav_path, x * .25)
        wav_bytes = wav_path.read_bytes()
        credit = dict(source_kind="recorded", license_id="CC0", provenance="Fixture",
                      sha256=hashlib.sha256(wav_bytes).hexdigest(), verified=True, cleared=True)
        # Positive check: raw WAV bytes with matching SHA-256 also bind cleanly.
        res_bytes = render_scene_mix([short], [SoundCue("ok", 0, SOURCE, wav_bytes, credit=credit)], 2)
        assert res_bytes["events"][0]["source_kind"] == "recorded"

        def scene(source=SOURCE, take=x, **kwargs):
            render_scene_mix([short], [SoundCue("bad", 0, source, take, **kwargs)], 2)

        cases = [
            lambda: render_scene_mix([SHOP, replace(HALL, start_frame=49)], [], 96),
            lambda: render_scene_mix([SHOP, replace(HALL, start_frame=47)], [], 96),
            lambda: render_scene_mix([short], [], 2, fps=0),
            lambda: render_scene_mix([short], [], 2, rate=-1),
            lambda: render_scene_mix([short], [SoundCue(123, 0, SOURCE, x)], 2),
            lambda: scene((8., 2., 1.5)),
            lambda: scene(contact_offset_samples=len(x)),
            lambda: scene(barrier=AcousticBarrier("glass_door", lambda f: 1.01)),
            lambda: scene(barrier=AcousticBarrier("stone_wall", lambda f: float("nan"))),
            lambda: AcousticBarrier("plastic", lambda f: 0.),
            lambda: AcousticBarrier("wood_door", None),
            lambda: AcousticBarrier("wood_door", lambda f: 1., closed_loss_db=-1),
            lambda: apply_barrier_occlusion(x, -.1, door),
            lambda: apply_barrier_occlusion(x, np.ones(15), door),
            lambda: apply_barrier_occlusion(x, 1., AcousticBarrier("glass_door", lambda f: 0., closed_lpf_hz=24000)),
            # Unbound in-memory array claiming recorded credit must fail closed.
            lambda: scene(take=x, credit=credit),
            # Mismatched SHA-256 on WAV bytes or Path must fail closed.
            lambda: scene(take=wav_bytes, credit=dict(credit, sha256="0" * 64)),
            lambda: scene(take=wav_path, credit=dict(credit, sha256="b" * 64)),
        ]
        for flag in ("cleared", "verified"):
            cases.append(lambda key=flag: scene(take=wav_bytes, credit={k: v for k, v in credit.items() if k != key}))
            cases.append(lambda key=flag: scene(take=wav_bytes, credit=dict(credit, **{key: False})))
        for case in cases:
            try:
                case()
            except ValueError:
                continue
            raise AssertionError(f"Accepted invalid case on line {case.__code__.co_firstlineno}")
        print(f"PASS validation  rejected={len(cases)}/{len(cases)} including unbound/mismatched recorded digests")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True)
    parser.parse_args()
    for test in (test_barrier, test_door_sync, test_rooms, test_timing, test_edges, test_export, test_invalid):
        test()
