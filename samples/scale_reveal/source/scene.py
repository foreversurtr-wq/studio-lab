"""The meridian gate. Metres, Z up, facing -Y. CPU checks need no Blender."""
import argparse
from dataclasses import replace
import json
from math import acos, cos, degrees, dist, pi, sin
from pathlib import Path
from random import Random
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
WORK = ROOT / '.work/scale_reveal'
sys.path.insert(0, str(ROOT / 'collections'))

from animation.motion import seek_error
from art import architecture as arch, dressing
from camera import moves
from directing import techniques

CAMERAS = dict(Cam_LowPullback='low_pullback_tilt', Cam_PolePass='foreground_pole_pass',
               Cam_BayAscend='window_bay_ascend')
FRAMES, FPS, RES = 72, 24, (1280, 720)
SMOKE = (0, 24, 48, 71)
STORY, BASE, HEIGHT, WIDTH = 4., 15., 64., 32.
SPAN = range(FRAMES)
NEAR_POST = (-1.85, -8.8, 0.)


def recipes():
    # 55 mm crops the reference at the prescribed three-metre starting radius.
    return {name: techniques.instantiate_technique(
        'scale_reveal_architecture', variant=variant, frames=FRAMES, fps=FPS, res=RES,
        hero_height_m=HEIGHT, hero_width_m=WIDTH, base_z=BASE, human_height_m=1.75,
        start_lens_mm=22.5) for name, variant in CAMERAS.items()}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def landmarks(r):
    s = r.staging
    x, y, z = s['facade_base']
    points = [*r.metrics['corners'], (x, y, z), (x, y, z+HEIGHT)]
    for mark in ('human_feet', 'balcony_feet'):
        x, y, z = s[mark]
        points.extend(((x, y, z), (x, y, z+s['human_height_m'])))
    if 'pole' in s:
        points.extend((*p[:2], 1.6) for p in (s['pole']['foot'], NEAR_POST))
    if 'bay' in s:
        points.append((1.2, s['bay']['sill'][1], 2.))
    return points


def coverage(base, roof):
    """Clip in top-origin image space. The roof can initially be behind the lens."""
    bottom = min(RES[1], max(0., base[1]))
    top = max(0., roof[1]) if roof[2] > 0 else 0.
    return max(0., bottom-top) / RES[1]


def test(rigs):
    stats = {}
    for name, r in rigs.items():
        require(r.passed and len(r.keys) == FRAMES, (name, r.failures))
        require(r.metrics['reference_frames'][0] == 0, name+' opening crop')

        def pose(f):
            eye, aim, lens, roll = r.move(f)
            return *eye, *aim, lens, roll

        drift = seek_error(pose, SPAN)
        require(drift == 0, name+' seek')
        base, roof = landmarks(r)[4:6]
        for f, k in enumerate(r.keys):
            a, b = dist(k.eye, base), dist(k.eye, roof)
            angle = degrees(acos((a*a+b*b-HEIGHT**2)/(2*a*b)))
            v = coverage(r.framing['base'][f], r.framing['roof'][f])
            require(abs(angle-r.metrics['angular_height_deg'][f]) < 1e-9 and
                    abs(v-r.metrics['vertical_coverage'][f]) < 1e-9, (name, f))
        for label in ('angular_height_deg', 'visible_angle_deg', 'vertical_coverage'):
            row = r.metrics[label]
            require(all(b >= a and (b == 0 or b > a) for a, b in zip(row, row[1:])),
                    (name, label))
        if 'pole' in r.staging:
            # The second post passes the actor, then clears the centre before the tilt.
            covered = []
            tx, ty, _ = r.staging['human_feet']
            for key in r.keys:
                require(dist(key.eye[:2], NEAR_POST[:2]) > .16, 'Camera hits gate post')
                ex, ey, _ = key.eye
                vx, vy = tx-ex, ty-ey
                u = ((NEAR_POST[0]-ex)*vx + (NEAR_POST[1]-ey)*vy)/(vx*vx+vy*vy)
                if 0 < u < 1 and dist((ex+u*vx, ey+u*vy), NEAR_POST[:2]) < r.staging['pole']['radius_m']:
                    covered.append(key.frame)
            dx = [k.optics.project((*NEAR_POST[:2], 1.4), k.world)[0] -
                  r.framing['reference'][k.frame][0] for k in r.keys]
            require(dx[24] > 150 and dx[30] < -30, 'Missed foreground wipe')
            require(covered == [26, 27, 28], ('Pole crossing', covered))
        stats[name] = dict(seek_drift=drift, timeline=r.timeline,
                           full_reference_frames=len(r.metrics['reference_frames']),
                           samples={f: [r.metrics[label][f] for label in
                                        ('angular_height_deg', 'vertical_coverage')] for f in SMOKE})
    return stats


