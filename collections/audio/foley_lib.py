"""Recorded WAVs, material studies and perspective on the shared foley clock.

Catalog JSON is {"assets": [ ... ]}. Each entry has the FoleyAsset fields
(except signal), a relative "file" and either "cleared": true, "verified": true
or a matching AssetCard supplied to FoleyCatalog.load. Velocity layers are normalized 0..1.
Provenance is the producer's credit line. A digest verifies bytes, not authorship.
Procedural contacts and beds in this module are temp sketches.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sys
import wave

import numpy as np

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
import foley
from assets import rights

RATE = foley.RATE
_LICENSES = {"CC0", "CC0-1.0", "CC-BY", "CC-BY-4.0", "ORIGINAL"}


def _text(row, key):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing {key}")
    return value.strip()


def recorded_credit(row):
    """Common minimum for an ingested take and its retained manifest credit."""
    if not isinstance(row, dict) or row.get("source_kind", "recorded") != "recorded":
        raise ValueError("Expected a recorded source")
    license_id = _text(row, "license_id")
    if license_id.upper() not in _LICENSES:
        raise ValueError("Unsupported recording license")
    for flag in ("cleared", "verified"):
        if row.get(flag) is not True:
            raise ValueError(f"Recording is not {flag}")
    sha = _text(row, "sha256").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("Invalid recording SHA-256")
    return dict(source_kind="recorded", cleared=True, verified=True,
                provenance=_text(row, "provenance"), license_id=license_id, sha256=sha)


def write_pcm24(path, signal, rate=RATE):
    """Portable PCM24 export, nearest LSB, with no silent overloads."""
    x = np.asarray(signal, dtype=np.float64)
    if (x.ndim not in (1, 2) or (x.ndim == 2 and x.shape[1] not in (1, 2))
            or not len(x) or not np.isfinite(x).all() or np.max(np.abs(x)) > 1):
        raise ValueError("Expected finite mono/stereo audio within full scale")
    pcm = np.minimum(np.rint(x * 8388608), 8388607).astype("<i4")
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1 if x.ndim == 1 else x.shape[1], 3, rate, 0, "NONE", ""))
        stream.writeframes(pcm.reshape(-1).view(np.uint8).reshape(-1, 4)[:, :3].tobytes())


def decode_wav(data: bytes, rate=RATE) -> np.ndarray:
    """Decode the very bytes that were hashed. PCM16/24/32 need no SoundFile."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("Expected RIFF WAV")
    try:
        import soundfile as sf
    except ImportError:
        with wave.open(io.BytesIO(data), "rb") as w:
            sr, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            raw = w.readframes(w.getnframes())
            if len(raw) != w.getnframes() * channels * width:
                raise ValueError("Incomplete WAV")
        if width == 3:
            # Align the sign bit with int32, including negative full scale.
            packed = np.frombuffer(raw, np.uint8).reshape(-1, 3)
            values = np.zeros((len(packed), 4), np.uint8)
            values[:, 1:] = packed
            x = values.view("<i4") / 2147483648.0
        elif width in (2, 4):
            x = np.frombuffer(raw, f"<i{width}") / float(1 << (8 * width - 1))
        else:
            raise ValueError("Expected PCM16/24/32")
        x = x.reshape(-1, channels)
    else:
        x, sr = sf.read(io.BytesIO(data), dtype="float64", always_2d=True)
    if sr != rate or x.shape[1] not in (1, 2) or not len(x) or not np.isfinite(x).all():
        raise ValueError(f"Expected finite mono/stereo {rate} Hz WAV")
    return x[:, 0] if x.shape[1] == 1 else x


def load_recorded(root, row, rate=RATE):
    """Read one credited, contact-indexed local take, also used by Key's compact map."""
    credit = recorded_credit(row)
    root = Path(root).resolve()
    name = _text(row, "file" if "file" in row else "path")
    path = (root / name).resolve()
    if Path(name).is_absolute() or root not in path.parents or path.suffix.lower() != ".wav":
        raise ValueError("WAV must be local to the catalog")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != credit["sha256"]:
        raise ValueError(f"Recording digest mismatch for {name}")
    samples = decode_wav(data, rate)
    offset = row.get("contact_offset_samples")
    if type(offset) is not int or not 0 <= offset < len(samples):
        raise ValueError("Invalid contact_offset_samples")
    if not np.any(samples):
        raise ValueError("Silent recording")
    return samples, dict(credit, contact_offset_samples=offset, file=name)


@dataclass(frozen=True)
class FoleyAsset:
    asset_id: str
    file: str
    sha256: str
    license_id: str
    provenance: str
    material: str
    action: str
    contact_offset_samples: int
    velocity_layer: float
    rms_dbfs: float
    signal: np.ndarray = field(repr=False, compare=False)
    cleared: bool = False
    verified: bool = False


