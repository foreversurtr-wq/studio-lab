"""Metre-scale street kit. Z up, shop facing -Y, origin at pavement grade."""
from dataclasses import dataclass
from functools import lru_cache
from math import cos, isfinite, pi, sin

import numpy as np


@dataclass(frozen=True)
class Bounds:
    lo: tuple
    hi: tuple

    def overlaps(self, other, clearance=0., axes=(0, 1, 2)):
        """Allow roundoff at a shared face (0.1 nm in world units)."""
        return all(self.lo[i] < other.hi[i]+clearance-1e-10 and other.lo[i] < self.hi[i]+clearance-1e-10
                   for i in axes)


@dataclass(frozen=True)
class Plane:
    point: tuple
    normal: tuple = (0., -1., 0.)


def _lathe(rings, sides=20):
    # Rings run bottom to top. Slot 1 marks the polished rim/cap and label bands.
    verts = [(r*cos(2*pi*j/sides), r*sin(2*pi*j/sides), z)
             for z, r, _ in rings for j in range(sides)]
    faces, slots = [tuple(reversed(range(sides)))], [rings[0][2]]
    for i, (_, _, slot) in enumerate(rings[1:]):
        for j in range(sides):
            a, b = i*sides+j, i*sides+(j+1) % sides
            faces.append((a, b, b+sides, a+sides))
            slots.append(slot)
    faces.append(tuple(range(len(verts)-sides, len(verts))))
    slots.append(rings[-1][2])
    return verts, faces, slots


@lru_cache(None)
def _geometry(shape):
    """Unit prototypes shared by the CPU bounds and Blender meshes."""
    if shape == 'cylinder':
        return _lathe([(-.5, .5, 0), (.5, .5, 0)])
    if shape == 'can':
        return _lathe([(-.5, .43, 1), (-.46, .5, 1), (-.32, .5, 0), (-.26, .5, 1),
                       (.4, .5, 0), (.47, .44, 1), (.5, .46, 1)])
    if shape == 'bottle':
        return _lathe([(-.5, .44, 0), (-.45, .5, 0), (-.28, .5, 0), (.1, .5, 1),
                       (.21, .48, 0), (.34, .22, 0), (.4, .22, 0), (.5, .25, 1)])
    if shape == 'pavement':
        # A shallow depression with a flat pool floor, off-centre towards the curb.
        nx, ny = 96, 48
        verts, faces = [], []
        for j in range(ny+1):
            for i in range(nx+1):
                x, y = i/nx-.5, j/ny-.5
                d = ((x+.0625)/.265)**2 + ((y+.115)/.235)**2 + .055*sin(41*x+12*y)
                u = min(1., max(0., (d-.48)/.7))
                verts.append((x, y, u*u*(3-2*u)-.5))
                a = j*(nx+1)+i
                if i < nx and j < ny:
                    faces.append((a, a+1, a+nx+2, a+nx+1))
        return verts, faces, [0]*len(faces)
    if shape not in ('box', 'bento'):
        raise ValueError(f"Unknown prototype {shape}")
    rings = [(-.5, .5), (.5, .5)] if shape == 'box' else [(-.5, .43), (.15, .5), (.26, .5), (.5, .46)]
    verts = [(x*r, y*r, z) for z, r in rings for x, y in ((-1,-1), (1,-1), (1,1), (-1,1))]
    faces = [(3, 2, 1, 0)]
    for i in range(len(rings)-1):
        for j in range(4):
            a, b = 4*i+j, 4*i+(j+1) % 4
            faces.append((a, b, b+4, a+4))
    faces.append(tuple(range(len(verts)-4, len(verts))))
    return verts, faces, [int(shape == 'bento' and i >= 5) for i in range(len(faces))]


@dataclass(frozen=True)
class Instance:
    name: str
    center: tuple
    size: tuple
    material: str
    shape: str = 'box'
    rotation: tuple = (0., 0., 0.)  # XYZ Euler, radians

    def __post_init__(self):
        if (any(len(v) != 3 for v in (self.center, self.size, self.rotation))
                or not all(map(isfinite, (*self.center, *self.size, *self.rotation)))
                or min(self.size) <= 0):
            raise ValueError("Invalid instance transform")

    @property
    def bounds(self):
        c, s = np.array(self.center), np.array(self.size)
        if not any(self.rotation):
            return Bounds(tuple(c-s/2), tuple(c+s/2))
        x, y, z = self.rotation
        rx = ((1, 0, 0), (0, cos(x), -sin(x)), (0, sin(x), cos(x)))
        ry = ((cos(y), 0, sin(y)), (0, 1, 0), (-sin(y), 0, cos(y)))
        rz = ((cos(z), -sin(z), 0), (sin(z), cos(z), 0), (0, 0, 1))
        vertices = np.asarray(_geometry(self.shape)[0])*s
        world = vertices @ (np.asarray(rz) @ ry @ rx).T + c
        return Bounds(tuple(world.min(0)), tuple(world.max(0)))


