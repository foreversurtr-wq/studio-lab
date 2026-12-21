"""《钥匙》Key — cross-genre 9 s / 24 fps / 48 kHz umbrella-shop acoustic stem builder (R06/R07/R03).

Optional --recorded-dir contains recorded_manifest.json, a partial map of
placement, release, thread_cut, pickup, Room or Rain to e.g.
{"file": "key.wav", "contact_offset_samples": 1440, "sha256": "<64 hex>",
 "license_id": "original", "cleared": true, "verified": true,
 "provenance": "credited recordist and take"}.
Times refer to the contact in the WAV, including sample zero of a bed.
Only omitted cues use temp sketches. Supply one continuous take per bed.
"""
from __future__ import annotations

from pathlib import Path
import argparse
import hashlib
import json
import sys
from tempfile import TemporaryDirectory
from typing import Optional

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
for sub in ("collections/audio", "collections/music", "."):
    p = str(ROOT / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import foley_lib  # noqa: E402
import foley  # noqa: E402
import mixer  # noqa: E402
import motif as motif_mod  # noqa: E402
from samples.key.source.scene import Action  # noqa: E402

TAU = foley.TAU


def _temp_key_contact(rate: int = 48000, seed: int = 6201, metallic: bool = True) -> np.ndarray:
    """Brass on display glass over oak, or the softer fingertip shift."""
    sig = foley_lib.materialize_contact("glass_over_wood", .86 if metallic else .22,
                                       duration_s=.43 if metallic else .19, rate=rate, seed=seed)
    if metallic:
        # The key's own short, bright attack precedes the longer sheet modes.
        t = np.arange(len(sig)) / rate
        sig += (.13 * np.sin(TAU * 6410 * t) + .09 * np.sin(TAU * 8570 * t)) * (
            np.exp(-t / .0026) * foley.smooth_ramp(t / .00012))
    else:
        sig = mixer.apply_biquad(sig, "lowpass", 940, rate)
    return sig / max(float(np.max(np.abs(sig))), 1e-9) * (.55 if metallic else .30)


def _temp_silk_break(rate: int = 48000, seed: int = 6301) -> tuple[np.ndarray, int]:
    """Gentle fibre friction followed by a dry, short break at the bite."""
    dur = 0.24
    n = round(dur * rate)
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float64) / rate
    snap_offset = round(0.072 * rate)  # fibre rustle before contact
    glide_env = foley.smooth_ramp(t / 0.015) * foley.smooth_ramp((0.085 - t) / 0.012)
    glide = foley.band_noise(n, 900.0, 4400.0, rate, rng) * glide_env * 0.16
    snap_t = np.maximum(t - 0.072, 0.0)
    mask = (t >= 0.072).astype(np.float64)
    snap = mask * (
        0.72 * np.sin(TAU * 1690.0 * snap_t) * np.exp(-snap_t / 0.011)
        + 0.54 * np.sin(TAU * 2960.0 * snap_t + 0.5) * np.exp(-snap_t / 0.007)
        + 0.45 * foley.band_noise(n, 3200.0, 11000.0, rate, rng) * np.exp(-snap_t / 0.003)
    ) * foley.smooth_ramp(snap_t / 0.0003)
    sig = (glide + snap) * foley.smooth_ramp((dur - t) / 0.02)
    return sig / max(float(np.max(np.abs(sig))), 1e-9) * 0.58, snap_offset


def _read_recordings(directory, rate):
    if directory is None:
        return {}
    directory = Path(directory)
    rows = json.loads((directory / "recorded_manifest.json").read_text(encoding="utf-8"))
    allowed = {"placement", "release", "thread_cut", "pickup", "Room", "Rain"}
    if not isinstance(rows, dict) or not rows or not rows.keys() <= allowed:
        raise ValueError("Expected a nonempty mapping of known Key cues to recorded WAVs")
    return {name: foley_lib.load_recorded(directory, row, rate) for name, row in rows.items()}


def _sketch(description):
    return dict(source_kind="temp_sketch", provenance=description)


