"""Perspective composition, moving reveals and native Blender camera keys.

Metres, millimetre optics, pixel edges measured from top left. Poses are
camera-to-world matrices in Blender convention (+Y up, -Z forward).
No Blender dependency until a rig is created.
"""

from dataclasses import dataclass
from math import acos, dist, isfinite, sin, sqrt
from itertools import product


def _v(p):
    p = tuple(map(float, p))
    if len(p) != 3 or not all(map(isfinite, p)):
        raise ValueError('Expected a finite 3D vector')
    return p


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return y * w - z * v, z * u - x * w, x * v - y * u


def _unit(a):
    r = sqrt(_dot(a, a))
    if r < 1e-12:
        raise ValueError('Degenerate axis')
    return tuple(x / r for x in a)


def _basis(matrix):
    # Blender normalizes the columns before inversion. Keep non-uniform scale out.
    axes = tuple(_unit(_v([matrix[i][j] for i in range(3)])) for j in range(3))
    return axes, _v([matrix[i][3] for i in range(3)])


def _frame(eye, z, up):
    x = _unit(_cross(up, z))
    y = _cross(z, x)
    return tuple(zip(x, y, z, eye)) + ((0.0, 0.0, 0.0, 1.0),)


def look_at(eye, aim, up=(0.0, 0.0, 1.0)):
    """One camera-to-world pose. Use transport_frame_sequence for moving shots near a pole.

    When up is nearly parallel to the sight line, roll is ill-conditioned.
    Inside sin(angle) <= 1e-4 project a fixed right axis without perturbing
    aim. Independent poses can disagree in roll across that boundary.
    """
    eye = _v(eye)
    z = _unit(_sub(eye, _v(aim)))
    up = _unit(_v(up))
    right = _cross(up, z)
    if _dot(right, right) <= 1e-8:  # sin(angle) <= 1e-4 at either pole
        reference = (1, 0, 0) if abs(z[0]) < 0.9 else (0, 1, 0)
        up = _cross(z, reference)
    return _frame(eye, z, up)


def transport_frame_sequence(positions, targets, initial_up=(0, 0, 1)):
    """Return camera-to-world poses with zero added roll along each sight-line arc.

    Only the first pose uses initial_up. Transport follows the shortest arc
    between consecutive viewing directions, independent of rail velocity.
    For exactly opposite views the arc is ambiguous, so keep the right axis.
    Each pose's +Y column can be passed as Key.up for baking or random access.
    """
    positions, targets = tuple(positions), tuple(targets)
    if not positions or len(positions) != len(targets):
        raise ValueError('Expected one target per camera position and at least one pose')
    frames = [look_at(positions[0], targets[0], initial_up)]
    for eye, aim in zip(positions[1:], targets[1:]):
        eye = _v(eye)
        z = _unit(_sub(eye, _v(aim)))
        x, _, previous_z, _ = zip(*frames[-1][:3])
        # For a tangent vector, shortest-arc rotation is reflection in the
        # plane normal to the bisector. This avoids dividing by 1 + cos(angle).
        bisector = tuple(a + b for a, b in zip(previous_z, z))
        if _dot(bisector, bisector) > 1e-24:
            n = _unit(bisector)
            scale = 2 * _dot(x, n)
            x = tuple(a - scale * b for a, b in zip(x, n))
        frames.append(_frame(eye, z, _cross(z, x)))
    return tuple(frames)


def camera_space(point, world):
    (x, y, z), o = _basis(world)
    co = _sub(_v(point), o)
    det = _dot(x, _cross(y, z))
    if abs(det) < 1.0e-12:
        raise ValueError('Singular camera matrix')
    return tuple(_dot(co, v) / det for v in (_cross(y, z), _cross(z, x), _cross(x, y)))