@dataclass(frozen=True)
class BuildingSpec:
    bays: int = 4
    stories: int = 3  # includes shop
    bay_width: float = 2.65
    story_height: float = 3.1
    origin: tuple = (0., 0., 0.)
    lod: str = 'hero'

    def __post_init__(self):
        if (self.lod not in ('hero', 'mid', 'bg')
                or not all(isinstance(n, int) and n >= 1 for n in (self.bays, self.stories))
                or len(self.origin) != 3 or not all(map(isfinite, (*self.origin, self.bay_width, self.story_height)))
                or self.bay_width < 2.1 or self.story_height < 2.65):
            raise ValueError("Invalid building dimensions or LOD")


@dataclass(frozen=True)
class FacadeLayout:
    spec: BuildingSpec
    instances: tuple
    bay_bounds: tuple
    window_bounds: tuple
    glass_plane: Plane
    doorway_center: tuple
    landmarks: dict

    @property
    def bounds(self):
        boxes = [p.bounds for p in self.instances]
        return Bounds(tuple(map(min, zip(*(b.lo for b in boxes)))),
                      tuple(map(max, zip(*(b.hi for b in boxes)))))

    @property
    def unique_meshes(self):
        return len({p.shape for p in self.instances})


def generate_facade_layout(spec=BuildingSpec()):
    """The doors occupy the rightmost bay. All returned coordinates are world space."""
    hero, near = spec.lod == 'hero', spec.lod != 'bg'
    w, h = spec.bay_width, spec.story_height
    width = w*spec.bays
    roof = 3.6+h*(spec.stories-1)
    parts, bays, windows = [], [], []

    def world(x, y, z):
        return tuple(a+b for a, b in zip(spec.origin, (x, y, z)))

    def add(name, xyz, size, material, shape='box', rotation=(0., 0., 0.)):
        item = Instance(name, world(*xyz), size, material, shape, rotation)
        parts.append(item)
        return item

    # Open-front shell, with true reveals and room to dress the interior.
    add('Shop floor', (0, 1.8, -.035), (width, 3.6, .11), 'tile')
    add('Shop rear', (0, 3.56, 1.81), (width, .08, 3.58), 'plaster')
    add('Soffit', (0, 1.8, 3.06), (width, 3.6, .12), 'plaster')
    for side in (-1, 1):
        add('Return', (side*(width/2-.05), 1.84, roof/2), (.1, 3.36, roof), 'stucco')
    door = (width-w)/2
    for i in range(spec.bays):
        x = (i+.5)*w-width/2
        bays.append(Bounds(world(x-w/2+.005, 0, .02), world(x+w/2-.005, .19, 2.64)))
        is_door = i == spec.bays-1
        add('Fascia housing', (x, .095, 3.12), (w, .25, .96), 'frame')
        add('Lightbox', (x, -.046, 3.145), (w-.008, .03, .665), 'lightbox')
        if near:
            for z, color in ((2.87, 'stripe'), (2.94, 'vermilion'), (3.43, 'stripe')):
                add('Sign stripe', (x, -.064, z), (w, .009, .045), color)
        if is_door:
            add('Sliding door', (x, .152, 1.31), (1.12, .016, 2.58), 'glass')
            for side in (-1, 1):
                add('Sidelight', (x+side*(w/4+.27), .152, 1.31), (w/2-.7, .016, 2.58), 'glass')
                add('Door jamb', (x+side*.59, .108, 1.31), (.06, .12, 2.58), 'frame')
            add('Pull', (x-.455, .066, 1.06), (.032, .032, .58), 'metal', 'cylinder')
            add('Door rail', (x, .11, .19), (1.12, .08, .34), 'frame')
            if hero:
                for row in range(3):
                    for col in range(6):
                        add('Threshold tile', (x+(col-2.5)*.245, -.125-.25*row, .01),
                            (.24, .245, .02), 'tile')
                for z in (.82, 1.30):
                    add('Handle mount', (x-.455, .106, z), (.035, .08, .035), 'metal')
            else:
                add('Threshold', (x, -.375, .01), (1.47, .75, .02), 'tile')
        else:
            add('Storefront pane', (x, .152, 1.45), (w-.16, .016, 2.3), 'glass')
            add('Kick wall', (x, .10, .15), (w, .2, .3), 'stucco')
            if near:
                add('Recessed mullion', (x, .104, 1.45), (.044, .094, 2.3), 'frame')
                add('Window rail', (x, .104, 2.26), (w-.14, .092, .046), 'frame')
            if hero:
                add('Safety band', (x, .142, .93), (w-.14, .003, .038), 'stripe')
        for level in range(spec.stories-1):
            bottom = 3.6+level*h
            z = bottom + .53*h
            pane_w, pane_h = w*.66, h*.5
            # Four strips surround a recessed aperture, not glass pasted over a wall.
            for side in (-1, 1):
                add('Bay pier', (x+side*(w+pane_w)/4, .15, z), ((w-pane_w)/2, .3, pane_h), 'stucco')
            add('Apron', (x, .15, bottom+.14*h), (w, .3, .28*h), 'stucco')
            add('Lintel', (x, .15, bottom+.89*h), (w, .3, .22*h), 'stucco')
            pane = add('Upper window', (x, .196, z), (pane_w, .02, pane_h), 'night')
            windows.append(pane.bounds)
            if near:
                add('Sill', (x, .04, z-pane_h/2+.036), (pane_w+.08, .34, .072), 'concrete')
                add('Window frame', (x, .155, z), (.056, .068, pane_h), 'frame')
                if (i+level) % 2 == 0:
                    ax, az = x+.12*w, bottom+.145*h
                    add('AC unit', (ax, -.19, az), (.86, .38, .52), 'plaster')
                    if hero:
                        add('Condenser', (ax-.11, -.39, az), (.428, .428, .018), 'frame',
                            'cylinder', (pi/2, 0., 0.))
                        for j in range(8):
                            add('AC grille', (ax-.11, -.405, az+(j-3.5)*.049), (.44, .012, .012), 'metal')
            if hero:
                for side in (-1, 1):
                    add('Window frame', (x+side*(pane_w/2-.028), .155, z),
                        (.056, .068, pane_h), 'frame')
                add('Transom', (x, .155, z+pane_h*.22), (pane_w, .068, .05), 'frame')

    for i in range(spec.bays+1):
        add('Store pier', (i*w-width/2, .08, 1.32), (.15, .22, 2.64), 'frame')
    for level in range(spec.stories):
        add('Concrete ledge', (0, -.055, 3.6+level*h), (width+.22, .46, .125), 'concrete')
    add('Awning', (0, -.433, 2.687), (width+.1, .96, .065), 'stripe', rotation=(.12, 0., 0.))
    add('Drip lip', (0, -.907, 2.57), (width+.1, .045, .14), 'frame')
    if near:
        for side in (-1, 1):
            add('Downpipe', (side*(width/2+.125), -.17, roof/2), (.104, .104, roof-.06),
                'metal', 'cylinder')
        # Clock-face roundel and a seven-segment "24" on the fascia.
        add('Roundel', (-.6, -.083, 3.187), (.38, .38, .03), 'vermilion', 'cylinder', (pi/2, 0., 0.))
        for x, segments in ((-.096, 'abdeg'), (.25, 'bcfg')):
            for key, dx, dz in zip('abcdefg', (0,1,1,0,-1,-1,0), (2,1,-1,-2,-1,1,0)):
                if key in segments:
                    size = (.204, .02, .038) if dx == 0 else (.04, .02, .154)
                    add('Clock sign', (x+dx*.105, -.083, 3.19+dz*.087), size, 'frame')

    street_w = width+3
    add('Wet walk', (0, -1.7, -.007), (street_w, 3.4, .014), 'asphalt', 'pavement' if near else 'box')
    add('Curb', (0, -3.49, -.076), (street_w, .18, .152), 'concrete')
    add('Road', (0, -5.58, -.225), (street_w, 4., .15), 'road')
    pole = (-width/2+.21, -3.085)
    add('Utility pole', (*pole, 3.8), (.215, .215, 7.6), 'concrete', 'cylinder')
    if near:
        for z in (.49, .68, .87, 1.06, 4.8, 5.45):
            add('Pole band', (*pole, z), (.226, .226, .083), 'ochre' if z < 2 else 'metal', 'cylinder')
        add('Crossarm', (*pole, 6.25), (1.86, .14, .15), 'frame')
        add('Storm grate', (.23*width, -3.79, -.147), (.61, .39, .009), 'frame')
        if hero:
            for i in range(10):
                add('Grate bar', (.23*width+(i-4.5)*.057, -3.79, -.14), (.022, .38, .008), 'metal')
    # A sightline to the facade centre hits a pier or a mullion. Use a clear
    # part of the left display pane (the sliding pane for a single bay).
    plane = Plane(world(-door+.22*w if spec.bays > 1 else 0, .144, 1.45))
    doorway = world(door, .144, 1.31)
    anchors = dict(doorway=doorway, glass=plane.point, handle=world(door-.455, .066, 1.06),
                   threshold=world(door, -.375, .02), eye=world(door, -.375, 1.64),
                   sign=world(.62, -.061, 3.145), pole=world(*pole, 1.6),
                   curb=world(0, -3.49, 0), puddle=world(-.0625*street_w, -2.091, -.014 if near else 0.),
                   shelf=world(-door, .52 if spec.bays > 1 else 3.1, .48))
    return FacadeLayout(spec, tuple(parts), tuple(bays), tuple(windows), plane, doorway, anchors)