@dataclass(frozen=True)
class FoleyCatalog:
    assets: tuple[FoleyAsset, ...]

    @classmethod
    def load(cls, path: Path, *, cards: dict[str, rights.AssetCard] | None = None):
        """Eager, all-or-nothing public film clearance. Cards are keyed by asset_id."""
        path = Path(path)
        rows = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(rows, dict):
            rows = rows.get("assets")
        if not isinstance(rows, list) or not rows:
            raise ValueError("Expected a nonempty assets list")
        assets = {}
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Invalid asset")
            key = _text(row, "asset_id")
            if key in assets:
                raise ValueError("Duplicate asset_id")
            if row.get("cleared") is False or row.get("verified") is False:
                raise ValueError(f"Recording explicitly rejected for {key}")
            if cards is not None:
                effective = dict(row, cleared=True, verified=True)
                credit = recorded_credit(effective)
                card = cards.get(key)
                if (not isinstance(card, rights.AssetCard) or card.asset_id != key
                        or (card.sha256 or "").lower() != credit["sha256"]
                        or card.license_id.upper() != credit["license_id"].upper()
                        or not rights.check_clearance(card, "public_film", catalog=cards.values())):
                    raise ValueError(f"Uncleared or mismatched AssetCard for {key}")
            else:
                effective = row
                credit = recorded_credit(effective)
            velocity, rms = row.get("velocity_layer"), row.get("rms_dbfs")
            if (type(velocity) not in (int, float) or not 0 <= velocity <= 1
                    or type(rms) not in (int, float) or not math.isfinite(rms) or rms > 0):
                raise ValueError("Invalid velocity_layer or rms_dbfs")
            samples, metadata = load_recorded(path.parent, effective)
            samples.setflags(write=False)
            metadata.pop("source_kind")
            assets[key] = FoleyAsset(key, material=_text(row, "material"), action=_text(row, "action"),
                                     velocity_layer=velocity, rms_dbfs=rms, signal=samples, **metadata)
        return cls(tuple(assets.values()))

    def select(self, material: str, action: str, force: float) -> FoleyAsset:
        """Nearest recorded layer, preserving producer order for ties."""
        if not 0.05 <= force <= 1:
            raise ValueError("Expected force in [0.05, 1]")
        choices = [a for a in self.assets if a.material == material and a.action == action]
        if not choices:
            raise KeyError((material, action))
        return min(choices, key=lambda a: abs(a.velocity_layer - force))


# Mode tuples: frequency, relative amplitude, amplitude e-fold time in ms.
# The backing plate damps the glass, but couples energy into the two oak modes.
@dataclass(frozen=True)
class _Surface:
    modes: tuple
    attack_ms: float
    noise_band: tuple
    noise_level: float
    noise_decay_ms: float


_SURFACES = {
    "wood": _Surface(((185, .90, 28), (273, .49, 19), (410, .35, 12), (890, .18, 8)),
                     .95, (350, 1500), .16, 6),
    "wet_pavement": _Surface(((330, .58, 12), (704, .31, 8), (1285, .18, 5)),
                            2.4, (480, 2500), .31, 34),
    "ceramic": _Surface(((965, .75, 72), (1670, .63, 54), (2513, .43, 39), (3430, .23, 27)),
                        .47, (1050, 4250), .18, 3.5),
    "glass_over_wood": _Surface(((164, .47, 34), (247, .28, 19), (1876, .65, 109),
                                 (2963, .68, 91), (3787, .47, 68), (4741, .39, 52)),
                                .22, (2450, 9800), .34, 1.8),
    "glass": _Surface(((2380, .65, 212), (3548, .72, 165), (4865, .46, 136), (6090, .3, 94)),
                      .16, (3100, 10900), .26, 1.55),
    "brass_metal": _Surface(((2890, .46, 145), (4390, .76, 178), (6476, .64, 99), (8730, .45, 64)),
                            .105, (4150, 13700), .38, 1.2),
    "paper_peel": _Surface(((608, .08, 16), (1860, .07, 12)),
                           6.2, (1700, 9800), .23, 105),
}


