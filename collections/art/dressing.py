"""Seeded merchandising, scene-linear shot palettes and native Cycles weathering."""
from dataclasses import dataclass, replace
from math import isfinite
from pathlib import Path
from random import Random
import sys

import numpy as np

if __package__:
    from .architecture import Instance
else:
    from architecture import Instance


@dataclass(frozen=True)
class PropCluster:
    """A rectangular support from its front-left corner, in world metres."""
    origin: tuple = (0., 0., 0.)
    width: float = 4.
    depth: float = 1.8
    count: int = 28
    affinity: str = 'counter'
    kinds: tuple = ('can', 'bottle', 'bento')

    def __post_init__(self):
        if (len(self.origin) != 3 or not all(map(isfinite, (*self.origin, self.width, self.depth)))
                or min(self.width, self.depth) <= 0 or not isinstance(self.count, int) or self.count < 1
                or self.affinity not in ('shelf', 'counter', 'wall', 'drain')
                or not self.kinds or not set(self.kinds) <= _STOCK.keys()):
            raise ValueError("Invalid prop cluster")


_STOCK = {
    'can': ((.066, .066, .121), ('vermilion', 'soda', 'ochre')),
    'bottle': ((.069, .069, .218), ('tea', 'soda', 'ochre')),
    'bento': ((.184, .135, .057), ('frame', 'vermilion')),
}


def _item(rng, kind, x, y, z, yaw):
    size, colors = _STOCK[kind]
    tilt = rng.uniform(-.022, .022)
    obj = Instance(kind.title(), (x, y, 0.), size, rng.choice(colors), kind,
                   (tilt, rng.uniform(-.015, .015), rng.uniform(-yaw, yaw)))
    return replace(obj, center=(x, y, float(z-obj.bounds.lo[2])))


