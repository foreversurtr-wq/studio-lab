"""Scalar mechanism acting. Times are seconds, frame zero is the first sample.

As in expressive, sampled derivatives are per frame. The standalone spring
uses seconds and radians/second. All evaluators are functions of absolute time.
"""
from dataclasses import dataclass, field
from math import (ceil, cos, exp, expm1, floor, fsum, isfinite, nextafter,
                  pi, sin, sqrt, tau)
from numbers import Real
from typing import NamedTuple

import numpy as np

if __package__:
    from .expressive import ExpressiveProfile, Sample, expressive_move
else:
    from expressive import ExpressiveProfile, Sample, expressive_move


def _finite(*values):
    return all(isinstance(x, Real) and not isinstance(x, bool) and isfinite(x)
               for x in values)


def _positive(*values):
    return _finite(*values) and min(values) > 0


@dataclass(frozen=True)
class PartSpec:
    """Signed stroke from zero. Settle Hz and anticipation refer to a 1 kg part."""
    name: str
    mass_kg: float
    travel: float
    open_duration_s: float
    anticipation_frac: float = .08
    overshoot_frac: float = .06
    settle_hz: float = 2.5
    damping_ratio: float = .35
    clearance_group: object = None
    min_lead_s: float = 0.

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Expected a nonempty part name")
        if not _positive(self.mass_kg, self.open_duration_s, self.settle_hz,
                         self.damping_ratio) or not _finite(self.travel) or not self.travel:
            raise ValueError("Need positive mass, duration, frequency and damping, and nonzero travel")
        if (not _finite(self.anticipation_frac, self.overshoot_frac, self.min_lead_s)
                or not 0 <= self.anticipation_frac < 1
                or not 0 <= self.overshoot_frac < 1 or self.min_lead_s < 0):
            raise ValueError("Expected stroke fractions in [0,1) and nonnegative lead")
        group = self.clearance_group
        if group is not None and not (isinstance(group, str) and group.strip()
                                      or type(group) is int):
            raise ValueError("Expected a named or numbered clearance group")

    @property
    def omega_n(self):
        """Fixed spring stiffness k = (2π settle_hz)² for the 1 kg reference."""
        return tau*self.settle_hz/sqrt(self.mass_kg)

    @property
    def _weight(self):
        """Bound the square-root mass cue for a fixed shot duration."""
        root = sqrt(self.mass_kg)
        return .7 + .3*root/(1 + root)

    @property
    def ramp_scale(self):
        # At fixed acceleration, time scales with sqrt(distance). Reserve
        # enough return time that the final fade cannot snap a heavy rib shut.
        rebound = sqrt(self.overshoot_frac/(1+self.overshoot_frac))
        return self._weight/(1+1.3*rebound)

    @property
    def anticipation(self):
        return self.anticipation_frac*self._weight/.85


def _free(dt, displacement, velocity, w, z):
    """Homogeneous oscillator. s is the response to unit initial velocity."""
    decay = w*z
    if z < 1:
        wd = w*sqrt((1-z)*(1+z))
        e = exp(-decay*dt)
        c, s = e*cos(wd*dt), e*sin(wd*dt)/wd
    elif z == 1:
        c = exp(-w*dt)
        s = dt*c
    else:
        # Rationalize the slow pole and avoid exp(-a*t)*cosh(b*t) overflow.
        b = sqrt(z-1)*sqrt(z+1)
        slow = exp(-w*dt/(z+b))
        delta = slow*expm1(-2*w*b*dt)
        c, s = slow + .5*delta, -delta/(2*w*b)
    return ((c+decay*s)*displacement + s*velocity,
            (c-decay*s)*velocity - w*w*s*displacement)


def analytical_spring_step(dt, x0, v0, target, omega_n, zeta):
    """Return (x, dx/dt) after dt seconds at a constant equilibrium target."""
    if (not _finite(dt, x0, v0, target) or dt < 0 or not _positive(omega_n, zeta)):
        raise ValueError("Invalid initial state, elapsed time or oscillator")
    if dt == 0:
        return x0, v0
    x, v = _free(dt, x0-target, v0, omega_n, zeta)
    return target+x, v


class PartState(NamedTuple):
    pos: float
    vel: float
    accel: float
    phase: str


# A callable two-sample trajectory supplies the continuous C2 envelope.
_fade = expressive_move(1., 0., 2, weight=0., anticipation=0., overshoot=0.)