@dataclass(frozen=True)
class Pinhole:
    size: tuple = (1920, 1080)
    lens: float = 36.0
    sensor: tuple = (36.0, 24.0)
    fit: str = 'AUTO'
    shift: tuple = (0.0, 0.0)
    pixel_aspect: tuple = (1.0, 1.0)

    def __post_init__(self):
        dims = (self.lens, *self.size, *self.sensor, *self.pixel_aspect)
        if (
            any(len(k) != 2 for k in (self.size, self.sensor, self.pixel_aspect, self.shift))
            or not all(map(isfinite, (*dims, *self.shift)))
            or min(dims) <= 0
            or self.fit.upper() not in ('AUTO', 'HORIZONTAL', 'VERTICAL')
        ):
            raise ValueError('Invalid camera intrinsics')

    def intrinsics(self):
        w, h = self.size
        fit = self.fit.upper()
        a = self.pixel_aspect[1] / self.pixel_aspect[0]
        # AUTO resolves the frame axis, but keeps sensor_width even in portrait.
        vertical = fit == 'VERTICAL' or (fit == 'AUTO' and w < h * a)
        ref = h * a if vertical else w
        fx = self.lens * ref / self.sensor[int(fit == 'VERTICAL')]
        return fx, fx / a, w * 0.5 - ref * self.shift[0], h * 0.5 + ref * self.shift[1] / a

    def project(self, point, world=None):
        """Return (x_px,y_px,signed depth). Negative depth means behind camera."""
        x, y, z = camera_space(point, world) if world is not None else _v(point)
        if z == 0:
            return self.size[0] / 2, self.size[1] / 2, 0.0
        fx, fy, cx, cy = self.intrinsics()
        return cx - fx * x / z, cy + fy * y / z, -z

    @classmethod
    def from_blender(cls, scene, cam):
        r = scene.render
        d = cam.data
        if d.type != 'PERSP':
            raise ValueError('Expected a perspective camera')
        return cls(
            (r.resolution_x, r.resolution_y),
            d.lens,
            (d.sensor_width, d.sensor_height),
            d.sensor_fit,
            (d.shift_x, d.shift_y),
            (r.pixel_aspect_x, r.pixel_aspect_y),
        )


def _ease(t):
    t = min(1.0, max(0.0, t))
    return t**3 * (10 + t * (-15 + 6 * t))


def pull_focus(t, start, end, world, source, destination, *, diopters=True):
    """Recompute both depths on the moving optical axis, then rack in diopters."""
    if not all(map(isfinite, (start, end, t))) or end <= start:
        raise ValueError('Invalid pull interval')
    a, b = (-camera_space(p, world)[2] for p in (source, destination))
    if min(a, b) <= 0:
        raise ValueError('Focus marks must be in front of the lens')
    u = _ease((t - start) / (end - start))
    return 1 / ((1 - u) / a + u / b) if diopters else a + (b - a) * u


@dataclass(frozen=True)
class Edge:
    """Finite 3D occluding edge. 'clear' points across the edge to free space.
    The surface extends width metres in the opposite direction (None = unlimited).
    """

    a: tuple
    b: tuple
    clear: tuple
    width: float = None

    def __post_init__(self):
        along = _unit(_sub(_v(self.b), _v(self.a)))
        _unit(_cross(along, _v(self.clear)))
        if self.width is not None and (self.width <= 0 or not isfinite(self.width)):
            raise ValueError('Use positive width')

    def visible(self, eye, target):
        """Exact visible fraction of a 3D segment and visibility of its midpoint.
        Clip the segment against the finite occluder's shadow cone, before division.
        """
        eye = _v(eye)
        p, q = map(_v, target)
        axis = _unit(_sub(self.b, self.a))
        normal = _unit(_cross(axis, self.clear))
        out = _cross(normal, axis)
        offset = _sub(eye, self.a)
        length = dist(self.a, self.b)
        depth = -_dot(normal, offset)
        if abs(depth) < 1e-12:
            raise ValueError('Camera on the blocking plane')

        def tests(point):
            ray = _sub(point, eye)
            den = _dot(normal, ray) * (1 if depth > 0 else -1)
            x = _dot(offset, axis) * den + abs(depth) * _dot(ray, axis)
            y = _dot(offset, out) * den + abs(depth) * _dot(ray, out)
            limits = [den - abs(depth), x, length * den - x, -y]
            if self.width is not None:
                limits.append(self.width * den + y)
            return limits

        lo, hi = 0.0, 1.0
        for a, b in zip(tests(p), tests(q)):
            if a < 0 and b < 0:
                return 1.0, True
            if a < 0:
                lo = max(lo, a / (a - b))
            elif b < 0:
                hi = min(hi, a / (a - b))
        return 1.0 - max(0.0, hi - lo), not lo <= 0.5 <= hi


