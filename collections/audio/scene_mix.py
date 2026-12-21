"""Picture-locked Foley, continuous ambience and optional score, in float64.

render_scene_mix(spaces, cues, total_frames, music_arc=..., export_dir=...)
returns a mixer session. Foley and Space are the direct and reflected effects
buses. Music and MusicSpace are the score and its own return. All buses start
at frame zero. Barrier callbacks take absolute picture frame numbers.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, replace
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Callable

import numpy as np

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent / "music"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import arc
import foley
import foley_lib
import mixer
import spatial_ir

RATE = foley_lib.RATE
_CLOSED = {"glass_door": (1450., 9.), "wood_door": (900., 15.), "stone_wall": (420., 28.)}
_ROOM_SEND = .16


def _integer(value, label, minimum=0):
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or value < minimum:
        raise ValueError(f"Expected integer {label} >= {minimum}")
    return int(value)


def _finite(value, label):
    if (isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating))
            or not math.isfinite(value)):
        raise ValueError(f"Expected finite {label}")
    return float(value)


def _audio(signal):
    x = np.asarray(signal, dtype=np.float64)
    if (x.ndim not in (1, 2) or not len(x) or (x.ndim == 2 and x.shape[1] not in (1, 2))
            or not np.isfinite(x).all()):
        raise ValueError("Expected non-empty finite mono or stereo audio")
    return x


class AcousticBarrier:
    """Frame-driven portal. Closed loss is a positive pressure loss in dB."""

    def __init__(self, kind: str, openness_fn: Callable[[int], float], *,
                 closed_lpf_hz=None, closed_loss_db=None):
        if kind not in _CLOSED or not callable(openness_fn):
            raise ValueError("Expected a known barrier and an openness function")
        hz, loss = _CLOSED[kind]
        self.kind = kind
        self.openness_fn = openness_fn
        self.closed_lpf_hz = hz if closed_lpf_hz is None else _finite(closed_lpf_hz, "cutoff")
        self.closed_loss_db = loss if closed_loss_db is None else _finite(closed_loss_db, "loss")
        if self.closed_lpf_hz <= 0 or self.closed_loss_db < 0:
            raise ValueError("Expected positive cutoff and non-negative transmission loss")


def apply_barrier_occlusion(signal, openness_curve, barrier: AcousticBarrier, rate=RATE):
    """Crossfade two synchronous paths with scalar or sample-wise openness.

    Only the control is smoothed (two causal 5 ms boxcars, unit-step slew
    <= 1 / width). The open path is sample-exact. The closed path retains
    the natural phase response of the two causal low-pass sections.
    """
    rate = _integer(rate, "rate", 1)
    if not isinstance(barrier, AcousticBarrier) or barrier.closed_lpf_hz >= rate / 2:
        raise ValueError("Expected a barrier with cutoff below Nyquist")
    x = _audio(signal)
    u = np.asarray(openness_curve, dtype=np.float64)
    if u.shape not in ((), (len(x),)) or not np.all((0 <= u) & (u <= 1)):
        raise ValueError("Expected scalar or one openness per sample in [0, 1]")
    if np.all(u == 1):
        return x.copy()
    if u.ndim:
        width = max(1, round(.005 * rate))
        for _ in range(2):
            prefix = np.cumsum(np.pad(u, (width, 0), mode="edge"))
            u = np.clip((prefix[width:] - prefix[:-width]) / width, 0., 1.)
        if x.ndim == 2:
            u = u[:, None]
    closed = x
    for _ in range(2):
        closed = mixer.apply_biquad(closed, "lowpass", barrier.closed_lpf_hz, rate)
    return u * x + (1 - u) * (10 ** (-barrier.closed_loss_db / 20) * closed)


@dataclass(frozen=True)
class ShotAcousticSpace:
    shot_id: str
    start_frame: int
    end_frame: int
    room: spatial_ir.RoomSpec | str
    listener_xyz: tuple[float, float, float]
    listener_yaw_deg: float = 0.
    ambience_zone: str = "street_rain_exterior"
    crossfade_s: float = .6


class SoundCue:
    """The take's contact sample, including any pre-roll, lands on frame."""

    def __init__(self, event_id, frame, source_xyz, signal_or_material, *, force=.7,
                 gain_db=0., contact_offset_samples=0, barrier=None, priority=False,
                 credit=None, seed=7501):
        self.event_id = event_id
        self.frame = frame
        self.source_xyz = source_xyz
        self.signal_or_material = signal_or_material
        self.force = force
        self.gain_db = gain_db
        self.contact_offset_samples = contact_offset_samples
        self.barrier = barrier
        self.priority = priority
        self.credit = credit
        self.seed = seed