def scatter_lived_in(clusters=None, *, seed=303, clearance=.008):
    """Sample small groups near edge activity centres. Reject conflicts across supports.

    Affinities use the front (-Y), wall (+Y) or a drain near the right front.
    Raise on saturation rather than silently relaxing the clearance or count.
    """
    if not isfinite(clearance) or clearance < 0:
        raise ValueError("Invalid clearance")
    if clusters is None:
        clusters = (PropCluster(),)
    if isinstance(clusters, PropCluster):
        clusters = (clusters,)
    rng, stock, occupied = Random(seed), [], []
    for c in clusters:
        x0, y0, z = c.origin
        n = max(1, (c.count+6)//7)
        centres = [c.width*(i+rng.uniform(.28, .72))/n for i in range(n)]
        if c.affinity == 'drain':
            centres = [.78*c.width]
        for i in range(c.count):
            kind = rng.choice(c.kinds)
            for attempt in range(500):
                spread = 1 + attempt/80
                along = rng.gauss(centres[i % len(centres)], .135*spread)
                reach = .052+abs(rng.gauss(0., .105*spread))
                if c.affinity == 'wall':
                    reach = c.depth-reach
                obj = _item(rng, kind, x0+along, y0+reach, z, .09 if c.affinity == 'shelf' else .36)
                b = obj.bounds
                if (b.lo[0] >= x0 and b.hi[0] <= x0+c.width and b.lo[1] >= y0
                        and b.hi[1] <= y0+c.depth and not any(b.overlaps(q, clearance) for q in occupied)):
                    stock.append(obj)
                    occupied.append(b)
                    break
            else:
                raise ValueError(f"No room for {kind} {i+1}/{c.count} at {c.origin}")
    return tuple(stock)


def clark_evans(points, area):
    """Planar nearest-neighbour R, against unbounded Poisson density N/area."""
    xy = np.asarray(points, float)
    if (xy.ndim != 2 or xy.shape[1] != 2 or len(xy) < 2 or not np.isfinite(xy).all()
            or not isfinite(area) or area <= 0):
        raise ValueError("Need planar points and positive support area")
    distances = np.linalg.norm(xy[:, None]-xy[None, :], axis=2)
    np.fill_diagonal(distances, np.inf)
    return float(2*np.sqrt(len(xy)/area)*distances.min(axis=1).mean())


def layout_konbini_shelves(origin=(0., .52, .48), *, width=1.84, levels=4, seed=24,
                           floor_z=None):
    """Origin is the front centre of the first deck, by default .46 m above the floor."""
    x, y, z = origin
    if floor_z is None:
        floor_z = z-.46
    if (not isfinite(width) or width < .86 or not isinstance(levels, int) or levels < 1
            or not isfinite(floor_z) or floor_z >= z-.024):
        raise ValueError("Invalid shelf")
    rng, pieces = Random(seed), []
    top_z = z+.32*(levels-1)+.20
    for side in (-1, 1):
        pieces.append(Instance('Rack', (x+side*(width/2+.014), y+.153, (floor_z+top_z)/2),
                               (.028, .306, top_z-floor_z), 'frame'))
    for level in range(levels):
        top = z+.32*level
        pieces.append(Instance('Deck', (x, y+.153, top-.012), (width, .306, .024), 'plaster'))
        pieces.append(Instance('Price rail', (x, y-.009, top-.01), (width, .014, .045), 'ochre'))
        # Families rotate by level. Each facing is two deep, with one guaranteed
        # missing front and occasional entire facings sold out.
        for section in range(2):
            kind = ('can', 'bottle', 'bento')[(level+section) % 3]
            dx, dy, _ = _STOCK[kind][0]
            step = dx+.028
            count = int((width/2-.036)/step)
            missing = rng.randrange(count)
            for j in range(count):
                cx = x+(section-.5)*width/2+(j-(count-1)/2)*step
                if j != missing and count > 3 and rng.random() < .12:
                    continue
                for row in (1, 0):
                    if not row and (j == missing or rng.random() < .19):
                        continue
                    cy = y+.01+dy/2+row*(dy+.018)
                    pieces.append(_item(rng, kind, cx+rng.uniform(-.004, .004),
                                        cy+rng.uniform(-.002, .002), top, .055 if kind == 'bento' else .14))
    return tuple(pieces)


_LUMA = np.array([.2126, .7152, .0722])


def _hue(rgb):
    # Hue angle on the plane perpendicular to the grey axis.
    r, g, b = np.moveaxis(rgb, -1, 0)
    return np.degrees(np.arctan2(np.sqrt(3)*(g-b), 2*r-g-b)) % 360


def _distance(a, b):
    return abs((a-b+180) % 360-180)


@dataclass(frozen=True)
class ColorScript:
    """One shot, linear RGB. Kelvin values are lighting intent, not an RGB inverse."""
    shot: str = 'Rain / 24h'
    dominant: tuple = (.055, .16, .24)
    accent: tuple = (1., .46, .12)
    shadow: tuple = (.009, .025, .046)
    exterior_k: float = 6200.
    interior_k: float = 2700.
    hue_tolerance: float = 34.
    key_tolerance_stops: float = 2.

    def __post_init__(self):
        palette = self.palette
        if (palette.shape != (3, 3) or not np.isfinite(palette).all() or palette.min() < 0
                or min(palette @ _LUMA) <= 0 or not 0 < self.hue_tolerance < 90
                or not all(isfinite(t) and t > 0 for t in (self.exterior_k, self.interior_k,
                                                           self.key_tolerance_stops))):
            raise ValueError("Invalid shot palette")

    @property
    def palette(self):
        return np.array([self.dominant, self.accent, self.shadow], float)

    @property
    def hue_separation(self):
        d, a, _ = _hue(self.palette)
        return float(_distance(d, a))

    @property
    def key_ratios(self):
        d, a, s = self.palette @ _LUMA
        return float(a/d), float(d/s)


def evaluate_color_script(script, rgb, masks=None):
    """Measure a linear RGB frame. Optional masks fix the spatial roles before grading.

    Without masks, infer accent from chroma and shadow from darker non-accent
    pixels. Require a larger dominant field. A swapped field cannot relabel itself.
    """
    image = np.asarray(rgb, float)
    if (image.ndim != 3 or image.shape[-1] != 3 or not image.size or not np.isfinite(image).all()
            or image.min() < 0):
        raise ValueError("Expected finite nonnegative HxWx3 RGB")
    target = _hue(script.palette)
    if masks is None:
        hue, y = _hue(image), image @ _LUMA
        accent = (_distance(hue, target[1]) < script.hue_tolerance) & (y > 0)
        field = ~accent
        mid = np.percentile(y[field], 80) if field.any() else 0.
        shadow = field & (y < .55*mid)
        masks = (field & ~shadow, accent, shadow)
    masks = np.asarray(masks, bool)
    if masks.shape != (3, *image.shape[:2]) or (masks.sum(0) > 1).any():
        raise ValueError("Need disjoint dominant, accent, shadow masks")
    coverage = masks.mean((1, 2))
    colors = np.array([np.median(image[m], axis=0) if m.any() else np.zeros(3) for m in masks])
    hue = _hue(colors)
    errors = _distance(hue, target)
    chroma = np.ptp(colors, axis=1)/np.maximum(colors.max(axis=1), 1e-12)
    d, a, s = np.maximum(colors @ _LUMA, 1e-12)
    ratios = np.array([a/d, d/s])
    stops = np.abs(np.log2(ratios/script.key_ratios))
    separation = float(_distance(*hue[:2]))
    passed = (coverage.min() >= .01 and coverage[0] > coverage[1]
              and chroma.min() > .18 and errors.max() <= script.hue_tolerance
              and abs(separation-script.hue_separation) <= script.hue_tolerance
              and stops.max() <= script.key_tolerance_stops)
    return dict(passed=bool(passed), hue_separation=separation, hue_errors=errors.tolist(),
                key_ratios=ratios.tolist(), key_errors_stops=stops.tolist(),
                coverage=coverage.tolist(), chroma=chroma.tolist(), medians=colors.tolist())


def _graph(name, params):
    # Reuse the lab's native graph builder. Keep lighting and bpy off the CPU path.
    lighting = str(Path(__file__).resolve().parents[1] / 'lighting')
    if lighting not in sys.path:
        sys.path.insert(0, lighting)
    import microsurface
    return microsurface.Graph("SL / "+name, params, {'BSDF': 'Shader', 'Roughness': 'Float'})


def _material(g, color, roughness, height, distance, *, ior=1.5, transmission=0., coat=0.):
    import microsurface
    bump = g.node('ShaderNodeBump', 'Surface relief', height, distance)
    g.feed(bump.inputs['Height'], height)
    g.feed(bump.inputs['Distance'], distance)
    g.feed(bump.inputs['Strength'], .32)
    bs = g.node('ShaderNodeBsdfPrincipled', 'Weathered surface', color, roughness, bump.outputs[0])
    for k, v in [('Base Color', color), ('Roughness', roughness), ('IOR', ior),
                 ('Transmission Weight', transmission), ('Normal', bump.outputs[0]),
                 ('Coat Weight', coat), ('Coat IOR', 1.333), ('Coat Roughness', .04),
                 ('Coat Normal', bump.outputs[0])]:
        g.feed(bs.inputs[k], v)
    return microsurface.material(g.end(bs.outputs[0], roughness))


def wet_asphalt_puddle(grade_z=0.):
    """Water line in world metres. Darker wet pores beneath a dielectric water film."""
    g = _graph('Wet asphalt', {'Grade': [grade_z, -1e5, 1e5],
                               'Aggregate': (.115, .14, .155), 'Wet pores': (.022, .033, .04),
                               'Waterline': [-.007, -.06, .06], 'Ripple height': [.00018, 0., .001]})
    p = g.p
    pos = g.node('ShaderNodeNewGeometry', 'World metres').outputs['Position']
    z = g.sub(g.xyz(pos)[2], p['Grade'])
    grain = g.noise(pos, 162., 2.)
    level = g.add(z, g.mul(.006, g.sub(g.noise(pos, 5.), .5)))
    wet = g.ramp(g.sub(p['Waterline'], level), -.004, .004)
    roughness = g.mix(.62, .04, wet)
    # Approximated absorption in flooded pores. Principled supplies view-dependent
    # Fresnel on the coat, independently of this diffuse albedo change.
    color = g.blend(p['Aggregate'], p['Wet pores'], wet)
    ripple = g.noise(g.vec('MULTIPLY', pos, (.65, 1.5, 1.)), 29., 1.5)
    return _material(g, color, roughness, g.mix(grain, ripple, wet),
                     g.mix(.0024, p['Ripple height'], wet), coat=wet)


def steamed_rain_glass():
    """Lower pane steamed on a per-pane gradient. Droplet and trail spacing in metres."""
    g = _graph('Rain glass', {'Tint': (.96, .99, 1.), 'Steam': [.34, 0., .65],
                              'Bead height': [.00065, 0., .002]})
    pos = g.node('ShaderNodeNewGeometry', 'World metres').outputs['Position']
    generated = g.node('ShaderNodeTexCoord', 'Pane bounds').outputs['Generated']
    z = g.xyz(generated)[2]
    fog = g.ramp(g.add(z, g.mul(.16, g.noise(pos, 4.))), .52, .09)
    x, _, height = g.xyz(pos)

    def drops(scale, stretch, radius):
        coord = g.combine(x, g.mul(height, stretch), 0.)
        cells = g.node('ShaderNodeTexVoronoi', 'Rain cells', coord)
        cells.voronoi_dimensions = '3D'
        g.feed(cells.inputs['Vector'], coord)
        g.feed(cells.inputs['Scale'], scale)
        d = g.mul(cells.outputs['Distance'], 1/radius)
        return g.sq(g.clamp(g.sub(1., g.sq(d))))

    beads = drops(66., .85, .31)
    runs = drops(38., .038, .22)
    water = g.clamp(g.add(beads, g.mul(.38, runs)))
    roughness = g.mix(g.add(.038, g.mul(fog, g.p['Steam'])), .018, water)
    return _material(g, g.p['Tint'], roughness, water, g.p['Bead height'], ior=1.49, transmission=1.)


def aged_stucco_grime(grade_z=0., story_height=3.1):
    """Cavity grime and long runoff aligned to the shop cap and upper ledges."""
    g = _graph('Aged stucco', {'Grade': [grade_z, -1e5, 1e5], 'Storey': [story_height, .1, 100.],
                               'Paint': (.49, .53, .51), 'Soot': (.061, .057, .046)})
    pos = g.node('ShaderNodeNewGeometry', 'World metres').outputs['Position']
    z = g.sub(g.xyz(pos)[2], g.p['Grade'])
    ao = g.node('ShaderNodeAmbientOcclusion', 'Ledge pockets')
    ao.only_local = False
    ao.samples = 3
    g.feed(ao.inputs['Distance'], .24)
    view = g.node('ShaderNodeCameraData', 'Distance fade').outputs['View Distance']
    cavity = g.mul(g.sub(1., ao.outputs['AO']), g.ramp(view, 45., 12.))
    down = g.sub(3.6, z)
    upper = g.mul(g.math('FRACT', g.div(down, g.p['Storey'])), g.p['Storey'])
    below = g.mix(upper, down, g.math('GREATER_THAN', down, 0.))
    trails = g.noise(g.vec('MULTIPLY', pos, (1., 1., .047)), 12., 3.)
    drip = g.mul(g.ramp(trails, .46, .73), g.ramp(below, 1.28, .025))
    flecks = g.noise(pos, 17., 4.)
    splash = g.ramp(g.sub(z, g.mul(.42, flecks)), .48, -.12)
    grime = g.clamp(g.add(g.mul(.66, cavity), g.add(g.mul(.56, splash), g.mul(.48, drip))))
    peel = g.ramp(g.add(flecks, g.mul(.15, grime)), .625, .66)
    roughness = g.mix(.54, .88, peel)
    color = g.blend(g.p['Paint'], g.p['Soot'], g.clamp(g.add(grime, g.mul(.17, peel))))
    return _material(g, color, roughness, g.sub(g.noise(pos, 186.), peel), .0018)