def _place_recorded(track, anchor, take, *, gain, pan=0., event_id, anchor_name, bed=False):
    signal, credit = take
    offset = credit["contact_offset_samples"]
    if not 0 <= anchor < len(track):
        raise ValueError(f"{event_id} contact outside timeline")
    # Keep headroom for overlapping dry stems and their shared return. Do
    # not time-stretch or move the contact to a detected transient peak.
    if bed:
        audible = signal[offset:offset + len(track)]
        rms = np.sqrt(np.mean(audible ** 2))
        if not rms:
            raise ValueError(f"Silent bed after offset for {event_id}")
        gain = min(gain / rms, .035 / np.max(np.abs(audible)))
    else:
        gain *= (.50 if signal.ndim == 1 else .37) / np.max(np.abs(signal))
    row = foley.place_take(track, anchor, signal, offset, gain=gain, pan=pan,
                           event_id=event_id, anchor_name=anchor_name, source_kind="recorded")
    row.update(credit)
    return row


def _ambience(takes, duration_s, rate):
    if not takes.keys() & {"Room", "Rain"}:
        return ({"Room": foley.room_tone(duration_s, rate=rate, seed=6101, exterior_rain=.85)},
                {"Room": _sketch("Seed 6101, synthetic filtered rain and interior room tone.")})
    beds, credits = {}, {}
    for name, level in (("Room", .005), ("Rain", .004)):
        if name in takes:
            beds[name] = foley.pan_buffer(duration_s, rate)
            credits[name] = _place_recorded(beds[name], 0, takes[name], gain=level,
                                            event_id=name, anchor_name="shop_start", bed=True)
        elif name == "Room":
            beds[name] = foley.room_tone(duration_s, rate=rate, seed=6101)
            credits[name] = _sketch("Seed 6101, synthetic interior room tone.")
        else:
            n = round(duration_s * rate)
            rng = np.random.default_rng(6102)
            beds[name] = level * np.column_stack([foley.band_noise(n, 850, 5300, rate, rng)
                                                  for _ in range(2)])
            credits[name] = _sketch("Seed 6102, synthetic filtered rain.")
    return beds, credits