@dataclass(frozen=True)
class Interval:
    part: PartSpec
    start_s: float
    end_s: float
    _stroke: object = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        p = self.part
        peak = 1+p.overshoot_frac
        stroke = expressive_move(0., peak, 2, anticipation=p.anticipation/peak,
                                 overshoot=0., weight=.55)
        object.__setattr__(self, '_stroke', stroke)

    def sample(self, frame, fps):
        p = self.part
        if frame < self.start_s*fps:
            return PartState(0., 0., 0., 'idle')
        if frame >= self.end_s*fps:
            return PartState(p.travel, 0., 0., 'locked')
        elapsed = (frame-self.start_s*fps)/fps
        ramp = p.open_duration_s*p.ramp_scale
        if elapsed < ramp:
            x = self._stroke(elapsed/ramp)
            if p.anticipation and (elapsed == 0 or x.velocity < 0):
                phase = 'anticipation'
            else:
                phase = 'overshoot' if x.position > 1 else 'drive'
            h = fps*ramp
            return PartState(p.travel*x.position, p.travel*x.velocity/h,
                             p.travel*x.acceleration/h**2, phase)

        # Release at rest from the apex. Ease the residual into the latch
        # with zero position, velocity and acceleration at the deadline.
        t, h = elapsed-ramp, p.open_duration_s-ramp
        w, z = p.omega_n, p.damping_ratio
        x, v = _free(t, p.overshoot_frac, 0., w, z)
        a = -w*w*x - 2*z*w*v
        g = _fade(t/h)
        return PartState(p.travel*(1+g.position*x),
                         p.travel*(g.position*v+g.velocity*x/h)/fps,
                         p.travel*(g.position*a+2*g.velocity*v/h+g.acceleration*x/h**2)/fps**2,
                         'settle')


def _cadence_weights(cadence, n):
    """Relative inter-onset gaps, with unit mean for a fair timing comparison."""
    phi = (1+sqrt(5))/2
    patterns = {
        'uniform': lambda i: 1.,
        'golden': lambda i: 1+.46*cos(tau*i/phi),
        'accelerating': lambda i: exp(-1.5*i/n),
        'wave': lambda i: 1+.42*sin(tau*(i+.25)/n),
        'breath': lambda i: 1+.52*cos(tau*(i+.25)/n),
    }
    if not isinstance(cadence, str) or cadence not in patterns:
        raise ValueError("Unknown cascade cadence")
    weights = [patterns[cadence](i) for i in range(n)]
    total = fsum(weights)
    return [x*n/total for x in weights]


def stagger_cascade(parts, total_s, *, cadence="golden", overlap=.35, fps=24.):
    """Return ordered intervals. Overlap sets the nominal mean onset spacing.

    Keep stroke lengths exact. Compress the gaps if needed. Consecutive
    members of a group need the larger of their two onset clearances, even
    when other groups intervene. There is no frame rounding.
    """
    try:
        parts = tuple(parts)
    except TypeError as exc:
        raise ValueError("Expected a sequence of parts") from exc
    if (not parts or any(not isinstance(p, PartSpec) for p in parts)
            or len({p.name for p in parts}) != len(parts)):
        raise ValueError("Expected distinct named parts")
    if not _positive(total_s, fps) or not _finite(overlap) or not 0 <= overlap < 1:
        raise ValueError("Invalid duration, frame rate or overlap")
    weights = _cadence_weights(cadence, len(parts)-1)
    mean_gap = (1-overlap)*fsum(p.open_duration_s for p in parts)/len(parts)
    # Back-propagate deadlines through both ordering and clearance edges.
    latest = [total_s-p.open_duration_s for p in parts]
    previous = {}
    links = []
    for i, p in enumerate(parts):
        j = previous.get(p.clearance_group)
        lead = max(p.min_lead_s, parts[j].min_lead_s) if j is not None else 0.
        links.append((j, lead))
        if p.clearance_group is not None:
            previous[p.clearance_group] = i
    for i in range(len(parts)-1, 0, -1):
        latest[i-1] = min(latest[i-1], latest[i])
        j, lead = links[i]
        if j is not None:
            latest[j] = min(latest[j], latest[i]-lead)
    if latest[0] < -1e-12*total_s:
        raise ValueError("Infeasible clearance or part duration")

    # Scale the nominal cadence as a whole before projecting onto the bounds.
    starts = [0.]
    for weight in weights:
        starts.append(starts[-1]+mean_gap*weight)
    scale = min([1.] + [(total_s-p.open_duration_s)/s
                        for p, s in zip(parts, starts) if s > 0])
    result = []
    for i, (p, target) in enumerate(zip(parts, starts)):
        j, lead = links[i]
        lower = result[-1].start_s if result else 0.
        if j is not None:
            lower = max(lower, result[j].start_s+lead)
        start = max(lower, min(latest[i], target*scale))
        result.append(Interval(p, start, min(total_s, start+p.open_duration_s)))
    return tuple(result)


def evaluate_cascade(schedule, frame, fps=24.):
    """Map part names to (position, velocity/frame, acceleration/frame², phase)."""
    if not _finite(frame) or not _positive(fps):
        raise ValueError("Invalid sample time")
    return {slot.part.name: slot.sample(frame, fps) for slot in schedule}


