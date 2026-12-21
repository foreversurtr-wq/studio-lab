"""Seekable Z-up camera rails. Frames start at zero, angles in radians.

A move(f) returns (eye_m, aim_m, lens_mm, local_Z_roll_rad). Callbacks must be
pure and accept fractional frames. Bounded moves hold their end poses.
"""
from bisect import bisect_right
from dataclasses import dataclass
from math import atan2, copysign, cos, exp, fsum, hypot, isfinite, sin, sqrt, tan

from . import cine
from directing.staging import sightline_visibility


def _clamp(x):
    if not isfinite(x):
        raise ValueError('Expected finite time')
    return min(1., max(0., x))


def _duration(frames):
    if type(frames) is not int or frames < 2:
        raise ValueError('Need at least two frames')
    return frames - 1


def _positive(*values):
    if not all(isfinite(x) and x > 0 for x in values):
        raise ValueError('Expected positive, finite dimensions')


def _lerp(a, b, u):
    return (1 - u) * a + u * b


def _add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def _point(p):
    return cine._v(getattr(p, 'position', p))


def ease_in_out(u):
    t = _clamp(u)
    return t * t * (3 - 2 * t)


def slow_out_revelation(u):
    """Front-load the move, then settle gently into the revealed composition."""
    t = _clamp(u)
    return t*t * (6 - 8*t + 3*t*t)


def weighted_push(u):
    t = _clamp(u)
    return t**3 * (4 - 3*t)


class CatmullRom3D:
    """Uniform interpolating Hermite spans, one-sided tangents at the ends."""
    def __init__(self, points):
        pts = tuple(map(_point, points))
        n = len(pts) - 1
        if n < 1:
            raise ValueError('Need at least two control points')
        self.knots = tuple(i / n for i in range(n + 1))
        tangents = []
        for i in range(n + 1):
            a, b = max(0, i - 1), min(n, i + 1)
            tangents.append(tuple((y - x) / (b - a) for x, y in zip(pts[a], pts[b])))
        self.spans = tuple(
            tuple((x, v, 3*(y-x) - 2*v - w, 2*(x-y) + v + w)
                  for x, y, v, w in zip(pts[i], pts[i+1], tangents[i], tangents[i+1]))
            for i in range(n)
        )

    @property
    def integration_knots(self):
        # A short turnaround near a knot can fall between *all* quadrature
        # samples. Split at each coordinate extremum, including speed zeros.
        cuts = set(self.knots)
        for i, span in enumerate(self.spans):
            for _, v, b, c in span:
                # 3c t² + 2b t + v = 0. Avoid cancellation at a small root.
                disc = b*b - 3*c*v
                if disc < 0:
                    continue
                q = -b - copysign(sqrt(disc), b)
                if q:
                    roots = (v/q, q/(3*c)) if c else (v/q,)
                    cuts.update((i+t) / len(self.spans) for t in roots if 0 < t < 1)
        return tuple(sorted(cuts))

    def _span(self, u):
        t = _clamp(u) * len(self.spans)
        i = min(int(t), len(self.spans) - 1)
        return self.spans[i], t - i

    def __call__(self, u):
        span, t = self._span(u)
        return tuple(x + t*(a + t*(b + t*c)) for x, a, b, c in span)

    def derivative(self, u):
        span, t = self._span(u)
        return tuple(len(self.spans)*(a + t*(2*b + 3*c*t)) for _, a, b, c in span)


# Five-point Gauss-Legendre rule on [-1,1] for integrating speed.
_GL = ((0., 128/225), (.5384693101056831, .4786286704993665),
       (-.5384693101056831, .4786286704993665), (.906179845938664, .2369268850561891),
       (-.906179845938664, .2369268850561891))