def reveal(rail, edge, target, start, end, steps=128):
    """Find first visible, centre clear and fully visible crossings, in rail time.
    rail(t) returns the eye. Both edge and target may also be time functions.
    """
    if not end > start or steps < 1:
        raise ValueError('Invalid search bracket')

    def at(t):
        e = edge(t) if callable(edge) else edge
        amount, centre = e.visible(rail(t), target(t) if callable(target) else target)
        return amount, (amount > 1e-12, centre, amount >= 1.0 - 1e-12)

    marks = [None] * 3
    curve = []
    for j in range(steps + 1):
        t = start + (end - start) * j / steps
        amount, flags = at(t)
        for i, ready in enumerate(flags):
            if not ready or marks[i] is not None:
                continue
            lo, hi = (curve[-1][0] if curve else start), t
            for _ in range(44):
                mid = 0.5 * (lo + hi)
                if at(mid)[1][i]:
                    hi = mid
                else:
                    lo = mid
            marks[i] = hi
        curve.append((t, amount))
    return dict(first=marks[0], center=marks[1], full=marks[2], curve=curve)


@dataclass(frozen=True)
class Key:
    frame: float
    eye: tuple
    aim: tuple
    optics: Pinhole
    focus: float
    up: tuple = (0.0, 0.0, 1.0)

    @property
    def world(self):
        return look_at(self.eye, self.aim, self.up)


def _validate(keys):
    keys = tuple(keys)
    if not keys or any(
        not isfinite(k.frame) or not isfinite(k.focus) or k.focus <= 0 for k in keys
    ):
        raise ValueError('Need finite time and positive focus')
    for k in keys:
        a, b = k.optics, keys[0].optics
        if (a.size, a.fit, a.sensor, a.pixel_aspect) != (b.size, b.fit, b.sensor, b.pixel_aspect):
            raise ValueError('Film gate changes inside a shot')
        _basis(k.world)
    if any(a.frame >= b.frame for a, b in zip(keys, keys[1:])):
        raise ValueError('Unordered keys')
    return keys


def _sweep(a, b, rect, near, far):
    """Separating-axis bounds for the swept frustum of a linear-key segment.
    Combine endpoint translation, rotation, lens and shift independently. Any
    intermediate orientation is <= half the minor arc from one endpoint.
    """
    (aa, ea), (ab, eb) = _basis(a.world), _basis(b.world)
    cosine = (sum(_dot(u, v) for u, v in zip(aa, ab)) - 1) * 0.5
    angle = acos(min(1.0, max(-1.0, cosine)))
    xs, ys = [], []
    for k in (a, b):
        fx, fy, cx, cy = k.optics.intrinsics()
        w, h = k.optics.size
        xs.extend((u * w - cx) / fx for u in (rect[0], rect[2]))
        ys.extend((cy - v * h) / fy for v in (rect[1], rect[3]))
    left, right = min(xs), max(xs)
    bottom, top = min(ys), max(ys)
    pad = 2 * far * sqrt(1 + max(left**2, right**2) + max(top**2, bottom**2)) * sin(0.25 * angle)
    axes = [(1.0, 0, 0), (0, 1.0, 0), (0, 0, 1.0)]
    offsets = []
    for u, v, z in (aa, ab):
        for e, t in ((u, left), (u, right), (v, bottom), (v, top)):
            axes.append(_unit(tuple(x + t * y for x, y in zip(e, z))))
        axes.append(z)
        for x, y, d in product((left, right), (bottom, top), (near, far)):
            offsets.append(tuple(d * (x * m + y * n - r) for m, n, r in zip(u, v, z)))
    for n in axes:
        o1, o2 = _dot(n, ea), _dot(n, eb)
        p = [_dot(n, r) for r in offsets]
        yield n, min(o1, o2) + min(p) - pad, max(o1, o2) + max(p) + pad


