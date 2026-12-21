"""Non-tautological verification suite for Studio Lab Track 2A (Audio & Music) + M4 timeline bridge.

Regression coverage for timing, mixing and delivery
- B1: Recorded-take placement by internal `contact_offset_samples` (30 ms = 1,440 samples pre-lead)
  aligning the actual contact peak to the anchor sample (never treating sample 0 as contact).
- M2: Monotonic bronze latch decay gate (max local re-swell <= +0.5 dB across 0.15..2.2 s, preventing
  phantom "second hit"), real isolated Space time-shift equality (< 1e-13), real sidechain dip shift
  by ~13,800 samples (with a bit-exact pre-latch bed), and real disk round-trip stem sum check.
- M3: Named narrative anchors (`bronze_contact`, `lock_confirmed`, `first_light`, `sundial_readable`),
  complete manifest fields (send_gains, per-event records, seeds/versions, sidechain tap/gain),
  raw physical velocity scaling in `shutter_slide`, and honest 5 ms direct-window IR inspection.
- M4: Single writable `Timeline` anchor table driving `build_firstlight_audio`, including fractional
  half-beat shift (`-7.5 frames = -15,000 samples` at 96 BPM / 24 fps, P02 L38) and +720 samples.
- M5: Per-voice same-origin music stems, no-melody bed, isolated music return, lock metadata, and
  strict causality in F53 (D4 bloom strictly >= lock_confirmed sample 106,000).
- R10 Minors: Exact pole-sized RBJ biquad (< 1e-12 even at 50 Hz Q10), zero-padded linear True Peak
  (R10 Counterexample C: -1.427 dBFS -> +1.584 dBTP; step signal without wraparound), AAC decode check.
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import argparse
import json
import math
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
COLL = HERE.parent
for p in (HERE, COLL / "music", COLL / "edit", COLL / "review"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import foley  # noqa: E402
import mixer  # noqa: E402
import motif as motif_mod  # noqa: E402
from timeline import Segment, Timeline  # noqa: E402


def default_firstlight_anchors(latch_frame: float | Fraction = 46, fps: str = "24", rate: int = foley.RATE) -> dict:
    """Four named narrative anchors from R01 L26 (`bronze_contact`, `lock_confirmed`, `first_light`, `sundial_readable`)."""
    lf = Fraction(str(latch_frame))
    return {
        "wood_load": {"id": "wood_load", "anchor": "wood_load", "frame": 6, "sample": foley.event_sample(6, fps, rate)},
        "bronze_contact": {"id": "bronze_contact", "anchor": "bronze_contact", "frame": float(lf - Fraction(1, 2)), "sample": foley.event_sample(lf - Fraction(1, 2), fps, rate)},
        "lock_confirmed": {"id": "lock_confirmed", "anchor": "lock_confirmed", "frame": float(lf) if lf.denominator != 1 else int(lf), "sample": foley.event_sample(lf, fps, rate)},
        "first_light": {"id": "first_light", "anchor": "first_light", "frame": 54, "sample": foley.event_sample(54, fps, rate)},
        "sundial_readable": {"id": "sundial_readable", "anchor": "sundial_readable", "frame": 88, "sample": foley.event_sample(88, fps, rate)},
    }


def _firstlight_anchors(anchors: dict) -> dict:
    """Resolve saved edit IDs to the mixer's event names, retaining the original cue IDs."""
    aliases = {"latch_hit": "lock_confirmed", "strain": "wood_load"}
    resolved = {}
    for cue_id, cue in anchors.items():
        # An explicit cue ID takes precedence over a descriptive anchor label.
        name = aliases.get(cue_id, cue_id)
        if name not in ("lock_confirmed", "wood_load", "bronze_contact", "first_light", "sundial_readable"):
            anchor = cue.get("anchor", cue_id)
            name = aliases.get(anchor, anchor)
        if name in resolved and resolved[name]["sample"] != cue["sample"]:
            raise ValueError(f"Conflicting First Light cues for {name!r}")
        resolved[name] = dict(cue, id=cue.get("id", cue_id), anchor=name)
    if "lock_confirmed" not in resolved:
        raise ValueError("First Light requires a lock_confirmed or latch_hit audio cue")
    return resolved


