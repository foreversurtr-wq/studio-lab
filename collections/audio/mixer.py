"""R01, R10, P09. Multi-bus stem mixer, shared acoustic space returns, sidechain ducking,
W3C RBJ biquad EQ, zero-padded linear 4x True Peak, and FFmpeg EBU R128 loudness verification.

Key invariants (R01, R10, P09):
- Dry stems and shared acoustic `Space` return are strictly separated. Active sends
  reject direct energy >= 1e-6 of total in the first 5 ms and suspicious late peaks.
- Shifting any dry event leaves untouched stems bit-exact while `Space` and sidechain follow.
- Manifest records send gains, per-event anchor & contact offset metadata, seeds/versions,
  IR inspection stats, sidechain detector/tap config, and optional encoded-file true peak.
"""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import math
import os
import re
import subprocess
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from foley import RATE, band_noise, smooth_ramp  # noqa: E402


def _run_sidechain_duck(bed: np.ndarray, key_mono: np.ndarray, rate: int, *, threshold: float, ratio: float, attack: float, release: float) -> np.ndarray:
    """Invoke collections/audio/duck.duck when soundfile is available, else direct FFmpeg sidechaincompress."""
    prev_ff = os.environ.get("FFMPEG_BIN")
    os.environ["FFMPEG_BIN"] = ffmpeg_bin()
    try:
        try:
            import duck as duck_mod

            return duck_mod.duck(bed, key_mono, rate, threshold=threshold, ratio=ratio, attack=attack, release=release)
        except ImportError:
            b = np.asarray(bed, dtype="float32")
            k = np.asarray(key_mono, dtype="float32").reshape(-1)
            if b.ndim == 1:
                b = b[:, None]
            packed = np.column_stack((b, k)).astype("<f4")
            ch = b.shape[1]
            src = "mono|c0=c0" if ch == 1 else "stereo|c0=c0|c1=c1"
            graph = (
                f"[0:a]asplit=2[b][c];[b]pan={src}[bed];[c]pan=mono|c0=c{ch}[key];"
                f"[bed][key]sidechaincompress=threshold={float(threshold)}:ratio={float(ratio)}:"
                f"attack={float(attack)}:release={float(release)}:knee=1:detection=peak[print]"
            )
            cmd = [ffmpeg_bin(), "-v", "error", "-nostdin", "-f", "f32le", "-ar", str(rate),
                   "-ac", str(ch + 1), "-i", "pipe:0", "-filter_complex", graph,
                   "-map", "[print]", "-f", "f32le", "pipe:1"]
            data = subprocess.run(cmd, input=packed.tobytes(), stdout=subprocess.PIPE, check=True).stdout
            return np.frombuffer(data, "<f4").reshape(-1, ch)
    finally:
        if prev_ff is None:
            os.environ.pop("FFMPEG_BIN", None)
        else:
            os.environ["FFMPEG_BIN"] = prev_ff


def ffmpeg_bin() -> str:
    hb = Path("/opt/homebrew/bin/ffmpeg")
    return os.getenv("FFMPEG_BIN", str(hb) if hb.is_file() else "ffmpeg")


def room_ir(
    duration_s: float = 2.2,
    rate: int = RATE,
    rt60_mid: float = 0.85,
    rt60_low: float = 1.25,
    predelay_ms: float = 14.0,
    seed: int = 5101,
    early_taps: list[tuple[float, float, float]] | None = None,
) -> np.ndarray:
    """Deterministic stereo room IR with discrete early reflections + diffuse tail.

    Direct window (< predelay) is strictly zero so dry stems + wet Space never comb-filter.
    """
    n = round(float(duration_s) * rate)
    if n < 256:
        raise ValueError("IR duration too short")
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float64) / rate
    predelay_s = max(0.006, float(predelay_ms) / 1000.0)
    tau_mid = max(0.05, float(rt60_mid) / 6.907755278982137)
    tau_low = max(0.08, float(rt60_low) / 6.907755278982137)

    ir = np.zeros((n, 2), dtype=np.float64)
    tail_onset = smooth_ramp((t - predelay_s) / 0.065) * smooth_ramp((duration_s - t) / 0.16)
    for ch in range(2):
        mid = band_noise(n, 280.0, 4400.0, rate, rng) * np.exp(-np.maximum(t - predelay_s, 0.0) / tau_mid)
        low = band_noise(n, 110.0, 950.0, rate, rng) * np.exp(-np.maximum(t - predelay_s, 0.0) / tau_low)
        diffuse = (0.72 * mid + 0.54 * low) * tail_onset
        norm = float(np.linalg.norm(diffuse))
        if norm > 1e-12:
            diffuse *= 0.48 / norm
        ir[:, ch] = diffuse

    taps = early_taps if early_taps is not None else [
        (0.016, 0.14, 0.05),
        (0.029, 0.06, -0.13),
        (0.044, -0.10, 0.09),
        (0.067, 0.08, 0.07),
        (0.091, -0.06, -0.05),
    ]
    for dt, gl, gr in taps:
        idx = round(float(dt) * rate)
        if 1 <= idx < n:
            ir[idx, 0] += float(gl)
            ir[idx, 1] += float(gr)

    # Guarantee zero direct window (< 5 ms) to prevent comb filtering (R10 L9).
    ir[: round(0.005 * rate), :] = 0.0
    return ir