def verify_blender(rigs):
    """Run against the reopened file, independently of which scene is active."""
    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    results = test(rigs)
    w, h = RES
    for name, r in rigs.items():
        s = bpy.data.scenes[r.staging['variant']]
        bpy.context.window.scene = s  # Evaluate the active graph, including lens and focus.
        cam = s.camera
        require(cam.name == name and (s.frame_start, s.frame_end) == (0, FRAMES-1)
                and (s.render.resolution_x, s.render.resolution_y) == RES
                and s.render.resolution_percentage == 100 and s.render.fps == FPS
                and s.render.fps_base == 1 and s.render.engine == 'CYCLES'
                and s.cycles.samples == 24 and not s.cycles.use_adaptive_sampling, name)
        for owner in (cam, cam.data):
            ad = owner.animation_data
            curves = ad.action.layers[0].strips[0].channelbag(ad.action_slot).fcurves
            require(all(len(c.keyframe_points) == FRAMES and
                        all(p.interpolation == 'LINEAR' for p in c.keyframe_points)
                        for c in curves), name+' keys')

        def state(f):
            s.frame_set(f)
            return (*(v for row in cam.matrix_world for v in row),
                    cam.data.lens, cam.data.dof.focus_distance)

        def view(p):
            v = world_to_camera_view(s, cam, Vector(p))
            return w*v.x, h*(1-v.y), v.z

        drift = seek_error(state, SPAN)
        peak, count, visible = 0., 0, []
        marks = landmarks(r)
        for k in r.keys:
            state(k.frame)
            require(dist(cam.location, k.eye) < 4e-6 and abs(cam.data.lens-k.optics.lens) < 4e-6
                    and abs(cam.data.dof.focus_distance-k.focus) < 6e-6, (name, k.frame))
            for p in (k.aim, *marks):
                x, y, z = k.optics.project(p, k.world)
                if z > 0 and 0 <= x <= w and 0 <= y <= h:
                    peak = max(peak, dist((x, y), view(p)[:2]))
                    count += 1
            visible.append(coverage(view(marks[4]), view(marks[5])))
        crop_error = h*max(abs(a-b) for a, b in zip(visible, r.metrics['vertical_coverage']))
        require(drift == 0 and count > 2*FRAMES and max(peak, crop_error) < .05
                and all(b >= a and (b == 0 or b > a) for a, b in zip(visible, visible[1:])),
                (name, drift, count, peak, crop_error))
        results[name].update(baked_seek_drift=drift, projections=count, max_error_px=peak,
                             max_coverage_error_px=crop_error, baked_vertical_coverage=visible,
                             angular_height_deg=r.metrics['angular_height_deg'])
        s.frame_set(0)
    return results


def tower():
    """The street kit starts its upper floors at 3.6 m. Keep its true pier reveals."""
    spec = arch.BuildingSpec(bays=8, stories=17, bay_width=4., story_height=STORY,
                             origin=(0, 0, BASE-3.6), lod='bg')
    kit = arch.generate_facade_layout(spec)
    parts = [replace(p, material='basalt' if p.name != 'Upper window' else 'glass')
             for p in kit.instances if p.name in ('Bay pier', 'Apron', 'Lintel', 'Upper window')]
    rng = Random(587)
    add = lambda *args: parts.append(arch.Instance(*args))
    for i, pane in enumerate(kit.window_bounds):
        x, _, z = ((a+b)/2 for a, b in zip(pane.lo, pane.hi))
        side = -1 if x < 0 else 1
        # A recessed slot per storey. Irregular occupancy inside the same structural grid.
        add('Cutwater', (x, -.06, z-1.05), (2.85, .42, .105), 'zinc')
        add('Recess', (x+.62*side, .065, z), (1.44, .17, 2.), 'slate')
        add('Bronze jamb', (x-1.06*side, .075, z), (.12, .19, 2.), 'bronze')
        lit = rng.choices(('ember', 'office', 'sleep'), (2, 4, 3))[0]
        if i < 16:
            lit = 'office' if i % 4 else 'ember'
        add('Slit', (x-.53*side, .172, z), (.39, .018, 1.87), lit)
        add('Blind', (x-.53*side, .142, z+.88), (.405, .018, rng.uniform(.14, .63)), 'zinc')
        add('Side light', (x-.84*side, .17, z), (.063, .028, 1.85), 'sleep' if lit == 'sleep' else 'office')
        add('Transom', (x-.53*side, .122, z+.47), (.58, .05, .069), 'zinc')
    for side in (-1, 1):
        for lane in range(4):
            x = side*(lane*4+.35)
            add('Flute', (x, -.37, 47), (.52, .84, HEIGHT), 'slate')
            add('Polished arris', (x-.235*side, -.818, 47), (.055, .08, HEIGHT), 'bronze')
            add('Companion', (x+.4*side, -.18, 46.7), (.14, .47, 63.4), 'basalt')
        # Projecting shoulders terminate below the crown.
        for x, top, depth in ((15.2, 69, 2.4), (14.8, 74, 1.4), (11.6, 77, .84)):
            add('Buttress', (x*side, -.45*depth, (BASE+top)/2), (1.2, depth, top-BASE), 'slate')
            add('Fin edge', ((x-.49)*side, -.96*depth, (BASE+top)/2), (.084, .1, top-BASE), 'bronze')
        add('Return', (side*15.8, 6.2, 47), (.4, 12, 64), 'basalt')
        add('Crown vane', (side*3.75, -.52, 71), (.39, 1.2, 16), 'bronze')
        for j in range(3):
            add('Stepped cornice', (side*(8+j*1.9), -.95, 77.85-.67*j),
                (3.81, 1.96, .66), 'slate')
            add('Eave bead', (side*(8+j*1.9), -1.96, 77.54-.67*j),
                (3.82, .14, .082), 'office')
        for bay in range(1, 4):
            for level in range(16):
                x = side*(4*bay+.35)
                add('Flute band', (x, -.81, BASE+level*STORY+.58), (.61, .21, .17), 'bronze')
                add('Drain channel', (x, -.81, BASE+level*STORY+2.4), (.22, .035, 3.18), 'zinc')
    for z in (31, 47, 63, 78.55):
        add('Shadow course', (0, -.18, z), (32, .54, .36), 'zinc')
        add('Drip edge', (0, -.52, z+.15), (32, .27, .055), 'bronze')
    add('Core', (0, 6.4, 47), (31.98, 12, HEIGHT), 'basalt')
    add('Meridian', (0, -.9, 42), (.083, .08, 53), 'office')
    add('Crown dial', (0, -1., 71), (5.9, 5.9, .54), 'zinc', 'cylinder', (pi/2, 0, 0))
    layout = replace(kit, instances=tuple(parts))
    bounds = layout.bounds
    require(len(layout.window_bounds) == 128 and bounds.lo[2] == BASE
            and bounds.hi[2] == BASE+HEIGHT and bounds.hi[0]-bounds.lo[0] == WIDTH,
            ('Bay grid', bounds))
    return layout


