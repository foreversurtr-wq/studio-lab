"""Last Warm Light • 24 s / 48 kHz / stereo PCM24.

Run with --recorded-dir DIR for a partial recorded_manifest.json mapping
footstep, glass_slide, door_chime, can_clink or tag to cleared WAVs. Each row
requires file, sha256, provenance, license_id, cleared:true, verified:true and the internal
contact_offset_samples. Only missing cues use the procedural performance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / ".work/konbini/sound"
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT / "collections" / sub) for sub in ("audio", "music")]
import arc
import foley
from foley import RATE, TAU, event_sample, smooth_ramp
import foley_lib as lib
import mixer

SECONDS = 24
SAMPLES = SECONDS * RATE
JCUT = lib.plan_jcut_reveal(288, lead_s=1.5)
BELL = JCUT["start_sample"] // event_sample(1)
CUES = {"footstep", "glass_slide", "door_chime", "can_clink", "tag"}


def score():
    # The door answers the open fifth. Repeat its descending third one
    # octave lower over the can. Leave just the rain in the last two beats.
    return arc.EmotionalArc(sections=(
        arc.ArcSection("After midnight", 8,
                       bass_pad=((.5, 5., 38, 45), (3., 4., 45, 36)),
                       texture=((4.5, 1.5, 76, 29),), levels_db=(-10., -12., -13.)),
        arc.ArcSection("Through glass", 8,
                       bass_pad=((0., 3.5, 43, 43), (.5, 3., 50, 34), (4., 3.5, 45, 46)),
                       melody=((.5, 1., 64, 45), (2., 1.5, 62, 46)),
                       texture=((3.5, .75, 76, 35), (5., 1., 81, 32)),
                       levels_db=(-9., -9., -11.)),
        arc.ArcSection("Warm hands", 8,
                       bass_pad=((0., 3.5, 47, 47), (.25, 3., 54, 39), (.75, 2.5, 62, 37),
                                 (4., 3.5, 43, 46), (4.25, 3., 50, 41), (4.75, 2.75, 59, 38)),
                       melody=((0., 1.25, 69, 58), (1.5, 1.5, 66, 57), (2.5, 1., 64, 48),
                               (4.5, 1.25, 62, 54), (6., 1.5, 69, 54)),
                       texture=((2., 1., 81, 35), (6.5, .75, 78, 34)),
                       levels_db=(-11., -9., -13.)),
        arc.ArcSection("One window", 8,
                       bass_pad=((0., 4.75, 38, 45), (.5, 3.5, 45, 37)),
                       melody=((0., 1., 66, 48), (2., 1.75, 64, 41)),
                       levels_db=(-10., -10., -14.)),
    ), breaths=(arc.BreathWindow(BELL / 24 - .12, BELL / 24 + .94,
                                depth_db=20., fade_s=.32, cue="Chime"),))


def ambience():
    # Perspective changes are *centered* on a zone marker. The first
    # crossfade runs from the bell to the cut with one continuous motor phase.
    bed = lib.render_ambience_bed(SECONDS, (
        lib.AmbienceZone("street_rain_exterior", 0),
        lib.AmbienceZone("glass_muffled_konbini_interior", (BELL + 288) // 2, 1.5),
        lib.AmbienceZone("street_rain_exterior", 432, .8),
    ), seed=6515)
    rng = np.random.default_rng(6516)
    t = np.arange(SAMPLES) / RATE
    outside = 1 - smooth_ramp((t - JCUT["start_sample"] / RATE) / 1.5) + smooth_ramp((t - 17.6) / .8)
    street = foley.pan_buffer(SECONDS)
    # Different sized awning drips. A short impact and a rising bubble tone
    # share the attack. Their density stays independent of the picture cuts.
    dt = np.arange(round(.055 * RATE)) / RATE
    for i in rng.integers(0, SAMPLES - len(dt), size=1750):
        freq = rng.uniform(470, 3100)
        hit = rng.normal(size=len(dt)) * np.exp(-dt / .0019)
        bubble = np.sin(TAU * freq * dt * (1 + 8 * dt)) * np.exp(-dt / .006)
        drop = (.35 * hit + bubble) * smooth_ramp(dt / .0004) * smooth_ramp((dt[-1] - dt) / .004)
        foley.place_take(street, i, drop, gain=.003 + .022 * rng.random() ** 5, pan=rng.uniform(-1, 1))
    # The camera walks through the wash left behind by passing tyres.
    for at, speed, gain in ((2.2, 1., .86), (21.3, -.58, .42)):
        d = speed * (t - at)
        wash = .008 * foley.band_noise(SAMPLES, 48, 295, RATE, rng)
        wash += .004 * foley.band_noise(SAMPLES, 300, 2350, RATE, rng)
        foley.place_take(street, 0, wash / (1 + d * d), gain=gain, pan=.88 * np.tanh(d))
    recede = 1 - .34 * smooth_ramp((t - 18.5) / 4.7)
    return 1.95 * (bed + street * outside[:, None]) * recede[:, None]


def door_chime():
    # A5, F#5 at a half-beat interval, slightly split upper partials.
    t = np.arange(round(2.2 * RATE)) / RATE
    tone = np.zeros_like(t)
    for start, hz, decay in ((0., 880., .27), (.375, 739.989, .45)):
        dt = np.maximum(0., t - start)
        phase = TAU * hz * dt
        voice = np.sin(phase) + .17 * np.sin(2.004 * phase) * np.exp(-dt / .2)
        voice += .07 * np.sin(3.12 * phase) * np.exp(-dt / .056)
        tone += voice * smooth_ramp(dt / .008) * np.exp(-dt / decay)
    return tone * smooth_ramp((t[-1] - t) / .18)


def contact(cue, seed):
    strike = lib.materialize_contact
    if cue == "door_chime":
        return door_chime()
    if cue == "glass_slide":
        rail = foley.shutter_slide(1.1, seed=seed) * .48
        for at, force in ((0, .16), (event_sample(20), .21)):
            ring = strike("glass", force, duration_s=.25, seed=seed + at)
            rail[at:at + len(ring)] += ring
        return rail
    if cue == "tag":
        return strike("paper_peel", .23, seed=seed)
    if cue == "can_clink":
        rim = strike("brass_metal", .58, seed=seed)
        t = np.arange(len(rim)) / RATE
        cavity = np.sin(TAU * 826 * t) + .55 * np.sin(TAU * 1292 * t)
        return .55 * rim + .22 * cavity * np.exp(-t / .042) * smooth_ramp(t / .0006)
    heel = strike("wet_pavement", .68, seed=seed)
    toe = strike("wet_pavement", .42, seed=seed + 100)
    dt = round(RATE * (.089 + .005 * (seed % 4)))
    heel[dt:] += toe[:-dt]
    t = np.arange(len(heel)) / RATE
    body = np.sin(TAU * (92 * t + .6 * (1 - np.exp(-30 * t))))
    return heel + .24 * body * np.exp(-t / .042) * smooth_ramp(t / .004)


def recordings(directory):
    if directory is None:
        return {}
    rows = json.loads((directory / "recorded_manifest.json").read_text(encoding="utf-8"))
    if not isinstance(rows, dict) or not rows or rows.keys() - CUES:
        raise ValueError(f"Expected a nonempty subset of {sorted(CUES)}")
    takes = {}
    for cue, row in rows.items():
        if not isinstance(row, dict) or row.get("cleared") is not True:
            raise ValueError(f"{cue} requires explicit clearance")
        signal, credit = lib.load_recorded(directory, row)
        takes[cue] = signal, dict(credit, cleared=True)
    return takes


def performance(takes):
    dry, chime = foley.pan_buffer(SECONDS), foley.pan_buffer(SECONDS)
    events = []

    def play(cue, frame, level, pan, seed):
        if cue in takes:
            sig, source = takes[cue]
            meta = {}
        else:
            sig = contact(cue, seed)
            source = dict(source_kind="temp_sketch", provenance=f"Procedural {cue} • seed {seed}")
            meta = dict(seed=seed, generator_version=foley.SKETCH_VERSION)
        offset = source.get("contact_offset_samples", 0)
        # Preserve pre-roll. Recorded stereo retains its original stereo image.
        scale = level * (.72 if sig.ndim == 2 else 1.) / np.max(np.abs(sig))
        bell = cue == "door_chime"
        anchor = JCUT["start_sample"] if bell else event_sample(frame)
        name = f"step_{frame}" if cue == "footstep" else cue
        row = foley.place_take(chime if bell else dry, anchor, sig, offset, gain=scale,
                               pan=pan, event_id=name, anchor_name=cue,
                               source_kind=source["source_kind"], **meta)
        row.update(source)
        events.append(dict(row, frame=frame, cue=cue, pan=pan if sig.ndim == 1 else None))

    for i, frame in enumerate((32, 49, 67, 86, 106, 129)):
        play("footstep", frame, .058 + .006 * i, -.4 + .065 * i, 7010 + i)
    play("glass_slide", 248, .045, .24, 7111)
    play("door_chime", BELL, .079, .11, 7112)
    play("can_clink", 355, .112, -.08, 7113)
    play("tag", 383, .047, .28, 7114)
    return dry, chime, events


def render(stage, takes):
    music = arc.render_arc_stems(score(), stage / "score")
    if [s["start_sample"] for s in music["sections"]] != [event_sample(f) for f in range(0, 576, 144)]:
        raise ValueError("Score sections missed picture cuts")
    dry, bell, events = performance(takes)
    mix = mixer.mix_session(
        stems={"Ambience": ambience(), "Music": music["combined"], "Foley": dry, "Chime": bell},
        send_gains={"Foley": .23, "Chime": .38},
        ir=mixer.room_ir(duration_s=1.45, rt60_mid=.56, rt60_low=.78, predelay_ms=12., seed=7311),
        eq_chain=[dict(stem="Ambience", kind="highshelf", fc_hz=3400, gain_db=-4.5)],
        fade_in_s=.17, fade_out_s=.72, events=events,
        anchor_meta={"jcut": JCUT, "sections": music["sections"], "breath": music["ducking_triggers"]})
    # One linear trim applied to all returns and stems. Never clip a recording
    # or move its contact to fit a compressor's lookahead.
    master = stage / "master.wav"
    lib.write_pcm24(master, mix["master"])
    ref = mixer.measure_loudness(master)
    ceiling = max(ref["true_peak_dbtp"], mix["master_true_peak_dbtp"])
    gain_db = min(-18 - ref["integrated_lufs"], -2.6 - ceiling)
    gain = 10 ** (gain_db / 20)
    lib.write_pcm24(master, mix["master"] * gain)
    with wave.open(str(master), "rb") as wav:
        if wav.getparams()[:4] != (2, 3, RATE, SAMPLES):
            raise ValueError("Expected 24 s stereo 48 kHz PCM24")
    pcm = lib.decode_wav(master.read_bytes())
    levels = mixer.measure_loudness(master)
    peak = mixer.true_peak_dbtp(pcm)
    clipped = int(np.count_nonzero(np.abs(pcm) >= 1 - 2**-23))
    if not (-19.5 <= levels["integrated_lufs"] <= -16.5 and levels["true_peak_dbtp"] <= -2
            and peak <= -2 and not clipped):
        raise ValueError(f"Master exceeds delivery limits {levels}, {peak} dBTP, {clipped} clipped")

    residual = -pcm
    for name, audio in mix["stems"].items():
        path = stage / (name + ".wav")
        lib.write_pcm24(path, audio * gain)
        residual += lib.decode_wav(path.read_bytes())
        stats = mix["stem_stats"][name]
        for key in ("peak_dbfs", "rms_dbfs"):
            stats[key] += gain_db
    err = float(np.max(np.abs(residual)))
    if err > 4e-7:
        raise ValueError(f"Stem sum differs from master by {err}")

    report = {k: mix[k] for k in ("rate", "events", "send_gains", "ir_meta", "eq_chain",
                                  "anchor_meta", "stem_stats")}
    sources = {e["event_id"]: {k: e[k] for k in ("source_kind", "provenance", "license_id",
                                                 "sha256", "contact_offset_samples", "file") if k in e}
               for e in events}
    sources.update(Ambience=dict(source_kind="temp_sketch", provenance="Rain, traffic and hum 6515/6516"),
                   Music=dict(source_kind="temp_sketch", provenance="Original 80 BPM synth score"),
                   Space=dict(source_kind="temp_sketch", provenance="Synthetic shop IR 7311 on sends"))
    report.update(samples=len(pcm), duration_s=len(pcm) / RATE, ebur128=levels, master_true_peak_dbtp=peak,
                  clipped_samples=clipped, trim_db=gain_db, disk_stem_sum_max_error=err, sources=sources,
                  files={str(p.relative_to(stage)): hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in sorted(stage.rglob("*")) if p.is_file()})
    (stage / "mix_manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2,
                                                       allow_nan=False) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recorded-dir", type=Path)
    args = parser.parse_args()
    takes = recordings(args.recorded_dir)
    OUT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=OUT) as tmp:
        stage = Path(tmp)
        report = render(stage, takes)
        if takes:
            inputs = {(args.recorded_dir / credit["file"]).resolve() for _, credit in takes.values()}
            if inputs & {(OUT / name).resolve() for name in report["files"]}:
                raise ValueError("A recorded input is also a mix output")
        for name in [*report["files"], "mix_manifest.json"]:
            (OUT / name).parent.mkdir(exist_ok=True)
            (stage / name).replace(OUT / name)
    print(json.dumps({key: report[key] for key in ("samples", "ebur128", "master_true_peak_dbtp",
                                                 "clipped_samples", "disk_stem_sum_max_error")}))


if __name__ == "__main__":
    main()