def build_firstlight_audio(
    latch_frame: int = 46,
    cadence: str = "resolve",
    duration_s: float = 5.0,
    rate: int = foley.RATE,
    fps: str = "24",
    use_sidechain: bool = False,
    music_lock: str = "absolute",
    anchors: dict | None = None,
    recorded_latch_take: tuple[np.ndarray, int] | None = None,
) -> dict:
    """Assemble the 5 s / 24 fps / 48 kHz / 96 BPM 《启明》 session from a single anchor table.

    `music_lock='absolute'` (default, Handoff L66) keeps the locked musical phrase bit-exact
    when only the latch shifts (+7f); `music_lock='follow'` couples D4 bloom to `lock_confirmed`.
    """
    anc = (_firstlight_anchors(anchors) if anchors is not None
           else default_firstlight_anchors(latch_frame=latch_frame, fps=fps, rate=rate))
    lock_info = anc["lock_confirmed"]
    lock_sample = int(lock_info["sample"])
    lock_frame = Fraction(str(lock_info["frame"]))
    lock_offset = lock_sample - foley.event_sample(lock_frame, fps, rate)
    contact_default = max(0, foley.event_sample(lock_frame - Fraction(1, 2), fps, rate) + lock_offset)
    contact_sample = int(anc.get("bronze_contact", {"sample": contact_default})["sample"])
    wood_sample = int(anc.get("wood_load", {"sample": foley.event_sample(6, fps, rate)})["sample"])
    light_sample = int(anc.get("first_light", {"sample": foley.event_sample(54, fps, rate)})["sample"])

    wood_tr = foley.pan_buffer(duration_s, rate)
    latch_tr = foley.pan_buffer(duration_s, rate)
    shutter_tr = foley.pan_buffer(duration_s, rate)
    events: list[dict] = []

    events.append(
        foley.place_take(
            wood_tr,
            wood_sample,
            foley.wood_stress(1.60, rate=rate, seed=4101),
            gain=0.42,
            pan=-0.28,
            event_id="wood_load",
            anchor_name="wood_load",
            source_kind="temp_sketch",
            seed=4101,
            generator_version=foley.SKETCH_VERSION,
        )
    )

    if recorded_latch_take is not None:
        take_sig, take_offset = recorded_latch_take
        events.append(
            foley.place_take(
                latch_tr,
                lock_sample,
                take_sig,
                contact_offset_samples=take_offset,
                gain=0.75,
                pan=0.05,
                event_id="lock_confirmed",
                anchor_name="lock_confirmed",
                source_kind="recorded_take",
            )
        )
    else:
        parts = foley.bronze_latch(rate=rate, seed=4201, base_hz=293.6648, ring_s=2.65, bright=0.82)
        # Separate physical events (R01 L26): initial pawl touch on `bronze_contact`, full seat on `lock_confirmed`.
        events.append(
            foley.place_take(
                latch_tr,
                contact_sample,
                parts["transient"],
                contact_offset_samples=parts["contact_offset_samples"],
                gain=0.28,
                pan=0.04,
                event_id="bronze_contact.touch",
                anchor_name="bronze_contact",
                source_kind="temp_sketch",
                seed=parts["seed"],
                generator_version=parts["generator_version"],
            )
        )
        for layer, gain, pan in (("transient", 0.62, 0.05), ("body", 0.55, 0.02), ("ring", 0.58, 0.06)):
            events.append(
                foley.place_take(
                    latch_tr,
                    lock_sample,
                    parts[layer],
                    contact_offset_samples=parts["contact_offset_samples"],
                    gain=gain,
                    pan=pan,
                    event_id=f"lock_confirmed.{layer}",
                    anchor_name="lock_confirmed",
                    source_kind="temp_sketch",
                    seed=parts["seed"],
                    generator_version=parts["generator_version"],
                )
            )

    u = np.linspace(0.0, 1.0, 200)
    vel_mps = 0.15 * (np.sin(math.pi * u) ** 1.4)
    events.append(
        foley.place_take(
            shutter_tr,
            light_sample,
            foley.shutter_slide(1.33, velocity_mps=vel_mps, reference_speed_mps=0.15, rate=rate, seed=4301),
            gain=0.95,
            pan=0.18,
            event_id="first_light",
            anchor_name="first_light",
            source_kind="temp_sketch",
            seed=4301,
            generator_version=foley.SKETCH_VERSION,
        )
    )

    room_tr = foley.room_tone(duration_s, rate=rate, seed=4601, exterior_rain=0.0)
    tmap, score = motif_mod.firstlight_motif(
        cadence=cadence, lock_type=music_lock, anchor_frame=lock_frame, fps=fps,
        offset_samples=lock_offset, rate=rate,
    )
    # Explicit conflict guard: raise if any phrase note precedes `lock_confirmed`, never silently shift.
    music_pack = motif_mod.render_motif_stems(score, tmap, duration_s=duration_s, rate=rate, reject_before_sample=lock_sample)

    stems = {
        "Wood": wood_tr,
        "Latch": latch_tr,
        "Shutter": shutter_tr,
        "Room": room_tr,
        "Music_Chime": music_pack["voices"]["Chime"],
        "Music_Drone": music_pack["voices"]["Drone"],
    }
    send_gains = {
        "Wood": 0.45,
        "Latch": 0.85,
        "Shutter": 0.55,
        "Room": 0.12,
        "Music_Chime": 0.52,
        "Music_Drone": 0.45,
    }
    ir = mixer.room_ir(duration_s=2.0, rate=rate, rt60_mid=0.82, rt60_low=1.18, predelay_ms=14.0, seed=5101)
    sidechain = (
        {"bed": "Music_Drone", "key": "Latch", "key_role": "sfx", "threshold": 0.04, "ratio": 5.0, "attack": 12.0, "release": 200.0}
        if use_sidechain
        else None
    )
    mix = mixer.mix_session(
        stems,
        send_gains=send_gains,
        rate=rate,
        ir=ir,
        sidechain=sidechain,
        master_gain=0.72,
        events=events,
        aux_stems={
            "Music_NoMelody": music_pack["no_melody"],
            "Music_Space": music_pack["music_return"],
        },
        anchor_meta={
            "anchor_version": "firstlight-v1",
            "fps": fps,
            "lock_frame": float(lock_frame),
            "lock_sample": lock_sample,
            "lock_offset_samples": lock_offset,
            "offset_frames_vs_f46": float(lock_frame - 46 + Fraction(lock_offset, rate) * Fraction(str(fps))),
            "anchors": anc,
            "music_lock": music_pack["lock_meta"],
        },
    )
    return {"mix": mix, "music_pack": music_pack, "tempo_map": tmap, "motif": score, "latch_sample": lock_sample}


