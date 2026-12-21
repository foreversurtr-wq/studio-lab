"""A05/A06/R07. Reversible visual mechanism in metres, radians and absolute time.
Gear pins are round. Contact diagnostics assume ideal rigid parts and prescribed motion.
"""

from dataclasses import dataclass
from math import atan2, ceil, cos, dist, floor, hypot, isclose, isfinite, pi, remainder, sin, tau

if __package__:
    from . import phase
else:
    import phase


def _polar(r, a):
    return r * cos(a), r * sin(a)


def _smooth(t):
    t = min(1.0, max(0.0, t))
    return t**3 * (10 + t * (-15 + 6 * t))


def cam_lift(angle):
    """One C2 rise, high dwell, return and low dwell per carrier revolution."""
    u = (angle / tau) % 1
    return _smooth((u - 0.14) / 0.25) - _smooth((u - 0.58) / 0.25)


def marked_tooth_error(driver_angle, driven_angle, ratio, z_driver, z_driven, phase_offset=0.0):
    """Absolute angular error of the marked driven slot in radians, modulo one revolution.

    Use unwrapped driver angles in the mesh frame (subtract the carrier for planets).
    ratio is signed driven/driver speed, negative for an external mesh. phase_offset
    is the calibrated driven orientation at driver zero for tooth #0 and slot #0.
    A shift by one pitch leaves the unmarked mesh unchanged but moves this slot.
    """
    if (
        any(type(z) is not int or z <= 0 for z in (z_driver, z_driven))
        or not all(map(isfinite, (driver_angle, driven_angle, ratio, phase_offset)))
        or not isclose(abs(ratio), z_driver / z_driven, rel_tol=1e-12)
    ):
        raise ValueError('Check angles and signed mesh ratio against tooth counts')
    return abs(remainder(driven_angle - phase_offset - ratio * driver_angle, tau))


@dataclass(frozen=True)
class CamPoint:
    pitch: tuple
    normal: tuple
    profile: tuple
    rho: float
    undercut: bool
    slope: float
    second: float


def cam_pitch_envelope(theta, displacement, base_radius, roller_radius):
    """One exact normal offset of an in-line translating roller, in cam coordinates.

    displacement(theta) returns (lift, first derivative, second derivative) in
    metres versus radians. The cam turns CCW under a follower on world +X.
    rho is signed, positive on convex arcs. Flag a cusp at equality too.
    This local test cannot exclude intersections of distant profile segments.
    """
    s, ds, dds = displacement(theta)
    r = base_radius + roller_radius + s
    if (
        not all(map(isfinite, (theta, base_radius, roller_radius, r, ds, dds)))
        or min(base_radius, roller_radius, r) <= 0
    ):
        raise ValueError('Invalid pitch law or radii')
    c, h = cos(theta), sin(theta)
    pitch = r * c, -r * h
    # p' = ds * e_r + r * e_theta, with clockwise e_theta in the body frame.
    speed = hypot(r, ds)
    normal = (r * c + ds * h) / speed, (-r * h + ds * c) / speed
    profile = tuple(p - roller_radius * n for p, n in zip(pitch, normal))
    curvature = (r * r + 2 * ds * ds - r * dds) / speed**3
    rho = 1 / curvature if curvature else float('inf')
    # Include exact cusps that round a few ulps above the roller radius.
    undercut = 0 < rho <= roller_radius or isclose(rho, roller_radius, rel_tol=1e-14)
    return CamPoint(pitch, normal, profile, rho, undercut, ds, dds)


@dataclass(frozen=True)
class FollowerContact:
    acceleration: float
    normal_per_mass: float

    @property
    def lift_off(self):
        return self.normal_per_mass < 0