def materialize_contact(material: str, force: float = .7, *, seed: int = 6201,
                        duration_s: float = .65, rate: int = RATE) -> np.ndarray:
    """Dry mono temp sketch. Fixed calibration preserves force and velocity differences."""
    if material not in _SURFACES or not .05 <= force <= 1:
        raise ValueError("Unknown material or force outside [0.05, 1]")
    s = _SURFACES[material]
    n = round(duration_s * rate)
    if n < 2 or rate / 2 <= s.noise_band[1]:
        raise ValueError("Insufficient duration or sample rate")
    rng = np.random.default_rng(seed)
    t = np.arange(n) / rate
    ms = t * 1000
    body = np.zeros(n)
    # Shorter contact time at higher load admits more upper partials.
    for hz, level, tau in s.modes:
        excitation = force ** (.00017 * hz)
        phase = foley.TAU * hz * t + rng.uniform(-.16, .16)
        body += level * excitation * np.sin(phase) * np.exp(-ms / tau)
    lo, hi = s.noise_band
    strike = foley.band_noise(n, lo * (.5 + .5 * force), hi * (.45 + .55 * force), rate, rng)
    strike *= s.noise_level * force ** .65 * np.exp(-ms / s.noise_decay_ms)
    # A cluster of separating fibres or droplets, with staggered lifetimes.
    if material in ("paper_peel", "wet_pavement"):
        paper = material == "paper_peel"
        grains = np.zeros(n)
        for onset in rng.uniform(0, 195 if paper else 58, 42 if paper else 12):
            dt = ms - onset
            grains += rng.uniform(.25, 1.) * foley.smooth_ramp(dt) * np.exp(-np.maximum(dt, 0) / (3 if paper else 7))
        strike *= .28 + grains
    attack = foley.smooth_ramp(ms * (.35 + 1.25 * force) / s.attack_ms)
    fade = foley.smooth_ramp((ms[-1] - ms) / min(38, ms[-1] * .25))
    return .245 * force ** .85 * (body + strike) * attack * fade


def apply_distance_space(signal, distance_m: float, *, room_send: float = .16, rate: int = RATE):
    """Direct pressure relative to 1 m, plus a separate feed for a shared mixer IR.

    A causal low-pass has magnitude exp(-a*d*(1-cos(w))), approximately
    exponential in path length and frequency squared. Its Poisson impulse
    avoids pre-echo and FFT wrap. A diffuse field falls off more slowly than
    the direct path. No propagation delay is added to picture-locked contacts.
    """
    x = np.asarray(signal, dtype=np.float64)
    if (not .2 <= distance_m <= 40 or not math.isfinite(room_send) or room_send < 0
            or rate <= 0 or x.ndim not in (1, 2) or (x.ndim == 2 and x.shape[1] not in (1, 2))
            or not len(x) or not np.isfinite(x).all()):
        raise ValueError("Expected finite mono/stereo input and distance in [0.2, 40] m")
    a = .042 * (distance_m - .2) * (rate / RATE) ** 2
    kernel = [math.exp(-a)]
    while kernel[-1] > 1e-15:
        kernel.append(kernel[-1] * a / len(kernel))
    direct = np.apply_along_axis(lambda ch: np.convolve(ch, kernel)[:len(x)], 0, x) / distance_m
    send_gain = room_send * math.sqrt(distance_m)
    return dict(direct=direct, send=direct * send_gain, send_gain=send_gain)


@dataclass(frozen=True)
class LayerSpec:
    """Supply a dry sketch array or a catalog asset with its own contact and credit."""
    name: str
    signal: np.ndarray | FoleyAsset
    offset_ms: float = 0.
    contact_offset_samples: int = 0
    gain_db: float = 0.
    pan: float = 0.
    distance_m: float = 1.
    room_send: float = .16

    def take(self):
        if isinstance(self.signal, FoleyAsset):
            asset = self.signal
            if self.contact_offset_samples:
                raise ValueError("Catalog layers already carry their contact offset")
            credit = recorded_credit(vars(asset))
            return asset.signal, asset.contact_offset_samples, dict(credit, asset_id=asset.asset_id)
        return self.signal, self.contact_offset_samples, dict(
            source_kind="temp_sketch", provenance=f"Procedural layer {self.name}")


def compose_layered_event(layers, contact_frame=0, *, fps="24", rate=RATE):
    """Preserve all pre-roll. Place mixed/send with the returned local contact offset.

    Per-layer event coordinates are local to the returned buffers. Add
    placed_start_sample to convert them to the picture timeline.
    """
    layers = tuple(layers)
    if not layers or len({layer.name for layer in layers if layer.name.strip()}) != len(layers):
        raise ValueError("Expected distinct named layers")
    anchor = foley.event_sample(contact_frame, fps, rate)
    placements = []
    left, right = 0, 1
    for layer in layers:
        signal, offset, credit = layer.take()
        if (type(offset) is not int or not 0 <= offset < len(signal) or not math.isfinite(layer.gain_db)
                or not -1 <= layer.pan <= 1):
            raise ValueError("Invalid layer timing, level or pan")
        dt = round(Fraction(str(layer.offset_ms)) * rate / 1000)
        left = min(left, dt - offset)
        right = max(right, dt - offset + len(signal))
        placements.append((layer, signal, offset, dt, credit))
    mixed = np.zeros((right - left, 2))
    send = np.zeros_like(mixed)
    tracks, events = {}, []
    for layer, signal, offset, dt, credit in placements:
        space = apply_distance_space(signal, layer.distance_m, room_send=layer.room_send, rate=rate)
        track = np.zeros_like(mixed)
        rec = foley.place_take(track, dt - left, space["direct"], offset,
                               gain=10 ** (layer.gain_db / 20), pan=layer.pan,
                               event_id=layer.name, source_kind=credit["source_kind"])
        tracks[layer.name] = track
        mixed += track
        send += track * space["send_gain"]
        events.append(dict(rec, send_gain=space["send_gain"], distance_m=layer.distance_m, **credit))
    return dict(mixed=mixed, send=send, layers=tracks, events=events, anchor_sample=anchor,
                contact_offset_samples=-left, placed_start_sample=anchor + left)