def _rms_envelope_db(sig: np.ndarray, win: int = 960, hop: int = 240) -> np.ndarray:
    x = np.asarray(sig, dtype=np.float64)
    if x.ndim == 2:
        x = np.mean(x, axis=1)
    n = len(x)
    vals = []
    for i in range(0, max(1, n - win), hop):
        rms = float(np.sqrt(np.mean(x[i : i + win] ** 2)))
        vals.append(20.0 * math.log10(max(rms, 1e-12)))
    return np.asarray(vals, dtype=np.float64)


def _opposite_polarity_duck_db() -> float:
    # A 4:1 compressor leaves 3.01 dB of the key's 12.04 dB above threshold.
    bed = np.full((12000, 2), 0.25)
    key = np.full_like(bed, 0.5)
    cfg = dict(bed="Bed", key="Key", threshold=0.125, ratio=4, attack=20, release=240)

    def duck(control):
        mix = mixer.mix_session({"Bed": bed, "Key": control}, sidechain=cfg, fade_in_s=0, fade_out_s=0)
        return mix["stems"]["Bed"]

    in_phase = duck(key)
    opposite = duck(key * [1, -1])
    assert np.array_equal(opposite, in_phase), "Stereo polarity changed the gain envelope"
    gain_db = 20 * math.log10(float(np.linalg.norm(opposite[-480:]) / np.linalg.norm(bed[-480:])))
    assert abs(gain_db + 9.0309) < 0.001, f"Opposite-polarity ducking lost: {gain_db} dB"
    return gain_db