def build_key_audio(
    order: str = "linger",
    snip_frame: Optional[int] = None,
    duration_s: float = 9.0,
    rate: int = 48000,
    fps: str = "24",
    recorded_dir: Optional[Path] = None,
) -> dict:
    action = Action(order)
    if snip_frame is None:
        snip_frame = action.thread_cut
    takes = _read_recordings(recorded_dir, rate)
    touch_frame = action.release if "release" in takes else 70
    anchors = dict(order=order, release_frame=action.release, snip_frame=snip_frame,
                   pickup_frame=action.pickup, touch_frame=touch_frame)

    beds, sources = _ambience(takes, duration_s, rate)
    key_tr = foley.pan_buffer(duration_s, rate)
    silk_tr = foley.pan_buffer(duration_s, rate)
    events = []
    # Keep the original F70 pause sketch separate from the F96 release cue.
    cues = [
        ("placement", action.placement, "key_place", "key_counter_contact", .28, -.16, 6201,
         "Brass strike on glass over oak."),
        ("release", touch_frame, "hand_linger", "hand_release" if "release" in takes else "hand_pause_shift",
         .22, -.12, 6202, "Fingertip shift on the glass."),
        ("pickup", action.pickup, "key_pickup", "key_taken", .30, .22, 6203,
         "Key lift and short glass-backed brass ring."),
        ("thread_cut", snip_frame, "thread_snip", "bite_silk", .32, -.26, 6301,
         "Filtered fibre friction and a damped snap at mouth contact."),
    ]
    for name, frame, event_id, anchor_name, gain, pan, seed, description in cues:
        anchor = foley.event_sample(frame, fps, rate)
        track = silk_tr if name == "thread_cut" else key_tr
        if name in takes:
            row = _place_recorded(track, anchor, takes[name], gain=gain, pan=pan,
                                  event_id=event_id, anchor_name=anchor_name)
            sources[event_id] = takes[name][1]
        else:
            if name == "thread_cut":
                signal, offset = _temp_silk_break(rate, seed)
            else:
                signal, offset = _temp_key_contact(rate, seed, metallic=name != "release"), 0
            row = foley.place_take(track, anchor, signal, offset, gain=gain, pan=pan, event_id=event_id,
                                   anchor_name=anchor_name, source_kind="temp_sketch", seed=seed,
                                   generator_version=foley.SKETCH_VERSION)
            sources[event_id] = _sketch(f"Seed {seed}, {description}")
            row.update(sources[event_id])
        events.append(dict(row, cue=name))

    tmap = motif_mod.TempoMap(((0.0, 80.0),))
    score = motif_mod.Motif(
        {
            "Guqin": [
                (0.5, 2.0, 50, 48),
                (4.0, 2.25, 57, 44),
                (8.5, 1.5, 62, 52),
                (10.0, 2.0, 55, 42),
            ],
            "Air": [(1.0, 10.5, 45, 30)],
        },
        total_beats=12.0,
        melody_voices=("Guqin",),
        lock_type="grid",
        release_window_beats=(0.5, 11.5),
    )
    music_pack = motif_mod.render_motif_stems(
        score,
        tmap,
        duration_s=duration_s,
        rate=rate,
        voice_timbres={"Guqin": "plucked_guqin", "Air": "bowed_string"},
        voice_pans={"Guqin": 0.15, "Air": -0.10},
    )

    ir = mixer.room_ir(duration_s=1.35, rate=rate, rt60_mid=0.46, rt60_low=0.62, predelay_ms=9.0, seed=6401)
    stems = {**beds, "Key": key_tr, "Silk": silk_tr, "Music": music_pack["combined"]}
    sends = {**dict.fromkeys(beds, .08), "Key": 0.42, "Silk": 0.48, "Music": 0.38}
    options = dict(
        stems=stems,
        send_gains=sends,
        rate=rate,
        ir=ir,
        sidechain={"bed": "Music", "key": "Silk", "key_role": "sfx", "threshold": 0.03, "ratio": 4.0, "attack": 10.0, "release": 260.0},
        events=events,
        anchor_meta=anchors,
    )
    gain = 3.52
    if takes:
        # Measure before raising the fader. A long or stereo take may have a
        # very different crest factor. Use one gain for all stems and returns.
        probe = mixer.mix_session(**options)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "probe.wav"
            foley_lib.write_pcm24(path, probe["master"], rate)
            levels = mixer.measure_loudness(path)
        ceiling = max(probe["master_true_peak_dbtp"], levels["true_peak_dbtp"])
        trim_db = min(-18 - levels["integrated_lufs"], -3.15 - ceiling)
        if levels["integrated_lufs"] + trim_db < -19:
            raise ValueError("Recording crest factor exceeds Key loudness/peak budget")
        gain = 10 ** (trim_db / 20)
    mix = mixer.mix_session(master_gain=gain, **options)
    return {"mix": mix, "sources": sources, "music_pack": music_pack, "tempo_map": tmap, "motif": score, **anchors}


def _export(out_dir, mix, master_name, extra):
    """Keep mixer float stems where available. Minimal Python uses PCM24 throughout."""
    try:
        import soundfile  # noqa: F401
    except ImportError:
        out_dir.mkdir(parents=True, exist_ok=True)
        files = {}
        tracks = {**mix["stems"], **mix["neutral_beds"], Path(master_name).stem: mix["master"]}
        summed = np.zeros_like(mix["master"])
        for name, audio in tracks.items():
            path = out_dir / (name + ".wav")
            foley_lib.write_pcm24(path, audio, mix["rate"])
            data = path.read_bytes()
            files[path.name] = hashlib.sha256(data).hexdigest()
            if name not in mix["neutral_beds"]:
                summed += (-1 if path.name == master_name else 1) * foley_lib.decode_wav(data)
        metadata = {key: mix[key] for key in ("rate", "events", "send_gains", "eq_chain", "ir_meta",
                    "sidechain", "anchor_meta", "stem_stats", "master_peak_dbfs", "master_true_peak_dbtp")}
        return dict(metadata, samples=mix["frames"], duration_s=mix["frames"] / mix["rate"],
                    disk_stem_sum_max_error=float(np.max(np.abs(summed))), files=files, extra=extra,
                    ebur128=mixer.measure_loudness(out_dir / master_name), ebur128_encoded_aac={})
    return mixer.export_session(out_dir, mix, master_name=master_name, extra=extra)


