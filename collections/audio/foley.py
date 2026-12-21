"""R01, P04, P09. Recorded-take contact placement (baseline) + labeled temp sketch generators.

Research discipline (R01 L7/L16, R09 L11, P04 L6/L24/L36-37):
- Baseline workflow is placing real recorded foley takes by their internal contact point
  (`contact_offset_samples`, NEVER treating sample 0 of a take as the contact instant).
- Procedural generators below (`wood_stress`, `bronze_latch`, `shutter_slide`, `room_tone`)
  are explicitly labeled TEMP/PLACEHOLDER SKETCHES for offline A/B comparison before
  replacing with recorded takes — not a general in-house DAW or sound-effect suite.
- Sample quantization delegates directly to `collections/edit/cuts.boundary` (single clock).
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import math
import sys
import wave

import numpy as np

HERE = Path(__file__).resolve().parent
EDIT_DIR = HERE.parent / "edit"
if str(EDIT_DIR) not in sys.path:
    sys.path.insert(0, str(EDIT_DIR))
import cuts as cuts_mod  # noqa: E402

RATE = 48000
TAU = 2.0 * math.pi
SKETCH_VERSION = "temp-sketch-0.2"


def event_sample(frame: int | float | str | Fraction, fps: str | int | Fraction = "24", rate: int = RATE) -> int:
    """Delegate rational frame->sample quantization to `collections/edit/cuts.boundary`."""
    return cuts_mod.boundary(frame, fps=str(fps), rate=rate)


def smooth_ramp(x: np.ndarray) -> np.ndarray:
    u = np.clip(x, 0.0, 1.0)
    return u * u * (3.0 - 2.0 * u)


def pan_buffer(duration_s: float, rate: int = RATE) -> np.ndarray:
    n = round(float(duration_s) * rate)
    if n <= 0:
        raise ValueError("Duration must yield at least one sample")
    return np.zeros((n, 2), dtype=np.float64)


def load_take(wav_path: Path, expected_rate: int = RATE) -> np.ndarray:
    """Load a recorded mono or stereo WAV take (uses soundfile if installed, else stdlib wave)."""
    path = Path(wav_path)
    try:
        import soundfile as sf  # lazy import so pure-CPU tests work on minimal runtimes

        data, sr = sf.read(path, dtype="float64", always_2d=False)
    except ImportError:
        with wave.open(str(path), "rb") as w:
            sr = w.getframerate()
            nch = w.getnchannels()
            sw = w.getsampwidth()
            raw = w.readframes(w.getnframes())
        if sw == 2:
            arr = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
        elif sw == 4:
            arr = np.frombuffer(raw, dtype="<i4").astype(np.float64) / 2147483648.0
        else:
            raise RuntimeError(f"Unsupported PCM width {sw} without soundfile")
        data = arr.reshape(-1, nch) if nch > 1 else arr
    if sr != expected_rate:
        raise ValueError(f"{path}: expected {expected_rate} Hz, got {sr} Hz")
    return np.asarray(data, dtype=np.float64)


def place_take(
    track: np.ndarray,
    anchor_sample: int,
    signal: np.ndarray,
    contact_offset_samples: int = 0,
    gain: float = 1.0,
    pan: float | np.ndarray = 0.0,
    *,
    event_id: str = "",
    anchor_name: str = "",
    source_kind: str = "recorded_take",
    seed: int | None = None,
    generator_version: str = "",
) -> dict:
    """Place a recorded take or temp sketch by aligning its internal contact point to `anchor_sample`.

    Per P04 L24 & R01 L16: `contact_offset_samples` marks the actual contact sample inside
    `signal` (e.g. 1,440 samples = 30 ms pre-contact lead), so the take begins at
    `placed_start_sample = anchor_sample - contact_offset_samples` and the contact lands
    precisely on `anchor_sample`. Returns a structured placement audit record for the manifest.
    """
    if contact_offset_samples < 0:
        raise ValueError("contact_offset_samples must be non-negative")
    sig = np.asarray(signal, dtype=np.float64)
    if track.ndim != 2 or track.shape[1] != 2:
        raise ValueError("track must have shape (N, 2)")
    if sig.ndim == 2 and sig.shape[1] not in (1, 2):
        raise ValueError("signal must be mono or stereo")
    if len(sig) == 0:
        return {
            "event_id": event_id,
            "anchor_name": anchor_name,
            "anchor_sample": int(anchor_sample),
            "contact_offset_samples": int(contact_offset_samples),
            "placed_start_sample": int(anchor_sample) - int(contact_offset_samples),
            "written_range": [len(track), len(track)],
            "gain": float(gain),
            "source_kind": source_kind,
            "seed": seed,
            "generator_version": generator_version,
        }
    if contact_offset_samples >= len(sig):
        raise ValueError("contact_offset_samples exceeds signal length")

    placed_start = int(anchor_sample) - int(contact_offset_samples)
    src_offset = max(0, -placed_start)
    dst_start = max(0, placed_start)
    count = min(len(sig) - src_offset, len(track) - dst_start)

    if count > 0 and dst_start < len(track):
        if sig.ndim == 2 and sig.shape[1] == 2:
            seg = sig[src_offset : src_offset + count]
            track[dst_start : dst_start + count] += float(gain) * seg
        else:
            seg = sig.reshape(-1)[src_offset : src_offset + count]
            pan_arr = np.asarray(pan, dtype=np.float64)
            if pan_arr.ndim == 0:
                theta = (float(np.clip(pan_arr, -1.0, 1.0)) + 1.0) * (math.pi * 0.25)
                track[dst_start : dst_start + count, 0] += float(gain) * math.cos(theta) * seg
                track[dst_start : dst_start + count, 1] += float(gain) * math.sin(theta) * seg
            else:
                p = np.clip(pan_arr.reshape(-1)[src_offset : src_offset + count], -1.0, 1.0)
                theta = (p + 1.0) * (math.pi * 0.25)
                track[dst_start : dst_start + count, 0] += float(gain) * np.cos(theta) * seg
                track[dst_start : dst_start + count, 1] += float(gain) * np.sin(theta) * seg

    return {
        "event_id": event_id,
        "anchor_name": anchor_name,
        "anchor_sample": int(anchor_sample),
        "contact_offset_samples": int(contact_offset_samples),
        "placed_start_sample": placed_start,
        "written_range": [dst_start, dst_start + max(0, count)],
        "gain": float(gain),
        "source_kind": source_kind,
        "seed": seed,
        "generator_version": generator_version,
    }


def place_stereo(
    track: np.ndarray,
    start_sample: int,
    signal: np.ndarray,
    gain: float = 1.0,
    pan: float | np.ndarray = 0.0,
    contact_offset_samples: int = 0,
) -> tuple[int, int]:
    """Compatibility wrapper over `place_take` returning the written [start, end) sample span."""
    rec = place_take(
        track,
        anchor_sample=start_sample,
        signal=signal,
        contact_offset_samples=contact_offset_samples,
        gain=gain,
        pan=pan,
    )
    return tuple(rec["written_range"])


def band_noise(n: int, lo_hz: float, hi_hz: float, rate: int = RATE, rng: np.random.Generator | None = None) -> np.ndarray:
    """Deterministic zero-phase FFT bandpass noise normalized to unit RMS."""
    if n <= 0 or lo_hz <= 0 or hi_hz <= lo_hz:
        raise ValueError("Invalid bandpass parameters")
    gen = rng if rng is not None else np.random.default_rng(101)
    x = np.fft.rfft(gen.normal(size=n))
    f = np.fft.rfftfreq(n, 1.0 / rate)
    filt = (1.0 - np.exp(-((f / lo_hz) ** 4))) * np.exp(-((f / hi_hz) ** 3))
    y = np.fft.irfft(x * filt, n)
    rms = float(np.sqrt(np.mean(y * y)))
    return y / max(rms, 1e-12)


def wood_stress(
    duration_s: float,
    rate: int = RATE,
    seed: int = 4101,
    load_curve: np.ndarray | None = None,
    creak_count: int = 11,
) -> np.ndarray:
    """TEMP SKETCH (placeholder for recorded timber foley): stick-slip load creak."""
    n = round(float(duration_s) * rate)
    if n <= 0:
        raise ValueError("duration_s must be positive")
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float64) / rate
    if load_curve is None:
        env = smooth_ramp(t / max(0.25 * duration_s, 0.05)) * smooth_ramp((duration_s - t) / max(0.18 * duration_s, 0.05))
    else:
        raw = np.asarray(load_curve, dtype=np.float64).reshape(-1)
        env = np.interp(np.linspace(0.0, 1.0, n), np.linspace(0.0, 1.0, len(raw)), np.clip(raw, 0.0, 1.0))

    out = np.zeros(n, dtype=np.float64)
    weights = np.maximum(env, 0.0) ** 1.35
    total_w = float(weights.sum())
    if total_w > 0 and creak_count > 0:
        cdf = np.cumsum(weights) / total_w
        picks = np.sort(rng.uniform(0.08, 0.94, size=creak_count))
        idxs = np.searchsorted(cdf, picks)
        modes = [(168.0, 0.52, 0.036), (312.0, 0.34, 0.025), (545.0, 0.22, 0.016), (985.0, 0.14, 0.009)]
        for k, idx in enumerate(idxs):
            grain_len = min(round(0.095 * rate), n - int(idx))
            if grain_len < 16:
                continue
            gt = np.arange(grain_len, dtype=np.float64) / rate
            pitch_jit = rng.uniform(0.91, 1.09)
            grain = np.zeros(grain_len, dtype=np.float64)
            for f0, w, tau in modes:
                f = f0 * pitch_jit * (1.0 - 0.04 * (1.0 - np.exp(-gt / 0.018)))
                grain += w * np.sin(TAU * f * gt + rng.uniform(-0.3, 0.3)) * np.exp(-gt / tau)
            scrape = band_noise(grain_len, 420.0, 2200.0, rate, rng) * np.exp(-gt / 0.011) * 0.18
            amp = (0.35 + 0.65 * env[int(idx)]) * (0.7 + 0.3 * math.sin(k * 1.7 + 0.5))
            win = smooth_ramp(gt / 0.0018) * smooth_ramp((gt[-1] - gt) / 0.012)
            out[int(idx) : int(idx) + grain_len] += amp * (grain + scrape) * win

    bed = (
        0.10 * band_noise(n, 130.0, 440.0, rate, rng)
        + 0.055 * band_noise(n, 480.0, 1650.0, rate, rng)
    ) * (env ** 1.2)
    out += bed
    peak = float(np.max(np.abs(out)))
    return out / max(peak, 1e-9) * 0.65


def bronze_latch(
    rate: int = RATE,
    seed: int = 4201,
    base_hz: float = 293.6648,
    ring_s: float = 2.6,
    bright: float = 0.85,
) -> dict[str, np.ndarray]:
    """TEMP SKETCH (placeholder for recorded bronze latch take): transient, body, modal ring.

    Beating depth is intentionally restrained (`0.94 / 0.06` with faster secondary decay)
    so the ring envelope decays monotonically without phantom re-swell ("第二道机关", R01 L6/L26).
    """
    n = round(float(ring_s) * rate)
    if n < 64:
        raise ValueError("ring_s too short")
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float64) / rate

    # 1) Crisp metallic strike transient (~12 ms).
    trans_len = min(n, round(0.032 * rate))
    tt = t[:trans_len]
    click_noise = band_noise(trans_len, 1800.0, 8800.0, rate, rng) * np.exp(-tt / 0.0028)
    click_ping = (
        0.55 * np.sin(TAU * 3920.0 * tt) * np.exp(-tt / 0.0042)
        + 0.35 * np.sin(TAU * 6410.0 * tt + 0.4) * np.exp(-tt / 0.0024)
    )
    transient = np.zeros(n, dtype=np.float64)
    transient[:trans_len] = (0.68 * click_noise + 0.42 * click_ping) * smooth_ramp(tt / 0.00045) * smooth_ramp((tt[-1] - tt) / 0.004)
    transient /= max(float(np.max(np.abs(transient))), 1e-9)
    transient *= 0.72

    # 2) Heavy bronze/timber mount body thud.
    body_len = min(n, round(0.42 * rate))
    bt = t[:body_len]
    body_sig = (
        0.82 * np.sin(TAU * (76.0 * bt + 0.85 * (1.0 - np.exp(-28.0 * bt)))) * np.exp(-bt / 0.085)
        + 0.36 * np.sin(TAU * 148.0 * bt + 0.25) * np.exp(-bt / 0.055)
    )
    body = np.zeros(n, dtype=np.float64)
    body[:body_len] = body_sig * smooth_ramp(bt / 0.0025) * smooth_ramp((bt[-1] - bt) / 0.04)
    body /= max(float(np.max(np.abs(body))), 1e-9)
    body *= 0.56

    # 3) Monotonically decaying inharmonic bronze modal ring (zero phantom re-swell).
    ring = np.zeros(n, dtype=np.float64)
    partials = [
        (1.000, 0.88, 1.00, 0.28),
        (2.005, 0.48, 0.78, 0.35),
        (2.719, 0.21, 0.55, 0.50),
        (3.996, 0.19, 0.58, 0.65),
        (5.368, 0.13, 0.30, 0.80),
        (6.012, 0.09, 0.40, 0.90),
        (8.790, 0.05, 0.20, 1.20),
    ]
    base_decay = max(0.35, ring_s * 0.40)
    for i, (ratio, weight, rel_decay, beat_hz) in enumerate(partials):
        freq = base_hz * ratio
        if freq >= 0.42 * rate:
            continue
        ph = rng.uniform(-0.18, 0.18)
        p = TAU * freq * t + ph + 0.08 * (1.0 - np.exp(-24.0 * t))
        # Restrained secondary split decays faster so energy envelope never re-swells.
        main_env = np.exp(-t / (rel_decay * base_decay))
        sub_env = np.exp(-t / (0.45 * rel_decay * base_decay))
        mode = 0.94 * np.sin(p) * main_env + 0.06 * np.sin(p + TAU * beat_hz * t) * sub_env
        ring += weight * (bright if i > 1 else 1.0) * mode
    ring *= smooth_ramp(t / 0.0075) * smooth_ramp((ring_s - t) / min(0.22, ring_s * 0.2))
    ring /= max(float(np.max(np.abs(ring))), 1e-9)
    ring *= 0.62

    combined = transient + body + ring
    return {
        "transient": transient,
        "body": body,
        "ring": ring,
        "combined": combined,
        "contact_offset_samples": 0,
        "seed": int(seed),
        "generator_version": SKETCH_VERSION,
    }


def shutter_slide(
    duration_s: float,
    velocity_mps: np.ndarray | None = None,
    reference_speed_mps: float = 0.15,
    rate: int = RATE,
    seed: int = 4301,
) -> np.ndarray:
    """TEMP SKETCH (placeholder for recorded metal slide foley): preserves raw physical speed.

    Per P09 L9: does NOT divide `velocity_mps` by its own peak. Amplitude and high-frequency
    brightness scale directly against `reference_speed_mps` (m/s), staying strictly zero when stopped.
    """
    n = round(float(duration_s) * rate)
    if n <= 0 or reference_speed_mps <= 0:
        raise ValueError("duration_s and reference_speed_mps must be positive")
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float64) / rate
    if velocity_mps is None:
        u = t / duration_s
        vel_rel = np.sin(math.pi * np.clip(u, 0.0, 1.0)) ** 1.4
    else:
        raw = np.abs(np.asarray(velocity_mps, dtype=np.float64).reshape(-1))
        scaled = raw / float(reference_speed_mps)
        vel_rel = np.interp(np.linspace(0.0, 1.0, n), np.linspace(0.0, 1.0, len(scaled)), scaled)

    low_rub = band_noise(n, 240.0, 920.0, rate, rng)
    bronze_hiss = band_noise(n, 1650.0, 5400.0, rate, rng)
    rail_res = np.sin(TAU * 432.0 * t) * 0.14 + np.sin(TAU * 876.0 * t + 0.5) * 0.08
    # Fixed physical gain calibration (no per-call peak renormalization).
    sig = 0.14 * vel_rel * (
        0.48 * low_rub
        + 0.34 * bronze_hiss * np.sqrt(np.maximum(vel_rel, 0.0))
        + rail_res * np.minimum(vel_rel ** 1.3, 2.5)
    )
    sig *= (vel_rel > 1e-6).astype(np.float64)
    return np.clip(sig, -0.95, 0.95)


def room_tone(duration_s: float, rate: int = RATE, seed: int = 4601, exterior_rain: float = 0.0) -> np.ndarray:
    """TEMP SKETCH (placeholder for recorded room tone): subtle stereo architectural noise floor."""
    n = round(float(duration_s) * rate)
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float64) / rate
    tr = np.zeros((n, 2), dtype=np.float64)
    for ch in range(2):
        air = (
            0.0048 * band_noise(n, 48.0, 210.0, rate, rng)
            + 0.0022 * band_noise(n, 220.0, 1200.0, rate, rng) * (0.85 + 0.15 * np.sin(TAU * 0.23 * t + ch * 1.4))
        )
        if exterior_rain > 0.0:
            rain = (
                0.0055 * band_noise(n, 850.0, 4800.0, rate, rng)
                + 0.0030 * band_noise(n, 4200.0, 10500.0, rate, rng)
            ) * (0.78 + 0.22 * np.sin(TAU * 0.17 * t + ch * 2.1))
            air += float(exterior_rain) * rain
        tr[:, ch] = air
    return tr
