"""Shared, metre-scale Z-up props and CPU screen-space LOD budgeting.

Local origins are at the centre of the bounds, as for architecture.Instance.
Geometry is read-only. Scale and translation belong to the instance.
"""
from dataclasses import dataclass
from functools import lru_cache
from math import hypot, isfinite
from numbers import Integral, Real
from typing import Optional

import numpy as np


_KINDS = ('lantern', 'column', 'can', 'pavilion_rib')
_LABELS = ('LOD0', 'LOD1', 'LOD2', 'culled')


def _positive(value, name):
    if (not isinstance(value, Real) or isinstance(value, bool)
            or not isfinite(value) or value <= 0):
        raise ValueError(f'{name} must be finite and positive')
    return float(value)


def _xyz(value):
    v = np.asarray(value, dtype=float)
    if v.shape != (3,) or not np.isfinite(v).all():
        raise ValueError('Expected a finite 3D vector')
    return v


def _level(value):
    if not isinstance(value, Integral) or isinstance(value, bool) or value not in (0, 1, 2):
        raise ValueError('Expected LOD 0, 1 or 2')


def _readonly(data):
    # Immutable backing storage also protects shared prototypes from caller edits.
    return np.frombuffer(data.tobytes(), dtype=data.dtype).reshape(data.shape)


@dataclass(frozen=True, eq=False)
class LodMesh:
    """Closed, outward-wound triangles with an origin-centred bounding sphere."""
    level: int
    name: str
    vertices: np.ndarray
    triangles: np.ndarray
    bbox_min: np.ndarray
    bbox_max: np.ndarray
    radius_m: float

    def __post_init__(self):
        _level(self.level)
        v = np.asarray(self.vertices, dtype=float)
        t = np.asarray(self.triangles)
        if v.ndim != 2 or v.shape[1] != 3 or len(v) < 4 or not np.isfinite(v).all():
            raise ValueError('Expected finite Nx3 vertices')
        if (t.ndim != 2 or t.shape[1] != 3 or len(t) < 4 or t.dtype.kind not in 'iu'
                or t.min() < 0 or t.max() >= len(v) or t.max() > np.iinfo(np.int32).max):
            raise ValueError('Invalid triangle indices')
        t = t.astype(np.int32, copy=False)
        a, b, c = v[t.T]
        normals = np.cross(b - a, c - a)
        if not np.isfinite(normals).all() or np.any(~normals.any(axis=1)):
            raise ValueError('Degenerate triangle')
        # Every directed edge must appear once and have exactly one reverse.
        start, end = t.ravel(), np.roll(t, -1, axis=1).ravel()
        edges = np.sort(start.astype(np.int64) * len(v) + end)
        back = np.sort(end.astype(np.int64) * len(v) + start)
        if (np.any(edges[1:] == edges[:-1]) or not np.array_equal(edges, back)
                or not np.bincount(start, minlength=len(v)).all()):
            raise ValueError('Expected closed, consistently wound geometry')
        volume6 = np.sum((a - v[0]) * normals)
        if not isfinite(volume6) or volume6 <= 0:
            raise ValueError('Expected outward-facing triangles')
        lo, hi = v.min(axis=0), v.max(axis=0)
        radius = _positive(self.radius_m, 'radius_m')
        if (not np.array_equal(_xyz(self.bbox_min), lo)
                or not np.array_equal(_xyz(self.bbox_max), hi)
                or np.linalg.norm(v, axis=1).max() > radius * (1 + 1e-12)):
            raise ValueError('Mesh bounds do not match vertices')
        object.__setattr__(self, 'vertices', _readonly(v))
        object.__setattr__(self, 'triangles', _readonly(t))
        object.__setattr__(self, 'bbox_min', _readonly(lo))
        object.__setattr__(self, 'bbox_max', _readonly(hi))
        object.__setattr__(self, 'radius_m', radius)

    @property
    def nbytes(self):
        """Resident vertex and triangle buffers, excluding object metadata."""
        return self.vertices.nbytes + self.triangles.nbytes