def _point(xyz, room):
    point = np.asarray(xyz, dtype=np.float64)
    if point.shape != (3,) or not np.all((point > .05) & (point < np.array(room.dims_m) - .05)):
        raise ValueError(f"Expected xyz with > 5 cm clearance inside {room.name}")
    return tuple(map(float, point))


def _shots(spaces, total_frames):
    shots = []
    previous = 0
    for space in spaces:
        start = _integer(space.start_frame, "start_frame")
        end = _integer(space.end_frame, "end_frame")
        if start != previous or end <= start or not space.shot_id.strip():
            raise ValueError("Expected contiguous, named, non-empty shots starting at frame 0")
        room = space.room
        if isinstance(room, str):
            room = spatial_ir.ROOM_PRESETS.get(room)
        if not isinstance(room, spatial_ir.RoomSpec):
            raise ValueError("Expected RoomSpec or room preset")
        shots.append(replace(space, start_frame=start, end_frame=end, room=room,
                             listener_xyz=_point(space.listener_xyz, room),
                             listener_yaw_deg=_finite(space.listener_yaw_deg, "yaw"),
                             crossfade_s=_finite(space.crossfade_s, "crossfade")))
        previous = end
    if previous != total_frames or len({s.shot_id for s in shots}) != len(shots):
        raise ValueError("Unique shots must tile [0, total_frames)")
    return shots


def _take(cue, rate):
    src = cue.signal_or_material
    material = isinstance(src, str)
    is_asset = isinstance(src, foley_lib.FoleyAsset)
    is_wav = isinstance(src, (Path, bytes, bytearray))
    credit = cue.credit
    if credit is None:
        if is_asset:
            credit = foley_lib.recorded_credit(vars(src))
        else:
            credit = dict(source_kind="temp_sketch",
                          provenance=src if material else "In-memory dry sketch")
    if not isinstance(credit, dict):
        raise ValueError("Expected a credit dictionary")
    kind = credit.get("source_kind")
    if kind == "recorded":
        if material or not (is_asset or is_wav):
            raise ValueError("Recorded credit requires WAV bytes, a local WAV Path, or a verified FoleyAsset")
        verified = foley_lib.recorded_credit(credit)
        credit = dict(credit, **verified)
        if is_asset:
            asset_credit = foley_lib.recorded_credit(vars(src))
            if asset_credit["sha256"] != verified["sha256"] or asset_credit["license_id"].upper() != verified["license_id"].upper():
                raise ValueError("FoleyAsset credit mismatch")
            x = _audio(src.signal)
            info = dict(asset_id=src.asset_id, file=src.file)
        else:
            if isinstance(src, Path):
                if src.is_symlink() or not src.is_file() or src.suffix.lower() != ".wav":
                    raise ValueError("Recorded Path must be a local non-symlink .wav file")
                raw = src.read_bytes()
                info = dict(file=src.name)
            else:
                raw = bytes(src)
                info = {}
            if hashlib.sha256(raw).hexdigest() != verified["sha256"]:
                raise ValueError("Recording digest mismatch")
            x = _audio(foley_lib.decode_wav(raw, rate))
    elif kind == "temp_sketch":
        if is_asset or is_wav:
            raise ValueError("Use recorded credit for WAV bytes, Path or FoleyAsset")
        if material:
            seed = _integer(cue.seed, "seed")
            force = _finite(cue.force, "force")
            x = foley_lib.materialize_contact(src, force, seed=seed, rate=rate)
            info = dict(material=src, force=force, seed=seed)
        else:
            x = _audio(src)
            info = dict(take_float64_sha256=hashlib.sha256(x.astype("<f8", copy=False).tobytes()).hexdigest())
    else:
        raise ValueError("Use temp_sketch for synthesis or a credited recorded take")
    info.update(credit=credit, source_kind=credit["source_kind"], take_samples=len(x),
                channels=1 if x.ndim == 1 else x.shape[1])
    offset = src.contact_offset_samples if (is_asset and cue.contact_offset_samples == 0) else _integer(cue.contact_offset_samples, "contact_offset_samples")
    if offset >= len(x):
        raise ValueError("Contact must fall inside the dry take")
    return x, offset, info