@dataclass(frozen=True)
class AmbienceZone:
    """First zone at F0, later perspective changes centered on start_frame.

    Occlusion is a mix between unobstructed rain and the same rain behind
    glass. Override it independently of hum to open a door before a cut.
    """
    name: str
    start_frame: int
    transition_s: float = .8
    occlusion: float | None = None
    hum: float | None = None


def render_ambience_bed(duration_s: float, zones, *, fps="24", seed=6501, rate=RATE):
    """Continuous stereo rain, room and compressor motor with no cut-local seeds."""
    n = round(duration_s * rate)
    zones = tuple(zones)
    if not zones or zones[0].start_frame != 0 or n < 2 or rate <= 22000:
        raise ValueError("Start the ambience at frame 0 and use a positive duration")
    presets = {"street_rain_exterior": (0., 0.), "glass_muffled_konbini_interior": (1., 1.)}
    previous = -1
    for i, zone in enumerate(zones):
        cut = foley.event_sample(zone.start_frame, fps, rate)
        if zone.name not in presets or not previous < cut < n or not zone.transition_s > 0:
            raise ValueError("Expected known, ordered zones with positive transitions")
        previous = cut
        occlusion, motor = presets[zone.name]
        if zone.occlusion is not None:
            occlusion = zone.occlusion
        if zone.hum is not None:
            motor = zone.hum
        if not 0 <= occlusion <= 1 or not 0 <= motor <= 1:
            raise ValueError("Occlusion and hum must be in [0, 1]")
        if i == 0:
            glass = np.full(n, occlusion, dtype=np.float64)
            hum = np.full(n, motor, dtype=np.float64)
        else:
            width = round(zone.transition_s * rate)
            if width < round(.01 * rate):
                raise ValueError("Perspective fade shorter than 10 ms")
            blend = foley.smooth_ramp((np.arange(n) - cut) / width + .5)
            glass += (occlusion - glass) * blend
            hum += (motor - hum) * blend

    rng = np.random.default_rng(seed)
    t = np.arange(n) / rate
    fade = foley.smooth_ramp(t / .03) * foley.smooth_ramp((t[-1] - t) / .05)
    bed = np.empty((n, 2))
    hz = np.fft.rfftfreq(n, 1 / rate)
    pane = .63 / np.sqrt(1 + (hz / 1450) ** 4)
    shared = foley.band_noise(n, 250, 3400, rate, rng)
    for ch in range(2):
        rain = (.0017 * shared + .0038 * foley.band_noise(n, 700, 8200, rate, rng))
        rain *= .88 + .09 * np.sin(foley.TAU * .17 * t + ch) + .03 * np.sin(foley.TAU * .61 * t)
        # Phase-coherent interpolation avoids comb filtering halfway through a cut.
        muffled = np.fft.irfft(np.fft.rfft(rain) * pane, n)
        room = .00095 * foley.band_noise(n, 80, 530, rate, rng)
        compressor = .0038 * np.sin(foley.TAU * 60 * t + .07 * ch)
        compressor += .00165 * np.sin(foley.TAU * 120 * t + .41 + .14 * ch)
        bed[:, ch] = fade * (rain + glass * (muffled - rain) + room + hum * compressor)
    return bed


def plan_jcut_reveal(cut_frame: int, lead_s=1.5, *, fps="24", rate=RATE):
    """Quantize the two absolute positions independently, including at fractional fps."""
    lead_frames = Fraction(str(lead_s)) * Fraction(str(fps))
    if lead_frames < 0 or cut_frame < lead_frames:
        raise ValueError("J-cut starts before frame zero or has a negative lead")
    cut = foley.event_sample(cut_frame, fps, rate)
    start = foley.event_sample(cut_frame - lead_frames, fps, rate)
    return dict(cut_frame=cut_frame, cut_sample=cut, start_sample=start,
                lead_frames=float(lead_frames), lead_samples=cut - start)