def corridor(keys, instances, *, rect=(0.38, 0.2, 0.62, 0.8), near=0.01, far=20.0, margin=0.0):
    """Keep IDs whose bounding spheres provably clear every swept segment.
    Input after scattering: (stable_id, world centre, world radius). Rect is
    normalized from top left. Conservative near corners, never centre-only.
    """
    keys = _validate(keys)
    if not (
        0 <= rect[0] < rect[2] <= 1
        and 0 <= rect[1] < rect[3] <= 1
        and 0 <= near < far
        and margin >= 0
        and isfinite(far + margin)
    ):
        raise ValueError('Invalid corridor')
    spans = [tuple(_sweep(a, b, rect, near, far)) for a, b in zip(keys, keys[1:] or keys)]
    kept = []
    seen = set()
    for name, center, radius in instances:
        if name in seen:
            raise ValueError('Duplicate instance ID')
        seen.add(name)
        center = _v(center)
        if radius < 0 or not isfinite(radius):
            raise ValueError('Invalid bounding radius')
        # Leave float32 headroom for Blender evaluation at the working scale.
        r = radius + margin + 2e-6 * max(1.0, far, *map(abs, center))
        if all(
            any(not lo - r <= _dot(n, center) <= hi + r for n, lo, hi in span) for span in spans
        ):
            kept.append(name)
    return kept


def camera(collection, name, keys, *, fstop=2.8):
    """Make a new native camera. No scene or old action is replaced."""
    import bpy
    from mathutils import Matrix

    keys = _validate(keys)
    p = keys[0].optics
    if not isfinite(fstop) or fstop <= 0:
        raise ValueError('Nonpositive aperture')
    d = bpy.data.cameras.new(name)
    cam = bpy.data.objects.new(name, d)
    collection.objects.link(cam)
    d.sensor_fit = p.fit.upper()
    d.sensor_width, d.sensor_height = p.sensor
    d.dof.use_dof = True
    d.dof.aperture_fstop = fstop
    cam.rotation_mode = 'QUATERNION'
    prev = None
    for k in keys:
        q = Matrix(k.world).to_quaternion()
        if prev is not None and q.dot(prev) < 0:
            q.negate()
        prev = q
        cam.location, cam.rotation_quaternion = k.eye, q
        d.lens = k.optics.lens
        d.shift_x, d.shift_y = k.optics.shift
        d.dof.focus_distance = k.focus
        for owner, path, group in (
            (cam, 'location', 'Rail'),
            (cam, 'rotation_quaternion', 'Aim'),
            (d, 'lens', 'Optics'),
            (d, 'shift_x', 'Optics'),
            (d, 'shift_y', 'Optics'),
            (d, 'dof.focus_distance', 'Focus'),
        ):
            owner.keyframe_insert(data_path=path, frame=k.frame, group=group)
    for owner in (cam, d):
        ad = owner.animation_data
        bag = ad.action.layers[0].strips[0].channelbag(ad.action_slot)
        for fc in bag.fcurves:
            for pt in fc.keyframe_points:
                pt.interpolation = 'LINEAR'
            fc.update()
    return cam