def _portal(x, barrier, start, total_frames, fps, rate):
    if not isinstance(barrier, AcousticBarrier):
        raise ValueError("Expected AcousticBarrier")
    # Include pre-roll and both interpolation endpoints. Hold at picture edges.
    first = max(0, math.floor(start * fps / rate))
    last = min(total_frames - 1, math.ceil((start + len(x)) * fps / rate))
    frames = range(first, last + 1)
    samples = [foley.event_sample(f, fps, rate) for f in frames]
    values = [_finite(barrier.openness_fn(f), "openness") for f in frames]
    if min(values) < 0 or max(values) > 1:
        raise ValueError("Expected frame openness in [0, 1]")
    curve = np.interp(start + np.arange(len(x)), samples, values)
    return apply_barrier_occlusion(x, curve, barrier, rate), dict(
        kind=barrier.kind, closed_lpf_hz=barrier.closed_lpf_hz,
        closed_loss_db=barrier.closed_loss_db, first_frame=first, frame_openness=values)


def _direct(x, lateral, rate):
    """Woodworth ITD about head centre and spatial_ir's mid-band head shadow."""
    if x.ndim == 2 and x.shape[1] == 2:
        return x, 0, 0.
    mono = x.reshape(-1)
    itd = .087 * (math.asin(lateral) + lateral) / 343 * rate
    shadow = math.tanh(lateral * math.log(10) * 6 / 20)
    pad = math.ceil(abs(itd) / 2)
    out = np.zeros((len(x) + 2 * pad, 2))
    for ear, sign in enumerate((1, -1)):
        delay = pad + sign * itd / 2
        i = math.floor(delay)
        fraction = delay - i
        pressure = math.sqrt(1 - sign * shadow) * mono
        out[i:i + len(x), ear] += (1 - fraction) * pressure
        if fraction:
            out[i + 1:i + 1 + len(x), ear] += fraction * pressure
    return out, pad, itd


def _add(bus, signal, start):
    left, right = max(0, start), min(len(bus), start + len(signal))
    bus[left:right] += signal[left - start:right - start]
    return [left, right]


def _render_cue(cue, shot, stems, total_frames, fps, rate):
    source = _point(cue.source_xyz, shot.room)
    d = math.dist(source, shot.listener_xyz)
    if math.isclose(d, .2, abs_tol=1e-14, rel_tol=0):
        d = .2
    dx, dy, _ = np.subtract(source, shot.listener_xyz)
    yaw = math.radians(shot.listener_yaw_deg)
    right = dx * math.cos(yaw) - dy * math.sin(yaw)
    front = dx * math.sin(yaw) + dy * math.cos(yaw)
    azimuth = math.degrees(math.atan2(right, front))
    x, offset, info = _take(cue, rate)
    anchor = foley.event_sample(cue.frame, fps, rate)
    start = anchor - offset
    gain_db = _finite(cue.gain_db, "cue gain")
    # Both causal filters return only the requested number of samples.
    # Leave room for their impulse responses, even for a one-sample take.
    tail = round(.002 * rate)
    if isinstance(cue.barrier, AcousticBarrier):
        fc = cue.barrier.closed_lpf_hz
        if fc >= rate / 2:
            raise ValueError("Barrier cutoff must be below Nyquist")
        tail += math.ceil(9 * rate / min(fc, rate / 2 - fc))
    span = min(len(stems["Foley"]) - start, len(x) + tail)
    padded = np.zeros((span,) + x.shape[1:])
    padded[:len(x)] = x[:span] * 10 ** (gain_db / 20)
    x = padded
    if cue.barrier is not None:
        x, info["barrier"] = _portal(x, cue.barrier, start, total_frames, fps, rate)

    path = foley_lib.apply_distance_space(x, d, room_send=0., rate=rate)
    direct, pad, itd = _direct(path["direct"], min(1., max(-1., right / d)), rate)
    # If the contact is at F0, put the near ear at the picture boundary
    # instead of discarding it. Move the reflection origin by the same amount.
    boundary_delay = max(0, pad - anchor)
    origin = start + boundary_delay
    written = _add(stems["Foley"], direct, origin - pad)

    # The physical IR already includes 1/r, air loss and ear delays per
    # image. Feed it source pressure before direct-path distance and pan.
    response = spatial_ir.render_spatial_ir(shot.room, source, shot.listener_xyz,
                                           listener_yaw_deg=shot.listener_yaw_deg,
                                           include_direct=False, rate=rate)
    ir = response["ir"]
    # convolve_stereo truncates to its input length. Let reflections ring
    # across cuts, cropping only at the outer picture boundaries.
    length = min(max(0, len(stems["Space"]) - origin), len(x) + len(ir) - 1)
    send = np.zeros((length, 2))
    take = x[:length]
    send[:len(take)] = _ROOM_SEND * (take[:, None] if take.ndim == 1 else take)
    wet = mixer.convolve_stereo(send, ir)
    wet_range = _add(stems["Space"], wet, origin)
    return dict(info, event_id=cue.event_id, shot_id=shot.shot_id, frame=int(cue.frame),
                anchor_sample=anchor, placed_start_sample=start, contact_offset_samples=offset,
                boundary_delay_samples=boundary_delay,
                written_range=written, wet_range=wet_range, gain_db=gain_db, priority=cue.priority,
                source_xyz=source, distance_m=d, azimuth_deg=azimuth, itd_samples=itd,
                send_gain=_ROOM_SEND, ir={k: v for k, v in response.items() if k != "ir"})