def check_unilateral_contact(
    point, angular_speed, restoring_acceleration, *, angular_acceleration=0.0
):
    """Required frictionless normal force per mass (N/kg) at one CamPoint.

    Supply the inward spring/gravity acceleration magnitude at this lift.
    Negative demand would require adhesion. Zero is the unloaded boundary.
    """
    if (
        point.undercut
        or restoring_acceleration < 0
        or not all(map(isfinite, (angular_speed, angular_acceleration, restoring_acceleration)))
    ):
        raise ValueError('Invalid contact geometry or acceleration')
    acc = point.second * angular_speed**2 + point.slope * angular_acceleration
    r = hypot(*point.pitch)
    pressure_cos = r / hypot(r, point.slope)
    return FollowerContact(acc, (acc + restoring_acceleration) / pressure_cos)


@dataclass(frozen=True)
class Joint:
    xy: tuple
    angle: float = 0.0
    parent: str = None


@dataclass(frozen=True)
class Drive:
    """Unaffected by seek order. Local planet poses inherit the carrier transform."""

    sun: int = 24
    planet: int = 18
    ring: int = 60
    count: int = 4
    module: float = 0.003
    leaves: int = 8

    def __post_init__(self):
        phase.planetary(self.sun, self.planet, self.ring, 0)
        if (
            type(self.count) != int
            or self.count < 1
            or (self.sun + self.ring) % self.count
            or type(self.leaves) != int
            or not 3 <= self.leaves <= 24
            or not isfinite(self.module)
            or self.module <= 0
            or min(self.sun, self.planet) < 6
        ):
            raise ValueError('Check module, tooth counts and equally spaced planet phases')
        if self.count > 1 and (self.sun + self.planet) * sin(pi / self.count) <= self.planet + 0.9:
            raise ValueError('Neighbouring planets overlap')

    def solve(self, master):
        """Absolute unwrapped sun angle. One index of a 12-notch wheel per cam cycle."""
        if not isfinite(master):
            raise ValueError('Invalid shaft angle')
        m = self.module
        train = phase.planetary(self.sun, self.planet, self.ring, master / tau)
        c = tau * train['carrier']
        turn = c / tau
        u = turn - floor(turn)
        lift = cam_lift(c)
        # Withdraw the pawl completely before moving the wheel, re-seat after dwell.
        release = _smooth((u - 0.08) / 0.08) - _smooth((u - 0.44) / 0.08)
        index = (floor(turn) + _smooth((u - 0.20) / 0.20)) * tau / 12
        x = self.ring / 2 + 22
        parts = {
            'Sun': Joint((0.0, 0.0), master),
            'Carrier': Joint((0.0, 0.0), c),
            'Ring': Joint((0.0, 0.0), (self.planet % 2) * pi / self.ring),
            'Cam': Joint((x * m, -16 * m), c),
            'Follower': Joint(((x + 9.25 + 3 * lift) * m, -16 * m)),
            'Index': Joint((x * m, 16 * m), index),
            'Pawl': Joint(((x + 10.4 + 2.1 * release) * m, 16 * m)),
        }
        for i in range(self.count):
            slot = i * tau / self.count
            offset = pi - pi / self.planet + (1 + self.sun / self.planet) * slot
            parts[f'Planet {i}'] = Joint(
                _polar(m * (self.sun + self.planet) / 2, slot),
                tau * train['planet_local'] + offset,
                'Carrier',
            )
        for i in range(self.leaves):
            a = tau * i / self.leaves
            dx, dy = _polar(6 * m * lift, a)
            parts[f'Blade {i}'] = Joint(((x + 40) * m + dx, -16 * m + dy), a)
        return parts

    def clearance(self):
        """Clearance bounds for the generated rig. Check all repeating pin pairings.
        One tooth period in carrier coordinates covers every revolution and slot.
        """
        m = self.module
        s, p, r = self.sun, self.planet, self.ring
        d = m * (s + p) / 2

        def pins(t):
            external = [_polar(m * s / 2, (i + t) * tau / s) for i in range(s)]
            internal = [_polar(m * r / 2, (i - t + (p % 2) * 0.5) * tau / r) for i in range(r)]
            planet = [
                (d + x, y)
                for x, y in (_polar(m * p / 2, pi + (i + 0.5 - t) * tau / p) for i in range(p))
            ]
            return min(dist(a, b) for a in external + internal for b in planet) - 0.9 * m

        # Each pitch point travels pi*module per unit tooth phase.
        pin = sweep(pins, 0.0, 1.0, tau * m)
        if pin.status != 'clear':
            raise ValueError(f'Pin clearance unresolved: {pin}')
        # In module units, inflate the follower on all sides. Allow one cam
        # polygon sample plus the worst chord error of the 2-degree key bake.
        dr = 3 * 1.875 / (0.25 * tau)
        chord = 3 * 5.774 / (0.25 * tau) ** 2 * (tau / 180) ** 2 / 8
        room = 0.25 - dr * (atan2(0.20 + 0.08, 9) + tau / 720) - chord
        bounds = {
            'pins': pin.lower,
            'discs': 0.18 * m,
            'pin_to_disc': 0.1 * m,
            'follower': m * min(0.08, room),
            'pawl': 0.2 * m,
            'blades': 2 * 0.35 * m * sin(0.025),
        }
        if self.count > 1:
            bounds['satellites'] = 2 * d * sin(pi / self.count) - m * (p + 0.9)
        return bounds