def inspect_ir(ir: np.ndarray, rate: int = RATE, direct_window_ms: float = 5.0) -> dict:
    """Measure direct energy and flag possible reversal by the first maximum of channel-summed power.

    For responses longer than 20 ms, a peak in the final quarter is a heuristic.
    Deliberate late reflections can also trigger it.
    """
    h = np.asarray(ir, dtype=np.float64)
    mag = np.max(np.abs(h), axis=1) if h.ndim == 2 else np.abs(h)
    nz = np.flatnonzero(mag > 1e-12)
    direct_n = min(len(h), max(1, round((direct_window_ms / 1000.0) * rate)))
    energy = np.sum(h * h, axis=1) if h.ndim == 2 else h * h
    total_e = float(energy.sum())
    direct_e = float(energy[:direct_n].sum())
    peak = int(np.argmax(energy)) if total_e > 0 else -1
    ratio = direct_e / max(total_e, 1e-18)
    return {
        "length_samples": int(len(h)),
        "first_nonzero_sample": int(nz[0]) if len(nz) else -1,
        "direct_window_ms": float(direct_window_ms),
        "early_direct_energy_ratio": ratio,
        "direct_peak_removed": bool(ratio < 1e-6),
        "peak_energy_sample": peak,
        "late_peak": bool(len(h) > 0.020 * rate and 4 * peak >= 3 * len(h)),
        "normalization": "diffuse_l2_0.48_plus_early_taps",
    }