def _loft(rings):
    """Stitch CCW sections in order, sharing seam vertices and cap rims."""
    count, sides, _ = rings.shape
    v = rings.reshape(-1, 3)
    bottom, top = len(v), len(v) + 1
    caps = rings[[0, -1]]
    v = np.vstack((v, (caps.min(axis=1) + caps.max(axis=1)) * .5))
    indices = np.arange(bottom).reshape(count, sides)
    nxt = np.roll(indices, -1, axis=1)
    a, b = indices[:-1].ravel(), nxt[:-1].ravel()
    t = np.vstack((np.column_stack((a, b, b + sides)),
                   np.column_stack((a, b + sides, a + sides)),
                   np.column_stack((np.full(sides, bottom), nxt[0], indices[0])),
                   np.column_stack((np.full(sides, top), indices[-1], nxt[-1]))))
    return v, t


def _lathe(kind, level, radius, height):
    # Profiles run foot to crown in fractions of total height and outer radius.
    hero = level == 0
    sides = (64, 16, 8)[level]
    if kind == 'lantern':
        # Double collars and raised horizontal hoops on a rounded paper body.
        z = np.linspace(.08, .92, (33, 9, 3)[level])
        r = .46 + .54 * np.sin(np.linspace(0, np.pi, len(z)))
        if hero:
            r[1::2] *= .975
        profile = [(0, .36), *zip(z, r), (1, .36)]
    elif kind == 'column':
        base = ([(0, .96), (.01, 1), (.055, 1), (.065, .92), (.08, .92),
                 (.10, .79), (.114, .83), (.128, .83), (.14, .74), (.16, .74)]
                if hero else [(0, 1), (.07, 1), (.14, .74)] if level == 1
                else [(0, 1), (.14, .74)])
        profile = base + [(1 - z, r) for z, r in reversed(base)]
    else:  # Seamed foot, drawn shoulder and rolled lip of a can.
        profile = (
            [(0, .84), (.012, .90), (.035, .94), (.058, .995), (.07, 1),
             (.865, 1), (.88, .995), (.94, .87), (.958, .86), (.968, .92),
             (.990, .92), (1, .89)],
            [(0, .84), (.06, 1), (.87, 1), (.95, .87), (1, .92)],
            [(0, 1), (1, 1)],
        )[level]
    z, r = np.asarray(profile).T
    angle = np.arange(sides) * (2 * np.pi / sides)
    radii = r[:, None] * radius
    if hero and kind == 'column':
        # Sixteen vertical flutes stop short of the mouldings.
        radii = radii * (1 - .04 * ((z >= .16) & (z <= .84))[:, None]
                         * (1 - np.cos(16 * angle)))
    x, y = radii * np.cos(angle), radii * np.sin(angle)
    return np.stack((x, y, np.broadcast_to((z[:, None] - .5) * height, x.shape)), axis=-1)


def _rib(level, radius, height):
    # Sweep a beam along a parabolic arch. All samplings include the crown.
    section = ([(-.75, -1), (.75, -1), (1, -.7), (1, .7),
                (.75, 1), (-.75, 1), (-1, .7), (-1, -.7)]
               if level == 0 else [(-1, -1), (1, -1), (1, 1), (-1, 1)])
    u = np.linspace(-1, 1, (25, 9, 5)[level])[:, None]
    y, z = np.asarray(section).T
    crown = .44 - .88 * u**2
    return np.stack(np.broadcast_arrays(u * radius, y * (.14 * radius),
                                        (crown + .06 * z) * height), axis=-1)


@lru_cache(maxsize=128)
def _prototypes(kind, radius, height):
    meshes = []
    for level in range(3):
        rings = (_rib(level, radius, height) if kind == 'pavilion_rib'
                 else _lathe(kind, level, radius, height))
        v, t = _loft(rings)
        meshes.append(LodMesh(level, f'{kind}_LOD{level}', v, t, v.min(axis=0),
                              v.max(axis=0), np.linalg.norm(v, axis=1).max()))
    return tuple(meshes)