def stone_material(name, tint, rough=.38, metal=0., glow=0., streak=False):
    import bpy
    mat = bpy.data.materials.new(name)
    tree = mat.node_tree
    p = tree.nodes['Principled BSDF']
    mat.diffuse_color = (*tint, 1.)
    for k, value in [('Base Color', (*tint, 1.)), ('Roughness', rough), ('Metallic', metal),
                     ('Emission Color', (*tint, 1.)), ('Emission Strength', glow)]:
        p.inputs[k].default_value = value
    if glow:
        mat.cycles.emission_sampling = 'NONE'
    if streak:
        # Rain runoff follows the building's world Z, even across instanced ledges.
        pos = tree.nodes.new('ShaderNodeNewGeometry')
        scale = tree.nodes.new('ShaderNodeVectorMath')
        scale.operation = 'MULTIPLY'
        scale.inputs[1].default_value = (4.7, 4.7, .24)
        tex = tree.nodes.new('ShaderNodeTexNoise')
        tex.inputs['Scale'].default_value = 2.4
        tex.inputs['Detail'].default_value = 4.
        ramp = tree.nodes.new('ShaderNodeValToRGB')
        for e, stop, intensity in zip(ramp.color_ramp.elements, (.29, .7), (.27, 1.6)):
            e.position, e.color = stop, (*[c*intensity for c in tint], 1.)
        bump = tree.nodes.new('ShaderNodeBump')
        bump.inputs['Distance'].default_value = .006
        bump.inputs['Strength'].default_value = .24
        link = tree.links.new
        link(pos.outputs['Position'], scale.inputs[0])
        link(scale.outputs[0], tex.inputs['Vector'])
        link(tex.outputs[0], ramp.inputs[0])
        link(ramp.outputs[0], p.inputs['Base Color'])
        link(tex.outputs[0], bump.inputs['Height'])
        link(bump.outputs[0], p.inputs['Normal'])
        for i, n in enumerate((pos, scale, tex, ramp, bump)):
            n.location = (-1170+220*i, 250 if n == ramp else -125)
    return mat


def palette():
    wet = dressing.wet_asphalt_puddle(grade_z=0.)
    controls = wet.node_tree.nodes['Controls'].inputs
    controls['Waterline'].default_value = .003
    controls['Ripple height'].default_value = .00048
    return dict(
        wet=wet, basalt=stone_material('Rain / basalt', (.095, .124, .148), .39, streak=True),
        slate=stone_material('Rain / blue slate', (.046, .073, .086), .33, .15, streak=True),
        glass=stone_material('Night glass', (.013, .039, .054), .16, .51),
        zinc=stone_material('Wet iron', (.024, .033, .039), .235, .66, streak=True),
        bronze=stone_material('Old bronze', (.46, .235, .086), .28, .76, streak=True),
        cloth=stone_material('Waxed coat', (.012, .018, .023), .48),
        scarf=stone_material('Cinnabar', (.32, .027, .008), .57),
        leather=stone_material('Leather', (.021, .011, .009), .41),
        office=stone_material('Honey glass', (1., .37, .084), glow=1.65),
        ember=stone_material('Brass lantern', (1., .315, .05), glow=5.8),
        hot=stone_material('Mantle', (1., .49, .112), glow=15.),
        sleep=stone_material('Shade', (.57, .24, .087), glow=.3),
        far=stone_material('Far bank', (.155, .28, .425), glow=.22),
        mid=stone_material('Near bank', (.073, .147, .237), glow=.12))