def _key(key_fn, frame):
    value = key_fn(frame)
    pos = value.position if isinstance(value, Sample) else value
    if not _finite(pos):
        raise ValueError("Expected a finite scalar key position")
    return float(pos)


def _slope(key_fn, frame, incoming=False):
    """Prefer the authored tangent. A clipped latch needs the incoming side."""
    value = key_fn(frame)
    if isinstance(value, Sample) and not incoming:
        if not _finite(value.velocity):
            raise ValueError("Invalid key tangent")
        return value.velocity
    h = 1e-4
    before = _key(key_fn, frame-h)
    if incoming:
        return (3*_key(key_fn, frame)-4*before+_key(key_fn, frame-2*h))/(2*h)
    return (_key(key_fn, frame+h)-before)/(2*h)


def _kernel(t, w, z):
    """Spring impulse h, step S and ramp R responses, with S'=h and R'=S."""
    x, impulse = _free(t, -1., 0., w, z)
    step = 1+x
    ramp = t-2*z*step/w-impulse/(w*w)
    # Near zero these primitives lose digits through cancellation.
    r = w*t
    if r*(1+2*z) < .01:
        a, b = 1., -2*z
        step = ramp = 0.
        term = .5*r*r
        for i in range(2, 9):
            step += a*term
            ramp += a*term*t/(i+1)
            a, b = b, -2*z*b-a
            term *= r/(i+1)
    return impulse, step, ramp


def _follow(key_fn, frame, fps, w, z, history_s, tangent=False):
    """Convolve linear key segments exactly on an absolute subframe grid.

    Each segment contributes [key*S] + slope*ΔR by integration by parts.
    Normalize by S(history) for unit DC gain. Clip the oldest segment and
    end the newest at the query itself, so there is no look-ahead. Sample
    both sides of grid-aligned jumps to retain exact step timing.
    """
    grid = max(8, ceil(4*w/fps))
    # Multiplying an exact grid knot by grid can round just above an integer.
    first = floor(frame*grid)
    if first/grid >= frame:
        first -= 1
    end = frame
    position = velocity = 0.
    h0 = s0 = r0 = previous = 0.
    for i in range(first, min(first, floor((frame-history_s*fps)*grid))-1, -1):
        start = i/grid
        new = _key(key_fn, nextafter(end, -float('inf')))
        old = _key(key_fn, start)
        m = (new-old)/(end-start)
        lag = (frame-start)/fps
        if lag > history_s:
            old += m*((frame-start)-history_s*fps)
            lag = history_s
        h1, s1, r1 = _kernel(lag, w, z)
        position += old*s1-new*s0 + m*fps*(r1-r0)
        if tangent:
            # Distributional derivative includes impulses at key jumps.
            velocity += m*(s1-s0) + (previous-new)*h0/fps
            if i == first and frame != (first+1)/grid:
                # The right knot moves with f, even if the window clips
                # this very segment. Its linear basis has this impulse weight.
                weight = (fps*r1 + (end-start-fps*lag)*s1)/(end-start)
                velocity += (_slope(key_fn, frame)-m)*weight
        previous, end = old, start
        h0, s0, r0 = h1, s1, r1
    return position/s0, velocity/s0


def _impact(key_fn, frame, fps, w, z, lock, limit, restitution, side=None):
    # Infer approach direction from the immediate pre-lock window (never frame 0),
    # or accept an explicit signed side (+1 approaching from below, -1 from above).
    speed = _slope(key_fn, lock, incoming=True)
    if side is not None:
        if type(side) is not int or side not in (-1, 1):
            raise ValueError("Impact side must be -1 or +1")
        sign = side
    elif abs(speed) > 1e-12:
        sign = 1 if speed > 0 else -1
    else:
        probe = _key(key_fn, lock - max(1., .25 * fps))
        sign = 1 if probe <= limit else -1
    if frame < lock:
        x = _key(key_fn, frame)
        return min(x, limit) if sign > 0 else max(x, limit)

    t = (frame-lock)/fps
    v = restitution*max(0., sign*speed)*fps
    if z < 1:
        # Each return to the stop takes half a damped period. Apply the
        # restitution law again on contact without iterating through bounces.
        period = pi/(w*sqrt(1-z*z))
        count, t = divmod(t, period)
        v *= restitution**count * exp(-z*w*period*count)
    gap, _ = _free(t, 0., v, w, z)
    return limit-sign*max(0., gap)


