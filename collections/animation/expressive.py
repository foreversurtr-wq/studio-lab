"""Seekable acting curves. Frame zero is the first sample, derivatives are per frame."""
from dataclasses import dataclass
from math import cos, exp, isfinite, pi, sin
from pathlib import Path
import subprocess

import numpy as np


def _components(value):
    # Snapshot caller-owned animation buffers, which may be reused on every seek.
    a = np.array(value, dtype=float, copy=True)
    if a.ndim > 1 or not a.size or not np.isfinite(a).all():
        raise ValueError("Expected a finite scalar or vector")
    return a


def _value(a):
    return float(a) if np.ndim(a) == 0 else tuple(map(float, a))


@dataclass(frozen=True)
class Sample:
    position: object
    velocity: object
    acceleration: object


@dataclass(frozen=True)
class Trajectory:
    """Call with a fractional frame or index/iterate the baked integer samples."""
    samples: tuple
    evaluate: object

    def __call__(self, frame):
        if not isfinite(frame):
            raise ValueError("Non-finite frame")
        return self.evaluate(frame)

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, index):
        return self.samples[index]


def _ease(t):
    return (t**3 * (10 - 15*t + 6*t*t), 30*t*t*(1-t)**2, 60*t*(1-t)*(1-2*t))


def expressive_move(start, end, frames, weight=0.6, anticipation=0.12,
                    overshoot=0.08, settle_cycles=1.5):
    """C2 move. Anticipation and overshoot are fractions of signed travel."""
    a, b = _components(start), _components(end)
    if a.shape != b.shape or a.shape not in ((), (3,)):
        raise ValueError("Use matching scalar or XYZ endpoints")
    if (not isinstance(frames, int) or frames < 2 or not 0 <= weight <= 1
            or not all(isfinite(x) and x >= 0 for x in (anticipation, overshoot, settle_cycles))):
        raise ValueError("Invalid move timing")
    travel = b - a
    last = frames - 1
    launch = last * (.12 + .10*weight) if anticipation else 0.
    peak = last * (.66 + .08*weight) if overshoot else last
    k = 2*pi*settle_cycles

    def sample(f):
        if f <= 0 or f >= last:
            return Sample(_value(a if f <= 0 else b), _value(0*a), _value(0*a))
        if f < launch:
            h = launch
            p, v, acc = (-anticipation*x for x in _ease(f/h))
        elif f < peak:
            h = peak - launch
            t = (f-launch)/h
            # Heavy timing delays the centre of travel without changing the holds.
            u, du, ddu = t-weight*t*(1-t), 1-weight*(1-2*t), 2*weight
            s, ds, dds = _ease(u)
            span = 1 + overshoot + anticipation
            p = span*s - anticipation
            v, acc = span*ds*du, span*(dds*du*du + ds*ddu)
        else:
            h = last - peak
            t = (f-peak)/h
            # Quintic fade and a zero initial phase rate join the apex at rest.
            s, ds, dds = _ease(t)
            angle = k*t*t*(2-t)
            rate, slope = k*t*(4-3*t), k*(4-6*t)
            c, r = cos(angle), sin(angle)
            p = 1 + overshoot*(1-s)*c
            v = -overshoot*(ds*c + (1-s)*r*rate)
            acc = overshoot*(-dds*c + 2*ds*r*rate - (1-s)*(c*rate**2 + r*slope))
        return Sample(*(_value(x) for x in (a+travel*p, travel*v/h, travel*acc/h**2)))

    return Trajectory(tuple(map(sample, range(frames))), sample)


def _position(fn, frame):
    p = fn(frame)
    return _components(p.position if isinstance(p, Sample) else p)


def overlap_chain(driver_fn, num_parts, lag_frames, damping_per_link, frames):
    """Rows are parts (driver first), columns are frames. Attenuate about rest."""
    if (num_parts < 1 or frames < 1 or not 0 <= damping_per_link <= 1
            or not isfinite(lag_frames) or lag_frames < 0):
        raise ValueError("Invalid chain")
    rest = _position(driver_fn, 0)
    return tuple(tuple(_value(rest + (1-damping_per_link)**i *
                              (_position(driver_fn, max(0, f-i*lag_frames))-rest))
                       for f in range(frames)) for i in range(num_parts))


def secondary_response(parent_accel_fn, natural_freq_hz, damping_ratio, fps=24, frames=120):
    """Relative displacement from rest. Input acceleration is in distance/frame².

    Integrate x'' + 2ζω x' + ω² x = -parent_accel. The parent acceleration
    interpolates linearly between samples. The augmented transition works for
    under-, critically and over-damped motion, without an Euler step-size limit.
    """
    if (not isinstance(frames, int) or frames < 2 or min(natural_freq_hz, fps) <= 0
            or damping_ratio < 0 or not all(map(isfinite, (natural_freq_hz, fps, damping_ratio)))):
        raise ValueError("Invalid oscillator")
    w = 2*pi*natural_freq_hz/fps
    force = np.stack([_components(parent_accel_fn(i)) for i in range(frames)])
    # State = relative position, velocity, base acceleration, base jerk.
    generator = np.array([[0., 1., 0., 0.], [-w*w, -2*w*damping_ratio, -1., 0.],
                          [0., 0., 0., 1.], [0., 0., 0., 0.]])

    def transition(h):
        # Scaling and squaring of a 4x4 exponential. Series argument norm <= 1/2.
        n = max(0, int(np.ceil(np.log2(max(1., 2*h*np.linalg.norm(generator, np.inf))))))
        step = generator*(h/2**n)
        term = matrix = np.eye(4)
        for i in range(1, 16):
            term = term @ step / i
            matrix = matrix + term
        for _ in range(n):
            matrix = matrix @ matrix
        return matrix

    advance = transition(1.)
    states = np.zeros((frames, 4) + force.shape[1:])
    states[:, 2] = force
    states[:-1, 3] = np.diff(force, axis=0)
    for i in range(1, frames):
        states[i, :2] = advance[:2] @ states[i-1]

    def sample(f):
        if not 0 <= f <= frames-1:
            raise ValueError("Outside simulated interval")
        i = int(f)
        state = states[i] if f == i else transition(f-i) @ states[i]
        return Sample(_value(state[0]), _value(state[1]), _value(generator[1] @ state))

    return Trajectory(tuple(map(sample, range(frames))), sample)