@dataclass(frozen=True)
class Sweep:
    status: str
    time: float
    gap: float
    lower: float
    samples: int


def sweep(clearance, start, end, speed_bound, *, tolerance=1.0e-7, budget=4096):
    """Certify a signed gap using an upper bound on |d(gap)/dt|.
    Positive samples alone never certify safety. Return the lowest sample and
    a conservative interval bound. Tangency or budget exhaustion can be unresolved.
    """
    if (
        not all(map(isfinite, (start, end, speed_bound, tolerance)))
        or start >= end
        or speed_bound < 0
        or tolerance <= 0
        or budget < 3
    ):
        raise ValueError('Invalid sweep interval or speed')

    def sample(t):
        g = clearance(t)
        if not isfinite(g):
            raise ValueError('Invalid clearance')
        return g, t

    best = min(sample(start), sample(end))
    bound = best[0] - speed_bound * (end - start) / 2
    stack = [(start, end)]
    certified = float('inf')
    count = 2
    while stack:
        a, b = stack.pop()
        if best[0] < 0 or count >= budget:
            return Sweep(
                'collision' if best[0] < 0 else 'unresolved', best[1], best[0], bound, count
            )
        f = (a + b) / 2
        g, t = sample(f)
        count += 1
        best = min(best, (g, t))
        radius = speed_bound * (b - a) / 2
        lower = g - radius
        if g < 0:
            return Sweep('collision', t, g, bound, count)
        if lower > 0:
            certified = min(certified, lower)
        elif radius <= tolerance or f in (a, b):
            certified = min(certified, lower)
        else:
            stack.extend(((f, b), (a, f)))
    return Sweep('clear' if certified > 0 else 'unresolved', best[1], best[0], certified, count)


def sweep_spheres(a, ra, b, rb, start, end, speed_bound, **kwargs):
    """Use a bound on relative centre speed, including angular tip motion."""
    if not isfinite(ra + rb) or min(ra, rb) < 0:
        raise ValueError('Invalid radii')
    return sweep(lambda t: dist(a(t), b(t)) - ra - rb, start, end, speed_bound, **kwargs)


def swept_clearance_moving_pair(traj_a, traj_b, clearance, start, end, speed_a, speed_b, **kwargs):
    """Sweep two poses on one clock using a signed clearance(pose_a, pose_b).

    Each speed bounds that body's contribution to |d(gap)/dt| over the whole
    interval. For Euclidean gaps include rotation at the furthest surface
    point. A collision time is a witness, not necessarily the first contact.
    """
    if not all(map(isfinite, (speed_a, speed_b))) or min(speed_a, speed_b) < 0:
        raise ValueError('Invalid body speed bound')
    return sweep(lambda t: clearance(traj_a(t), traj_b(t)), start, end, speed_a + speed_b, **kwargs)