def generate_prop_lods(kind='lantern', *, radius_m=.15, height_m=.4
                       ) -> tuple[LodMesh, LodMesh, LodMesh]:
    """Return shared hero, mid and proxy meshes. Input radius is the outer
    lathe radius or arch half-span. Mesh radii enclose the full 3D geometry.
    """
    if kind not in _KINDS:
        raise ValueError(f'Unknown prop kind {kind!r}')
    return _prototypes(kind, _positive(radius_m, 'radius_m'), _positive(height_m, 'height_m'))


def _diameters(centers, radii, key):
    """Project one or many spheres using cine.Key's orthonormal camera axes."""
    pose = np.asarray(key.world, dtype=float)
    x, y, z = ((centers - pose[:3, 3]) @ pose[:3, :3]).T
    depth = -z
    fx, fy, cx, cy = key.optics.intrinsics()
    w, h = key.optics.size
    # Inward plane normals in (right, up, forward) coordinates. Scale the
    # radius by each normal's length so a straddling sphere remains visible.
    visible = ((depth > 0)
               & (cx * depth + fx * x >= -radii * hypot(cx, fx))
               & ((w - cx) * depth - fx * x >= -radii * hypot(w - cx, fx))
               & (cy * depth - fy * y >= -radii * hypot(cy, fy))
               & ((h - cy) * depth + fy * y >= -radii * hypot(h - cy, fy)))
    return np.divide(2 * fy * radii, depth, out=np.zeros_like(depth), where=visible)


def projected_diameter_px(center_xyz, radius_m, camera_key):
    """Vertical pixel diameter at axial depth. Return zero for centres on or
    behind the eye plane and spheres wholly beyond any side plane.
    """
    return float(_diameters(_xyz(center_xyz), _positive(radius_m, 'radius_m'), camera_key))


def _policy(thresholds_px, hysteresis):
    high, low = (_positive(t, 'threshold') for t in thresholds_px)
    if high <= low:
        raise ValueError('Pixel thresholds must be strictly decreasing')
    if (not isinstance(hysteresis, Real) or isinstance(hysteresis, bool)
            or not 0 <= hysteresis < 1):
        raise ValueError('Hysteresis must be in [0, 1)')
    return (high, low), float(hysteresis)


def _choose(diameter, thresholds, previous, band):
    if diameter == 0:
        return None
    for level, limit in enumerate(thresholds):
        if previous is not None:
            limit *= 1 + band if previous > level else 1 - band
        if diameter >= limit:
            return level
    return 2


def select_lod(center_xyz, radius_m, camera_key, *, thresholds_px=(120., 28.),
               prev_lod=None, hysteresis=.12) -> dict:
    """Use the finer level at a threshold. Pass the last result's lod to
    retain detail inside a hysteresis band, or None for a stateless seek.
    """
    thresholds, band = _policy(thresholds_px, hysteresis)
    if prev_lod is not None:
        _level(prev_lod)
    diameter = projected_diameter_px(center_xyz, radius_m, camera_key)
    level = _choose(diameter, thresholds, prev_lod, band)
    return {'lod': level, 'diameter_px': diameter, 'culled': level is None}


@dataclass(frozen=True)
class SceneInstance:
    """A uniformly scaled prototype. An explicit radius overrides the default
    local bounding sphere for selection and culling, before instance scaling.
    """
    instance_id: object
    asset_kind: str
    position_xyz: tuple
    scale: float = 1.
    radius_m: Optional[float] = None
    lods: Optional[tuple] = None

    def __post_init__(self):
        if self.asset_kind not in _KINDS:
            raise ValueError(f'Unknown prop kind {self.asset_kind!r}')
        position = tuple(map(float, _xyz(self.position_xyz)))
        scale = _positive(self.scale, 'scale')
        meshes = generate_prop_lods(self.asset_kind) if self.lods is None else tuple(self.lods)
        if len(meshes) != 3 or any(not isinstance(m, LodMesh) or m.level != i
                                   for i, m in enumerate(meshes)):
            raise ValueError('Expected meshes in LOD0, LOD1, LOD2 order')
        radius = (max(m.radius_m for m in meshes) if self.radius_m is None
                  else _positive(self.radius_m, 'radius_m'))
        _positive(radius * scale, 'scaled radius')
        object.__setattr__(self, 'position_xyz', position)
        object.__setattr__(self, 'scale', scale)
        object.__setattr__(self, 'radius_m', radius)
        object.__setattr__(self, 'lods', meshes)