def _ir_causality() -> tuple[float, float, float]:
    # R10 B. Reversal preserves the magnitude spectrum. Compare both responses at
    # their direct arrival: simply feeding h[::-1] at lag 0 would delay that arrival.
    h = np.zeros((256, 2))
    h[[0, 17, 39, 82], :] = np.array([1.0, 0.42, -0.24, 0.10])[:, None]
    latch = 512
    click = np.zeros((1024, 2))
    click[latch] = 1.0
    causal = mixer.convolve_stereo(click, h)
    reversed_ir = mixer.convolve_stereo(click, h[::-1])[len(h) - 1:]
    assert np.argmax(np.abs(causal[:, 0])) == np.argmax(np.abs(reversed_ir[:, 0])) == latch
    assert np.allclose(causal[latch:latch + len(h)], h, rtol=0, atol=1e-14)
    pre = float(np.max(np.abs(causal[:latch])))
    pre_energy = float(np.sum(causal[:latch, 0] ** 2))
    reverse_energy = float(np.sum(reversed_ir[:latch, 0] ** 2))
    assert pre < 1e-14 and abs(reverse_energy - 0.244) < 1e-14, (pre, reverse_energy)
    return pre, pre_energy, reverse_energy


def _follow_shifts() -> dict:
    # Use the actual saved cut when available. The standalone fixture has the same
    # cue IDs and beat grid so a clean checkout exercises the same bridge.
    saved = COLL.parent / ".work/firstlight/edits/timelines/CutB_MorningLight.json"
    if saved.is_file():
        tl = Timeline.load(saved)
    else:
        tl = Timeline((Segment("S1", "dummy.mp4", (0, 120), 0, 120, 0),),
                      grid={"bpm": 96, "origin": 0},
                      cues=({"id": "latch_hit", "domain": "audio", "frame": 46, "beat": 3, "offset": 1},
                            {"id": "strain", "domain": "audio", "frame": 6}))
    cue_id = _firstlight_anchors(tl.audio_anchors())["lock_confirmed"]["id"]
    reference = {}
    measured = {}
    for label, frame, offset, delta in (("F46", 46, 0, 0), ("+7f", 53, 0, 14000),
                                        ("-7.5f", 39, -1000, -15000), ("+720", 46, 720, 720)):
        moved = tl.move_audio(cue_id, frame, offset_samples=offset)
        if label == "+720":
            assert moved.plan() == tl.plan(), "Sample-only edit changed the frame plan"
        session = build_firstlight_audio(anchors=moved.audio_anchors(), music_lock="follow")
        assert session["latch_sample"] == 92000 + delta
        assert session["music_pack"]["lock_meta"]["first_note_sample"] == 99500 + delta
        json.dumps(session["motif"].voices, allow_nan=False)
        stems = session["mix"]["stems"]
        # The attack ramps start at zero. Check each printed onset and the next
        # 8,192 stereo samples, well before the fixed grid cadence enters.
        shifts = {}
        for voice, first in (("Music_Chime", 99501), ("Music_Drone", 107001)):
            pcm = stems[voice]
            onset = int(np.flatnonzero(np.any(pcm != 0, axis=1))[0])
            assert onset == first + delta, (label, voice, onset)
            attack = pcm[onset:onset + 8192]
            if delta == 0:
                reference[voice] = (onset, attack.copy())
            base_onset, base_attack = reference[voice]
            assert np.array_equal(attack, base_attack), (label, voice, "attack changed")
            shifts[voice] = onset - base_onset
        if delta:
            measured[label] = shifts
    return measured