class ArcLengthPath:
    """A normalized rail. speed_fn(u) gives cumulative distance fraction s(u).

    Accepts control points or a callable spline exposing knots and derivative.
    Adaptive quadrature is split at knots. Invert inside one leaf so even a
    straight span with nonuniform parameter speed gets the right spacing.
    """
    def __init__(self, curve, speed_fn=lambda u: u, *, tolerance=1e-9):
        _positive(tolerance)
        self.curve = curve if callable(curve) else CatmullRom3D(curve)
        self.speed_fn = speed_fn
        self.tolerance = tolerance
        knots = tuple(getattr(self.curve, 'integration_knots', self.curve.knots))
        if knots[0] != 0 or knots[-1] != 1 or any(b <= a for a, b in zip(knots, knots[1:])):
            raise ValueError('Expected increasing knots spanning [0,1]')
        times, lengths = [0.], [0.]

        def split(a, b, whole, depth):
            m = (a + b) / 2
            left, right = self._integral(a, m), self._integral(m, b)
            if abs(left + right - whole) > tolerance * (b - a):
                if depth >= 40:
                    raise ArithmeticError('Arc length did not converge')
                split(a, m, left, depth + 1)
                split(m, b, right, depth + 1)
            else:
                times.extend((m, b))
                lengths.extend((lengths[-1] + left, lengths[-1] + left + right))

        for a, b in zip(knots, knots[1:]):
            split(a, b, self._integral(a, b), 0)
        self.length = lengths[-1]
        _positive(self.length)
        self.times, self.lengths = tuple(times), tuple(lengths)

    def _integral(self, a, b):
        mid, half = (a+b)/2, (b-a)/2
        return half * fsum(w * hypot(*self.curve.derivative(mid + half*x)) for x, w in _GL)

    def parameter(self, s):
        """Invert normalized distance, before applying any timing profile."""
        s = _clamp(s)
        if s == 0 or s == 1:
            return s
        length = s * self.length
        i = bisect_right(self.lengths, length) - 1
        if i == len(self.times) - 1:
            return 1.
        origin = lo = self.times[i]
        hi = self.times[i + 1]
        goal = length - self.lengths[i]
        t = _lerp(lo, hi, goal / (self.lengths[i+1] - self.lengths[i]))
        for _ in range(50):
            error = self._integral(origin, t) - goal
            if abs(error) <= self.tolerance:
                return t
            if error > 0:
                hi = t
            else:
                lo = t
            speed = hypot(*self.curve.derivative(t))
            candidate = t - error / speed if speed else lo
            t = candidate if lo < candidate < hi else (lo + hi) / 2
        raise ArithmeticError('Arc inverse did not converge')

    def __call__(self, u, speed_fn=None):
        profile = self.speed_fn if speed_fn is None else speed_fn
        return self.curve(self.parameter(profile(_clamp(u))))

    eval = __call__


@dataclass(frozen=True)
class CameraMove:
    eval: object
    # For a reveal: every integer blocked interval [entry, exit), and the
    # corresponding refined transition times (None for a missing boundary).
    intervals: tuple = ()
    contacts: tuple = ()

    def __call__(self, f):
        return self.eval(f)

    @property
    def entry_frame(self):
        return self.intervals[0][0] if self.intervals else None

    @property
    def exit_frame(self):
        if self.contacts and self.contacts[0][1] is not None:
            return self.intervals[0][1]
        return None


def follow_track(subject_fn, offset, lag_frames=0., damping=4., *, window=24,
                 focal_mm=40., roll_rad=0.):
    """Aim at the current subject. Eye follows past samples (points or motion.Pose).

    damping is an exponential time constant in frames, zero means a single tap.
    Provide pre-roll back through window, including fractional lag.
    """
    _positive(focal_mm)
    if (type(window) is not int or not 0 <= lag_frames <= window or damping < 0
            or not isfinite(lag_frames + damping + roll_rad)):
        raise ValueError('Invalid causal filter')
    offset = _point(offset)
    taps = tuple(exp(-i/damping) for i in range(int(window-lag_frames) + 1)) if damping else (1.,)
    total = fsum(taps)

    def at(f):
        samples = tuple(_point(subject_fn(f - lag_frames - i)) for i in range(len(taps)))
        centre = tuple(fsum(w*x for w, x in zip(taps, axis)) / total for axis in zip(*samples))
        return _add(centre, offset), _point(subject_fn(f)), focal_mm, roll_rad
    return CameraMove(at)


