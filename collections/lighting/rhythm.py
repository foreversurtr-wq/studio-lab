"""G12 rhythmic multi-lamp controller: beat trigger, stable per-lamp phase, iso-luminant Kelvin.

Grounded in Light-Atlas L028 (Night Ride local fixture coords), L030 (RE:SIMULATED BPM timeline),
and L041 (PearRay Blackbody separation of color temperature from perceived luminance).
Pure Python + Blender 5.2 native keyframes (no drivers, no add-ons).
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Iterable

# Rec.709 / sRGB linear luminance weights (matches relight.LUMA).
LUMA = (0.2126, 0.7152, 0.0722)


def kelvin_to_linear_rgb(kelvin: float) -> tuple[float, float, float]:
    """Smooth Planckian-locus approximation in linear Rec.709 RGB, normalized to unit luminance.

    Valid across 1200 K .. 15000 K. Returning luminance-normalized RGB ensures changing color
    temperature does not silently alter perceived brightness (G12).
    """
    k = max(1200.0, min(15000.0, float(kelvin)))
    # Tanner Helland sRGB approximation converted to linear Rec.709, then luminance-normalized.
    t = k / 100.0
    if t <= 66.0:
        r_s = 1.0
        g_s = max(0.0, min(1.0, (99.4708025861 * math.log(t) - 161.1195681661) / 255.0))
        if t <= 19.0:
            b_s = 0.0
        else:
            b_s = max(0.0, min(1.0, (138.5177312231 * math.log(t - 10.0) - 305.0447927307) / 255.0))
    else:
        r_s = max(0.0, min(1.0, (329.698727446 * ((t - 60.0) ** -0.1332047592)) / 255.0))
        g_s = max(0.0, min(1.0, (288.1221695283 * ((t - 60.0) ** -0.0755148492)) / 255.0))
        b_s = 1.0

    def srgb_to_lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = srgb_to_lin(r_s), srgb_to_lin(g_s), srgb_to_lin(b_s)
    y = r * LUMA[0] + g * LUMA[1] + b * LUMA[2]
    if y <= 1e-8:
        return (1.0, 1.0, 1.0)
    return (r / y, g / y, b / y)


def lamp_phase_offset(lamp_id: str, spread_beats: float = 0.25, seed: int = 1207) -> float:
    """Deterministic, order-independent micro-phase offset in beats for a lamp ID."""
    if spread_beats < 0.0:
        raise ValueError("spread_beats must be >= 0")
    digest = hashlib.blake2b(f"{seed}:{lamp_id}".encode("utf-8"), digest_size=8).digest()
    u = int.from_bytes(digest, "big") / float((1 << 64) - 1)
    return u * spread_beats


def beat_envelope(
    seconds: float,
    bpm: float,
    phase_beats: float = 0.0,
    *,
    attack_beats: float = 0.12,
    decay_beats: float = 0.55,
    floor: float = 0.15,
    ceiling: float = 1.0,
    travel_delay_beats: float = 0.0,
) -> float:
    """Evaluate a smooth, non-robotic periodic beat pulse separated from global clock.

    Combines shared BPM trigger with per-lamp local phase + spatial wave delay so an array
    of lamps breathes rhythmically instead of flashing in rigid lockstep.
    """
    if bpm <= 0.0:
        raise ValueError("bpm must be > 0")
    if attack_beats <= 0.0 or attack_beats >= 1.0 or decay_beats <= 0.0:
        raise ValueError("Require 0 < attack_beats < 1 and decay_beats > 0")
    beat = seconds * (bpm / 60.0) - phase_beats - travel_delay_beats
    frac = beat - math.floor(beat)
    tau = decay_beats * 0.45
    tail = math.exp(-(1.0 - attack_beats) / tau)
    if frac < attack_beats:
        u = frac / attack_beats
        pulse = u * u * (3.0 - 2.0 * u)
    else:
        dt = frac - attack_beats
        # Normalize decay so pulse returns cleanly to 0 at frac == 1.0 (continuous wrap).
        pulse = (math.exp(-dt / tau) - tail) / max(1.0 - tail, 1e-12)
    return floor + (ceiling - floor) * max(0.0, min(1.0, pulse))


def evaluate_array(
    lamp_ids: Iterable[str],
    frames: Iterable[int],
    *,
    fps: float = 24.0,
    fps_base: float = 1.0,
    bpm: float = 120.0,
    spread_beats: float = 0.35,
    wave_step_beats: float = 0.08,
    base_watts: float = 40.0,
    kelvin_low: float = 2300.0,
    kelvin_high: float = 3400.0,
    seed: int = 1207,
) -> dict[str, list[dict]]:
    """Compute per-frame iso-luminant RGB, watts, and effective luminance for a lamp array.

    Travel follows lexicographic fixture ID order, independent of enumeration order.
    Use zero-padded spatial IDs (e.g. Lantern_02, Lantern_10) for a physical wave.
    """
    lamps = list(lamp_ids)
    frames = list(frames)  # Each lamp needs a fresh pass, even for a one-shot source.
    if len(set(lamps)) != len(lamps):
        raise ValueError("Lamp IDs must be unique")
    rank = {lid: i for i, lid in enumerate(sorted(lamps))}
    dt_frame = fps_base / fps
    out: dict[str, list[dict]] = {}
    for lid in lamps:
        phase = lamp_phase_offset(lid, spread_beats=spread_beats, seed=seed)
        wave = rank[lid] * wave_step_beats
        rows = []
        for f in frames:
            sec = f * dt_frame
            env = beat_envelope(sec, bpm, phase_beats=phase, travel_delay_beats=wave)
            kelvin = kelvin_low + (kelvin_high - kelvin_low) * env
            rgb = kelvin_to_linear_rgb(kelvin)
            watts = base_watts * env
            eff_luma = watts * (rgb[0] * LUMA[0] + rgb[1] * LUMA[1] + rgb[2] * LUMA[2])
            rows.append(
                dict(
                    frame=int(f),
                    seconds=sec,
                    envelope=env,
                    kelvin=kelvin,
                    rgb=rgb,
                    watts=watts,
                    effective_luma=eff_luma,
                )
            )
        out[lid] = rows
    return out


def schedule_hash(schedule: dict[str, list[dict]]) -> str:
    """Fingerprint all timed values independent of fixture and frame traversal order."""
    canonical = {lid: sorted(rows, key=lambda row: row["frame"]) for lid, rows in schedule.items()}
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.blake2b(payload.encode("utf-8"), digest_size=16).hexdigest()


def apply_array_keyframes(
    scene,
    fixtures: Iterable[tuple[str, object, object | None]],
    frames: Iterable[int],
    *,
    bpm: float = 120.0,
    spread_beats: float = 0.35,
    wave_step_beats: float = 0.08,
    base_watts: float = 40.0,
    paper_strength: float = 4.0,
    kelvin_low: float = 2300.0,
    kelvin_high: float = 3400.0,
    seed: int = 1207,
) -> dict[str, list[dict]]:
    """Keyframe both physical lamp emission and optional visible lantern paper shader.

    Each tuple is (lamp_id, light_object, paper_emission_node_or_None). Separating visible
    paper strength from physical lamp wattage prevents glowing screens from failing to light
    nearby surfaces (G12).
    """
    fixtures = list(fixtures)
    schedule = evaluate_array(
        (item[0] for item in fixtures),
        frames,
        fps=scene.render.fps,
        fps_base=scene.render.fps_base,
        bpm=bpm,
        spread_beats=spread_beats,
        wave_step_beats=wave_step_beats,
        base_watts=base_watts,
        kelvin_low=kelvin_low,
        kelvin_high=kelvin_high,
        seed=seed,
    )
    for lid, lamp_obj, paper_node in fixtures:
        data = lamp_obj.data
        for row in schedule[lid]:
            f = row["frame"]
            rgb = row["rgb"]
            data.energy = row["watts"]
            data.color = rgb
            data.keyframe_insert(data_path="energy", frame=f)
            data.keyframe_insert(data_path="color", frame=f)
            if paper_node is not None:
                paper_node.inputs["Color"].default_value = (*rgb, 1.0)
                paper_node.inputs["Strength"].default_value = paper_strength * row["envelope"]
                paper_node.inputs["Color"].keyframe_insert(data_path="default_value", frame=f)
                paper_node.inputs["Strength"].keyframe_insert(data_path="default_value", frame=f)
    return schedule


def self_test() -> dict:
    """Fast deterministic CPU verification of G12 invariants (<10 ms)."""
    if not __debug__:
        raise RuntimeError("Run the rhythm checks with assertions enabled")
    # 1. Iso-luminant Kelvin check across 1800 K .. 10000 K.
    max_luma_err = 0.0
    for k in (1800, 2200, 2700, 3200, 4500, 6500, 10000):
        rgb = kelvin_to_linear_rgb(k)
        y = rgb[0] * LUMA[0] + rgb[1] * LUMA[1] + rgb[2] * LUMA[2]
        max_luma_err = max(max_luma_err, abs(y - 1.0))
    assert max_luma_err < 1e-12, max_luma_err

    # 2. Warm vs cool tint direction sanity.
    warm = kelvin_to_linear_rgb(2200)
    cool = kelvin_to_linear_rgb(9000)
    assert warm[0] > warm[2] and cool[2] > cool[0], (warm, cool)

    # 3. Array anti-lockstep check: distinct peak frames / envelopes across 6 lamps.
    ids = [f"Lantern_{i:02d}" for i in range(6)]
    sched = evaluate_array(ids, range(48), bpm=120.0, spread_beats=0.35, wave_step_beats=0.08)
    f12_vals = [sched[lid][12]["envelope"] for lid in ids]
    spread = max(f12_vals) - min(f12_vals)
    assert spread > 0.20, f"Lamps flashing in lockstep: spread={spread}"

    # 4. Effective luminance tracks base_watts * envelope exactly regardless of Kelvin shift.
    max_eff_err = max(
        abs(row["effective_luma"] - row["watts"])
        for rows in sched.values()
        for row in rows
    )
    assert max_eff_err < 1e-10, max_eff_err

    # 5. Reverse both one-shot sources with the spatial wave still enabled.
    reordered = evaluate_array(reversed(ids), reversed(range(48)))
    assert list(reordered) == ids[::-1]
    assert all(reordered[lid] == sched[lid][::-1] for lid in ids)
    digest = schedule_hash(sched)
    assert schedule_hash(reordered) == digest
    reordered[ids[2]][7]["seconds"] += 1.0 / 24.0
    changed = schedule_hash(reordered)
    assert changed != digest, "Schedule hash ignored a single timing change"
    assert lamp_phase_offset("Lantern_01") != lamp_phase_offset("Lantern_02")

    # 6. Exercise fixture iteration too, including the actual keyframe writes.
    from types import SimpleNamespace
    writes = {lid: [] for lid in ids}
    scene = SimpleNamespace(render=SimpleNamespace(fps=24, fps_base=1))
    def fixture(lid):
        lamp = SimpleNamespace(keyframe_insert=lambda **kw: writes[lid].append((kw["data_path"], kw["frame"])))
        return lid, SimpleNamespace(data=lamp), None

    applied = apply_array_keyframes(scene, map(fixture, reversed(ids)), iter(range(48)))
    assert applied == sched
    expected = [(path, f) for f in range(48) for path in ("energy", "color")]
    assert all(writes[lid] == expected for lid in ids)

    return dict(
        max_luma_err=max_luma_err,
        f12_envelope_spread=spread,
        max_eff_err=max_eff_err,
        lamps=len(ids),
        frames=48,
        schedule_hash=digest,
        changed_timing_hash=changed,
        keyframe_writes=sum(map(len, writes.values())),
    )


if __name__ == "__main__":
    print("G12 rhythm self_test OK:", self_test())