@dataclass(frozen=True)
class FourBar:
    """Full-turn planar crank AB, rigid coupler BC and rocker CD. A and D are fixed."""

    a: tuple
    d: tuple
    crank: float
    coupler: float
    rocker: float
    branch: int = 1

    def __post_init__(self):
        lengths = self.crank, self.coupler, self.rocker
        if (
            len(self.a) != 2
            or len(self.d) != 2
            or self.branch not in (-1, 1)
            or not all(map(isfinite, (*self.a, *self.d, *lengths)))
            or min(lengths) <= 0
        ):
            raise ValueError('Invalid four-bar geometry or branch')
        # Extremes of BD over a full turn. Both circle intersections must
        # remain distinct even if no target samples an exact change point.
        ground = dist(self.a, self.d)
        margin = 1e-12 * max(ground, *lengths)
        if (
            ground - self.crank <= abs(self.coupler - self.rocker) + margin
            or ground + self.crank >= self.coupler + self.rocker - margin
        ):
            raise ValueError('Singular or unreachable crank-rocker cycle')

    def pose(self, angle):
        """Return both world pins (B,C), fixing the entire coupler pose.

        angle is AB measured CCW from world +X. Positive branch puts C
        to the left of the directed segment B->D.
        """
        if not isfinite(angle):
            raise ValueError('Invalid crank angle')
        x, y = _polar(self.crank, angle)
        bx, by = self.a[0] + x, self.a[1] + y
        u, v = phase.elbow(self.d[0] - bx, self.d[1] - by, self.coupler, self.rocker, self.branch)
        return (bx, by), (bx + u, by + v)


def _pivot(points):
    """Circumcentre from three spread poses, allowing repeated dwells and reset."""
    origin = points[0]
    offsets = [(x - origin[0], y - origin[1]) for x, y in points]
    u, v = max(offsets, key=lambda p: hypot(*p))
    x, y = max(offsets, key=lambda p: abs(u * p[1] - v * p[0]))
    det = 2 * (u * y - v * x)
    first, second = u * u + v * v, x * x + y * y
    if abs(det) <= 1e-12 * first:
        raise ValueError('Need three non-collinear pin positions')
    return origin[0] + (first * y - second * v) / det, origin[1] + (second * u - first * x) / det


def verify_fourbar_trajectory(linkage, schedule, targets, *, tolerance=1e-9):
    """Return maximum pin error (m) or reject a mismatched timed trajectory.

    Supply independent (time, crank angle) commands and corresponding world
    (B,C) pairs. No sorting, nearest-point matching or per-sample branch swaps.
    """
    schedule, targets = tuple(schedule), tuple(targets)
    if not schedule or len(schedule) != len(targets) or not isfinite(tolerance) or tolerance < 0:
        raise ValueError('Invalid trajectory size or tolerance')
    peak = 0.0
    previous = -float('inf')
    for (t, angle), (b, c) in zip(schedule, targets):
        if not isfinite(t) or t <= previous:
            raise ValueError('Expected strictly increasing times')
        previous = t
        if len(b) != 2 or len(c) != 2 or not all(map(isfinite, (*b, *c))):
            raise ValueError('Invalid target pose')
        dx, dy = linkage.d[0] - b[0], linkage.d[1] - b[1]
        if linkage.branch * (dx * (c[1] - b[1]) - dy * (c[0] - b[0])) <= 0:
            raise ValueError(f'Wrong or singular assembly branch at time {t}')
        expected_b, expected_c = linkage.pose(angle)
        error = max(dist(b, expected_b), dist(c, expected_c))
        if error > tolerance:
            raise ValueError(f'Timed coupler mismatch at time {t}: {error} m')
        peak = max(peak, error)
    return peak