def orbit_arc(center, radius, az0, az1, elev0, elev1, speed_fn=ease_in_out, *,
              frames=96, focal_mm=40., end_lens_mm=None, roll_rad=0.):
    """Spherical radius. Azimuth runs from +X towards +Y, elevation above XY."""
    center, last = _point(center), _duration(frames)
    end = focal_mm if end_lens_mm is None else end_lens_mm
    _positive(radius, focal_mm, end)
    if not all(map(isfinite, (az0, az1, elev0, elev1, roll_rad))):
        raise ValueError('Invalid angles')

    def at(f):
        p = _clamp(speed_fn(_clamp(f/last)))
        a, e = _lerp(az0, az1, p), _lerp(elev0, elev1, p)
        r = radius*cos(e)
        eye = _add(center, (r*cos(a), r*sin(a), radius*sin(e)))
        return eye, center, _lerp(focal_mm, end, p), roll_rad
    return CameraMove(at)


def pass_through_reveal(start, end, occluder_pos, occluder_radius, target_fn, focal_mm,
                        *, frames=96, speed_fn=ease_in_out):
    """Track the target along a line. Classify every frame by finite segment/sphere.

    Contacts refine adjacent changes by bisection, assuming one crossing in
    that bracket. An event entirely between two open frames has no blocked frame.
    """
    start, end, last = _point(start), _point(end), _duration(frames)
    _positive(occluder_radius, focal_mm)
    sphere = dict(type='sphere', center=_point(occluder_pos), radius=occluder_radius)
    target = target_fn if callable(target_fn) else _point(target_fn)

    def at(f):
        f = min(last, max(0., f))
        u = _clamp(speed_fn(f/last))
        eye = tuple(_lerp(x, y, u) for x, y in zip(start, end))
        aim = _point(target(f)) if callable(target) else target
        return eye, aim, focal_mm, 0.

    def blocked(f):
        eye, aim, _, _ = at(f)
        return not sightline_visibility(eye, aim, (sphere,))['visible']

    def crossing(f, state):
        lo, hi = f - 1, f
        for _ in range(46):
            mid = (lo + hi) / 2
            if blocked(mid) == state:
                hi = mid
            else:
                lo = mid
        return (lo + hi)/2

    spans, contacts = [], []
    first = None
    for f in range(frames + 1):
        hit = f < frames and blocked(f)
        if hit and first is None:
            first = f
        elif not hit and first is not None:
            spans.append((first, f))
            contacts.append((crossing(first, True) if first else None,
                             crossing(f, False) if f < frames else None))
            first = None
    return CameraMove(at, tuple(spans), tuple(contacts))


def compound_move(base_move, boom_fn=None, pan_offset_fn=None, lens_fn=None):
    """Callbacks take absolute frame, returning delta Z, world aim delta, absolute mm."""
    def at(f):
        eye, aim, lens, roll = base_move(f)
        if boom_fn is not None:
            eye = _point(_add(eye, (0, 0, boom_fn(f))))
        if pan_offset_fn is not None:
            aim = _add(aim, _point(pan_offset_fn(f)))
        if lens_fn is not None:
            lens = lens_fn(f)
            _positive(lens)
        return eye, aim, lens, roll
    return CameraMove(at)


