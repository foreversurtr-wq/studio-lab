"""Run with --test. All recorded-take fixtures and exports live in temporary directories."""
from __future__ import annotations

import argparse
from dataclasses import replace
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import wave

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent / "music"), str(HERE.parent), str(ROOT)]

import arc
import foley
import foley_lib as lib
import mixer
from assets import rights
from samples.key.source import assemble, sound

R = foley.RATE


def check(ok, detail):
    if not ok:
        raise AssertionError(detail)


def rejects(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError(f"{fn.__name__} accepted an invalid input")


def db(power):
    return float(10 * np.log10(max(float(power), 1e-30)))


def rms_db(x):
    return db(np.mean(x * x))


def centroid(x):
    magnitude = np.abs(np.fft.rfft(x))
    hz = np.fft.rfftfreq(len(x), 1 / R)
    return float((hz * magnitude).sum() / magnitude.sum())


def band_db(x, lo, hi, *, relative=False):
    power = abs(np.fft.rfft(x, axis=0) / len(x)) ** 2
    hz = np.fft.rfftfreq(len(x), 1 / R)
    return db(power[(lo <= hz) & (hz < hi)].sum()) - (db(power.sum()) if relative else 0.)


def test_materials():
    # Exact copy of v0.1 brass-on-wood placement sketch (_temp_key_contact(metallic=True) at 89d2db5)
    # as well as its pure wood-counter sub-component.
    dur = 0.28
    t = np.arange(round(dur * R)) / R
    rng = np.random.default_rng(6201)
    wood = (.65 * np.sin(foley.TAU * 185 * t) * np.exp(-t / .016)
            + .35 * np.sin(foley.TAU * 410 * t + .4) * np.exp(-t / .010))
    brass = (.52 * np.sin(foley.TAU * 2340 * t) * np.exp(-t / .042)
             + .44 * np.sin(foley.TAU * 4180 * t + .7) * np.exp(-t / .028)
             + .26 * np.sin(foley.TAU * 6890 * t + 1.1) * np.exp(-t / .015))
    old_full = (0.55 * wood + 0.65 * brass
                + 0.20 * foley.band_noise(len(t), 1400.0, 7200.0, R, rng) * np.exp(-t / 0.004))
    env = foley.smooth_ramp(t / .0005) * foley.smooth_ramp((dur - t) / .025)
    wood *= env
    old_full *= env
    old_full = old_full / max(float(np.max(np.abs(old_full))), 1e-9) * 0.55
    key = sound._temp_key_contact()
    old_full_hz = centroid(old_full)
    old_wood_hz = centroid(wood)
    key_hz = centroid(key)
    # Compare honestly against the full v0.1 placement sound: glass-over-oak is brighter
    # (~1.16x centroid) and carries substantially stronger 1.8-4.8 kHz glass modal sustain.
    check(key_hz > old_full_hz * 1.10, (key_hz, old_full_hz))
    check(key_hz / old_wood_hz >= 2, (key_hz, old_wood_hz))
    ring = key[round(.04 * R):round(.14 * R)]
    old_ring = old_full[round(.04 * R):round(.14 * R)]
    check(band_db(ring, 1800, 4800) - band_db(old_ring, 1800, 4800) > 6.0, "Missing glass ring gain over v0.1")
    # Check the backing and modal sustain independently of broadband click energy.
    check(band_db(key, 140, 280, relative=True) > -20, "Missing oak backing")
    for hz in (1876, 2963, 3787, 4741):
        check(band_db(ring, hz - 30, hz + 30) - band_db(ring, hz + 80, hz + 140) > 10, hz)
    order = ("wood", "wet_pavement", "ceramic", "glass_over_wood", "glass", "paper_peel", "brass_metal")
    centers, decays, sweep = {}, {}, {}
    for material in order:
        hits = [lib.materialize_contact(material, force) for force in (.2, .4, .7, .9)]
        levels = [rms_db(x) for x in hits]
        freqs = [centroid(x) for x in hits]
        check(min(np.diff(levels)) > 0 and min(np.diff(freqs)) > 0, (material, levels, freqs))
        centers[material] = freqs[2]
        energy = np.cumsum(hits[2] ** 2)
        decays[material] = float(np.searchsorted(energy, .9 * energy[-1]) * 1000 / R)
        sweep[material] = dict(rms_dbfs=levels, centroid_hz=freqs)
    check(min(np.diff(list(centers.values()))) > 100, centers)
    check(decays["wood"] < decays["ceramic"] < decays["glass_over_wood"] < decays["glass"], decays)
    for bad in (.049, 1.01):
        rejects(lib.materialize_contact, "wood", bad)
    x = lib.materialize_contact("glass_over_wood")
    distance = []
    for d in (.5, 2, 6, 15):
        view = lib.apply_distance_space(x, d)
        direct = view["direct"]
        distance.append([rms_db(direct), band_db(direct, 4000, 24000, relative=True),
                         rms_db(view["send"]) - rms_db(direct)])
    check(np.all(np.diff(distance, axis=0) * [-1, -1, 1] > 0), distance)
    check(distance[0][0] - distance[-1][0] >= 20 * np.log10(15 / .5), distance)
    check(distance[0][1] - distance[-1][1] > .25, distance)
    for bad in (.19, 41):
        rejects(lib.apply_distance_space, x, bad)
    return dict(old_full_hz=old_full_hz, old_wood_hz=old_wood_hz, key_hz=key_hz,
                key_full_ratio=key_hz / old_full_hz, key_wood_ratio=key_hz / old_wood_hz,
                centroid_hz=centers, energy90_ms=decays, force_sweep=sweep,
                distance_direct_hf_send_db=distance)


def test_layers():
    marker = np.zeros(720)
    marker[37] = .125
    layers = [
        lib.LayerSpec("approach", marker, -45, 37, -6, -.5),
        lib.LayerSpec("strike", marker, 0, 37),
        lib.LayerSpec("settle", marker, 65, 37, -9, .5),
        lib.LayerSpec("plate", lib.materialize_contact("wood", .4), gain_db=-9),
    ]
    event = lib.compose_layered_event(layers, 28)
    check(np.array_equal(event["mixed"], sum(event["layers"].values())), "Layer sum")
    check(np.max(abs(event["send"] - .16 * event["mixed"])) < 1e-14, "Layer sends")
    peaks = []
    for name in ("approach", "strike", "settle"):
        track = foley.pan_buffer(2)
        foley.place_take(track, event["anchor_sample"], event["layers"][name], event["contact_offset_samples"])
        peaks.append(int(abs(track[:, 0]).argmax()))
    check(peaks == [56000 - 2160, 56000, 56000 + 3120], peaks)
    return peaks


def test_ambience():
    exterior = lib.AmbienceZone("street_rain_exterior", 0)
    inside = lib.AmbienceZone("glass_muffled_konbini_interior", 72)
    x = lib.render_ambience_bed(6, [exterior, inside])
    control = lib.render_ambience_bed(6, [exterior, replace(exterior, start_frame=36), inside])
    check(np.array_equal(x, control), "An unchanged picture cut restarted the bed")
    step = float(abs(np.diff(x, axis=0)).max())
    outside, interior = x[R:2 * R], x[4 * R:5 * R]
    loss = band_db(outside, 4000, 16000) - band_db(interior, 4000, 16000)
    rises = [band_db(interior, h - 1, h + 2) - band_db(outside, h - 1, h + 2) for h in (60, 120)]
    check(step < .02 and loss >= 6 and min(rises) > 6, (step, loss, rises))
    check(abs(x.mean(axis=0)).max() < 1e-5, "DC offset")
    check(not np.array_equal(x[:, 0], x[:, 1]), "Dual mono ambience")
    cue = lib.plan_jcut_reveal(72)
    check((cue["start_sample"], cue["lead_samples"], cue["lead_frames"]) == (72000, 72000, 36), cue)
    frac = lib.plan_jcut_reveal(127, 1.13, fps="30000/1001")
    check(frac["start_sample"] == round((Fraction(127 * 1001, 30000) - Fraction(113, 100)) * R)
          and frac["start_sample"] + frac["lead_samples"] == frac["cut_sample"], frac)
    return dict(max_step=step, hf_loss_db=loss, hum_rise_db=rises, jcut=cue)


def test_arc(folder):
    windows = (arc.BreathWindow(10.25, 10.85, 18., cue="Door"),
               arc.BreathWindow(20.25, 20.55, cue="Steam"))
    base = arc.EmotionalArc()
    control = arc.render_arc_stems(base)["combined"]
    result = arc.render_arc_stems(replace(base, breaths=windows), folder)
    x = result["combined"]
    check(x.shape == (24 * R, 2) and x.dtype == np.float64, x.shape)
    check(set(result["stems"]) == {"Bass/Pad", "Motif", "Texture", "Space"}, "Missing stems")
    for name, path in result["files"].items():
        decoded = lib.decode_wav((folder / path).read_bytes())
        check(np.max(abs(decoded - result["stems"][name])) <= .501 / 8388608, name)
        check(rms_db(decoded) > -75, name)
    midi = (folder / "Arc.mid").read_bytes()
    check(midi.startswith(b"MThd") and midi.count(b"MTrk") == 5 and b"Expression" in midi, "MIDI")
    levels = {s["name"]: rms_db(x[s["start_sample"]:s["end_sample"]]) for s in result["sections"]}
    lift = levels["warm_bloom"] - levels["sparse_rain"]
    check(lift >= 4 and levels["open_resolve"] < levels["warm_bloom"], levels)
    cue = slice(round(10.25 * R), round(10.85 * R))
    drop = rms_db(control[cue]) - rms_db(x[cue])
    check(drop >= 12 and rms_db(control[cue]) > -50, drop)
    silent = slice(round(20.25 * R), round(20.55 * R))
    check(rms_db(control[silent]) > -60 and all(not np.any(v[silent]) for v in result["stems"].values()),
          "Breath leaked a dry voice or room tail")
    check(np.array_equal(x[:9 * R], control[:9 * R]), "Automation changed earlier shots")
    trigger = json.loads((folder / "automation.json").read_text(encoding="utf-8"))["ducking_triggers"][0]
    check((trigger["start_sample"], trigger["end_sample"]) == (cue.start, cue.stop), trigger)
    sidechain = mixer.mix_session({"Music": control[cue], "Door": np.full_like(control[cue], .12)},
                                  sidechain=trigger["sidechain"])
    check(rms_db(sidechain["stems"]["Music"]) < rms_db(control[cue]) - 3, "Inactive sidechain")
    muted = arc.ArcSection("solo", 2, melody=((0., 1., 69, 70),), levels_db=(0., -120., 0.))
    solo = arc.render_arc_stems(arc.EmotionalArc(sections=(muted,)))
    check(rms_db(solo["stems"]["Space"]) < -120, "Muted voice leaked into the room")
    return dict(section_rms_dbfs=levels, bloom_lift_db=lift, breath_drop_db=drop,
                silent_samples=silent.stop - silent.start)


def fixture(root, name, signal, offset, width=3):
    path = root / (name + ".wav")
    if width == 2:
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, R, 0, "NONE", ""))
            wav.writeframes(np.rint(signal * 32768).astype("<i2").tobytes())
    else:
        lib.write_pcm24(path, signal)
    return dict(file=path.name, contact_offset_samples=offset,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(), license_id="original",
                cleared=True, verified=True,
                provenance="Studio Lab generated WAV alignment fixture " + name)