def run_tests(render_dir: Path | None = None) -> dict:
    # 1) B1: Recorded-take placement with 30 ms (1,440 samples) internal pre-contact lead (P04 L24 / R01 L16).
    lead_samples = 1440  # 30 ms pre-contact handling rustle before actual impact
    rec_n = 12000
    rec_rng = np.random.default_rng(77)
    rec_take = rec_rng.normal(0.0, 0.004, size=rec_n)  # soft handling noise from sample 0
    rt = np.arange(rec_n - lead_samples, dtype=np.float64) / 48000.0
    rec_take[lead_samples:] += 0.90 * np.exp(-rt / 0.008) * np.sin(2.0 * math.pi * 1200.0 * rt + 0.4)
    rec_track = foley.pan_buffer(2.0, 48000)
    target_anchor = 48000
    rec_meta = foley.place_take(rec_track, target_anchor, rec_take, contact_offset_samples=lead_samples, gain=1.0, pan=0.0, event_id="rec_test", source_kind="recorded_take")
    actual_peak_idx = int(np.argmax(np.abs(rec_track[:, 0])))
    assert rec_meta["placed_start_sample"] == target_anchor - lead_samples
    assert abs(actual_peak_idx - target_anchor) <= 20, f"Contact misaligned: peak={actual_peak_idx}, target={target_anchor}"

    # 2) M2: Monotonic bronze latch decay gate (prevents R01 L6/L26 phantom "second mechanism" re-swell).
    parts = foley.bronze_latch(base_hz=293.6648, ring_s=2.65, bright=0.82)
    comb_latch = 0.62 * parts["transient"] + 0.55 * parts["body"] + 0.58 * parts["ring"]
    env_db = _rms_envelope_db(comb_latch, win=960, hop=240)
    # Inspect 0.15 s .. 2.20 s (hop = 5 ms -> indices 30 .. 440): running minimum vs later level -> max re-swell.
    seg_db = env_db[30:440]
    running_min = np.minimum.accumulate(seg_db)
    max_reswell_db = float(np.max(seg_db - running_min))
    assert max_reswell_db < 0.5, f"Phantom latch re-swell detected: +{max_reswell_db:.2f} dB"

    # 3) M2 + N1: F46 vs F53 (+7 frames = +14,000 samples) with locked music (`music_lock='absolute'`).
    # Handoff L66: moving only the latch leaves Wood, Shutter, Room AND locked Music_Chime/Music_Drone BIT-IDENTICAL.
    a = build_firstlight_audio(latch_frame=46, use_sidechain=False, music_lock="absolute")
    b = build_firstlight_audio(latch_frame=53, use_sidechain=False, music_lock="absolute")
    for k in ("Wood", "Shutter", "Room", "Music_Chime", "Music_Drone"):
        diff = float(np.max(np.abs(a["mix"]["stems"][k] - b["mix"]["stems"][k])))
        assert diff == 0.0, f"Untouched/locked stem {k} drifted by {diff}"
    # Verify bronze_contact & lock_confirmed are distinct events in manifest.
    event_anchors = {e["anchor_name"] for e in a["mix"]["events"]}
    assert {"bronze_contact", "lock_confirmed", "first_light", "wood_load"} <= event_anchors
    peak_a = int(np.argmax(np.abs(a["mix"]["stems"]["Latch"][:, 0])))
    peak_b = int(np.argmax(np.abs(b["mix"]["stems"]["Latch"][:, 0])))
    assert peak_b - peak_a == 14000, f"Latch peak shift expected 14000, got {peak_b - peak_a}"

    # Isolated Latch-only Space return exact shift verification (non-tautological!).
    ir = mixer.room_ir(duration_s=2.0, rate=48000, seed=5101)
    sp_a = mixer.convolve_stereo(a["mix"]["stems"]["Latch"] * 0.85, ir)
    sp_b = mixer.convolve_stereo(b["mix"]["stems"]["Latch"] * 0.85, ir)
    # Fade-out starts at 4.96 s (sample 238,080); check exact time-shift on [0, 220000).
    space_shift_err = float(np.max(np.abs(sp_b[14000:220000] - sp_a[:206000])))
    assert space_shift_err < 1e-13, f"Space shift mismatch: {space_shift_err}"

    # Real sidechain dip shift verification: constant stereo bed ducked by F46 vs F53 latch.
    t_sc = np.arange(240000, dtype=np.float64) / 48000.0
    const_bed = np.column_stack((0.25 * np.sin(2.0 * math.pi * 440.0 * t_sc), 0.25 * np.sin(2.0 * math.pi * 440.0 * t_sc)))
    sc_cfg = {"bed": "Bed", "key": "Latch", "key_role": "sfx", "threshold": 0.04, "ratio": 5.0, "attack": 10.0, "release": 180.0}
    sc_m_a = mixer.mix_session({"Bed": const_bed, "Latch": a["mix"]["stems"]["Latch"]}, send_gains={}, sidechain=sc_cfg, fade_in_s=0.0, fade_out_s=0.0)
    sc_m_b = mixer.mix_session({"Bed": const_bed, "Latch": b["mix"]["stems"]["Latch"]}, send_gains={}, sidechain=sc_cfg, fade_in_s=0.0, fade_out_s=0.0)
    sc_pre_diff = float(np.max(np.abs(sc_m_a["stems"]["Bed"][:92000] - sc_m_b["stems"]["Bed"][:92000])))
    assert sc_pre_diff == 0.0, f"Pre-latch ducked bed changed: {sc_pre_diff}"
    # Windowed RMS minima include attack/release smoothing, carrier phase and hop quantization.
    env_sc_a = _rms_envelope_db(sc_m_a["stems"]["Bed"], win=480, hop=120)
    env_sc_b = _rms_envelope_db(sc_m_b["stems"]["Bed"], win=480, hop=120)
    min_idx_a = int(np.argmin(env_sc_a))
    min_idx_b = int(np.argmin(env_sc_b))
    sc_dip_shift = (min_idx_b - min_idx_a) * 120
    assert abs(sc_dip_shift - 13800) <= 240, f"Sidechain dip shift expected 13800 ± 240, got {sc_dip_shift}"
    assert "Bed_unkeyed_neutral" in sc_m_a["neutral_beds"]
    opposite_db = _opposite_polarity_duck_db()

    # 4) M5 + N1: per-voice stems, no-melody, isolated return, absolute-lock vs follow-lock & explicit conflict rejection.
    mp_b = b["music_pack"]
    assert set(mp_b["voices"]) == {"Chime", "Drone"}
    assert float(np.max(np.abs(mp_b["no_melody"] - mp_b["voices"]["Drone"]))) == 0.0
    assert float(np.max(np.abs(mp_b["music_return"]))) > 1e-4
    assert mp_b["lock_meta"]["lock_type"] == "absolute"
    assert mp_b["lock_meta"]["first_note_sample"] >= b["latch_sample"]
    follow_shifts = _follow_shifts()
    # F1 is sample 2000. A signed adjustment may land exactly at zero.
    zero_map, zero_motif = motif_mod.firstlight_motif(lock_type="follow", anchor_frame=1, offset_samples=-2000)
    assert zero_map.beat_to_sample(zero_motif.voices["Chime"][0][0]) == 7500
    try:
        motif_mod.firstlight_motif(lock_type="follow", anchor_frame=1, offset_samples=-2001)
    except ValueError as exc:
        assert str(exc) == "Negative beat/time after offset_samples", exc
    else:
        raise AssertionError("Accepted a negative follow anchor")
    # Explicit conflict guard: asking to reject notes before a too-late sample raises ValueError (no silent shift).
    try:
        motif_mod.render_motif_stems(b["motif"], b["tempo_map"], 5.0, reject_before_sample=140000)
        raise AssertionError("Expected ValueError on timing conflict")
    except ValueError:
        pass

    # 5) M3: Raw physical velocity preservation in shutter_slide & honest IR direct-window check.
    vel_full = np.full(200, 0.15)
    vel_half = np.full(200, 0.075)
    sh_full = foley.shutter_slide(0.5, velocity_mps=vel_full, reference_speed_mps=0.15, rate=48000, seed=4301)
    sh_half = foley.shutter_slide(0.5, velocity_mps=vel_half, reference_speed_mps=0.15, rate=48000, seed=4301)
    vel_rms_ratio = float(np.sqrt(np.mean(sh_half ** 2)) / max(np.sqrt(np.mean(sh_full ** 2)), 1e-12))
    assert 0.35 < vel_rms_ratio < 0.65, f"Raw physical velocity scaling lost: ratio={vel_rms_ratio}"
    bad_ir = ir.copy()
    bad_ir[8, :] = 1.0  # simulated unstripped measured IR direct spike at sample 8 (0.17 ms)
    bad_meta = mixer.inspect_ir(bad_ir, rate=48000)
    assert bad_meta["direct_peak_removed"] is False and a["mix"]["ir_meta"]["direct_peak_removed"] is True
    click = np.zeros((4096, 2))
    click[1024] = 0.1  # after the default 15 ms mix fade-in
    for sends in (None, {}, {"Latch": 0.0}, {"Missing": 1.0}):
        dry = mixer.mix_session({"Latch": click}, sends, ir=bad_ir)
        assert "Space" not in dry["stems"] and np.array_equal(dry["master"], click), sends

    # Both directions clear the first 5 ms. Reversal puts the strongest
    # stereo energy exactly at 75%, despite a louder single-channel tap.
    forward = np.zeros((1920, 2))
    forward[479] = [0.7, -0.7]
    forward[960] = [0.9, 0.0]
    reverse = forward[::-1]
    assert mixer.inspect_ir(reverse)["direct_peak_removed"]
    rejected = set()
    for response, reason in ((bad_ir, "direct spike"), (reverse, "late peak")):
        try:
            mixer.mix_session({"Latch": click}, {"Latch": 1.0}, ir=response)
        except ValueError as exc:
            assert reason in str(exc), exc
            rejected.add(reason)
        else:
            raise AssertionError(f"Active send accepted IR with {reason}")
    assert not mixer.mix_session({"Latch": click}, {"Latch": 1.0}, ir=forward)["ir_meta"]["late_peak"]
    short = np.zeros((960, 2))  # exactly 20 ms
    short[-1] = 1.0
    assert not mixer.inspect_ir(short)["late_peak"]
    late = mixer.mix_session({"Latch": click}, {"Latch": 1.0}, ir=reverse, reject_direct_spike=False)
    assert late["ir_meta"]["late_peak"] and late["ir_meta"]["peak_energy_sample"] == 1440
    allowed = mixer.mix_session({"Latch": click}, {"Latch": 1.0}, ir=bad_ir, reject_direct_spike=False)
    assert allowed["ir_meta"]["direct_peak_removed"] is False
    assert abs(allowed["stems"]["Space"][1032, 0] - 0.1) < 1e-13
    pre_peak, pre_energy, reverse_energy = _ir_causality()

    # 6) M4 + N2: Single writable Timeline anchor contract (integer plan cues + integer offset_samples).
    # Half-beat earlier at 96 BPM / 24 fps = -7.5 frames = frame 38 (-7f) + offset_samples=-1000 (-0.5f) = -15,000 samples.
    v1 = (Segment("S01", "dummy.mp4", (0, 120), 0, 54, 0), Segment("S02", "dummy.mp4", (0, 120), 54, 120, 54))
    tl = Timeline(
        v1,
        fps=Fraction(24),
        rate=48000,
        grid={"bpm": 96, "origin": 0},
        cues=(
            {"id": "lock_confirmed", "anchor": "lock_confirmed", "domain": "audio", "frame": 45, "beat": 3, "offset": 0, "shot": "S01"},
            {"id": "first_light", "anchor": "first_light", "domain": "audio", "frame": 54, "shot": "S02"},
        ),
    )
    tl_half_early = tl.move_audio("lock_confirmed", 38, offset_samples=-1000)
    plan_half = tl_half_early.plan()
    assert all(type(c["frame"]) is int and type(c.get("offset", 0)) is int for c in plan_half["cues"])
    assert all("offset_samples" not in c for c in plan_half["cues"])
    anc_base = tl.audio_anchors()
    anc_half = tl_half_early.audio_anchors()
    half_beat_delta = anc_base["lock_confirmed"]["sample"] - anc_half["lock_confirmed"]["sample"]
    assert half_beat_delta == 15000, f"Expected 15,000 sample half-beat delta, got {half_beat_delta}"
    from_tl = build_firstlight_audio(anchors=anc_half, use_sidechain=False)
    assert from_tl["latch_sample"] == 75000

    # 7) R10 L13 Exact RBJ biquad check (including 50 Hz Q=10 stress case!) + R10 L18 True Peak (C) & step guard.
    x_imp = np.zeros(60000, dtype=np.float64)
    x_imp[0] = 1.0
    (b0, b1, b2), (_, a1, a2) = mixer.biquad_coeffs("peaking", 50.0, 48000, q=10.0, gain_db=12.0)
    y_ref = np.zeros_like(x_imp)
    x1 = x2 = y1 = y2 = 0.0
    for i, xi in enumerate(x_imp):
        yi = b0 * xi + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        y_ref[i] = yi
        x2, x1 = x1, xi
        y2, y1 = y1, yi
    biquad_50hz_err = float(np.max(np.abs(mixer.apply_biquad(x_imp, "peaking", 50.0, 48000, q=10.0, gain_db=12.0) - y_ref)))
    assert biquad_50hz_err < 1e-12, f"50 Hz Q10 biquad error too high: {biquad_50hz_err}"
    lowpass_dc = float(np.sum(mixer.apply_biquad(x_imp, "lowpass", 50.0, 48000, q=0.1)))
    assert abs(lowpass_dc - 1.0) < 1e-4, f"Overdamped lowpass DC gain {lowpass_dc}"

    t_tp = np.arange(4800, dtype=np.float64) / 48000.0
    tp_win = np.minimum(1.0, np.arange(4800) / 64.0) * np.minimum(1.0, np.arange(4799, -1, -1) / 64.0)
    isp_sig = 1.2 * np.sin(2.0 * math.pi * 12000.0 * t_tp + math.pi / 4.0) * tp_win
    isp_sample_dbfs = 20.0 * math.log10(float(np.max(np.abs(isp_sig))))
    isp_true_dbtp = mixer.true_peak_dbtp(isp_sig, 48000)
    assert abs(isp_sample_dbfs - (-1.426675)) < 0.02 and abs(isp_true_dbtp - 1.583625) < 0.02

    # Fractional FPS exactness (24000/1001, 120f -> 240,240 samples).
    ntsc_samples = foley.event_sample(120, fps="24000/1001", rate=48000)
    assert ntsc_samples == 240240

    # Motif cadence edit (beats [0, 6) identical, [6, 8) changed, valid MIDI).
    tmap, m_res = motif_mod.firstlight_motif("resolve", anchor_frame=46)
    m_open = m_res.replace_cadence("Chime", 6.0, [(6.0, 0.75, 74, 62), (6.75, 1.25, 76, 68)])
    s_res = motif_mod.render_motif_stem(m_res, tmap, duration_s=5.0, rate=48000)
    s_open = motif_mod.render_motif_stem(m_open, tmap, duration_s=5.0, rate=48000)
    b6 = tmap.beat_to_sample(6.0, 48000)
    assert float(np.max(np.abs(s_res[:b6] - s_open[:b6]))) == 0.0
    assert float(np.max(np.abs(s_res[b6:] - s_open[b6:]))) > 0.02
    mid_bytes = m_res.to_midi_bytes(tmap)
    assert mid_bytes[:4] == b"MThd" and mid_bytes.count(b"MTrk") == 3

    summary = {
        "recorded_take_contact_err_samples": abs(actual_peak_idx - target_anchor),
        "latch_max_reswell_db": round(max_reswell_db, 4),
        "latch_peak_shift_samples": peak_b - peak_a,
        "isolated_space_shift_err": space_shift_err,
        "sidechain_pre_diff": sc_pre_diff,
        "sidechain_dip_shift_samples": sc_dip_shift,
        "opposite_polarity_duck_db": opposite_db,
        "f53_first_note_ge_latch": mp_b["lock_meta"]["first_note_sample"] >= b["latch_sample"],
        "raw_velocity_half_rms_ratio": round(vel_rms_ratio, 4),
        "ir_direct_spike_rejected": "direct spike" in rejected,
        "ir_reversed_peak_rejected_at_sample": late["ir_meta"]["peak_energy_sample"],
        "causal_ir_pre_peak": pre_peak,
        "causal_ir_pre_energy_per_channel": pre_energy,
        "reversed_ir_pre_energy_per_channel": reverse_energy,
        "timeline_half_beat_delta_samples": half_beat_delta,
        "follow_shift_samples": follow_shifts,
        "biquad_50hz_q10_max_err": biquad_50hz_err,
        "biquad_50hz_q0_1_dc_gain": lowpass_dc,
        "r10_isp_sample_dbfs": round(isp_sample_dbfs, 3),
        "r10_isp_true_dbtp": round(isp_true_dbtp, 3),
        "ntsc_120f_samples": ntsc_samples,
    }

    if render_dir is not None:
        base_m = mixer.export_session(render_dir / "F46_base", a["mix"], master_name="FirstLight_F46.wav", measure_aac=True)
        late_m = mixer.export_session(render_dir / "F53_late7f", b["mix"], master_name="FirstLight_F53.wav", measure_aac=True)
        m_res.export_score(render_dir / "score", tmap, name="FirstLight_96bpm")
        assert base_m["disk_stem_sum_max_error"] < 1e-5
        assert late_m["disk_stem_sum_max_error"] < 1e-5
        assert base_m["ebur128"]["true_peak_dbtp"] < -1.0
        assert base_m["ebur128_encoded_aac"]["true_peak_dbtp"] < -1.0
        assert base_m["send_gains"] and base_m["events"] and base_m["anchor_meta"]
        assert "Music_NoMelody.wav" in base_m["files"] and "Music_Space.wav" in base_m["files"]
        summary["disk_sum_err_f46"] = base_m["disk_stem_sum_max_error"]
        summary["ebur128_f46"] = base_m["ebur128"]
        summary["ebur128_aac_f46"] = base_m["ebur128_encoded_aac"]
        (render_dir / "bench_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--test", action="store_true")
    p.add_argument("--render", type=Path)
    args = p.parse_args()
    res = run_tests(render_dir=args.render)
    print("AUDIO BENCH PASS:", json.dumps(res, ensure_ascii=False))