def scale_reveal_move(hero_height_m, hero_width_m, start_focus_point, start_dist_m,
                      end_dist_m, start_lens_mm, end_lens_mm, tilt_up_end_z, frames,
                      *, eye_end_z=1.35, lateral_m=None, speed_fn=ease_in_out,
                      base_z=15., size=(1920, 1080)):
    """Pull away from a detail on the podium, tilt up to the facade on its XY axis.

    Distances are horizontal radii. A sideways arc gives the foreground parallax
    without altering that radius. Finish widening before the roof settles in.
    Pass None for end tilt and/or lens to centre the angular span and fit
    the facade to 88.5% of frame height with at least 5% horizontal margins.
    """
    _positive(hero_height_m, hero_width_m, start_dist_m, end_dist_m, start_lens_mm)
    x, y, z = _point(start_focus_point)
    last = _duration(frames)
    if tilt_up_end_z is None or end_lens_mm is None:
        lo = base_z - eye_end_z
        hi = lo + hero_height_m
        lower, upper = atan2(lo, end_dist_m), atan2(hi, end_dist_m)
        centre = (lower + upper)/2
        if tilt_up_end_z is None:
            tilt_up_end_z = eye_end_z + end_dist_m * tan(centre)
        else:
            centre = atan2(tilt_up_end_z - eye_end_z, end_dist_m)
        if end_lens_mm is None:
            fx, fy, cx, cy = cine.Pinhole(size, lens=1.).intrinsics()
            near = end_dist_m*cos(centre) + min(lo*sin(centre), hi*sin(centre))
            half = max(upper-centre, centre-lower)
            _positive(half, near)
            end_lens_mm = min(.885*cy / (fy*tan(half)), 1.8*cx*near / (fx*hero_width_m))
    _positive(end_lens_mm)
    if lateral_m is None:
        lateral_m = min(hero_width_m * .06, start_dist_m * .7)
    if (end_dist_m <= start_dist_m or tilt_up_end_z <= z
            or not all(map(isfinite, (tilt_up_end_z, lateral_m, eye_end_z)))
            or abs(lateral_m) >= start_dist_m):
        raise ValueError('Invalid pullback, lateral excursion or tilt')
    pitch0 = atan2(-.15, start_dist_m)
    pitch1 = atan2(tilt_up_end_z - eye_end_z, end_dist_m)

    def at(f):
        t = _clamp(f/last)
        u = _clamp(speed_fn(t))
        d = _lerp(start_dist_m, end_dist_m, u)
        side = 4 * u * (1 - u) * lateral_m
        # Let the ground reference read head-to-toe before the crane rises.
        height = _lerp(z + .15, eye_end_z, ease_in_out((t-.24)/.76))
        eye = (x + side, y - sqrt(d*d - side*side), height)
        tilt = ease_in_out((t-.2)/.8)
        pitch = _lerp(pitch0, pitch1, tilt * (2 - tilt))
        aim_z = height + d * tan(pitch)
        lens = _lerp(start_lens_mm, end_lens_mm, ease_in_out(t/.5))
        return eye, (x, y, aim_z), lens, 0.
    return CameraMove(at)


def camera_key(move_fn, frame, size=(1920, 1080), *, focus=None):
    """Bridge to cine.camera, including optical roll and optional axial focus."""
    eye, aim, lens, roll = move_fn(frame)
    right, up, _, _ = zip(*cine.look_at(eye, aim)[:3])
    up = tuple(cos(roll)*y - sin(roll)*x for x, y in zip(right, up))
    if focus is None:
        focus = hypot(*(a-b for a, b in zip(aim, eye)))
    _positive(focus)
    return cine.Key(frame, eye, aim, cine.Pinhole(size, lens), focus, up)


def bake_camera_move(cam_obj, move_fn, frame_start, frame_end, fps=24, *, focus_fn=None):
    """Key a fresh unparented perspective camera, inclusive. Leave scene FPS alone."""
    from mathutils import Matrix

    _positive(fps)
    data = cam_obj.data
    if (frame_start > frame_end or cam_obj.parent or cam_obj.constraints or data.type != 'PERSP'
            or cam_obj.animation_data or data.animation_data):
        raise ValueError('Expected an empty camera rig and an ordered frame range')
    keys = tuple(camera_key(move_fn, f, focus=focus_fn(f) if focus_fn else None)
                 for f in range(frame_start, frame_end + 1))
    data.sensor_fit, data.sensor_width, data.sensor_height = 'AUTO', 36., 24.
    data.shift_x = data.shift_y = 0.
    if focus_fn is not None:
        data.dof.use_dof = True
    cam_obj.rotation_mode = 'QUATERNION'
    previous = None
    for key in keys:
        q = Matrix(key.world).to_quaternion()
        if previous is not None and q.dot(previous) < 0:
            q.negate()
        previous = q
        cam_obj.location, cam_obj.rotation_quaternion = key.eye, q
        data.lens, data.dof.focus_distance = key.optics.lens, key.focus
        for owner, path in ((cam_obj, 'location'), (cam_obj, 'rotation_quaternion'),
                            (data, 'lens'), (data, 'dof.focus_distance')):
            owner.keyframe_insert(data_path=path, frame=key.frame)
    for owner in (cam_obj, data):
        ad = owner.animation_data
        for curve in ad.action.layers[0].strips[0].channelbag(ad.action_slot).fcurves:
            for pt in curve.keyframe_points:
                pt.interpolation = 'LINEAR'
            curve.update()
    return cam_obj
