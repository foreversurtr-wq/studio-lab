"""Shoebox image sources and a statistical diffuse field, in metres and seconds.

The listener faces +Y at zero yaw. +X is right, +Z is up and positive yaw
turns towards +X. Pressure is relative to an omnidirectional source at 1 m.
Use include_direct=False for mixer.mix_session's parallel Space send.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import math
from types import MappingProxyType

import numpy as np


_C = 343.0
_BANDS = ("low", "mid", "high")
_HEAD_RADIUS = .087


def _xyz(value):
    point = np.asarray(value, dtype=np.float64)
    if point.shape != (3,) or not np.isfinite(point).all():
        raise ValueError("Expected three finite coordinates in metres")
    return tuple(map(float, point))


def _seed(value):
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or value < 0:
        raise ValueError("Expected a non-negative integer seed")
    return int(value)


@dataclass(frozen=True)
class RoomSpec:
    """Effective energy absorption, including furnishings, in three bands."""

    name: str
    dims_m: tuple[float, float, float]
    wall_absorption: Mapping[str, float]
    ceiling_absorption: Mapping[str, float]
    floor_absorption: Mapping[str, float]
    air_absorption_per_m: float = .002
    diffusion: float = .65
    seed: int = 7401

    def __post_init__(self):
        dims = _xyz(self.dims_m)
        if min(dims) <= 0:
            raise ValueError("Room dimensions must be positive")
        object.__setattr__(self, "dims_m", dims)
        object.__setattr__(self, "seed", _seed(self.seed))
        for attr in ("wall_absorption", "ceiling_absorption", "floor_absorption"):
            surface = getattr(self, attr)
            if not isinstance(surface, Mapping) or set(surface) != set(_BANDS):
                raise ValueError(f"{attr} requires low, mid and high")
            values = {b: float(surface[b]) for b in _BANDS}
            if not all(0 < a < 1 for a in values.values()):
                raise ValueError(f"{attr} must be strictly between zero and one")
            object.__setattr__(self, attr, MappingProxyType(values))
        if not math.isfinite(self.air_absorption_per_m) or self.air_absorption_per_m < 0:
            raise ValueError("Invalid air absorption")
        if not 0 <= self.diffusion <= 1:
            raise ValueError("Diffusion must be in [0, 1]")

    @property
    def volume_m3(self):
        return math.prod(self.dims_m)

    @property
    def surface_area_m2(self):
        x, y, z = self.dims_m
        return 2 * (x * y + (x + y) * z)

    V = volume_m3
    S = surface_area_m2

    @property
    def mean_absorption(self):
        x, y, z = self.dims_m
        return {
            b: (2 * (x + y) * z * self.wall_absorption[b]
                + x * y * (self.floor_absorption[b] + self.ceiling_absorption[b])) / self.S
            for b in _BANDS
        }


def _preset(name, dims, walls, ceiling, floor, diffusion):
    return RoomSpec(name, dims, *(dict(zip(_BANDS, a)) for a in (walls, ceiling, floor)),
                    diffusion=diffusion)


# Effective surfaces of occupied spaces. The courtyard roof represents escape
# through an opening. In the shop the fabric absorbs much more treble than bass.
ROOM_PRESETS = {r.name: r for r in (
    _preset("umbrella_wood_shop", (6, 5, 3),
            (.23, .25, .30), (.24, .28, .34), (.11, .11, .14), .80),
    _preset("konbini_tiled_interior", (11, 8, 3.6),
            (.22, .20, .18), (.29, .39, .47), (.055, .045, .04), .63),
    _preset("rainy_alley_courtyard", (8, 18, 6),
            (.10, .14, .19), (.97, .99, .995), (.04, .05, .07), .26),
    _preset("glass_megastructure_atrium", (24, 16, 13),
            (.21, .19, .17), (.27, .29, .32), (.07, .075, .085), .57),
    _preset("stone_pavilion_hall", (30, 19, 16),
            (.15, .17, .20), (.19, .23, .27), (.035, .045, .065), .72),
)}


def _room(spec):
    if isinstance(spec, RoomSpec):
        return spec
    if isinstance(spec, str) and spec in ROOM_PRESETS:
        return ROOM_PRESETS[spec]
    raise ValueError(f"Unknown room preset: {spec!r}")


def eyring_rt60(room):
    """Band RT60 in seconds, with air loss expressed per metre of travel."""
    r = _room(room)
    return {b: .161 * r.V / (-r.S * math.log1p(-a) + 4 * r.air_absorption_per_m * r.V)
            for b, a in r.mean_absorption.items()}


def _images(source, dims, order):
    """One image per signed lattice cell. The origin is the direct path."""
    for i in range(-order, order + 1):
        y_max = order - abs(i)
        for j in range(-y_max, y_max + 1):
            z_max = y_max - abs(j)
            for k in range(-z_max, z_max + 1):
                image = tuple(q * length + (length - x if q % 2 else x)
                              for q, length, x in zip((i, j, k), dims, source))
                # Negative odd z cells cross the floor one extra time.
                floor = abs(k) // 2 + int(k < 0 and k % 2)
                yield image, (abs(i) + abs(j), abs(k) - floor, floor)


def _weights(n, rate):
    """Raised cosine power crossovers, flat below 250, at 500-2000 and above 3500 Hz."""
    f = np.fft.rfftfreq(n, 1 / rate)
    low = .5 + .5 * np.cos(np.pi * np.clip((f - 250) / 250, 0, 1))
    high = .5 - .5 * np.cos(np.pi * np.clip((f - 2000) / 1500, 0, 1))
    return np.column_stack((low, 1 - low - high, high))


def _path_filter(weights, log_gains):
    """Causal minimum-phase FIR from log pressure gains via real cepstrum."""
    if np.all(log_gains == log_gains[0]):
        return np.exp(log_gains[:1])
    log_spectrum = np.einsum("fb,be->fe", weights, log_gains)
    cep = np.fft.irfft(log_spectrum, axis=0)
    half = len(cep) // 2
    cep[1:half] *= 2
    cep[half + 1:] = 0
    return np.fft.irfft(np.exp(np.fft.rfft(cep, axis=0)), axis=0)[:half]


def _place(channel, sample, pulse):
    """Linear fractional delay, conserving the pressure integral and centroid."""
    i = math.floor(sample)
    frac = sample - i
    for start, weight in ((i, 1 - frac), (i + 1, frac)):
        skip = max(0, -start)
        dst = start + skip
        n = min(len(channel) - dst, len(pulse) - skip)
        if n > 0:
            channel[dst:dst + n] += weight * pulse[skip:skip + n]


def _diffuse(ir, rate, room, rt, onset, width, seed, shift=0.0):
    """Complete the specular-to-diffuse equal-power crossfade."""
    n = len(ir)
    t = np.arange(n) / rate
    u = np.maximum(t - onset, 0) / width
    diffuse = np.sqrt(-np.expm1(-u * u))
    # A spherical shell has 4*pi*r²*c*dt/V images. Each has 1/r²
    # pressure-squared before absorption, so the radii cancel.
    diffuse *= math.sqrt(4 * math.pi * _C / (room.V * rate))
    diffuse *= np.clip((t[-1] - t) / .012, 0, 1)
    size = 1 << (n - 1).bit_length()
    weights = np.sqrt(_weights(size, rate))
    rng = np.random.default_rng(seed)
    for i, band in enumerate(_BANDS):
        envelope = diffuse * np.exp((-3 * math.log(10) / rt[band]) * (t + shift))
        for ear in range(2):
            spectrum = np.fft.rfft(rng.standard_normal(size))
            ir[:, ear] += envelope * np.fft.irfft(spectrum * weights[:, i])[:n]


def render_spatial_ir(room, source_xyz, listener_xyz, *, listener_yaw_deg=0.0,
                      rate=48000, max_order=3, duration_s=None, include_direct=True,
                      seed=None) -> dict:
    """Render a RoomSpec or preset name. Direct delay is the head-centre time.

    Full IRs include propagation and suit convolution of a dry signal. The
    parallel mixer already supplies the dry path at t=0, so include_direct=False
    shifts reflections and the diffuse onset earlier by direct_delay_s (landing
    each reflection at (r - d)/c after dry) and then applies the 5 ms anti-comb guard.
    """
    room = _room(room)
    source, listener = _xyz(source_xyz), _xyz(listener_xyz)
    for point in (source, listener):
        if any(not .05 < x < length - .05 for x, length in zip(point, room.dims_m)):
            raise ValueError("Source and listener need > 0.05 m clearance on every side")
    distance = math.dist(source, listener)
    # Decimal metre inputs such as 1.2 - 1.0 can round just below 0.2.
    if distance < .2 and not math.isclose(distance, .2, rel_tol=0, abs_tol=1e-14):
        raise ValueError("Source and listener must be at least 0.2 m apart")
    if isinstance(max_order, bool) or not isinstance(max_order, (int, np.integer)) or max_order < 0:
        raise ValueError("Expected a non-negative integer reflection order")
    if (isinstance(rate, bool) or not isinstance(rate, (int, np.integer)) or rate < 8000
            or isinstance(listener_yaw_deg, bool)
            or not isinstance(listener_yaw_deg, (int, float, np.number))
            or not math.isfinite(listener_yaw_deg)):
        raise ValueError("Expected integer rate >= 8000 Hz and finite yaw")
    seed = room.seed if seed is None else _seed(seed)
    direct = distance / _C
    shift = 0.0 if include_direct else direct
    rt = eyring_rt60(room)
    # 4V/S is the mean free path. More scattering transfers energy from
    # individual images to the diffuse field after fewer free flights.
    flight = 4 * room.V / (room.S * _C)
    abs_onset = max(direct + .004, flight * max(1, max_order * (1 - room.diffusion)))
    onset = abs_onset - shift
    width = flight * (1.8 - .8 * room.diffusion)
    if duration_s is None:
        duration_s = onset + 1.15 * max(rt.values())
    min_dur = .006 if not include_direct else direct + .001
    if (isinstance(duration_s, bool) or not isinstance(duration_s, (int, float, np.number))
            or not math.isfinite(duration_s) or duration_s <= min_dur):
        raise ValueError("IR duration is too short for the requested response mode")
    n = round(duration_s * rate)
    ir = np.zeros((n, 2), dtype=np.float64)
    yaw = math.radians(listener_yaw_deg)
    weights = _weights(1 << (round(.04 * rate) - 1).bit_length(), rate)
    # Pressure reflection coefficients are sqrt(1 - energy absorption).
    surfaces = (room.wall_absorption, room.ceiling_absorption, room.floor_absorption)
    log_reflection = .5 * np.log1p(-np.array([[a[b] for b in _BANDS] for a in surfaces]))
    right_x, right_y = math.cos(yaw), -math.sin(yaw)
    shadow_db = np.array([1.5, 6., 14.])
    count = 0
    for image, hits in _images(source, room.dims_m, max_order):
        bounce = sum(hits) > 0
        if not bounce and not include_direct:
            continue
        r = math.dist(image, listener)
        delay = r / _C - shift
        dx, dy = image[0] - listener[0], image[1] - listener[1]
        lateral = (right_x * dx + right_y * dy) / r
        lateral = min(1., max(-1., lateral))
        # Woodworth rigid sphere, folded into the frontal hemisphere.
        itd = _HEAD_RADIUS * (math.asin(lateral) + lateral) / _C
        # Approximate head shadow at full lateral incidence in dB. Keep
        # the sum of squared ear gains constant in each band.
        shadow = np.tanh(lateral * math.log(10) / 20 * shadow_db)
        log_ears = .5 * np.log1p(np.column_stack((-shadow, shadow)))
        log_surface = np.asarray(hits) @ log_reflection
        u = max(0., delay - onset) / width
        gain = math.exp(-.5 * (room.air_absorption_per_m * r + u * u)) / r
        samples = ((delay + itd / 2) * rate, (delay - itd / 2) * rate)
        if min(samples) >= n:
            continue
        pulse = gain * _path_filter(weights, log_surface[:, None] + log_ears)
        for ear, sample in enumerate(samples):
            _place(ir[:, ear], sample, pulse[:, ear])
        count += int(bounce)

    _diffuse(ir, rate, room, rt, onset, width, seed, shift=shift)
    if not include_direct:
        ir[:round(.005 * rate)] = 0
    # Cancel residual DC locally with a smooth sub-bass correction. Subtracting
    # a global mean would leak into the predelay and flatten the decay floor.
    for channel in ir.T:
        first = np.argmax(channel != 0)
        start = max(first, min(round(onset * rate), (first + n) // 2))
        length = min(n - start, round(.05 * rate))
        window = np.hanning(length + 2)[1:-1]
        channel[start:start + length] -= window * (channel.sum() / window.sum())
    return dict(ir=ir, rate=rate, direct_delay_s=direct, eyring_rt60=rt,
                early_reflections_count=count,
                meta=dict(room=room.name, source_xyz=source, listener_xyz=listener,
                          listener_yaw_deg=listener_yaw_deg, include_direct=include_direct,
                          time_origin="emission" if include_direct else "direct_arrival",
                          max_order=max_order, seed=seed, diffuse_onset_s=onset,
                          wet_guard_s=0 if include_direct else .005))


def _audio(ir, rate):
    h = np.asarray(ir, dtype=np.float64)
    if h.ndim == 1:
        h = h[:, None]
    if (h.ndim != 2 or h.shape[1] not in (1, 2) or not len(h)
            or not np.isfinite(h).all() or not math.isfinite(rate) or rate <= 0):
        raise ValueError("Expected finite mono or stereo IR and positive rate")
    return h


def measure_rt60_schroeder(ir, rate=48000, band=None):
    """T30 (T20 fallback) in seconds from the slope of integrated energy.

    Optional low/mid/high analysis uses independent windowed-sinc bandpasses
    with linear convolution. Channels contribute energy even in antiphase.
    """
    h = _audio(ir, rate)
    if band is not None:
        bands = {"low": (80, 240), "mid": (500, 2000), "high": (3500, min(8000, .48 * rate))}
        if band not in bands:
            raise ValueError("Expected low, mid or high")
        lo, hi = bands[band]
        if not lo < hi < rate / 2:
            raise ValueError("Insufficient rate for analysis band")
        half = math.ceil(3 * rate / lo)
        t = np.arange(-half, half + 1) / rate
        fir = (2 * hi * np.sinc(2 * hi * t) - 2 * lo * np.sinc(2 * lo * t))
        fir *= np.blackman(len(t)) / rate
        size = 1 << (len(h) + len(fir) - 2).bit_length()
        spectrum = np.fft.rfft(h, size, axis=0) * np.fft.rfft(fir, size)[:, None]
        h = np.fft.irfft(spectrum, axis=0)[:len(h) + len(fir) - 1]
    energy = np.cumsum(np.sum(h * h, axis=1)[::-1])[::-1]
    if energy[0] <= 0:
        raise ValueError("Silent response")
    db = 10 * np.log10(np.maximum(energy / energy[0], 1e-30))
    for bottom in (-35, -25):
        indices = np.flatnonzero((db <= -5) & (db >= bottom))
        if len(indices) >= 3 and db[indices[0]] - db[indices[-1]] >= .9 * (-5 - bottom):
            slope = np.polyfit(indices / rate, db[indices], 1)[0]
            return float(-60 / slope)
    raise ValueError("Insufficient decay range for T20")


def measure_drr_db(ir, direct_delay_s, rate=48000, window_ms=2.5):
    """Energy within +/- window_ms of the direct path vs all remaining energy."""
    h = _audio(ir, rate)
    centre = round(direct_delay_s * rate)
    if not 0 <= centre < len(h) or window_ms <= 0:
        raise ValueError("Invalid direct arrival or window")
    radius = round(rate * window_ms / 1000)
    a, b = max(0, centre - radius), centre + radius + 1
    power = np.sum(h * h, axis=1)
    direct, reverb = power[a:b].sum(), power[:a].sum() + power[b:].sum()
    if direct + reverb == 0:
        raise ValueError("Silent response")
    if min(direct, reverb) == 0:
        return math.inf if direct else -math.inf
    return 10 * math.log10(direct / reverb)


def measure_iacc(ir, start_s=.08, end_s=None, rate=48000, max_lag_ms=1.0):
    """Maximum absolute normalized interaural correlation over signed lags."""
    h = _audio(ir, rate)
    if h.shape[1] != 2 or start_s < 0 or max_lag_ms < 0:
        raise ValueError("Expected stereo and non-negative start and lag")
    end = len(h) if end_s is None else round(end_s * rate)
    if end <= round(start_s * rate):
        raise ValueError("Empty IACC interval")
    left, right = h[round(start_s * rate):end].T
    norm = math.sqrt(np.sum(left * left) * np.sum(right * right))
    if not norm:
        raise ValueError("IACC needs energy in both channels")
    lag = min(len(left) - 1, round(max_lag_ms * rate / 1000))
    corr = np.correlate(np.pad(left, lag), right, mode="valid")
    return float(np.max(np.abs(corr)) / norm)