def test_catalog(root, take):
    path = root / "catalog.json"
    row = dict(take, asset_id="one", material="glass_over_wood", action="placement",
               velocity_layer=.6, rms_dbfs=rms_db(lib.decode_wav((root / take["file"]).read_bytes())),
               cleared=True, license_id="CC0-1.0")
    path.write_text(json.dumps({"assets": [row]}), encoding="utf-8")
    selected = lib.FoleyCatalog.load(path).select("glass_over_wood", "placement", .7)
    check(selected.sha256 == take["sha256"] and selected.signal.argmax() == 1440, selected)
    placed = lib.compose_layered_event([lib.LayerSpec("key", selected)], 28)
    event = placed["events"][0]
    check(placed["placed_start_sample"] == 54560 and event["contact_offset_samples"] == 1440
          and event["source_kind"] == "recorded" and event["sha256"] == take["sha256"], event)
    card = rights.AssetCard("one", "Tick", "Studio Lab", "", "", "test", "WAV", "fixture",
                            "2026-12-19", "CC0-1.0", "https://creativecommons.org/publicdomain/zero/1.0/",
                            "Test", "None", True, take["sha256"], rights.DeliverableClearance(public_film="yes"))
    check(len(lib.FoleyCatalog.load(path, cards={"one": card}).assets) == 1, "Card bridge")
    rejects(lib.FoleyCatalog.load, path, cards={"one": replace(card, clearance=rights.DeliverableClearance())})
    rejects(lib.FoleyCatalog.load, path, cards={"one": replace(card, sha256="a" * 64)})
    for key, bad in (("license_id", "CC-BY-NC-4.0"), ("cleared", False), ("verified", False),
                     ("cleared", None), ("verified", None),
                     ("sha256", None), ("sha256", "a" * 64), ("provenance", "  "),
                     ("contact_offset_samples", 999999), ("contact_offset_samples", 1.25),
                     ("file", "../outside.wav")):
        bad_row = dict(row)
        if bad is None and key in ("cleared", "verified"):
            bad_row.pop(key, None)
        else:
            bad_row[key] = bad
        path.write_text(json.dumps({"assets": [bad_row]}), encoding="utf-8")
        rejects(lib.FoleyCatalog.load, path)
    # Omitting cleared/verified in JSON still passes ONLY when backed by a cleared AssetCard.
    no_flags = {k: v for k, v in row.items() if k not in ("cleared", "verified")}
    path.write_text(json.dumps({"assets": [no_flags]}), encoding="utf-8")
    rejects(lib.FoleyCatalog.load, path)
    check(len(lib.FoleyCatalog.load(path, cards={"one": card}).assets) == 1, "Card clearance bridge")