def hybrid_blend(keyframe_fn, physics_fn, blend_curve_fn):
    """Return a position function. A linear 0..1 mix ramp suffices for C1 joins.

    The two sources and the mix inside (0, 1) should be C1. Only evaluate
    active sources, so a simulation may begin at the first blend frame.
    """
    def evaluate(f):
        t = float(blend_curve_fn(f))
        if not isfinite(t):
            raise ValueError("Invalid blend weight")
        if t <= 0:
            return _value(_position(keyframe_fn, f))
        if t >= 1:
            return _value(_position(physics_fn, f))
        a, b = _position(keyframe_fn, f), _position(physics_fn, f)
        if a.shape != b.shape:
            raise ValueError("Incompatible tracks")
        return _value(a + _ease(t)[0]*(b-a))

    return evaluate


@dataclass(frozen=True)
class ExpressiveProfile:
    """Shape-preserving cubic Hermite fit on normalized clip time, retaining reversals."""
    progress: tuple
    tangents: tuple

    @classmethod
    def fit(cls, progress):
        d = np.diff(progress)
        m = np.zeros(len(progress))
        # Harmonic mean on monotonic segments. Hold at extrema and endpoints.
        np.divide(2*d[1:]*d[:-1], d[1:]+d[:-1], out=m[1:-1], where=d[1:]*d[:-1] > 0)
        return cls(tuple(map(float, progress)), tuple(map(float, m)))

    def __call__(self, t):
        x = min(1., max(0., t))*(len(self.progress)-1)
        i = min(int(x), len(self.progress)-2)
        u = x-i
        a, b = self.progress[i:i+2]
        m, n = self.tangents[i:i+2]
        return a+(b-a)*u*u*(3-2*u)+u*(1-u)*((1-u)*m-u*n)


@dataclass(frozen=True)
class VideoMotion:
    centroids: np.ndarray
    progress: np.ndarray
    velocity: np.ndarray
    peak_velocity_frame: int
    ease_asymmetry: float
    profile: ExpressiveProfile


def _fftool(name):
    # The studio PATH may shadow Homebrew with a build predating -fps_mode.
    binary = Path('/opt/homebrew/bin')/name
    return str(binary) if binary.is_file() else name


def extract_motion_from_video(video_path, roi=None, fps=24):
    """Track one contrasting subject. ROI is (left, top, width, height) in pixels.

    Use encoded frame order and dimensions, top-left origin. fps is the time
    base for signed progress/second, no frame duplication or resampling.
    """
    if not isfinite(fps) or fps <= 0:
        raise ValueError("Invalid time base")
    path = str(Path(video_path).resolve())
    dims = subprocess.check_output([_fftool("ffprobe"), "-v", "error", "-select_streams", "v:0",
                                    "-show_entries", "stream=width,height", "-of", "csv=p=0", path])
    w, h = map(int, dims.splitlines()[0].split(b",")[:2])
    x, y, width, height = (0, 0, w, h) if roi is None else roi
    if (not all(isinstance(i, int) for i in (x, y, width, height))
            or min(x, y) < 0 or min(width, height) <= 0 or x+width > w or y+height > h):
        raise ValueError("ROI outside encoded frame")
    cmd = [_fftool("ffmpeg"), "-v", "error", "-nostdin", "-xerror", "-noautorotate", "-i", path,
           "-map", "0:v:0", "-fps_mode", "passthrough", "-pix_fmt", "gray", "-f", "rawvideo", "-"]
    points = []
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        try:
            while True:
                buf = proc.stdout.read(w*h)
                if not buf:
                    break
                frame = np.frombuffer(buf, np.uint8).reshape(h, w)
                crop = frame[y:y+height, x:x+width]
                delta = crop.astype(float)-np.median(crop)
                if -delta.min() > delta.max():
                    delta = -delta
                if delta.max() < 24:
                    raise ValueError(f"No contrasting subject at frame {len(points)}")
                # Suppress codec ringing, retain partial coverage at the boundary.
                mass = np.maximum(delta-.15*delta.max(), 0)
                points.append((x+mass.sum(0) @ np.arange(width)/mass.sum(),
                               y+mass.sum(1) @ np.arange(height)/mass.sum()))
        except BaseException:
            proc.kill()
            raise
        if proc.wait():
            raise ValueError("FFmpeg failed to decode video")
    if len(points) < 3:
        raise ValueError("Need at least three frames")
    xy = np.asarray(points)
    axis = xy[-1]-xy[0]
    if np.linalg.norm(axis) < 1:
        raise ValueError("Need distinct start and end positions")
    s = (xy-xy[0]) @ axis / (axis @ axis)
    velocity = np.gradient(s)*fps
    peak = int(np.argmax(velocity))
    # Positive = more time to speed up than slow down on the principal stroke.
    first = int(s[:peak+1].argmin())
    last = peak + int(s[peak:].argmax())
    asymmetry = (2*peak-first-last) / max(1, last-first)
    return VideoMotion(xy, s, velocity, peak, asymmetry, ExpressiveProfile.fit(s))
