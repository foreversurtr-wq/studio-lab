"""Commercial mechanical product film utilities: overlapped staging, cut-safe shutter
handles, reflection-solved sweep lights, screen-space action-match audit, and physics-modeled
modal mechanical foley synthesis.

Pure Python + NumPy (no Blender or Pillow required). Designed for reuse across
multi-camera industrial CAD showcase films and zero-rerender audio/HUD pipelines.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import wave
import numpy as np


@dataclass(frozen=True)
class ShotSpan:
    shot_id: str
    start: int
    end: int


def shot_handles(shots: list[ShotSpan] | tuple[ShotSpan, ...], total_frames: int,
                 pad: int = 1) -> dict[str, range]:
    """Compute inclusive pre/post-roll bake ranges per camera for centered Cycles motion blur.

    Baking 1-frame handles on each shot camera and pinning sc.camera per frame in
    the render worker prevents outgoing/incoming camera smear across timeline marker cuts.
    """
    if total_frames < 2 or pad < 0:
        raise ValueError("total_frames must be >= 2 and pad >= 0")
    ordered = sorted(shots, key=lambda s: s.start)
    if ordered[0].start != 0 or ordered[-1].end != total_frames - 1:
        raise ValueError("Shots must tile [0, total_frames - 1]")
    for a, b in zip(ordered, ordered[1:]):
        if b.start != a.end + 1:
            raise ValueError(f"Gap or overlap between {a.shot_id} and {b.shot_id}")
    out: dict[str, range] = {}
    for s in ordered:
        lo = max(0, s.start - pad)
        hi = min(total_frames - 1, s.end + pad)
        out[s.shot_id] = range(lo, hi + 1)
    return out


def overlapped_stage_schedule(
    stage_names: list[str] | tuple[str, ...],
    start_frame: float,
    stage_duration: float,
    *,
    overlap: float = 0.25,
) -> list[dict[str, float | str]]:
    """Build causally overlapped disassembly/reassembly stage windows.

    Consecutive stages overlap by an exact fraction `overlap` in [0, 0.5), avoiding
    robotic stop-and-go motion while preserving sequential clearance ordering.
    """
    if not stage_names or stage_duration <= 0.0:
        raise ValueError("Need non-empty stage_names and positive stage_duration")
    if not (0.0 <= overlap < 0.5):
        raise ValueError("overlap must lie in [0.0, 0.5)")
    step = stage_duration * (1.0 - overlap)
    rows: list[dict[str, float | str]] = []
    for idx, name in enumerate(stage_names):
        t0 = start_frame + idx * step
        t1 = t0 + stage_duration
        rows.append({"name": name, "start": t0, "end": t1})
    return rows


def verify_stage_overlap(schedule: list[dict[str, float | str]]) -> list[float]:
    """Measure exact overlap fractions between adjacent stage windows."""
    fracs: list[float] = []
    for a, b in zip(schedule, schedule[1:]):
        dur = float(a["end"]) - float(a["start"])
        if dur <= 0.0:
            raise ValueError("Non-positive stage duration")
        fracs.append((float(a["end"]) - float(b["start"])) / dur)
    return fracs


def solve_reflection_sweep(
    eye: np.ndarray | tuple[float, float, float],
    surface_point: np.ndarray | tuple[float, float, float],
    surface_normal: np.ndarray | tuple[float, float, float],
    distance: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Solve specular light position & ray direction so a strip reflects directly into the eye.

    Returns (light_position, reflected_unit_dir).
    """
    if distance <= 0.0:
        raise ValueError("distance must be positive")
    e = np.asarray(eye, dtype=np.float64)
    p = np.asarray(surface_point, dtype=np.float64)
    n = np.asarray(surface_normal, dtype=np.float64)
    n_norm = float(np.linalg.norm(n))
    if n_norm < 1e-12:
        raise ValueError("Zero surface normal")
    n = n / n_norm
    inc = p - e
    inc_norm = float(np.linalg.norm(inc))
    if inc_norm < 1e-12:
        raise ValueError("Eye coincides with surface point")
    inc = inc / inc_norm
    refl = inc - 2.0 * float(np.dot(inc, n)) * n
    refl = refl / float(np.linalg.norm(refl))
    return p + distance * refl, refl