def test_key(root):
    n = 7200
    signal = np.zeros(n)
    signal[[13, 1439, 1440, 1441, 2251]] = [-.025, .12, .76, -.32, .18]
    placement = fixture(root, "strike", signal, 1440)
    test_catalog(root, placement)
    # Exercise the CLI rather than calling the builder with a pre-decoded vector.
    manifest = root / "recorded_manifest.json"
    manifest.write_text(json.dumps({"placement": placement}), encoding="utf-8")
    folder = root / "audio"
    cmd = [sys.executable, "-B", str(ROOT / "samples/key/source/sound.py"), str(folder),
           "--recorded-dir", str(root)]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE)
    wav, receipt = assemble.locked_master(root)
    m = json.loads(receipt.read_text(encoding="utf-8"))
    event = next(e for e in m["events"] if e["event_id"] == "key_place")
    check(event["source_kind"] == "recorded" and all(event[k] == v for k, v in placement.items()), event)
    check(event["placed_start_sample"] == 56000 - 1440, event)
    check(sum(e["source_kind"] == "temp_sketch" for e in m["events"]) == 3, "Partial replacement")
    with wave.open(str(wav), "rb") as stream:
        check(stream.getparams()[:4] == (2, 3, R, 432000), stream.getparams())
    check(m["disk_stem_sum_max_error"] < 5e-7, "PCM24 sum mismatch")
    levels = mixer.measure_loudness(wav)
    check(-19 <= levels["integrated_lufs"] <= -17 and levels["true_peak_dbtp"] <= -3, levels)
    key = lib.decode_wav((folder / "Key.wav").read_bytes())
    expected = foley.event_sample(assemble.ACTION.placement)
    error = int(abs(key[:2 * R, 0]).argmax()) - expected
    check(abs(error) <= 2, error)
    aligned = key[expected - 1440:expected - 1440 + n, 0]
    check(abs(aligned / aligned[1440] - signal / signal[1440]).max() < 1e-6, "Lost take pre-roll")
    for field, value in (("sha256", None), ("license_id", " "), ("provenance", ""),
                         ("source_kind", "unknown"), ("sha256", "xyz"),
                         ("cleared", None), ("verified", None)):
        broken = json.loads(json.dumps(m))
        row = next(e for e in broken["events"] if e["event_id"] == "key_place")
        for item in (row, broken["sources"]["key_place"]):
            if value is None:
                del item[field]
            else:
                item[field] = value
        receipt.write_text(json.dumps(broken), encoding="utf-8")
        rejects(assemble.locked_master, root)
    rejects(assemble.validate_provenance, dict(m, events=[event] * 4))
    rejects(assemble.validate_provenance, dict(m, stems=dict(m["stems"], Room=event)))
    receipt.write_text(json.dumps(m), encoding="utf-8")
    # Both event and ambience substitutions, including stereo and PCM16.
    tick = fixture(root, "tick", signal, 1440, 2)
    room = fixture(root, "bed", foley.room_tone(9.1), 83)
    rows = dict(placement=placement, thread_cut=tick, release=tick, pickup=tick, Room=room, Rain=room)
    manifest.write_text(json.dumps(rows), encoding="utf-8")
    all_takes = sound.render_key_audio(folder, recorded_dir=root)
    assemble.locked_master(root)
    paths = {name: root / (name + ".mp4") for name in assemble.CAMERAS}
    cuts = assemble.edit(paths, wav, (1920, 1080), touch_frame=all_takes["extra"]["touch_frame"])
    for timeline in cuts.values():
        check(timeline.audio_anchors()["touch"]["sample"] == foley.event_sample(assemble.ACTION.release),
              "The recorded release did not follow the action in both edits")
    for row in all_takes["events"]:
        anchor = foley.event_sample(getattr(assemble.ACTION, row["cue"]))
        check(row["source_kind"] == "recorded" and row["anchor_sample"] == anchor, row)
        stem = "Silk" if row["cue"] == "thread_cut" else "Key"
        samples = lib.decode_wav((folder / (stem + ".wav")).read_bytes())
        check(abs(samples[anchor - 100:anchor + 100, 0]).argmax() == 100, row)
    for bed in ("Room", "Rain"):
        row = all_takes["sources"][bed]
        check(row["source_kind"] == "recorded" and row["placed_start_sample"] == -83, row)
    collision = fixture(root, "Key", signal, 1440)
    manifest.write_text(json.dumps({"placement": collision}), encoding="utf-8")
    rejects(sound.render_key_audio, root, recorded_dir=root)
    check(hashlib.sha256((root / "Key.wav").read_bytes()).hexdigest() == collision["sha256"],
          "Recording overwritten")
    manifest.write_text(json.dumps(rows), encoding="utf-8")
    (root / placement["file"]).write_bytes((root / tick["file"]).read_bytes())
    rejects(sound.build_key_audio, recorded_dir=root)
    # Verify the legacy four-sketch layout without accessing a production receipt.
    fallback = sound.render_key_audio(folder)
    fallback["extra"].pop("touch_frame")
    for row in fallback["events"]:
        row.pop("cue")
    receipt.write_text(json.dumps(fallback), encoding="utf-8")
    assemble.locked_master(root)
    fallback["sources"]["Room"]["provenance"] = "  "
    rejects(assemble.validate_provenance, fallback)
    return dict(samples=m["samples"], placement_error_samples=error, partial=levels,
                all_recorded=all_takes["ebur128"], fallback=fallback["ebur128"])


def run_tests():
    with TemporaryDirectory(prefix="studio-v2-sound-") as folder:
        root = Path(folder)
        results = dict(materials=test_materials(), layer_peaks=test_layers(), ambience=test_ambience(),
                       arc=test_arc(root / "music"), key=test_key(root))
        print(json.dumps(results, indent=2, allow_nan=False))
        print("PASS V2 sound, music and Key WAV/credit checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", required=True)
    parser.parse_args()
    run_tests()