def tube(col, name, mat, points, radius, loop=False):
    import bpy
    data = bpy.data.curves.new(name, 'CURVE')
    data.dimensions, data.bevel_depth, data.bevel_resolution = '3D', radius, 2
    spline = data.splines.new('POLY')
    spline.points.add(len(points)-1)
    for p, xyz in zip(spline.points, points):
        p.co = (*xyz, 1)
    spline.use_cyclic_u = loop
    data.materials.append(mat)
    col.objects.link(bpy.data.objects.new(name, data))


def dial(col, mats, center, radius):
    x, y, z = center
    for r, weight, mat in ((1., .056, 'bronze'), (.905, .027, 'ember'), (.78, .016, 'bronze')):
        pts = [(x+radius*r*cos(i*pi/48), y, z+radius*r*sin(i*pi/48)) for i in range(96)]
        tube(col, 'Solar ring', mats[mat], pts, weight*radius, True)
    for i in range(12):
        a = i*pi/6
        pts = [(x+radius*r*cos(a), y, z+radius*r*sin(a)) for r in (.63, .77)]
        tube(col, 'Hour', mats['office'], pts, radius*.013)
    tube(col, 'Gnomon', mats['ember'], [(x, y, z-radius*1.16), (x, y, z+radius*1.16)], .025*radius)