def evaluate_action_match_splice(
    out_p_prev: np.ndarray,
    out_p_cut: np.ndarray,
    in_p_cut: np.ndarray,
    in_p_next: np.ndarray,
    *,
    cam_out_side: float,
    cam_in_side: float,
    max_splice_gap_px: float = 2.0,
    max_dir_deg: float = 12.0,
    speed_ratio_bounds: tuple[float, float] = (0.65, 1.55),
) -> dict[str, float | bool]:
    """Audit screen-space position, trajectory direction, speed continuity & 180-deg axis across a cut."""
    p0 = np.asarray(out_p_prev, dtype=np.float64)
    p1 = np.asarray(out_p_cut, dtype=np.float64)
    q0 = np.asarray(in_p_cut, dtype=np.float64)
    q1 = np.asarray(in_p_next, dtype=np.float64)
    v_out = p1 - p0
    v_in = q1 - q0
    n_out = float(np.linalg.norm(v_out))
    n_in = float(np.linalg.norm(v_in))
    if n_out < 1e-9 or n_in < 1e-9:
        raise ValueError("Tracked action has zero screen-space velocity across cut")
    gap_px = float(np.linalg.norm(p1 - q0))
    speed_ratio = n_in / n_out
    cross = abs(v_out[0] * v_in[1] - v_out[1] * v_in[0])
    dot = float(np.dot(v_out, v_in))
    dir_deg = math.degrees(math.atan2(cross, dot))
    same_side = (cam_out_side * cam_in_side) > 0.0
    lo_r, hi_r = speed_ratio_bounds
    passed = (
        same_side
        and gap_px <= max_splice_gap_px
        and dir_deg <= max_dir_deg
        and lo_r <= speed_ratio <= hi_r
    )
    return {
        "passed": bool(passed),
        "same_side": bool(same_side),
        "splice_gap_px": gap_px,
        "direction_deg": dir_deg,
        "speed_ratio": speed_ratio,
    }


def _pan_stereo(mono: np.ndarray, pan: float = 0.0) -> np.ndarray:
    angle = (max(-1.0, min(1.0, pan)) + 1.0) * (math.pi / 4.0)
    return np.stack([mono * math.cos(angle), mono * math.sin(angle)], axis=1)


def synthesize_modal_impact(
    freqs_hz: tuple[float, ...],
    decays_s: tuple[float, ...],
    amps: tuple[float, ...],
    *,
    duration_s: float = 0.14,
    rate: int = 48000,
    click_ms: float = 1.6,
    pan: float = 0.0,
    seed: int = 101,
) -> np.ndarray:
    """Synthesize a crisp damped metallic modal impact (hard-stop lock clack, detent click)."""
    n = max(1, int(round(duration_s * rate)))
    t = np.arange(n, dtype=np.float64) / float(rate)
    sig = np.zeros(n, dtype=np.float64)
    for f, tau, a in zip(freqs_hz, decays_s, amps):
        sig += a * np.sin(math.tau * f * t) * np.exp(-t / max(tau, 1e-4))
    rng = np.random.default_rng(seed)
    click_n = min(n, max(1, int(round(click_ms * 0.001 * rate))))
    tc = np.arange(click_n, dtype=np.float64) / float(rate)
    sig[:click_n] += 0.35 * rng.standard_normal(click_n) * np.exp(-tc / max(click_ms * 0.0004, 1e-5))
    peak = float(np.max(np.abs(sig)))
    if peak > 1e-12:
        sig /= peak
    return _pan_stereo(sig, pan)


def synthesize_spring_recoil(
    *,
    base_hz: float = 780.0,
    duration_s: float = 0.22,
    rate: int = 48000,
    pan: float = 0.0,
) -> np.ndarray:
    """Synthesize helical compression-spring release ring with mild pitch settle."""
    n = max(1, int(round(duration_s * rate)))
    t = np.arange(n, dtype=np.float64) / float(rate)
    phase = math.tau * (base_hz * t + 110.0 * (1.0 - np.exp(-t / 0.04)) * 0.04)
    sig = (
        0.55 * np.sin(phase) * np.exp(-t / 0.075)
        + 0.30 * np.sin(2.07 * phase) * np.exp(-t / 0.045)
        + 0.15 * np.sin(3.41 * phase) * np.exp(-t / 0.025)
    )
    peak = float(np.max(np.abs(sig)))
    if peak > 1e-12:
        sig /= peak
    return _pan_stereo(sig, pan)


def normalize_stereo_peak(audio: np.ndarray, *, ceiling_dbfs: float = -1.5) -> np.ndarray:
    """Peak-limit stereo float64 master cleanly below target dBFS ceiling without clipping."""
    arr = np.asarray(audio, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[1] != 2:
        raise ValueError("Expected stereo (N, 2) array")
    if not np.isfinite(arr).all():
        raise ValueError("Non-finite audio sample detected")
    peak = float(np.max(np.abs(arr)))
    ceiling = 10.0 ** (ceiling_dbfs / 20.0)
    if peak > ceiling and peak > 1e-12:
        arr = arr * (ceiling / peak)
    return arr


def write_pcm24_wav(path: Path, stereo: np.ndarray, rate: int = 48000) -> dict[str, float | int]:
    """Write a deterministic 24-bit stereo PCM WAV file using stdlib wave only."""
    clipped = np.clip(stereo, -1.0, 1.0 - 1.0 / (1 << 23))
    ints = np.rint(clipped * ((1 << 23) - 1)).astype(np.int32)
    raw = ints.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(3)
        wf.setframerate(rate)
        wf.writeframes(raw)
    peak = float(np.max(np.abs(stereo))) if stereo.size else 0.0
    rms = float(np.sqrt(np.mean(stereo ** 2))) if stereo.size else 0.0
    return {
        "samples": int(stereo.shape[0]),
        "rate": int(rate),
        "peak_dbfs": round(20.0 * math.log10(max(peak, 1e-12)), 2),
        "rms_dbfs": round(20.0 * math.log10(max(rms, 1e-12)), 2),
    }