def solve_fourbar_rocker(schedule, targets, *, branch=1, tolerance=1e-9):
    """Synthesize an exact crank-rocker from timed rigid poses with known local pins.

    Transform those pins to world pairs (B,C) before calling. Recover A and D
    independently, then check *every* pair against the prescribed crank motion.
    The return value can be evaluated at unseen angles with .pose(angle).
    """
    targets = tuple(targets)
    if len(targets) < 3:
        raise ValueError('Need at least three coupler poses')
    b, c = zip(*targets)
    a, d = _pivot(b), _pivot(c)
    linkage = FourBar(a, d, dist(a, b[0]), dist(b[0], c[0]), dist(c[0], d), branch)
    verify_fourbar_trajectory(linkage, schedule, targets, tolerance=tolerance)
    return linkage


@dataclass(frozen=True)
class TwoLink:
    a: float
    b: float
    branch: int = 1
    singular: float = 1.0e-8

    def solve(self, wrist):
        """Fixed elbow side. Return elbow, shoulder angle and relative elbow angle."""
        x, y = wrist
        d = hypot(x, y)
        if (
            not all(map(isfinite, (d, self.a, self.b, self.singular)))
            or self.singular < 0
            or not abs(self.a - self.b) + self.singular < d < self.a + self.b - self.singular
        ):
            raise ValueError('Singular or unreachable wrist')
        u, v = phase.elbow(x, y, self.a, self.b, self.branch)
        shoulder = atan2(v, u)
        return (u, v), shoulder, remainder(atan2(y - v, x - u) - shoulder, tau)

    def track(self, wrists):
        """Solve at each wrist sample, unwrap the shoulder across +/- pi."""
        result = []
        for wrist in wrists:
            elbow, a, b = self.solve(wrist)
            if result:
                prev = result[-1][1]
                a = prev + remainder(a - prev, tau)
            result.append((elbow, a, b))
        return result


def build_mechanism(collection, drive=Drive(), prefix='Dawn'):
    """Blender 5.2. Exploded, editable bronze proxy parts. Use bake() to animate."""
    import bpy

    drive.clearance()
    m = drive.module
    mats = []
    for label, rgb in [
        ('Bronze', (0.34, 0.15, 0.052)),
        ('Brass', (0.66, 0.37, 0.105)),
        ('Oxide', (0.055, 0.14, 0.12)),
    ]:
        mat = bpy.data.materials.new(prefix + ' / ' + label)
        mat.diffuse_color = (*rgb, 1.0)
        mat.metallic = 0.84
        mat.roughness = 0.34
        mats.append(mat)

    def extrude(loop, z, h, hole=None):
        n = len(loop)
        first = len(vertices)
        for path in (loop, hole) if hole else (loop,):
            for level in (z, z + h):
                vertices.extend((m * x, m * y, m * level) for x, y in path)
        for i in range(n):
            a = first + i
            b = first + (i + 1) % n
            faces.append((a, b, b + n, a + n))
            if hole:
                faces.extend(
                    (
                        (b + 2 * n, a + 2 * n, a + 3 * n, b + 3 * n),
                        (a + n, b + n, b + 3 * n, a + 3 * n),
                        (b, a, a + 2 * n, b + 2 * n),
                    )
                )
        if not hole:
            faces.extend(
                (tuple(reversed(range(first, first + n))), tuple(range(first + n, first + 2 * n)))
            )

    def circle(radius, n, offset=(0, 0)):
        return [
            (x + offset[0], y + offset[1])
            for x, y in (_polar(radius, i * tau / n) for i in range(n))
        ]

    objects = {}
    for name, pose in drive.solve(0.0).items():
        vertices, faces = [], []
        material = 0
        if name == 'Carrier':
            # Backing plate below the planet wheels.
            extrude(circle((drive.sun + drive.planet) / 2 + 1, 144), -1.5, 1.0)
            material = 2
        elif name in ('Sun', 'Ring') or name.startswith('Planet'):
            n = drive.sun if name == 'Sun' else drive.ring if name == 'Ring' else drive.planet
            r = n / 2
            if name == 'Ring':
                steps = max(n * 4, 180)
                extrude(circle(r + 2, steps), 0, 1, circle(r + 0.14, steps))
            else:
                extrude(circle(r - 0.10, 128), 0, 1, circle(r * 0.30, 128))
            for i in range(n):
                foot = r + (0.28 if name == 'Ring' else -0.24)
                extrude(circle(0.12, 16, _polar(foot, tau * i / n)), 1.0, 0.1)
                extrude(circle(0.45, 16, _polar(r, tau * i / n)), 1.1, 0.95)
            material = int(name != 'Ring' and name != 'Sun')
        elif name == 'Cam':
            extrude(
                [_polar(9 + 3 * cam_lift(-a), a) for a in (i * tau / 720 for i in range(720))], 0, 2
            )
        elif name == 'Index':

            def radius(a):
                # Seat around each 30-degree mark, with a steep locking flank.
                t = remainder(a, tau / 12)
                return 10 + 2 * _smooth((t - 0.055) / 0.15 if t > 0 else (-t - 0.055) / 0.035)

            extrude([_polar(radius(a), a) for a in (i * tau / 720 for i in range(720))], 0, 2)
        elif name in ('Pawl', 'Follower'):
            extrude([(0, -0.20), (4, -0.20), (4, 0.20), (0, 0.20)], 0.2, 1.65)
            material = 1
        else:
            half = pi / drive.leaves - 0.025
            extrude(
                [_polar(0.35, -half), _polar(16, -half), _polar(16, half), _polar(0.35, half)],
                0,
                0.6,
            )
            material = 2 if int(name.split()[1]) % 2 else 0
        mesh = bpy.data.meshes.new(prefix + ' / ' + name)
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        mesh.materials.append(mats[material])
        obj = bpy.data.objects.new(mesh.name, mesh)
        collection.objects.link(obj)
        if pose.parent:
            obj.parent = objects[pose.parent]
        obj.location = (*pose.xy, 0.0)
        obj.rotation_euler.z = pose.angle
        objects[name] = obj
    return objects