def light(col, name, loc, watts, size, color, target=None, *, kind='POINT', kelvin=2700):
    import bpy
    from mathutils import Vector
    data = bpy.data.lights.new(name, kind)
    data.energy, data.color = watts, color
    data.use_temperature, data.temperature = True, kelvin
    if kind == 'AREA':
        data.shape, data.size = 'DISK', size
    elif kind == 'SUN':
        data.angle = size
    else:
        data.shadow_soft_size = size
    obj = bpy.data.objects.new(name, data)
    obj.location = loc
    if target:
        obj.rotation_euler = (Vector(target)-Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
    col.objects.link(obj)
    return data


def keeper(col, mats, foot, parts):
    """A hooded lamplighter, seen from behind. All profiles are local to the boot mark."""
    import bpy
    x, y, z = foot

    def at(dx, dy, dz):
        return x+dx, y+dy, z+dz

    def loft(name, mat, rows, folds=0.):
        n = 40
        vertices, faces = [], []
        for j, (dx, dy, h, rx, ry) in enumerate(rows):
            for i in range(n):
                a = i*2*pi/n
                rho = 1 + folds*(sin(8*a+.7*h)+.5*sin(13*a-2*h))
                vertices.append(at(dx+rx*rho*cos(a), dy+ry*rho*sin(a), h))
                if j:
                    u, v = (j-1)*n+i, (j-1)*n+(i+1) % n
                    faces.append((u, v, v+n, u+n))
        faces += [tuple(reversed(range(n))), tuple(range(len(vertices)-n, len(vertices)))]
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(vertices, [], faces)
        mesh.materials.append(mats[mat])
        for p in mesh.polygons:
            p.use_smooth = len(p.vertices) == 4
        mesh.update()
        col.objects.link(bpy.data.objects.new(name, mesh))

    for side in (-1, 1):
        a, b = side*.133, -.065*side
        loft('Boot', 'leather', [(a-.045, b+.021, h, rx, ry) for h, rx, ry in
                                [(0, .107, .103), (.042, .115, .114), (.08, .108, .105)]] +
             [(a, b, .147, .063, .073), (a, b, .285, .077, .083), (a, b, .30, .079, .088)])
        loft('Trouser', 'cloth', [(a, b, .23, .068, .07), (a, b, .33, .076, .073),
                                   (side*.12, b+.03, .5, .086, .083),
                                   (side*.085, 0, .92, .097, .104)], .045)
    loft('Oilskin', 'cloth', [(.062, -.055, .47, .286, .201), (.04, -.042, .55, .27, .18),
                               (.012, -.022, .85, .211, .145), (0, 0, 1.02, .168, .117),
                               (-.008, 0, 1.29, .187, .131), (0, 0, 1.38, .208, .125),
                               (0, 0, 1.43, .174, .10), (-.015, 0, 1.48, .087, .085)], .061)
    loft('Right sleeve', 'cloth', [(.27, -.047, .89, .056, .062), (.249, -.068, 1.13, .077, .077),
                                    (.182, 0, 1.36, .077, .089), (.15, .01, 1.42, .05, .067)], .047)
    loft('Gauntlet', 'leather', [(.27, -.04, .786, .026, .03), (.27, -.04, .824, .042, .057),
                                 (.267, -.045, .93, .046, .044)])
    loft('Left sleeve', 'cloth', [(-.246, -.028, 1.08, .044, .05), (-.235, -.028, 1.13, .083, .081),
                                   (-.18, 0, 1.37, .08, .086), (-.147, 0, 1.42, .053, .066)], .052)
    loft('Raised cuff', 'cloth', [(-.24, -.03, 1.093, .054, .052), (-.285, 0, 1.162, .107, .078),
                                   (-.382, .027, 1.241, .079, .073), (-.41, .03, 1.278, .057, .055)], .05)
    loft('Glove', 'leather', [(-.431, .03, 1.232, .052, .047), (-.458, .035, 1.285, .061, .047),
                               (-.47, .04, 1.339, .035, .032)])
    loft('Capelet', 'cloth', [(.016, -.018, 1.27, .276, .169), (0, 0, 1.4, .233, .149),
                               (-.02, 0, 1.48, .128, .12)], .056)
    loft('Hood', 'cloth', [(-.015, .005, 1.436, .097, .091), (-.04, 0, 1.52, .123, .127),
                            (-.038, 0, 1.61, .133, .132), (-.053, .012, 1.704, .126, .109),
                            (-.047, .015, 1.743, .069, .067), (-.04, .015, 1.75, .031, .03)], .025)
    loft('Collar', 'scarf', [(-.01, 0, 1.39, .148, .14), (-.013, 0, 1.425, .164, .153),
                              (-.023, 0, 1.48, .147, .142), (-.02, 0, 1.5, .115, .124)], .04)
    verts, quads = [], []
    for i in range(37):
        u = i/36
        for j in range(4):
            v = j/3
            verts.append(at(.061+.53*u-v*.018, -.114+.064*sin(u*6)+.024*v,
                            1.477-.115*u-.041*sin(u*7+v*.5)-v*(.091-.034*u)))
            if i*j:
                a = i*4+j
                quads.append((a-5, a-1, a, a-4))
    silk = bpy.data.meshes.new('Windblown ribbon')
    silk.from_pydata(verts, [], quads)
    silk.materials.append(mats['scarf'])
    silk.update()
    col.objects.link(bpy.data.objects.new('Silk', silk))
    tube(col, 'Selvedge', mats['bronze'], verts[3::4], .0024)
    tube(col, 'Baldric', mats['leather'], [at(-.16, -.136, 1.395), at(-.08, -.17, 1.275),
                                           at(.133, -.119, 1.032)], .02)
    # Hanging oil lamp with openwork ribs, bail, vent and glowing inner envelope.
    def lamp(h, dia, thick, mat):
        parts.append(arch.Instance('Hand lamp', at(-.47, .035, h), (dia, dia, thick), mat, 'cylinder'))
    for row in ((.883, .185, .035, 'bronze'), (.911, .157, .023, 'zinc'), (1., .133, .163, 'hot'),
                (1.09, .181, .026, 'bronze'), (1.126, .101, .05, 'zinc'), (1.16, .119, .018, 'bronze')):
        lamp(*row)
    tube(col, 'Bail', mats['bronze'], [at(-.47+.103*cos(i*pi/18), .035, 1.1+.202*sin(i*pi/18))
                                      for i in range(19)], .006)
    for i in range(5):
        tube(col, 'Rib', mats['zinc'],
             [at(-.47+.077*cos(i*2*pi/5), .035+.077*sin(i*2*pi/5), h) for h in (.9, 1.1)], .005)


def court(col, mats, stage):
    parts = []
    add = lambda *args: parts.append(arch.Instance(*args))
    sodium = (1., .89, .79)  # glass tint over the lamp's native 2700 K setting
    keeper(col, mats, stage['human_feet'], parts)
    bx, _, bz = stage['balcony_feet']
    keeper(col, mats, (bx, -.85, bz), parts)  # stand outboard of the masonry
    light(col, 'Wick', (.43, -.656, 1.), 5., .102, (1., .69, .46))
    light(col, 'Gantry wick', (-3.67, -.96, 16.), 16., .15, sodium)
    light(col, 'Rain rim', (1.82, .36, 2.68), 153., 1.54, (.42, .72, 1.),
          (.88, -.6, 1.14), kind='AREA', kelvin=6500)
    # Recess the entry behind the facade plane. Wet joints lead into a flight of stairs.
    add('Subgrade', (0, -5, -.14), (120, 76, .21), 'slate')
    for ix in range(-9, 10):
        for j in range(-11, 5):
            add('Flagstone', (ix*1.24, .84*j, -.042), (1.226, .828, .084), 'wet')
    for i in range(8):
        add('Riser', (0, 1.09+i*.37, (i+1)*.084), (8.75, .39, (i+1)*.168), 'basalt')
        add('Step bead', (0, .89+i*.37, (i+1)*.168-.015), (8.72, .027, .021), 'bronze')
    add('Landing', (0, 6.41, .66), (12, 5.1, 1.35), 'wet')
    add('Threshold', (0, 8.1, 7.5), (13, .5, 15), 'glass')
    add('Umbra', (0, 7.8, 5.66), (5.94, .3, 9.5), 'zinc')
    for i in range(-14, 15):
        add('Door reed', (.194*i, 7.59, 5.51), (.039, .17, 8.23), 'bronze' if i%3 == 0 else 'zinc')
    add('Daybreak', (0, 7.53, 5.6), (.08, .05, 8.57), 'hot')
    dial(col, mats, (0, 7.4, 3.57), 1.34)
    dial(col, mats, (0, -1.35, 71), 2.72)
    add('Podium vault', (0, 5., 13.), (32., 9.98, 4.), 'basalt')
    add('Gallery floor', (0, -.61, 14.81), (32, 1.29, .38), 'slate')
    add('Gallery underlight', (0, -.98, 14.59), (30., .23, .06), 'office')
    for sign in (-1, 1):
        add('Door light', (sign*3, 7.53, 5.39), (.115, .095, 8.25), 'ember')
        add('Raised wing', (sign*10.24, 4.91, 5.71), (11.48, 9.75, 11.42), 'slate')
        for k in range(5):
            x = sign*(4.67+2.63*k)
            add('Propylon', (x, -.52, 7.18), (1.28, 1.53, 14.36), 'basalt')
            add('Propylon foot', (x, -.62, .455), (1.67, 1.74, .91), 'zinc')
            add('Pilaster trim', (x, -1.33, 6.82), (.077, .14, 11.31), 'bronze')
            add('Fanlight', (x-.81*sign, -.08, 6.08), (.16, .23, 8.97), 'office')
            light(col, 'Wash', (x, -1.88, 1.13), 31., .35, sodium)
        for i in range(4):
            x, y = sign*(1.85+i*.56), .33+i*1.57
            bottom = (0., .5, 1.18, 1.34)[i]
            for h, w, depth, mat in [(.11, .41, .22, 'slate'), (.245, .35, .053, 'bronze'),
                                      (.464, .265, .388, 'ember'), (.69, .38, .076, 'zinc'),
                                      (.746, .244, .04, 'bronze')]:
                add('Path lantern', (x, y, bottom+h), (w, w, depth), mat)
            for side in (-1, 1):
                add('Lamp frame', (x+side*.124, y-.137, bottom+.462), (.027, .02, .414), 'zinc')
            light(col, 'Sodium 2700 K', (x, y-.19, bottom+.47), 21., .23, sodium)
        for i in range(6):
            x, y = sign*(3.38+i*.21), 1.5+i*1.022
            add('Folded entry jamb', (x, y, 5.56), (.47, .65, 11.12), 'basalt')
            add('Copper return', (x-sign*.24, y, 5.56), (.06, .53, 11.1), 'bronze')
        for j in range(4):
            add('Causeway rail', (sign*3.6, -3.-j*4, .19), (.39, 3.98, .38), 'slate')
            add('Run light', (sign*3.6, -3.-j*4, .381), (.048, 3.8, .022), 'office')
        light(col, 'Portico', (sign*2.7, 5.33, 4.), 109., 2., sodium,
              (sign*3, 7.5, 4.), kind='AREA')
        light(col, 'Uplight', (sign*8.1, -3.5, 15.7), 610., 3.43, sodium,
              (sign*8.1, 0., 26.), kind='AREA')
    light(col, 'Cool slot', (0, 3.2, 10.77), 940., 6., (.33, .62, 1.),
          (0, .13, 0), kind='AREA', kelvin=6500)
    # Layered riverside city. Distant silhouettes never close the gap around the crown.
    rng = Random(69)
    for side in (-1, 1):
        for i in range(17):
            x = side*(24+i*4.2+rng.uniform(-1.8, 1.8))
            width, height = rng.uniform(5, 11), rng.uniform(18, 54)
            y = rng.uniform(24, 64)
            mat = 'mid' if y < 40 else 'far'
            add('River bank', (x, y, height/2), (width, 10., height), mat)
            add('Stack', (x, y, height), (width*.55, 6., 3.8), mat)
            add('Aerial', (x+1, y, height+3), (.105, .1, 7), mat)
            for j in range(6):
                add('Distant lights', (x+rng.uniform(-2, 2), y-5.1, rng.uniform(5, height-1)),
                    (rng.uniform(.25, 1.4), .08, .21), 'office')
        for j in range(3):
            tube(col, 'Slack wire', mats['zinc'],
                 [(side*(13+i*1.3), 2+i*.23, 23+1.2*j-.63*i+.035*i*i) for i in range(28)], .028)
    return parts


def sky(col, mats):
    import bpy
    world = bpy.data.worlds.new('Blue hour')
    tree = world.node_tree
    bg = tree.nodes['Background']
    bg.inputs['Strength'].default_value = .32
    coord = tree.nodes.new('ShaderNodeTexCoord')
    split = tree.nodes.new('ShaderNodeSeparateXYZ')
    scale = tree.nodes.new('ShaderNodeVectorMath')
    scale.operation = 'MULTIPLY'
    scale.inputs[1].default_value = (1., 1., 3.2)
    cloud = tree.nodes.new('ShaderNodeTexNoise')
    cloud.inputs['Scale'].default_value = 3.8
    cloud.inputs['Detail'].default_value = 6.
    blend = tree.nodes.new('ShaderNodeMath')
    blend.operation = 'MULTIPLY_ADD'
    blend.inputs[1].default_value = .62
    ramp = tree.nodes.new('ShaderNodeValToRGB')
    # The sky is brighter at the horizon. Remap the cloud-distorted altitude.
    remap = tree.nodes.new('ShaderNodeMapRange')
    remap.inputs['From Min'].default_value = .64
    remap.inputs['From Max'].default_value = 1.34
    ramp.color_ramp.elements[0].color = (.61, .965, 1.37, 1)
    ramp.color_ramp.elements[1].color = (.026, .076, .163, 1)
    ramp.color_ramp.elements.new(.62).color = (.193, .429, .716, 1)
    link = tree.links.new
    link(coord.outputs['Generated'], split.inputs[0])
    link(coord.outputs['Generated'], scale.inputs[0])
    link(scale.outputs[0], cloud.inputs['Vector'])
    link(cloud.outputs[0], blend.inputs[0])
    link(split.outputs[2], blend.inputs[2])
    link(blend.outputs[0], remap.inputs[0])
    link(remap.outputs[0], ramp.inputs[0])
    link(ramp.outputs[0], bg.inputs['Color'])
    for i, n in enumerate((coord, split, scale, cloud, blend, remap, ramp)):
        n.location = (-1660+220*i, 240 if n == split else -120)
    # A bounded homogeneous layer leaves the keeper and all paving out of the fog.
    mist = mats['mist'] = bpy.data.materials.new('Rain haze above 8 m')
    tree = mist.node_tree
    tree.nodes.clear()
    co = tree.nodes.new('ShaderNodeVolumeCoefficients')
    co.inputs['Scatter Coefficients'].default_value = (.0011, .0017, .0022)
    co.inputs['Absorption Coefficients'].default_value = (.0006, .0004, .00024)
    co.inputs['Anisotropy'].default_value = .44
    out = tree.nodes.new('ShaderNodeOutputMaterial')
    out.location = (310, 0)
    tree.links.new(co.outputs[0], out.inputs['Volume'])
    light(col, 'Skylight / 6500 K', (-54, -19, 88), 1.09, .1, (.54, .76, 1.),
          (0, 0, 40), kind='SUN', kelvin=6500)
    return world


def off_axis(stage):
    """Only the corresponding Blender scene carries each foreground set piece."""
    parts = []
    add = lambda *args: parts.append(arch.Instance(*args))
    if 'pole' in stage:
        p = stage['pole']
        for x, y, _ in (p['foot'], NEAR_POST):
            r, h = p['radius_m'], p['height_m']
            add('Wet stanchion', (x, y, h/2), (2*r, 2*r, h), 'zinc', 'cylinder')
            for z, dia, thick, mat in ((.27, .27, .54, 'slate'), (.58, .235, .078, 'bronze'),
                                       (.78, .15, .028, 'bronze'), (.88, .15, .015, 'bronze'),
                                       (2.7, .19, .11, 'bronze'), (3.15, .197, .57, 'office'),
                                       (3.49, .29, .13, 'zinc')):
                add('Collar', (x, y, z), (dia, dia, thick), mat, 'cylinder')
        for sign in (-1, 1):
            for j in range(3):
                x, y = sign*(6.3+j*4), -15.+j*5.7
                add('Lamp standard', (x, y, 6), (.24, .24, 12.), 'zinc', 'cylinder')
                add('Beacon', (x, y, 11.35), (.36, .36, 1.2), 'ember', 'cylinder')
                add('Cap', (x, y, 12), (.53, .53, .16), 'bronze', 'cylinder')
    if 'bay' in stage:
        b = stage['bay']
        _, y, sill = b['sill']
        add('Entry return', (-.65, y, 2.3), (.072, .17, 4.6), 'zinc')
        add('Entry lintel', (0, y, 4.6), (2.45, .21, .18), 'bronze')
        add('Entry sill', (-.925, y, sill), (.55, .21, .105), 'slate')
        add('Entry pane', (-.925, y+.04, 2.6), (.54, .055, 4.), 'glass')
        for sign in (-1, 1):
            x = sign*b['width_m']/2
            add('Entry mullion', (x, y, 2.3), (.053, .14, 4.6), 'bronze')
            add('Sill', (x+sign*1.2, y, sill), (2.4, .21, .105), 'slate')
            add('Fanlight rail', (x+sign*1.2, y, 4.6), (2.4, .21, .18), 'bronze')
            for j in range(3):
                x, y2 = sign*(3.6+3.4*j), y-4*j
                levels = 3+2*j
                add('Bay plinth', (x+1.2*sign, y2, .28), (2.6, 1., .56), 'zinc')
                add('Canopy', (x+1.2*sign, y2, sill+levels*STORY), (3.1, 1.2, .23), 'bronze')
                for floor in range(levels):
                    z = sill+floor*b['height_m']
                    add('Bay jamb', (x, y2, z+2), (.46, .75, 4.), 'slate')
                    add('Recessed glass', (x+sign*1.2, y2+.19, z+2), (2.4, .11, 3.99), 'glass')
                    add('Mullion', (x+sign*1.45, y2+.11, z+2), (.087, .18, 4.), 'bronze')
                    add('Transom', (x+sign*1.2, y2+.09, z+3), (2.4, .18, .12), 'bronze')
                    add('Sill', (x+1.2*sign, y2, z), (2.4, .82, .21), 'basalt')
                    add('Bay light', (x+sign*.62, y2, z+1.9), (.14, .23, 3.3), 'office')
                    add('Bay return', (x+sign*2.4, y2, z+2), (.41, .51, 4.), 'zinc')
    return parts


def halation(s):
    import bpy
    tree = bpy.data.node_groups.new('Lantern diffusion', 'CompositorNodeTree')
    s.compositing_node_group = tree
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    src = tree.nodes.new('CompositorNodeRLayers')
    src.scene, src.layer = s, s.view_layers[0].name
    glow = tree.nodes.new('CompositorNodeGlare')
    glow.inputs['Type'].default_value = 'Fog Glow'
    glow.inputs['Threshold'].default_value = 1.1
    glow.inputs['Strength'].default_value = .18
    glow.inputs['Size'].default_value = .67
    out = tree.nodes.new('NodeGroupOutput')
    src.location, out.location = (-350, 0), (350, 0)
    tree.links.new(src.outputs['Image'], glow.inputs['Image'])
    tree.links.new(glow.outputs['Image'], out.inputs['Image'])


def build(rigs):
    import bpy
    require(bpy.app.background and not bpy.data.filepath, 'Start with blender -b --factory-startup')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    hall = bpy.data.collections.new('Meridian Gate / shared')
    mats = palette()
    world = sky(hall, mats)
    layout = tower()
    extras = court(hall, mats, next(iter(rigs.values())).staging)
    extras.append(arch.Instance('Blue hour', (0, 18, 52), (204, 128, 88), 'mist'))
    arch.build_facade_blender(layout, hall, dressing=extras, materials=mats)
    for i, (name, r) in enumerate(rigs.items()):
        variant = r.staging['variant']
        s = bpy.context.scene if i == 0 else bpy.data.scenes.new(variant)
        s.name = variant
        s.world = world
        s.collection.children.link(hall)
        local = bpy.data.collections.new(name+' / staging')
        s.collection.children.link(local)
        arch.build_facade_blender(replace(layout, instances=tuple(off_axis(r.staging))),
                                  local, materials=mats)
        cam = bpy.data.objects.new(name, bpy.data.cameras.new(name))
        local.objects.link(cam)
        moves.bake_camera_move(cam, r.move, 0, FRAMES-1, fps=FPS)
        cam.data.clip_start, cam.data.clip_end = .025, 450.
        cam.data.dof.use_dof, cam.data.dof.aperture_fstop = True, 5.6
        s.camera = cam
        s.frame_start, s.frame_end = 0, FRAMES-1
        s.render.engine, s.cycles.device = 'CYCLES', 'GPU'
        s.cycles.samples, s.cycles.use_adaptive_sampling = 24, False
        s.cycles.max_bounces, s.cycles.diffuse_bounces, s.cycles.glossy_bounces = 4, 2, 2
        s.cycles.volume_bounces, s.cycles.volume_biased = 0, False
        s.cycles.use_denoising = True
        s.cycles.sample_clamp_indirect = 6.
        s.render.fps = FPS
        s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage = *RES, 100
        s.render.image_settings.file_format = 'PNG'
        s.render.image_settings.color_mode, s.render.image_settings.color_depth = 'RGB', '8'
        s.render.image_settings.compression = 15
        s.render.filepath = str(WORK / 'manual' / name) + '/'
        s.view_settings.view_transform, s.view_settings.look = 'AgX', 'AgX - Medium High Contrast'
        halation(s)
        s['technique'] = r.tech_id
        s['beats'] = json.dumps(r.timeline)
        s.frame_set(0)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                area.spaces.active.region_3d.view_perspective = 'CAMERA'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true', required=True)
    parser.parse_args()
    tower()
    print(json.dumps(test(recipes()), indent=2, allow_nan=False))