def _music(score, events, stems, fps, rate):
    n = len(stems["Foley"])
    beats = sum(section.beats for section in score.sections)
    end = min(n, score.tempo_map.beat_to_sample(beats, rate))
    windows = list(score.breaths)
    for event in events:
        i = event["anchor_sample"]
        if event["priority"] and i < end:
            windows.append(arc.BreathWindow(max(0., i / rate - .08), min(end / rate, i / rate + .36),
                                            depth_db=16., fade_s=.15, cue=event["event_id"]))
    music = arc.render_arc_stems(replace(score, breaths=tuple(windows)), rate=rate, fps=fps)
    tracks = music["stems"]
    for name, audio in (("Music", sum(tracks[v] for v in arc.VOICES)), ("MusicSpace", tracks["Space"])):
        stems[name] = np.zeros((n, 2))
        stems[name][:end] = audio[:end]
        if music["samples"] > n:
            fade = min(n, round(.015 * rate))
            stems[name][-fade:] *= foley.smooth_ramp(np.linspace(1., 0., fade))[:, None]
    return dict(samples=music["samples"], sections=music["sections"],
                ducking_triggers=music["ducking_triggers"],
                midi_sha256=hashlib.sha256(music["midi"]).hexdigest())


def _block_powers(stereo, rate):
    """BS.1770 stereo K weighting and 400 ms blocks with 75% overlap.

    Evaluate the two digital biquads on the FFT grid, with 0.5 s of zero
    padding to decay the 38 Hz section before wrap. No file or codec needed.
    """
    n = len(stereo)
    size = 1 << (n + rate // 2 - 1).bit_length()
    z = np.exp(-2j * np.pi * np.fft.rfftfreq(size))

    def section(hz, q, high=None):
        k = math.tan(math.pi * hz / rate)
        a0 = 1 + k / q + k * k
        den = a0 + 2 * (k * k - 1) * z + (1 - k / q + k * k) * z**2
        if high is None:
            return a0 * (1 - z)**2 / den
        mid = high**.4996667741545416
        return (high * (1 - z)**2 + mid * k / q * (1 - z**2) + k * k * (1 + z)**2) / den

    response = (section(1681.974450955533, .7071752369554196, 10**(3.999843853973347 / 20))
                * section(38.13547087602444, .5003270373238773))
    width = round(.4 * rate)
    power = np.zeros(max(width, n))
    for channel in stereo.T:
        weighted = np.fft.irfft(np.fft.rfft(channel, size) * response, size)
        power[:n] += weighted[:n]**2
    energy = np.concatenate(([0.], np.cumsum(power)))
    starts = np.arange(0, len(power) - width + 1, round(.1 * rate))
    return (energy[starts + width] - energy[starts]) / width


def _integrated(powers, gain):
    scaled = powers * gain**2
    above = scaled[scaled > 10**((-70 + .691) / 10)]
    if not len(above):
        return None
    gated = above[above > .1 * above.mean()]
    return -.691 + 10 * math.log10(gated.mean())


def _master(stems, events, rate, target, ceiling):
    raw = sum(stems.values())
    peak = mixer.true_peak_dbtp(raw, rate)
    stem_peak = max(float(np.max(np.abs(x))) for x in stems.values())
    # A little headroom for PCM rounding. Protect separately printed stems
    # even when cancellation leaves a quiet master.
    cap = .998 / max(stem_peak, 1e-15)
    if math.isfinite(peak):
        cap = min(cap, 10 ** ((ceiling - .01 - peak) / 20))
    powers = _block_powers(raw, rate)
    gain = min(1., cap)
    # A change of gain can move blocks across the absolute gate.
    for _ in range(4):
        level = _integrated(powers, gain)
        if level is None:
            if not powers.max():
                break
            level = -.691 + 10 * math.log10(powers.max() * gain**2)
        adjusted = min(cap, gain * 10 ** ((target - level) / 20))
        if math.isclose(gain, adjusted, rel_tol=1e-10):
            break
        gain = adjusted
    # Returns are already printed. No global IR, dynamics or extra fades.
    session = mixer.mix_session(stems, rate=rate, events=events, master_gain=gain,
                                fade_in_s=0, fade_out_s=0)
    session.update(master_gain=gain, integrated_lufs=_integrated(powers, gain),
                   target_lufs=target, peak_ceiling_dbtp=ceiling, peak_limited=gain == cap,
                   clipped_samples=int(np.count_nonzero(np.abs(session["master"]) >= 1.)))
    return session


def _shot_metadata(shot):
    room = shot.room
    return dict(vars(shot), room=dict(vars(room), wall_absorption=dict(room.wall_absorption),
                                     ceiling_absorption=dict(room.ceiling_absorption),
                                     floor_absorption=dict(room.floor_absorption)))


def _export(directory, session, manifest):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    rate = session["rate"]
    residual = np.zeros_like(session["master"])
    hashes = {}
    for name, audio in dict(session["stems"], master=session["master"]).items():
        path = directory / (name + ".wav")
        foley_lib.write_pcm24(path, audio, rate)
        data = path.read_bytes()
        hashes[path.name] = hashlib.sha256(data).hexdigest()
        decoded = foley_lib.decode_wav(data, rate)
        residual += -decoded if name == "master" else decoded
    error = float(np.max(np.abs(residual)))
    if error >= 5e-7:
        raise ValueError(f"PCM24 stem sum residual {error}")
    manifest.update(files=hashes, disk_stem_sum_max_error=error)
    (directory / "mix_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def render_scene_mix(spaces, cues, total_frames, *, fps="24", rate=RATE,
                     music_arc: arc.EmotionalArc | None = None, target_lufs=-18.,
                     peak_ceiling_dbtp=-3., export_dir=None):
    """Mix half-open shots, preserving take pre-roll and room tails across cuts.

    The peak ceiling wins when linear gain alone cannot reach target_lufs.
    For clips under 400 ms the meter zero-pads one block for gain estimation.
    Rates must cover the ambience band and any requested synthesized material.
    """
    rate = _integer(rate, "rate", 22001)
    total_frames = _integer(total_frames, "total_frames", 1)
    try:
        fps = Fraction(str(fps))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("Invalid fps") from exc
    if not 0 < fps <= rate:
        raise ValueError("Expected positive fps with at least one sample per frame")
    target = _finite(target_lufs, "loudness target")
    ceiling = _finite(peak_ceiling_dbtp, "true peak ceiling")
    if ceiling > 0:
        raise ValueError("Peak ceiling must be <= 0 dBTP")
    shots = _shots(spaces, total_frames)
    starts = [s.start_frame for s in shots]
    n = foley.event_sample(total_frames, fps, rate)
    zones = [foley_lib.AmbienceZone(s.ambience_zone, s.start_frame, s.crossfade_s) for s in shots]
    stems = dict(Foley=np.zeros((n, 2)), Space=np.zeros((n, 2)),
                 Ambience=foley_lib.render_ambience_bed(n / rate, zones, fps=fps, rate=rate))
    events = []
    ids = set()
    for cue in cues:
        frame = _integer(cue.frame, "frame")
        if (frame >= total_frames or not isinstance(cue.event_id, str)
                or not cue.event_id.strip() or cue.event_id in ids
                or not isinstance(cue.priority, bool)):
            raise ValueError("Expected distinct named cues in the scene with boolean priority")
        ids.add(cue.event_id)
        shot = shots[bisect_right(starts, frame) - 1]
        events.append(_render_cue(cue, shot, stems, total_frames, fps, rate))
    music = _music(music_arc, events, stems, fps, rate) if music_arc is not None else None
    session = _master(stems, events, rate, target, ceiling)
    fields = ("rate", "events", "master_gain", "integrated_lufs", "target_lufs", "master_true_peak_dbtp",
              "peak_ceiling_dbtp", "peak_limited", "clipped_samples")
    manifest = {key: session[key] for key in fields}
    manifest.update(fps=str(fps), total_frames=total_frames, samples=n, music=music,
                    shots=[_shot_metadata(s) for s in shots], stems=list(stems), files={})
    if export_dir is not None:
        _export(export_dir, session, manifest)
    session["manifest"] = manifest
    return session