def bake(objects, drive, keys):
    """Bake (frame, unwrapped master radians). Subdivide fast carrier swings.
    Supply all parts or a subset of fresh objects, in their joint's parent space.
    Z offsets and X/Y tilt are left alone. Never replace an existing action.
    """
    keys = tuple(keys)
    if (
        not keys
        or not objects
        or not all(isfinite(f + a) for f, a in keys)
        or any(a[0] >= b[0] for a, b in zip(keys, keys[1:]))
    ):
        raise ValueError('Invalid shaft samples')
    model = drive.solve(0.0)
    for name, obj in objects.items():
        parent = model[name].parent
        if (
            obj.animation_data
            or obj.rotation_mode != 'XYZ'
            or (parent and (parent not in objects or obj.parent != objects[parent]))
        ):
            raise ValueError('Use fresh XYZ parts with the expected parent: ' + name)
    times = [keys[0]]
    for (f, a), (g, b) in zip(keys, keys[1:]):
        # At most 2 degrees per carrier step keeps cam error small and avoids
        # bridging the release/advance/reseat dwells of the indexing wheel.
        n = max(1, ceil(abs(b - a) * drive.sun / (drive.sun + drive.ring) * 180 / tau))
        times.extend((f + (g - f) * i / n, a + (b - a) * i / n) for i in range(1, n + 1))
    for frame, angle in times:
        poses = drive.solve(angle)
        for name, obj in objects.items():
            p = poses[name]
            obj.location.xy = p.xy
            obj.rotation_euler.z = p.angle
            for path, idx in (('location', 0), ('location', 1), ('rotation_euler', 2)):
                obj.keyframe_insert(data_path=path, index=idx, frame=frame, group='Transmission')
    for obj in objects.values():
        ad = obj.animation_data
        for fc in ad.action.layers[0].strips[0].channelbag(ad.action_slot).fcurves:
            for pt in fc.keyframe_points:
                pt.interpolation = 'LINEAR'
            fc.update()
    return len(times)