# Base colour (scene-linear), roughness, emission strength, metalness.
_FINISH = {
    'frame': ((.04, .065, .072), .29, 0, .58), 'metal': ((.44, .49, .51), .28, 0, .8),
    'tile': ((.42, .4, .33), .32, 0, 0), 'plaster': ((.62, .53, .41), .64, 0, 0),
    'concrete': ((.26, .3, .31), .68, 0, 0), 'night': ((.015, .042, .062), .17, 0, .4),
    'lightbox': ((1., .46, .12), .38, 2.3, 0), 'stripe': ((.012, .29, .245), .36, .08, .3),
    'vermilion': ((.86, .084, .022), .35, .2, .1), 'ochre': ((.93, .46, .045), .44, 0, .2),
    'road': ((.056, .073, .088), .25, 0, 0), 'tea': ((.16, .39, .108), .24, 0, .12),
    'soda': ((.04, .29, .45), .24, 0, .36), 'rice': ((.92, .78, .6), .33, 0, 0),
}


def _finish(name, spec):
    import bpy
    if __package__:
        from . import dressing
    else:
        import dressing
    if name == 'asphalt':
        return dressing.wet_asphalt_puddle(spec.origin[2])
    if name == 'glass':
        return dressing.steamed_rain_glass()
    if name == 'stucco':
        return dressing.aged_stucco_grime(spec.origin[2], spec.story_height)
    color, roughness, power, metal = _FINISH[name]
    mat = bpy.data.materials.new("SL / "+name)
    inputs = mat.node_tree.nodes['Principled BSDF'].inputs
    for socket, value in (('Base Color', (*color, 1.)), ('Roughness', roughness), ('Metallic', metal),
                          ('Emission Color', (*color, 1.)), ('Emission Strength', power)):
        inputs[socket].default_value = value
    return mat


def build_facade_blender(layout, collection=None, *, dressing=(), materials=None):
    """Link objects into a new or supplied collection. Share prototypes within this build.

    Pass extra Instance objects (shelves, stock, curb props) in dressing.
    Optional materials maps finish names to shot overrides, without modifying them.
    """
    import bpy
    if isinstance(layout, BuildingSpec):
        layout = generate_facade_layout(layout)
    if collection is None:
        collection = bpy.data.collections.new("SL / Street")
        bpy.context.scene.collection.children.link(collection)
    meshes, finishes = {}, dict(materials or {})
    for piece in (*layout.instances, *dressing):
        shape = piece.shape
        if shape not in meshes:
            verts, faces, slots = _geometry(shape)
            mesh = meshes[shape] = bpy.data.meshes.new("SL / "+shape)
            mesh.from_pydata(verts, [], faces)
            for _ in range(max(slots)+1):
                mesh.materials.append(None)
            for poly, slot in zip(mesh.polygons, slots):
                poly.material_index = slot
                poly.use_smooth = shape == 'pavement' or (shape in ('cylinder', 'bottle', 'can')
                                                         and len(poly.vertices) == 4)
            mesh.update()
        obj = bpy.data.objects.new(piece.name, meshes[shape])
        collection.objects.link(obj)
        obj.location, obj.scale, obj.rotation_euler = piece.center, piece.size, piece.rotation
        trim = 'metal' if shape == 'can' else 'rice'
        for slot, name in zip(obj.material_slots, (piece.material, trim)):
            if name not in finishes:
                finishes[name] = _finish(name, layout.spec)
            slot.link = 'OBJECT'
            slot.material = finishes[name]
    return collection