def biquad_coeffs(
    kind: str,
    fc_hz: float,
    rate: int = RATE,
    q: float = 0.70710678,
    gain_db: float = 0.0,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """W3C Audio EQ Cookbook (RBJ) biquad filter coefficients (R10 L13)."""
    if fc_hz <= 0 or fc_hz >= 0.5 * rate or q <= 0:
        raise ValueError("Invalid biquad fc_hz, rate, or Q")
    w0 = 2.0 * math.pi * fc_hz / rate
    cw = math.cos(w0)
    sw = math.sin(w0)
    alpha = sw / (2.0 * q)
    a_amp = 10.0 ** (gain_db / 40.0)

    if kind == "lowpass":
        b0, b1, b2 = (1.0 - cw) * 0.5, 1.0 - cw, (1.0 - cw) * 0.5
        a0, a1, a2 = 1.0 + alpha, -2.0 * cw, 1.0 - alpha
    elif kind == "highpass":
        b0, b1, b2 = (1.0 + cw) * 0.5, -(1.0 + cw), (1.0 + cw) * 0.5
        a0, a1, a2 = 1.0 + alpha, -2.0 * cw, 1.0 - alpha
    elif kind == "peaking":
        b0, b1, b2 = 1.0 + alpha * a_amp, -2.0 * cw, 1.0 - alpha * a_amp
        a0, a1, a2 = 1.0 + alpha / a_amp, -2.0 * cw, 1.0 - alpha / a_amp
    elif kind == "lowshelf":
        beta = 2.0 * math.sqrt(a_amp) * alpha
        b0 = a_amp * ((a_amp + 1.0) - (a_amp - 1.0) * cw + beta)
        b1 = 2.0 * a_amp * ((a_amp - 1.0) - (a_amp + 1.0) * cw)
        b2 = a_amp * ((a_amp + 1.0) - (a_amp - 1.0) * cw - beta)
        a0 = (a_amp + 1.0) + (a_amp - 1.0) * cw + beta
        a1 = -2.0 * ((a_amp - 1.0) + (a_amp + 1.0) * cw)
        a2 = (a_amp + 1.0) + (a_amp - 1.0) * cw - beta
    elif kind == "highshelf":
        beta = 2.0 * math.sqrt(a_amp) * alpha
        b0 = a_amp * ((a_amp + 1.0) + (a_amp - 1.0) * cw + beta)
        b1 = -2.0 * a_amp * ((a_amp - 1.0) + (a_amp + 1.0) * cw)
        b2 = a_amp * ((a_amp + 1.0) + (a_amp - 1.0) * cw - beta)
        a0 = (a_amp + 1.0) - (a_amp - 1.0) * cw + beta
        a1 = 2.0 * ((a_amp - 1.0) - (a_amp + 1.0) * cw)
        a2 = (a_amp + 1.0) - (a_amp - 1.0) * cw - beta
    else:
        raise ValueError(f"Unsupported biquad kind: {kind!r}")
    return (b0 / a0, b1 / a0, b2 / a0), (1.0, a1 / a0, a2 / a0)


def apply_biquad(signal: np.ndarray, kind: str, fc_hz: float, rate: int = RATE, q: float = 0.70710678, gain_db: float = 0.0) -> np.ndarray:
    """Apply a causal W3C RBJ biquad with the response length set by the slowest pole."""
    x = np.asarray(signal, dtype=np.float64)
    was_1d = x.ndim == 1
    if was_1d:
        x = x[:, None]
    (b0, b1, b2), (_, a1, a2) = biquad_coeffs(kind, fc_hz, rate, q, gain_db)
    n = len(x)
    # For z² + a1*z + a2, only a conjugate pair shares radius sqrt(a2).
    # With real poles take the larger modulus, including when a2 is negative.
    discriminant = a1 * a1 - 4.0 * a2
    r = (abs(a1) + math.sqrt(discriminant)) * 0.5 if discriminant >= 0.0 else math.sqrt(a2)
    est_len = n if r >= 0.9999 else min(n, max(256, math.ceil(-15.0 / math.log10(max(r, 1e-12))) + 128))
    h = np.zeros(est_len, dtype=np.float64)
    y1 = y2 = 0.0
    quiet = 0
    used = est_len
    for i in range(est_len):
        x0 = 1.0 if i == 0 else 0.0
        x1 = 1.0 if i == 1 else 0.0
        x2 = 1.0 if i == 2 else 0.0
        y0 = b0 * x0 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        h[i] = y0
        y2, y1 = y1, y0
        if i > 64 and abs(y0) < 1e-15:
            quiet += 1
            if quiet >= 64:
                used = i + 1
                break
        else:
            quiet = 0
    h = h[:used]
    n_fft = 1 << (n + len(h) - 1).bit_length()
    H = np.fft.rfft(h, n_fft)
    out = np.empty_like(x)
    for ch in range(x.shape[1]):
        out[:, ch] = np.fft.irfft(np.fft.rfft(x[:, ch], n_fft) * H, n_fft)[:n]
    return out[:, 0] if was_1d else out


def convolve_stereo(signal: np.ndarray, ir: np.ndarray) -> np.ndarray:
    """Exact linear FFT convolution (pure NumPy), truncated to len(signal)."""
    sig = np.asarray(signal, dtype=np.float64)
    h = np.asarray(ir, dtype=np.float64)
    if sig.ndim != 2 or sig.shape[1] != 2 or h.ndim != 2 or h.shape[1] != 2:
        raise ValueError("Expected stereo arrays of shape (N, 2)")
    n_out = len(sig)
    n_fft = 1 << (n_out + len(h) - 1).bit_length()
    mono = 0.5 * (sig[:, 0] + sig[:, 1])
    wet = np.zeros_like(sig)
    for ch in range(2):
        feed = 0.68 * mono + 0.32 * sig[:, ch]
        wet[:, ch] = np.fft.irfft(np.fft.rfft(feed, n_fft) * np.fft.rfft(h[:, ch], n_fft), n_fft)[:n_out]
    return wet


def true_peak_dbtp(stereo: np.ndarray, rate: int = RATE, oversample: int = 4) -> float:
    """ITU-R BS.1770 Annex 2 4x polyphase windowed-sinc FIR true-peak estimator in dBTP.

    Uses a symmetric linear FIR polyphase bank (25 taps/phase, Kaiser beta=6.0, zero-padded
    convolution) so non-periodic signals have zero circular FFT wraparound.
    """
    x = np.asarray(stereo, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    n = len(x)
    if n == 0:
        return -float("inf")
    m = int(oversample)
    half_taps = 12  # symmetric -12..+12 (25 taps per phase, flat passband to 0.002 dB)
    k = np.arange(-half_taps, half_taps + 1, dtype=np.float64)
    win = np.kaiser(len(k), 6.0)
    kernels = []
    for p in range(m):
        frac = p / m
        h = np.sinc(k - frac) * win
        h /= float(np.sum(h))
        kernels.append(h)

    peak = float(np.max(np.abs(x)))
    for ch in range(x.shape[1]):
        sig = x[:, ch]
        for p in range(1, m):
            y = np.convolve(sig, kernels[p], mode="same")
            peak = max(peak, float(np.max(np.abs(y))))
    return -float("inf") if peak <= 1e-12 else 20.0 * math.log10(peak)


def measure_loudness(audio_path: Path) -> dict[str, float]:
    """Measure real ITU-R BS.1770 Integrated LUFS, LRA, and True Peak via FFmpeg ebur128."""
    cmd = [
        ffmpeg_bin(),
        "-v",
        "info",
        "-nostdin",
        "-i",
        str(audio_path),
        "-af",
        "ebur128=peak=true",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
    text = proc.stderr
    summary_idx = text.rfind("Summary:")
    tail = text[summary_idx:] if summary_idx >= 0 else text

    def _grab(pattern: str) -> float:
        m = re.search(pattern, tail)
        return float(m.group(1)) if m else float("nan")

    return {
        "integrated_lufs": _grab(r"I:\s*([-+]?\d+(?:\.\d+)?)\s*LUFS"),
        "lra_lu": _grab(r"LRA:\s*([-+]?\d+(?:\.\d+)?)\s*LU"),
        "true_peak_dbtp": _grab(r"Peak:\s*([-+]?\d+(?:\.\d+)?)\s*dBFS"),
    }


def measure_encoded_loudness(wav_path: Path, codec: str = "aac", bitrate: str = "192k") -> dict[str, float]:
    """Encode a WAV master to a delivery codec (e.g. AAC/ALAC) and re-measure decoded EBU R128 (R10 L18)."""
    with TemporaryDirectory() as tmp:
        ext = ".m4a"
        enc = Path(tmp) / f"delivery{ext}"
        cmd = [ffmpeg_bin(), "-v", "error", "-nostdin", "-y", "-i", str(wav_path), "-c:a", codec]
        if codec == "aac":
            cmd.extend(["-b:a", bitrate])
        cmd.append(str(enc))
        subprocess.run(cmd, check=True)
        res = measure_loudness(enc)
        res["codec"] = codec
        return res


def mix_session(
    stems: dict[str, np.ndarray],
    send_gains: dict[str, float] | None = None,
    rate: int = RATE,
    ir: np.ndarray | None = None,
    sidechain: dict | None = None,
    master_gain: float = 1.0,
    fade_in_s: float = 0.015,
    fade_out_s: float = 0.04,
    events: list[dict] | None = None,
    anchor_meta: dict | None = None,
    eq_chain: list[dict] | None = None,
    aux_stems: dict[str, np.ndarray] | None = None,
    *,
    reject_direct_spike: bool = True,
) -> dict:
    """Compute shared Space, optional sidechain ducking, and the linear master mix.

    Only nonzero sends from present stems use the IR. Set reject_direct_spike=False
    to allow direct sound or a late peak while retaining the inspection results.
    """
    if not stems:
        raise ValueError("stems cannot be empty")
    lengths = {len(v) for v in stems.values()}
    if len(lengths) != 1:
        raise ValueError(f"All stems must share identical length, got {lengths}")
    n = next(iter(lengths))

    work: dict[str, np.ndarray] = {}
    for name, arr in stems.items():
        a = np.asarray(arr, dtype=np.float64)
        if a.ndim == 1:
            a = np.column_stack((a, a))
        if a.shape != (n, 2) or not np.isfinite(a).all():
            raise ValueError(f"Stem {name!r} must be finite (N, 2)")
        work[name] = a.copy()

    # Optional explicit per-stem RBJ EQ steps (R10 L13: order, kind, fc, Q, gain_db recorded).
    applied_eq: list[dict] = []
    for step in eq_chain or []:
        sname = step["stem"]
        if sname not in work:
            raise ValueError(f"EQ target stem {sname!r} not found")
        work[sname] = apply_biquad(
            work[sname],
            kind=step["kind"],
            fc_hz=float(step["fc_hz"]),
            rate=rate,
            q=float(step.get("q", 0.70710678)),
            gain_db=float(step.get("gain_db", 0.0)),
        )
        applied_eq.append(
            {
                "stem": sname,
                "kind": step["kind"],
                "fc_hz": float(step["fc_hz"]),
                "q": float(step.get("q", 0.70710678)),
                "gain_db": float(step.get("gain_db", 0.0)),
                "rate": int(rate),
            }
        )

    # Optional sidechain ducking on a designated bed stem (R10 L8/L16).
    neutral_beds: dict[str, np.ndarray] = {}
    sidechain_record: dict | None = None
    if sidechain is not None:
        bed_name = sidechain["bed"]
        key_name = sidechain["key"]
        if bed_name not in work or key_name not in work:
            raise ValueError("Sidechain bed and key must exist in stems")
        key_role = sidechain.get("key_role", "sfx")
        neutral_name = f"{bed_name}_ME_neutral" if key_role == "dialogue" else f"{bed_name}_unkeyed_neutral"
        neutral_beds[neutral_name] = work[bed_name].copy()
        input_gain_db = float(sidechain.get("input_gain_db", 0.0))
        key_scale = 10.0 ** (input_gain_db / 20.0)
        # Link channel power before envelope detection so opposite polarities never cancel.
        key = work[key_name]
        key_mono = np.sqrt(0.5 * (key[:, 0] ** 2 + key[:, 1] ** 2)) * key_scale
        ducked = _run_sidechain_duck(
            work[bed_name].astype(np.float32),
            key_mono.astype(np.float32),
            rate,
            threshold=sidechain.get("threshold", 0.06),
            ratio=sidechain.get("ratio", 4.0),
            attack=sidechain.get("attack", 15.0),
            release=sidechain.get("release", 220.0),
        )
        work[bed_name] = ducked.astype(np.float64)
        sidechain_record = {
            "bed": bed_name,
            "key": key_name,
            "key_role": key_role,
            "neutral_bed_name": neutral_name,
            "sum_tap": "sqrt(0.5*(L^2+R^2))_pre_fader",
            "input_gain_db": input_gain_db,
            "threshold": float(sidechain.get("threshold", 0.06)),
            "ratio": float(sidechain.get("ratio", 4.0)),
            "attack_ms": float(sidechain.get("attack", 15.0)),
            "release_ms": float(sidechain.get("release", 220.0)),
        }

    # Shared acoustic space return computed strictly from dry send bus (R10 L9).
    sends = {k: float(v) for k, v in (send_gains or {}).items()}
    ir_meta: dict = {}
    active_sends = {name: g for name, g in sends.items() if name in work and g != 0.0}
    if active_sends:
        active_ir = ir if ir is not None else room_ir(rate=rate)
        ir_meta = inspect_ir(active_ir, rate=rate)
        ir_meta["reject_direct_spike"] = reject_direct_spike
        if reject_direct_spike and not ir_meta["direct_peak_removed"]:
            raise ValueError(
                f"IR direct spike in first {ir_meta['direct_window_ms']:g} ms "
                f"(energy ratio {ir_meta['early_direct_energy_ratio']:.6g}). "
                "Strip direct sound or explicitly set reject_direct_spike=False."
            )
        if reject_direct_spike and ir_meta["late_peak"]:
            raise ValueError(
                f"IR late peak at sample {ir_meta['peak_energy_sample']} in the final quarter. "
                "Check for reversal or explicitly set reject_direct_spike=False."
            )
        feed = np.zeros((n, 2), dtype=np.float64)
        for name, g in active_sends.items():
            feed += g * work[name]
        work["Space"] = convolve_stereo(feed, active_ir)

    t = np.arange(n, dtype=np.float64) / rate
    dur = n / rate
    env = np.ones(n, dtype=np.float64)
    if fade_in_s > 0:
        env *= smooth_ramp(t / fade_in_s)
    if fade_out_s > 0:
        env *= smooth_ramp((dur - t) / fade_out_s)
    scale = (float(master_gain) * env)[:, None]

    out_stems = {name: arr * scale for name, arr in work.items()}
    out_neutral = {name: arr * scale for name, arr in neutral_beds.items()}
    out_aux = {name: np.asarray(arr, dtype=np.float64) * scale for name, arr in (aux_stems or {}).items()}
    master = sum(out_stems.values(), np.zeros((n, 2), dtype=np.float64))

    peak = float(np.max(np.abs(master)))
    if peak >= 0.999:
        raise ValueError(f"Master clips or hits 0 dBFS (peak={peak:.5f}); lower master_gain")
    stats = {
        name: {
            "peak_dbfs": -float("inf") if float(np.max(np.abs(v))) <= 1e-12 else 20.0 * math.log10(float(np.max(np.abs(v)))),
            "rms_dbfs": -float("inf") if float(np.sqrt(np.mean(v * v))) <= 1e-12 else 20.0 * math.log10(float(np.sqrt(np.mean(v * v)))),
        }
        for name, v in out_stems.items()
    }
    return {
        "rate": rate,
        "frames": n,
        "stems": out_stems,
        "neutral_beds": out_neutral,
        "aux_stems": out_aux,
        "send_gains": sends,
        "ir_meta": ir_meta,
        "sidechain": sidechain_record,
        "eq_chain": applied_eq,
        "events": list(events or []),
        "anchor_meta": dict(anchor_meta or {}),
        "master": master,
        "master_peak_dbfs": -float("inf") if peak <= 1e-12 else 20.0 * math.log10(peak),
        "master_true_peak_dbtp": true_peak_dbtp(master, rate),
        "stem_stats": stats,
    }


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def export_session(
    out_dir: Path,
    mix: dict,
    master_name: str = "Master.wav",
    measure_ebur128: bool = True,
    measure_aac: bool = False,
    extra: dict | None = None,
) -> dict:
    """Write float32 WAV stems, PCM-24 master, round-trip sum check, and full P09/R10 manifest."""
    import soundfile as sf  # lazy import so pure-CPU tests work on minimal runtimes

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rate = int(mix["rate"])
    files: dict[str, str] = {}
    reloaded_sum = np.zeros((int(mix["frames"]), 2), dtype=np.float64)
    for name, arr in mix["stems"].items():
        p = out_dir / f"{name}.wav"
        sf.write(p, arr.astype(np.float32), rate, subtype="FLOAT")
        files[p.name] = _sha256(p)
        reloaded, _ = sf.read(p, dtype="float64", always_2d=True)
        reloaded_sum += reloaded
    for name, arr in mix.get("neutral_beds", {}).items():
        p = out_dir / f"{name}.wav"
        sf.write(p, arr.astype(np.float32), rate, subtype="FLOAT")
        files[p.name] = _sha256(p)
    for name, arr in mix.get("aux_stems", {}).items():
        p = out_dir / f"{name}.wav"
        sf.write(p, arr.astype(np.float32), rate, subtype="FLOAT")
        files[p.name] = _sha256(p)
    master_path = out_dir / master_name
    sf.write(master_path, mix["master"], rate, subtype="PCM_24")
    files[master_path.name] = _sha256(master_path)
    reloaded_master, _ = sf.read(master_path, dtype="float64", always_2d=True)
    disk_roundtrip_err = float(np.max(np.abs(reloaded_sum - reloaded_master)))

    loudness = measure_loudness(master_path) if measure_ebur128 else {}
    encoded_loudness = measure_encoded_loudness(master_path, codec="aac") if measure_aac else {}
    manifest = {
        "rate": rate,
        "samples": int(mix["frames"]),
        "duration_s": float(mix["frames"]) / rate,
        "disk_stem_sum_max_error": disk_roundtrip_err,
        "master_peak_dbfs": float(mix["master_peak_dbfs"]),
        "master_true_peak_dbtp": float(mix["master_true_peak_dbtp"]),
        "send_gains": mix.get("send_gains", {}),
        "ir_meta": mix.get("ir_meta", {}),
        "sidechain": mix.get("sidechain"),
        "eq_chain": mix.get("eq_chain", []),
        "events": mix.get("events", []),
        "anchor_meta": mix.get("anchor_meta", {}),
        "ebur128": loudness,
        "ebur128_encoded_aac": encoded_loudness,
        "stem_stats": mix["stem_stats"],
        "files": files,
    }
    if extra:
        manifest["extra"] = extra
    (out_dir / "mix_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest
