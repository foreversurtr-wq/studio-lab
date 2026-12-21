"""Rigid contacts and bounded mechanical acting, in frames, metres and radians.
Quaternions are (w,x,y,z). No previous-frame state or Blender import at load.
"""

from dataclasses import dataclass
from math import acos, cos, dist, exp, isfinite, pi, sin, sqrt
from random import Random


def _tuple(v, n):
    a = tuple(map(float, v))
    if len(a) != n or not all(map(isfinite, a)):
        raise ValueError('Invalid components')
    return a


def _norm(a):
    return sqrt(sum(x * x for x in a))


def _unit(v):
    s = _norm(v)
    if s < 1e-14:
        raise ValueError('Zero axis or quaternion')
    return tuple(x / s for x in v)


def axis_angle(axis, radians):
    t = 0.5 * radians
    return (cos(t), *(x * sin(t) for x in _unit(_tuple(axis, 3))))


def _mul(q, p):
    a, b, c, d = q
    w, x, y, z = p
    return (
        a * w - b * x - c * y - d * z,
        a * x + b * w + c * z - d * y,
        a * y - b * z + c * w + d * x,
        a * z + b * y - c * x + d * w,
    )


def _inv(q):
    return (q[0], -q[1], -q[2], -q[3])


@dataclass(frozen=True)
class Pose:
    position: tuple = (0.0, 0.0, 0.0)
    rotation: tuple = (1.0, 0.0, 0.0, 0.0)

    def __post_init__(self):
        object.__setattr__(self, 'position', _tuple(self.position, 3))
        object.__setattr__(self, 'rotation', _unit(_tuple(self.rotation, 4)))

    def point(self, p):
        q = self.rotation
        v = _mul(_mul(q, (0.0, *p)), _inv(q))
        return tuple(a + b for a, b in zip(self.position, v[1:]))

    def __matmul__(self, other):
        return Pose(self.point(other.position), _mul(self.rotation, other.rotation))

    def inverse(self):
        inv = Pose(rotation=_inv(self.rotation))
        return Pose(inv.point(tuple(-x for x in self.position)), inv.rotation)

    def blend(self, other, t):
        """Linear translation and shortest-arc spherical orientation."""
        if t <= 0:
            return self
        if t >= 1:
            return other
        q, r = self.rotation, other.rotation
        dot = sum(a * b for a, b in zip(q, r))
        if dot < 0:
            r = tuple(-x for x in r)
        angle = acos(min(1.0, abs(dot)))
        u, v = 1 - t, t
        if angle > 1.0e-6:
            u, v = sin(u * angle) / sin(angle), sin(v * angle) / sin(angle)
        return Pose(
            tuple(a + (b - a) * t for a, b in zip(self.position, other.position)),
            tuple(u * a + v * b for a, b in zip(q, r)),
        )


def _ease(t):
    t = min(1.0, max(0.0, t))
    return t**3 * (10 + t * (-15 + 6 * t))


def detach(hand, local, at, free, fade=0.0):
    """Release to the free track's relative motion without a world pose jump."""
    if fade < 0 or not isfinite(at + fade):
        raise ValueError('Invalid release')
    locked = hand(at) @ local
    correction = locked @ free(at).inverse()

    def released(f):
        if f <= at:
            return hand(f) @ local
        after = correction @ free(f)
        if f >= at + fade:
            return after
        return (hand(f) @ local).blend(after, _ease((f - at) / fade))

    return released


@dataclass(frozen=True)
class Grip:
    hand: object
    free: object
    first: float
    last: float
    fade_in: float
    fade_out: float
    local: Pose
    released: object

    def __call__(self, f):
        if f > self.last:
            return self.released(f)
        if f >= self.first:
            return self.hand(f) @ self.local
        if f <= self.first - self.fade_in:
            return self.free(f)
        return self.free(f).blend(
            self.hand(f) @ self.local, _ease(1 + (f - self.first) / self.fade_in)
        )


def attach(hand, prop, first, last, *, fade_in=0.0, fade_out=0.0, local=None, after=None):
    """Inclusive stable interval. A supplied local pose may implement a specific socket.
    Apply any smoothing to hand/free tracks *before* establishing this constraint.
    """
    if last < first or fade_in < 0 or not all(map(isfinite, (first, last, fade_in))):
        raise ValueError('Invalid grip range')
    if local is None:
        local = hand(first).inverse() @ prop(first)
    release = detach(hand, local, last, prop if after is None else after, fade_out)
    return Grip(hand, prop, first, last, fade_in, fade_out, local, release)