def _bytes(meshes):
    return sum(mesh.nbytes for mesh in meshes)


def audit_scene_budget(instances, camera_keys, *, max_visible_tris=250_000,
                       max_unique_mesh_bytes=64_000_000, thresholds_px=(120., 28.),
                       hysteresis=.12) -> dict:
    """Audit one frame per ordered key. The byte cap covers all resident LOD
    buffers, counted once per shared mesh. Frame bytes cover just drawn meshes.
    The all-hero comparison uses identical visibility. A pop is a level change
    between consecutive visible samples of one instance. Culling resets history.
    """
    thresholds, band = _policy(thresholds_px, hysteresis)
    for limit in (max_visible_tris, max_unique_mesh_bytes):
        if not isinstance(limit, Integral) or isinstance(limit, bool) or limit < 0:
            raise ValueError('Budget caps must be nonnegative integers')
    instances = tuple(instances)
    if len({obj.instance_id for obj in instances}) != len(instances):
        raise ValueError('Duplicate instance ID')
    centers = np.array([obj.position_xyz for obj in instances], dtype=float).reshape(-1, 3)
    radii = np.array([obj.radius_m * obj.scale for obj in instances])
    resident = [m for obj in instances for m in obj.lods]
    unique_bytes, copy_bytes = _bytes(set(resident)), _bytes(resident)
    previous = [None] * len(instances)
    frames = []
    for key in camera_keys:
        if not isfinite(key.frame) or (frames and key.frame <= frames[-1]['frame']):
            raise ValueError('Expected increasing finite frame numbers')
        counts = dict.fromkeys(_LABELS, 0)
        drawn = []
        baseline = pops = pairs = 0
        diameters = _diameters(centers, radii, key)
        for i, (obj, pixels) in enumerate(zip(instances, diameters)):
            old = previous[i]
            level = _choose(pixels, thresholds, old, band)
            previous[i] = level
            if level is None:
                counts['culled'] += 1
                continue
            counts[_LABELS[level]] += 1
            drawn.append(obj.lods[level])
            baseline += len(obj.lods[0].triangles)
            if old is not None:
                pairs += 1
                pops += int(old != level)
        frames.append({
            'frame': key.frame, 'lod_counts': counts,
            'visible_tris': sum(len(m.triangles) for m in drawn),
            'all_lod0_tris': baseline,
            'visible_unique_mesh_bytes': _bytes(set(drawn)),
            'visible_copy_bytes': _bytes(drawn),
            'pops': pops, 'visible_pairs': pairs, 'pop_rate': pops / pairs if pairs else 0.,
        })
    if not frames:
        raise ValueError('Expected at least one camera key')
    peak = max(frames, key=lambda row: row['visible_tris'])
    tri_ok = peak['visible_tris'] <= max_visible_tris
    memory_ok = unique_bytes <= max_unique_mesh_bytes
    pops = sum(row['pops'] for row in frames)
    pairs = sum(row['visible_pairs'] for row in frames)
    return {
        'frames': frames, 'peak_frame': peak['frame'], 'peak_visible_tris': peak['visible_tris'],
        'lod_counts': {label: sum(row['lod_counts'][label] for row in frames) for label in _LABELS},
        'visible_tris': sum(row['visible_tris'] for row in frames),
        'all_lod0_tris': sum(row['all_lod0_tris'] for row in frames),
        'unique_mesh_bytes': unique_bytes, 'naive_copy_bytes': copy_bytes,
        'mesh_bytes_saved': copy_bytes - unique_bytes,
        'pops': pops, 'visible_pairs': pairs, 'pop_rate': pops / pairs if pairs else 0.,
        'tri_budget_ok': tri_ok, 'memory_budget_ok': memory_ok, 'passed': tri_ok and memory_ok,
    }