def _protect_recordings(out_dir, directory, built):
    """Refuse collisions with original WAVs, including aliases to the same inode."""
    inputs = {Path(directory) / source["file"] for source in built["sources"].values()
              if source["source_kind"] == "recorded"}
    inputs.add(Path(directory) / "recorded_manifest.json")
    names = [*built["mix"]["stems"], *built["mix"]["neutral_beds"], "Key_" + built["order"]]
    outputs = [name + ".wav" for name in names]
    outputs.extend(("mix_manifest.json", "score/Key_80bpm.mid", "score/Key_80bpm_cues.csv"))
    for name in outputs:
        path = out_dir / name
        if path.exists() and any(path.samefile(original) for original in inputs):
            raise ValueError(f"Output {name} would overwrite a recorded input")


def render_key_audio(out_dir: Path, order: str = "linger", snip_frame: Optional[int] = None,
                     recorded_dir: Optional[Path] = None) -> dict:
    built = build_key_audio(order=order, snip_frame=snip_frame, recorded_dir=recorded_dir)
    out_dir = Path(out_dir)
    if recorded_dir is not None:
        _protect_recordings(out_dir, recorded_dir, built)
    extra = dict(project="Key (钥匙)", fps="24", frames=216, music_lock=built["music_pack"]["lock_meta"],
                 **built["mix"]["anchor_meta"])
    manifest = _export(out_dir, built["mix"], f"Key_{order}.wav", extra)
    if not (-19 <= manifest["ebur128"]["integrated_lufs"] <= -17
            and max(manifest["master_true_peak_dbtp"], manifest["ebur128"]["true_peak_dbtp"]) <= -3):
        raise ValueError(f"Key master outside loudness contract: {manifest['ebur128']}")
    descriptions = {
        "Guqin": "Algorithmic plucked-string sketch sequenced at 80 BPM, no recorded instrument.",
        "Air": "Synthesized sustained bowed-string voice on the same tempo map.",
        "Key": "Editorial sum of key_place, hand_linger and key_pickup. See individual event credits.",
        "Music": "Guqin and Air synthesizer voices with sidechain gain from Silk.",
        "Space": "Seed 6401, synthetic short shop impulse response applied to dry sends.",
        manifest["sidechain"]["neutral_bed_name"]: "Unducked Guqin and Air reference mix.",
        "Key_" + order: "PCM24 editorial mix of credited dry stems and synthetic shop return.",
    }
    sources = {k: _sketch(v) for k, v in descriptions.items()}
    sources.update(built["sources"])
    sources["Silk"] = sources["thread_snip"]
    key_events = [sources[k] for k in ("key_place", "hand_linger", "key_pickup")]
    if all(ev.get("source_kind") == "recorded" for ev in key_events):
        primary = key_events[0]
        sources["Key"] = dict(
            source_kind="recorded",
            cleared=True,
            verified=True,
            provenance="Editorial sum of recorded key takes: " + "; ".join(ev["provenance"] for ev in key_events),
            license_id=primary["license_id"],
            sha256=primary["sha256"],
        )
    for name, stats in manifest["stem_stats"].items():
        stats.update(sources[name])
    manifest["sources"] = sources
    manifest["stems"] = {Path(k).stem:sources[Path(k).stem] for k in manifest["files"]}
    (out_dir/"mix_manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n", encoding="utf-8")
    built["motif"].export_score(out_dir / "score", built["tempo_map"], name="Key_80bpm", fps="24", rate=48000)
    return manifest


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--order", choices=("linger", "take_first"), default="linger")
    p.add_argument("--snip-frame", type=int, help="Override the action's thread cut for a sound study")
    p.add_argument("--recorded-dir", type=Path, help="Directory containing recorded_manifest.json and WAVs")
    args = p.parse_args()
    m = render_key_audio(args.output, order=args.order, snip_frame=args.snip_frame, recorded_dir=args.recorded_dir)
    print(json.dumps({"order": args.order, "ebur128": m["ebur128"], "true_peak_dbtp": m["master_true_peak_dbtp"]}, ensure_ascii=False))