def bake_attachment(collection, name, grip, frames):
    """Two new empties. Locked local keys hold between frames, including shutter samples."""
    import bpy

    times = set(frames) | {grip.first, grip.last}
    frames = sorted(
        times
        | {min(max(times), grip.last + grip.fade_out), max(min(times), grip.first - grip.fade_in)}
    )
    if not all(map(isfinite, frames)):
        raise ValueError('Invalid sample times')
    hand, prop = [bpy.data.objects.new(name + ' / ' + k, None) for k in ('Hand', 'Socket')]
    prop.parent = hand
    for obj in (hand, prop):
        obj.rotation_mode = 'QUATERNION'
        collection.objects.link(obj)
    for obj in (hand, prop):
        prev = None
        for f in frames:
            world = grip.hand(f)
            if obj == hand:
                pose = world
            elif grip.first <= f <= grip.last:
                pose = grip.local
            else:
                pose = world.inverse() @ grip(f)
            q = pose.rotation
            if prev and sum(a * b for a, b in zip(prev, q)) < 0:
                q = tuple(-x for x in q)
            prev = q
            obj.location, obj.rotation_quaternion = pose.position, q
            for k in ('location', 'rotation_quaternion'):
                obj.keyframe_insert(data_path=k, frame=f, group='Contact')
        ad = obj.animation_data
        for fc in ad.action.layers[0].strips[0].channelbag(ad.action_slot).fcurves:
            for pt in fc.keyframe_points:
                pt.interpolation = 'LINEAR'
            fc.update()
    return hand, prop


@dataclass(frozen=True)
class State:
    value: float
    velocity: float
    acceleration: float


def _ramp(f, a, b):
    if f <= a:
        return 0.0, 0.0, 0.0
    if f >= b:
        return 1.0, 0.0, 0.0
    t = (f - a) / (b - a)
    return (
        _ease(t),
        30 * t * t * (1 - t) ** 2 / (b - a),
        60 * t * (1 - t) * (1 - 2 * t) / (b - a) ** 2,
    )


def _approach(style, f):
    if style == 'stone':
        if f < 8:
            return 0.0, 0.0, 0.0
        knots = ((8, 0, 0), (20, 0.12, 0.025), (35, 0.83, 0.043), (42, 1, 0))
        for (a, x, p), (b, y, q) in zip(knots, knots[1:]):
            if f < b:
                h = b - a
                t = (f - a) / h
                c2 = 3 * (y - x) - h * (2 * p + q)
                c3 = 2 * (x - y) + h * (p + q)
                return (
                    x + t * (p * h + t * (c2 + t * c3)),
                    p + t * (2 * c2 + 3 * c3 * t) / h,
                    (2 * c2 + 6 * c3 * t) / h**2,
                )
    if style == 'servo':
        z = f - 4
        if z < 0:
            return 0.0, 0.0, 0.0
        if 5 <= z <= 19:
            return (z - 2.5) / 19, 1 / 19, 0.0
        t = min(z, 24 - z)
        x = (t - 5 / pi * sin(pi * t / 5)) / 38
        return (
            (1 - x if z > 19 else x),
            (1 - cos(pi * t / 5)) / 38,
            (-1 if z > 19 else 1) * pi * sin(pi * t / 5) / 190,
        )
    if style == 'slip':
        if f < 20:
            return tuple(0.05 * x for x in _ramp(f, 9, 15))
        u = (f - 20) / 12
        return 0.05 + 0.95 * u * u, 1.9 * u / 12, 1.9 / 144
    return tuple(0.08 * x + 0.92 * y for x, y in zip(_ramp(f, 8, 15), _ramp(f, 24, 39)))


def weight(style, frame, *, last=47.0, travel=1.0, rebound=None, cycles=2.0, decay=3.0):
    """P01 timing in frames. Rebound is a fraction of travel and stays inside the stop.
    Derivatives are per frame, right-sided at knots. Default slip matches P01 L15 exactly
    (F32 impact, F36 = 95.5%, F40 re-contact, F42 = 99.3%, F44–47 settled at 100%).
    """
    stops = {'stone': 42, 'servo': 28, 'slip': 32, 'pause': 39}
    if (
        style not in stops
        or min(last, travel, cycles) <= 0
        or (rebound is not None and not 0 <= rebound <= 1)
        or decay < 0
        or not all(map(isfinite, (frame, last, travel, cycles, decay)))
        or (rebound is not None and not isfinite(rebound))
    ):
        raise ValueError('Invalid timing profile')
    scale = 47 / last
    f = frame * scale
    stop = stops[style]
    if f < stop:
        x, v, a = _approach(style, f)
    elif style == 'slip' and rebound is None:
        # Exact P01 L15 / spacing.closure('slip') piecewise parabolic bounces:
        # F32..40 amp=0.18 (peak dip 4.5% at F36 -> 95.5%), F40..44 amp=0.028 (F42 -> 99.3%), F44..47 rest.
        x, v, a = 1.0, 0.0, 0.0
        for a0, b0, amp in ((32.0, 40.0, 0.18), (40.0, 44.0, 0.028)):
            if f < b0:
                h = b0 - a0
                t = (f - a0) / h
                x = 1.0 - amp * t * (1.0 - t)
                v = -amp * (1.0 - 2.0 * t) / h
                a = 2.0 * amp / (h * h)
                break
    elif f >= 47 or not rebound:
        x, v, a = 1.0, 0.0, 0.0
    else:
        h = 47 - stop
        t = (f - stop) / h
        u = 1 - t
        k = pi * cycles
        # Custom non-default rebound envelope (nonnegative pulse inside hard stop).
        e = rebound * exp(-decay * t)
        g = e * u**3
        dg = -e * (3 * u * u + decay * u**3)
        ddg = e * (6 * u + 6 * decay * u * u + decay**2 * u**3)
        p, dp, ddp = sin(k * t) ** 2, k * sin(2 * k * t), 2 * k * k * cos(2 * k * t)
        x, v, a = 1 - g * p, -(dg * p + g * dp) / h, -(ddg * p + 2 * dg * dp + g * ddp) / h**2
    return State(travel * min(1.0, max(0.0, x)), travel * v * scale, travel * a * scale**2)


def _sample(v):
    a = (float(v),) if isinstance(v, (float, int)) else tuple(map(float, v))
    if not a or not all(map(isfinite, a)):
        raise ValueError('Invalid signal')
    return a


def _delta(a, b):
    return tuple(x - y for x, y in zip(a, b))


def best_loop(signal, starts, ends, *, radius=1, velocity=1.0, direction=1.0):
    """Select inclusive duplicate endpoints. Neighbourhood, one-sided velocity and heading."""
    data = [_sample(v) for v in signal]
    ends = tuple(ends)
    if radius < 0 or min(velocity, direction) < 0 or len({len(v) for v in data}) != 1:
        raise ValueError('Invalid signal or weights')
    best = None
    for i in starts:
        for j in ends:
            if i < radius or j + radius >= len(data) or j <= i + 1:
                continue
            a = _delta(data[i + 1], data[i])
            b = _delta(data[j], data[j - 1])
            u, v = _norm(a), _norm(b)
            turn = (
                max(0.0, 1 - sum(x * y for x, y in zip(a, b)) / (u * v))
                if u * v > 0
                else float(u != v)
            )
            err = sum(dist(data[i + k], data[j + k]) ** 2 for k in range(-radius, radius + 1)) / (
                2 * radius + 1
            )
            score = err + velocity * dist(a, b) ** 2 + direction * turn
            if best is None or score < best[0]:
                best = score, i, j
    if best is None:
        raise ValueError('No admissible seam with handles')
    return best[1], best[2], best[0]


def close_loop(signal, handles=5):
    """Correct only the handles. Endpoints and one-sided differences agree.
    Return a duplicate final sample for validation. Exclude it for playback.
    """
    signal = tuple(signal)
    p = [_sample(v) for v in signal]
    if handles < 2 or len(p) < 2 * handles + 1 or len({len(x) for x in p}) != 1:
        raise ValueError('Insufficient loop handles')
    mid = tuple((x + y) / 2 for x, y in zip(p[0], p[-1]))
    vel = tuple((x + y) / 2 for x, y in zip(_delta(p[1], p[0]), _delta(p[-1], p[-2])))
    for origin, sign in ((0, 1), (-1, -1)):
        shift = _delta(mid, p[origin])
        slope = _delta(tuple(v * sign for v in vel), _delta(p[origin + sign], p[origin]))
        for k in range(handles):
            fade = 1.0 if (k <= 1 or handles <= 2) else 1.0 - _ease((k - 1) / (handles - 2))
            i = origin + sign * k
            p[i] = tuple(x + fade * (a + k * b) for x, a, b in zip(p[i], shift, slope))
        p[origin] = mid
    return [x[0] for x in p] if isinstance(signal[0], (float, int)) else p


def seek_error(evaluate, frames, seed=303):
    """Max absolute component delta under sequential, shuffled and reverse seeks."""
    frames = tuple(frames)
    if len(frames) < 3 or len(set(frames)) != len(frames):
        raise ValueError('Use distinct frames')
    ref = {t: _sample(evaluate(t)) for t in frames}
    shuffled = list(frames)
    Random(seed).shuffle(shuffled)
    error = 0.0
    for t in (*shuffled, *reversed(frames)):
        row = _sample(evaluate(t))
        if len(row) != len(ref[t]):
            raise ValueError('Changed snapshot width')
        error = max(error, max(abs(a - b) for a, b in zip(row, ref[t])))
    return error