def hybrid_keyframe_dynamics(key_fn, frame, fps=24., *, mode="spring_follow",
                             omega_n=18., zeta=.32, history_s=None,
                             blend_window_frames=(40, 56), lock_frame=None,
                             lock_limit=None, restitution=.25, lock_side=None):
    """Return a scalar position like expressive.hybrid_blend.

    Supply a pure scalar or expressive.Sample track, including pre-roll for
    follow. When history_s is omitted, the convolution window auto-sizes to
    max(1.2, 7/(zeta*omega_n)) so low-damping springs never truncate ringing.
    A C1 handoff uses a cubic with endpoint tangents in frame units.
    For impact, author the incoming key to reach the signed stop at lock_frame.
    """
    eff_history = (min(25., max(1.2, 7. / (zeta * omega_n)))
                   if history_s is None and _positive(omega_n, zeta) else history_s)
    if (not callable(key_fn) or not _finite(frame) or not _positive(fps, omega_n, zeta, eff_history)
            or not _finite(restitution) or not 0 <= restitution <= 1):
        raise ValueError("Invalid hybrid track, time, response or restitution")
    if mode == 'lock_impact':
        if not _finite(lock_frame, lock_limit):
            raise ValueError("Impact requires a finite lock frame and limit")
        return _impact(key_fn, frame, fps, omega_n, zeta, lock_frame, lock_limit, restitution, side=lock_side)
    if mode == 'spring_follow':
        return _follow(key_fn, frame, fps, omega_n, zeta, eff_history)[0]
    if mode != 'c1_blend':
        raise ValueError("Unknown hybrid mode")
    if (not isinstance(blend_window_frames, (tuple, list)) or len(blend_window_frames) != 2
            or not _finite(*blend_window_frames) or blend_window_frames[0] >= blend_window_frames[1]):
        raise ValueError("Expected an increasing blend window")
    a, b = blend_window_frames
    if frame <= a:
        return _key(key_fn, frame)
    if frame >= b:
        return _follow(key_fn, frame, fps, omega_n, zeta, eff_history)[0]
    x, v = _follow(key_fn, b, fps, omega_n, zeta, eff_history, tangent=True)
    span = b-a
    cubic = ExpressiveProfile((_key(key_fn, a), x), (span*_slope(key_fn, a), span*v))
    return cubic((frame-a)/span)


def pavilion_unfold_study(n_parts=12, total_s=4.5, fps=24.):
    """Compare equal-duration CAD and golden strokes with opposing latch pins.

    Velocity contrast is measured within each active stroke, excluding idle
    holds. The petals can overshoot freely. Their separate pins have hard stops.
    """
    if type(n_parts) is not int or n_parts < 3 or not _positive(total_s, fps):
        raise ValueError("Need at least three parts and a positive time base")
    overlap = .8
    duration = total_s/(1+(n_parts-1)*(1-overlap))
    parts = [PartSpec('rib%d' % i, float(m), (-1.)**i, duration,
                      clearance_group='crown', min_lead_s=.07*duration)
             for i, m in enumerate(np.geomspace(.5, 5., n_parts))]
    cad, cinema = (stagger_cascade(parts, total_s, cadence=c, overlap=overlap, fps=fps)
                   for c in ('uniform', 'golden'))
    cad_gaps, gaps = (np.diff([s.start_s for s in seq]) for seq in (cad, cinema))

    def contrast(velocities):
        speed = np.abs(velocities)
        return float(np.mean(speed.max(axis=1)/speed.mean(axis=1)))

    u = (np.arange(128)+.5)/128
    linear = [[s.part.travel/((s.end_s-s.start_s)*fps) for _ in u] for s in cad]
    weighted = [[s.sample((s.start_s+t*duration)*fps, fps).vel for t in u] for s in cinema]

    def pose(f):
        return tuple(x[:3] for x in evaluate_cascade(cinema, f, fps).values())

    frames = np.linspace(0., total_s*fps, max(3, ceil(total_s*fps)+1))
    reference = np.array([pose(f) for f in frames])
    drift = 0.
    for order in (np.arange(len(frames))[::-1], np.random.default_rng(42).permutation(len(frames))):
        replay = np.array([pose(frames[i]) for i in order])
        drift = max(drift, float(np.abs(replay-reference[order]).max()))

    penetration = 0.
    for sign in (-1, 1):
        lock = .72*duration*fps
        for f in np.linspace(0., duration*fps, 257):
            pin = hybrid_keyframe_dynamics(lambda t: sign*t/lock, f, fps, mode='lock_impact',
                                           lock_frame=lock, lock_limit=sign)
            penetration = max(penetration, sign*pin-1.)
    return dict(cad_onset_cv=float(cad_gaps.std()/cad_gaps.mean()),
                onset_cv=float(gaps.std()/gaps.mean()),
                cad_peak_mean_velocity=contrast(linear), peak_mean_velocity=contrast(weighted),
                mass_frequency_corr=float(np.corrcoef([p.mass_kg for p in parts],
                                                     [p.omega_n/tau for p in parts])[0, 1]),
                clearance_margin_s=float(gaps.min()-parts[0].min_lead_s),
                lock_penetration=penetration, seek_drift=drift)
