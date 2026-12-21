"""《荷灯》 · a parametric metalwork and lighting study for Blender 5.2."""
from math import sin, cos, pi, exp, sqrt, atan2, radians
from pathlib import Path
import bpy, bmesh, sys, random
from mathutils import Vector
from mathutils.noise import noise
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'collections/lighting'))
import lightkit as lk

TAU = 2 * pi
rng = random.Random(7821)
NFRAMES = 192
NAMES = ('Dusk', 'Blade', 'Ember', 'Silk', 'Drift', 'Shore')
V = Vector


def col(name):
    c = bpy.data.collections.new(name)
    s.collection.children.link(c)
    return c


def obj(name, data, collection, xyz=(0, 0, 0)):
    ob = bpy.data.objects.new(name, data)
    collection.objects.link(ob)
    ob.location = xyz
    return ob


def mesh(name, pts, faces, mat, collection, smooth=True):
    me = bpy.data.meshes.new(name)
    me.from_pydata(pts, [], faces)
    me.materials.append(mat)
    me.update()
    if smooth:
        me.polygons.foreach_set('use_smooth', [True] * len(faces))
    return obj(name, me, collection)


def spline(name, strokes, radius, mat, collection, cyclic=False, bevel=2):
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    cu.bevel_depth = radius
    cu.bevel_resolution = bevel
    cu.resolution_u = 1
    cu.materials.append(mat)
    for pts in strokes:
        sp = cu.splines.new('POLY')
        sp.points.add(len(pts) - 1)
        sp.points.foreach_set('co', [c for p in pts for c in (*p[:3], 1)])
        if len(pts[0]) == 4:
            sp.points.foreach_set('radius', [p[3] for p in pts])
        sp.use_cyclic_u = cyclic
    return obj(name, cu, collection)


sphere_data = {}


def bead(name, pos, radii, mat, collection, detail=2, group=None):
    k = mat.name, detail
    if k not in sphere_data:
        me = bpy.data.meshes.new('Cast • ' + mat.name)
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=detail, radius=1)
        bm.to_mesh(me)
        bm.free()
        me.materials.append(mat)
        me.polygons.foreach_set('use_smooth', [True] * len(me.polygons))
        sphere_data[k] = me
    ob = obj(name, sphere_data[k], collection, pos)
    ob.scale = (radii,) * 3 if isinstance(radii, (int, float)) else radii
    if group:
        ob.lightgroup = group
        ob.visible_shadow = False
    return ob


def polar(r, a, z):
    return V((r * cos(a), r * sin(a), z))


def turn(name, profile, mat, collection, ribs=0, relief=0):
    pts = []
    faces = []
    n = 192
    for j, (z, r) in enumerate(profile):
        for i in range(n):
            a = TAU * i / n
            pts.append(polar(r + relief * cos(ribs * a), a, z))
            if j:
                p = (j - 1) * n + i
                q = (j - 1) * n + (i + 1) % n
                faces.append((p, q, q + n, p + n))
    return mesh(name, pts, faces, mat, collection)


def ring(name, z, r, th, mat, collection):
    return turn(name, [(z + th * sin(k * TAU / 10), r + th * cos(k * TAU / 10)) for k in range(11)], mat, collection)


def pbr(name, color, metal, rough, coat=0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.diffuse_color = (*color, 1)
    p = m.node_tree.nodes.get('Principled BSDF')
    for key, val in [('Base Color', (*color, 1)), ('Metallic', metal), ('Roughness', rough), ('Coat Weight', coat), ('Coat Roughness', .15)]:
        p.inputs[key].default_value = val
    return m


def metal(name, palette, metallic, rough, pits):
    m = pbr(name, palette[0][1], metallic, rough, .21)
    t = m.node_tree
    add = t.nodes.new
    con = t.links.new
    p = t.nodes.get('Principled BSDF')
    xyz = add('ShaderNodeTexCoord')
    xyz.location = (-1140, 50)
    for i, (sc, det) in enumerate(((5.5, 5.5), (127, 2.8))):
        nn = add('ShaderNodeTexNoise')
        nn.location = (-902, 210 - 405 * i)
        nn.inputs['Scale'].default_value = sc
        nn.inputs['Detail'].default_value = det
        nn.inputs['Roughness'].default_value = .7
        con(xyz.outputs['Object'], nn.inputs['Vector'])
        if i == 0:
            ramp = add('ShaderNodeValToRGB')
            ramp.location = (-530, 255)
            rr = ramp.color_ramp
            rr.elements.remove(rr.elements[1])
            for j, (u, c) in enumerate(palette):
                pt = rr.elements.new(u) if j else rr.elements[0]
                pt.position = u
                pt.color = (*c, 1)
            con(nn.outputs[0], ramp.inputs[0])
            con(ramp.outputs[0], p.inputs['Base Color'])
        else:
            b = add('ShaderNodeBump')
            b.location = (-365, -310)
            b.inputs['Strength'].default_value = pits
            b.inputs['Distance'].default_value = .005
            con(nn.outputs[0], b.inputs['Height'])
            con(b.outputs[0], p.inputs['Normal'])
            r = add('ShaderNodeMapRange')
            r.location = (-683, -84)
            r.inputs[3].default_value = rough - .13
            r.inputs[4].default_value = rough + .15
            con(nn.outputs[0], r.inputs[0])
            con(r.outputs[0], p.inputs['Roughness'])
    return m


def emission(name, rgb, power):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    t = mat.node_tree
    t.nodes.remove(t.nodes.get('Principled BSDF'))
    em = t.nodes.new('ShaderNodeEmission')
    em.inputs[0].default_value = (*rgb, 1)
    em.inputs[1].default_value = power
    t.links.new(em.outputs[0], t.nodes.get('Material Output').inputs[0])
    mat.cycles.emission_sampling = 'NONE'
    return mat, em.inputs[1]


def lamp(name, group, kind, loc, color, power, size, short=None, target=(0, 0, .5)):
    data = bpy.data.lights.new(name, kind)
    ob = obj(name, data, lights, loc)
    data.color = color
    data.energy = power
    ob.lightgroup = group
    if kind == 'AREA':
        data.shape = 'RECTANGLE' if short else 'DISK'
        data.size = size
        if short:
            data.size_y = short
        lk.aim(ob, target)
    else:
        data.shadow_soft_size = size
    return ob


def key(thing, field, frame, value):
    setattr(thing, field, value)
    thing.keyframe_insert(data_path=field, frame=frame)


def smooth(t):
    x = min(1, max(0, t))
    return x * x * (3 - 2 * x)


def init():
    global s, brass, cloisonne, rose, black, old, gold, jade, wax, drop, body, trim, heart, pond, lights, air, stage
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.name = 'LOTUS   /   Night Study'
    print('Cycles', lk.device(s), flush=True)
    s.render.resolution_x = 1920
    s.render.resolution_y = 960
    s.render.resolution_percentage = 100
    s.frame_start = 0
    s.frame_end = NFRAMES - 1
    s.render.fps = 24
    s.render.use_persistent_data = True
    s.render.image_settings.file_format = 'PNG'
    s.render.image_settings.color_mode = 'RGB'
    s.render.image_settings.color_depth = '16'
    s.render.filepath = '//renders/Lotus_'
    s.render.use_motion_blur = True
    s.render.motion_blur_shutter = .36
    s.cycles.samples = 32
    s.cycles.use_adaptive_sampling = True
    s.cycles.adaptive_threshold = .045
    s.cycles.adaptive_min_samples = 5
    s.cycles.max_bounces = 5
    s.cycles.diffuse_bounces = 2
    s.cycles.glossy_bounces = 3
    s.cycles.caustics_reflective = False
    s.cycles.caustics_refractive = False
    s.cycles.blur_glossy = .65
    s.cycles.sample_clamp_indirect = 6
    s.cycles.use_denoising = True
    s.cycles.denoiser = 'OPENIMAGEDENOISE'
    s.cycles.denoising_use_gpu = (s.cycles.device == 'GPU')
    s.cycles.seed = 231
    s.view_settings.view_transform = 'AgX'
    s.view_settings.look = 'AgX - Medium High Contrast'
    s.view_settings.exposure = -.26
    s.world = bpy.data.worlds.new('Cool horizon')
    s.world.use_nodes = True
    sky = s.world.node_tree.nodes.get('Background')
    sky.inputs[0].default_value = (.085, .174, .31, 1)
    sky.inputs[1].default_value = .34
    body = col('10   •   LOTUS  /  cast petals')
    trim = col('11   •   GOLD  /  chased lines')
    heart = col('12   •   HEART  /  light silk')
    pond = col('20   •   WATER  /  ripples')
    stage = col('21   •   MARSH  /  shore')
    air = col('30   •   SPARKS  /  depth')
    lights = col('40   •   LIGHT  /  named passes')
    lk.groups(s.view_layers[0], NAMES)
    s.world.lightgroup = 'Dusk'
    cloisonne = metal('01 • Peacocks · aged copper', [(.25, (.016, .037, .033)), (.41, (.014, .073, .066)),
                      (.54, (.036, .167, .144)), (.62, (.063, .23, .187)), (.72, (.24, .099, .039))], .74, .31, .14)
    brass = metal('02 • Honey bronze', [(.22, (.16, .049, .02)),
                  (.5, (.44, .183, .058)), (.74, (.64, .338, .123))], .86, .27, .115)
    rose = metal('03 • Fired copper', [(.20, (.16, .044, .018)),
                 (.52, (.53, .19, .065)), (.75, (.73, .38, .125))], .78, .32, .09)
    old = metal('04 • Ink bronze', [(.18, (.02, .014, .011)),
                (.52, (.07, .047, .027)), (.68, (.045, .085, .056))], .88, .28, .13)
    gold = metal('05 • Chased gilt', [(.2, (.53, .22, .046)), (.68, (.91, .55, .19))], .91, .195, .045)
    black = pbr('06 • Basalt', (.013, .018, .018), .35, .37)
    jade = pbr('07 • Turquoise studs', (.028, .37, .31), .34, .19, .52)
    drop = pbr('08 • Rain', (.25, .52, .44), .21, .07, .6)
    p = drop.node_tree.nodes.get('Principled BSDF')
    p.inputs['Transmission Weight'].default_value = .62
    p.inputs['IOR'].default_value = 1.334


# Each petal is a dished, pitched sheet. u is the meridian, v spans the blade.
# Both metal wires and their supporting surface use the same map.
specs = [(10, .28, 1.51, .235, .755, .394, .162, .17),
         (9, .225, 1.15, .29, 1.104, .352, .117, .43),
         (8, .205, .789, .352, 1.276, .269, .092, .18)]


def sheet(k, j, u, v):
    n, a, b, lo, hi, w, h, off = specs[k]
    p = TAU * j / n + off
    arch = max(0, sin(pi * u))**.68
    r = a + (b - a) * (u + .105 * sin(pi * u) * u**2) + .036 * arch * (v * v)
    # Broader at the shoulder, narrowing to a raised beak.
    y = w * (.88 + .21 * u) * arch * v
    z = lo + (hi - lo) * (u**(2.42 - .51 * k)) + (.055 - .025 * k) * sin(pi * u)
    z += .047 * sin(7 * p + 1) * u * u + h * arch * (v * v + .28 * v)
    z += .009 * arch * cos(v * pi * 3.0)
    r += .025 * sin(5 * p) * u
    return polar(r, p, z) + polar(y, p + pi / 2, 0)


def normal(k, j, u, v):
    p = lambda a, b: sheet(k, j, a, b)
    e = .0001
    return (p(u + e, v) - p(u - e, v)).cross(p(u, v + e) - p(u, v - e)).normalized()


def petal(k, j):
    verts = []
    faces = []
    nu = 49
    nv = 29
    for i in range(nu):
        u = .009 + .987 * i / (nu - 1)
        for m in range(nv):
            v = 2 * m / (nv - 1) - 1
            verts.append(sheet(k, j, u, v))
            if i * m:
                p = i * nv + m
                faces.append((p - nv - 1, p - 1, p, p - nv))
    ob = mesh(f'Blade {k + 1} / {j + 1:02}', verts, faces, [cloisonne, brass, rose][k], body)
    sol = ob.modifiers.new('Forged skin', 'SOLIDIFY')
    sol.thickness = .014
    sol.offset = 0
    ob.data.materials.append([cloisonne, cloisonne, brass][k])
    sol.material_offset = 1

    def wire(u, v, side=1, lift=.008):
        return sheet(k, j, u, v) + normal(k, j, u, v) * side * lift
    rim = [sheet(k, j, .009 + .987 * i / 65, sign) for sign in (-1, 1)
           for i in (range(66) if sign == -1 else reversed(range(66)))]
    spline('Rolled lip', [rim], .014 if k == 0 else .011, gold, trim, True)
    # Raised wires fan out of a single keel. The thinner lines taper into metal.
    for side in (1, -1):
        veins = []
        for d in (-1, 1):
            veins.append([(*wire(.085 + t * .883, d * .875, side), .66) for t in np.linspace(0, 1, 56)])
            for rib in range(4):
                start = .15 + .144 * rib
                stop = .486 + .137 * rib
                veins.append([(*wire(start + (stop - start) * t, d * (.032 + .78 * t**1.62), side),
                               .16 + .63 * sin(pi * t)**.52) for t in np.linspace(.0, 1, 23)])
        veins.append([(*wire(.068 + .898 * t, 0, side), .65 + .45 * sin(pi * t))
                     for t in np.linspace(0, 1, 54)])
        spline('Gold inlay', veins, .0066, gold, trim, bevel=1)
        if side == -1 or k == 0:
            relief = []
            for d in (-1, 1):
                relief.append([(*wire(.692 + .207 * t, d * .297 * sin(pi * t)**.83, side), .72)
                              for t in np.linspace(.0, 1, 25)])
            spline('Teardrop bezel', relief, .0062, gold, trim)
            if side == -1:
                for sign in (-1, 1):
                    for i in range(7):
                        u = .45 + i * .066
                        v = .71 - .125 * cos(pi * i / 6)
                        bead('Inlaid amber • pin fire', wire(u, sign * v, -1, .009), .006 + .004 *
                             sin(i * pi / 6), flecks[k], trim, 2, 'Silk')
            bead('Cabochon', wire(.8, .0, side, .014), .025, jade if k != 1 else gold, trim, 3)
            for l in range(5):
                bead('Gold granule', wire(.62 - .045 * l, 0, side, .011), .013 - .0018 * l, gold, trim)
    bead('Finial', sheet(k, j, .994, 0), .017, gold, trim, 3)


def bronze():
    turn('Reflecting foot', [(.004, .24), (.012, .48), (.03, .575), (.068, .57), (.091, .55),
         (.135, .53), (.157, .46), (.21, .39), (.29, .347), (.36, .31), (.36, .005)], old, body)
    for z, r, w, m in ((.022, .573, .011, gold), (.068, .567, .014, brass), (.136, .53, .012, gold), (.153, .487, .019, cloisonne), (.202, .407, .01, gold), (.238, .39, .02, brass)):
        ring('Reeded foot', z, r, w, m, body)
    turn('Flutes', [(.074, .543), (.091, .55), (.114, .542), (.134, .521)], brass, body, 64, .008)
    for i in range(48):
        bead('Foot • jewels', polar(.552, i * TAU / 48, .103), .015, jade if i % 4 == 0 else gold, body)
    global flecks
    flecks = []
    for k, (n, *_) in enumerate(specs):
        gem = pbr(f'Glow • rock crystal {k}', (.86, .413, .089), .61, .18, .23)
        gem.cycles.emission_sampling = 'NONE'
        node = gem.node_tree.nodes.get('Principled BSDF')
        node.inputs['Emission Color'].default_value = (1, .285, .029, 1)
        for f, v in [(0, 0), (95 - 3 * k, .02), (116 - 5 * k, 3.25), (149 - 5 * k, .82), (181 - 2 * k, 1.34), (191, 1.23)]:
            key(node.inputs['Emission Strength'], 'default_value', f, v)
        flecks.append(gem)
        for j in range(n):
            petal(k, j)
    turn('Lamp cup', [(.31, .06), (.38, .188), (.56, .216),
         (.596, .266), (.636, .262), (.634, .01)], gold, heart, 24, .012)
    ring('Inner hoop', .599, .26, .014, gold, heart)
    for k in range(2):
        lines = []
        for j in range(28):
            a = TAU * (j + k * .59) / 28
            r = .28 + .11 * k
            h = .82 + .06 * k + .069 * sin(j * 43.21)
            line = [polar(.195 + (r - .195) * t**1.8, a + .122 * t, .573 + (h - .573) * t)
                    for t in np.linspace(0, 1, 11)]
            lines.append(line)
            bead('Anther', line[-1], (.017, .017, .034), gold, heart)
        spline('Filaments', lines, .006, gold, heart, bevel=1)
    # A soft translucent porcelain shade with separate physical lighting.
    m = pbr('09 • Eggshell porcelain', (.44, .23, .092), .16, .23, .26)
    bs = m.node_tree.nodes.get('Principled BSDF')
    bs.inputs['Emission Color'].default_value = (1, .407, .078, 1)
    for f, v in [(0, 0), (68, .012), (83, .11), (91, 5), (98, 13), (116, 6), (137, 7.2), (154, 6.4), (171, 7.8), (191, 6.3)]:
        key(bs.inputs['Emission Strength'], 'default_value', f, v)
    m.cycles.emission_sampling = 'NONE'
    lampbody = turn('Porcelain • visible lantern', [(.615, .004), (.625, .146), (.72, .225), (.87, .254), (.94, .25), (
        1.02, .227), (1.09, .188), (1.165, .093), (1.251, .004)], m, heart, 12, .004)
    # Slight taper in the apparent thickness of the lamp's shell.
    n = m.node_tree.nodes
    link = m.node_tree.links.new
    tc = n.new('ShaderNodeTexCoord')
    tc.location = (-862, 125)
    sep = n.new('ShaderNodeSeparateXYZ')
    sep.location = (-628, 170)
    ra = n.new('ShaderNodeValToRGB')
    ra.location = (-350, 140)
    link(tc.outputs['Generated'], sep.inputs[0])
    link(sep.outputs['Z'], ra.inputs[0])
    ramp = ra.color_ramp
    ramp.elements[0].position = .15
    ramp.elements[0].color = (.38, .032, .002, 1)
    ramp.elements[1].position = .976
    ramp.elements[1].color = (.53, .098, .005, 1)
    ramp.elements.new(.56).color = (1., .586, .144, 1)
    link(ra.outputs[0], bs.inputs['Emission Color'])
    lampbody.visible_shadow = False
    lampbody.lightgroup = 'Silk'
    sm = lampbody.modifiers.new('Blown glass', 'SUBSURF')
    sm.levels = 2
    sm.render_levels = 2
    meridians = []
    for j in range(12):
        aa = j * TAU / 12
        meridians.append([(*polar(r + .003, aa + .89 * (z - .6), z), .88 - .37 * (z - .85))
                          for z, r in [(.625, .149), (.72, .225), (.87, .254), (.94, .25), (1.02, .227),
                                       (1.09, .188), (1.165, .093), (1.251, .005)]])
    wires = spline('Lantern • chased cage', meridians, .0061, gold, heart)
    for path in wires.data.splines:
        path.type = 'NURBS'
        path.order_u = 4
        path.use_endpoint_u = True
    wires.data.resolution_u = 12
    for z, r in ((.659, .184), (.697, .213)):
        ring('Gilt collar', z, r, .006, gold, heart)


def water():
    mat = pbr('Pond • ink tide', (.007, .039, .048), .31, .136, .17)
    pp = mat.node_tree.nodes.get('Principled BSDF')
    pp.inputs['IOR'].default_value = 1.335
    tr = mat.node_tree
    uv = tr.nodes.new('ShaderNodeTexCoord')
    uv.location = (-920, 22)
    n = tr.nodes.new('ShaderNodeTexNoise')
    n.location = (-668, 85)
    n.inputs['Scale'].default_value = 5.74
    n.inputs['Detail'].default_value = 3.5
    n.inputs['Roughness'].default_value = .56
    b = tr.nodes.new('ShaderNodeBump')
    b.location = (-286, 85)
    b.inputs['Strength'].default_value = .24
    b.inputs['Distance'].default_value = .015
    tr.links.new(uv.outputs['Object'], n.inputs['Vector'])
    tr.links.new(n.outputs[0], b.inputs['Height'])
    tr.links.new(b.outputs[0], pp.inputs['Normal'])
    # Analytic, low-slope radial waves in quadrature. Long and short waves
    # run at different speeds. Geometry continues behind the depth of field.
    nx = 321
    ny = 361
    xx, yy = np.meshgrid(np.linspace(-5.4, 5.4, nx), np.linspace(-4.4, 7.1, ny))
    rr = np.sqrt(xx * xx + yy * yy)
    hh = .004 * np.sin(2 * xx + .9 * yy) + .006 * np.cos(2.76 * yy - xx * .71)
    hh += .0016 * np.sin(10.9 * yy + np.cos(5 * xx)) + .0012 * np.cos(8 * xx + 4 * yy)

    def flat(z):
        return np.column_stack([xx.ravel(), yy.ravel(), z.ravel()]).astype('float32')
    ids = np.arange(nx * ny).reshape(ny, nx)[:-1, :-1].ravel()
    qa = np.column_stack([ids, ids + 1, ids + 1 + nx, ids + nx]).astype('int32')
    me = bpy.data.meshes.new('Water / quadrature')
    me.vertices.add(nx * ny)
    me.vertices.foreach_set('co', flat(hh).ravel())
    me.loops.add(4 * len(ids))
    me.loops.foreach_set('vertex_index', qa.ravel())
    me.polygons.add(len(ids))
    me.polygons.foreach_set('loop_start', np.arange(0, len(ids) * 4, 4, dtype='int32'))
    me.polygons.foreach_set('use_smooth', np.ones(len(ids), dtype='bool'))
    me.update()
    me.materials.append(mat)
    surf = obj('Water • animated crests', me, pond)
    surf.shape_key_add(name='Rest')
    for j, (phase, amp, speed) in enumerate([(rr * 17 + .14 * np.sin(6 * xx), .0064 / np.sqrt(rr + .5), 2.75),
                                            (yy * 8.42 + 1.7 * np.sin(xx * 3.02 + yy), .0041, 1.76),
                                             (rr * 28.5 + .21 * np.sin(4 * yy), .0027 / (rr + .4), 5.83)]):
        for k in range(2):
            sh = surf.shape_key_add(name=f'Tide {j + 1} • {"AB"[k]}', from_mix=False)
            sh.slider_min = -1
            sh.data.foreach_set('co', flat(hh + amp * np.cos(phase - k * pi / 2)).ravel())
            for f in range(0, NFRAMES + 4, 3):
                a = (.39 + .23 * smooth((f - 86) / 34)) if j != 1 else 1
                key(sh, 'value', f, a * cos(f / 24 * speed - k * pi / 2))
    # A single dispersing pulse. Precompute the radial displacement at 4-frame
    # intervals. The central lobe travels smoothly through the underlying swell.
    for f in range(96, 192, 4):
        age = (f - 96) / 24
        dist = rr - .515 - 1.11 * age
        a = .022 * smooth(age / .44) * exp(-age * .32)
        wave = a * np.exp(-(dist / .47)**2) * np.cos(11.3 * dist)
        sh = surf.shape_key_add(name=f'Ring • {f:03d}', from_mix=False)
        sh.data.foreach_set('co', flat(hh + wave).ravel())
        for off, w in [(-4, 0.), (-2, .5), (0, 1.), (2, .5), (4, 0.)]:
            key(sh, 'value', f + off, w)
    mesh('Still depths', [(-100, -15, -.033), (100, -15, -.033),
         (100, 80, -.033), (-100, 80, -.033)], [(0, 1, 2, 3)], mat, pond)


def camera():
    data = bpy.data.cameras.new('65 mm  /  waterline')
    cam = obj('Camera • dolly', data, lights)
    s.camera = cam
    data.lens = 65
    data.dof.use_dof = True
    data.dof.aperture_fstop = .465
    data.dof.aperture_blades = 9
    data.dof.aperture_rotation = .13
    data.dof.aperture_ratio = 1.14
    for f in range(0, NFRAMES + 4, 4):
        u = f / (NFRAMES - 1)
        v = smooth(u)
        theta = -pi / 2 - .215 + .39 * (.47 * u + .53 * v)
        target = V((.12 - .16 * v, .0, .68 - .175 * v))
        phi = .433 - .147 * v
        dist = 8.135 + 1.425 * (.58 * u + .42 * v)
        cam.location = target + polar(dist * cos(phi), theta, dist * sin(phi))
        lk.aim(cam, target)
        cam.keyframe_insert(data_path='location', frame=f)
        cam.keyframe_insert(data_path='rotation_euler', frame=f)
        key(data.dof, 'focus_distance', f, dist - .616 + .21 * v)
    return cam


def lighting(cam):
    lamp('01  /  blue hour', 'Dusk', 'AREA', (-2.5, 3.5, 4.9), (.213, .612, 1), 384, 4.75, 2.2)
    lamp('02  /  cold silk', 'Dusk', 'AREA', (3.15, -2.6, 3.26), (.21, .59, 1), 94, 3.25, 1.88)
    lamp('03  /  river edge', 'Dusk', 'AREA', (-3.3, -1.7, 1.8), (.36, .81, 1), 67, .63, 4)
    lamp('Moon glitter', 'Dusk', 'AREA', (-2.5, 4.8, 1.61), (.47, .79, 1), 16, 1.51, .83, (-1.5, 0, 0))
    lamp('Lacquer wash', 'Dusk', 'AREA', (-.54, -3.32, 1.32), (.22, .71, 1), 30, 2.63, 1.1)
    lamp('Bow fill', 'Dusk', 'AREA', (-1.59, -2.54, .44), (.31, .75, 1), 62, 2.7, .38)
    lamp('Starboard edge', 'Dusk', 'AREA', (2.62, -1.39, .48), (.17, .72, 1), 36, .4, 1.65)
    s.frame_set(51)
    bpy.context.view_layer.update()
    # Solve once, then move the source.
    # The slightly convex boss on the foremost inlay.
    center = sheet(1, 6, .8, 0) - normal(1, 6, .8, 0) * .014
    nn = V((-.32, -1, .247)).normalized()
    pt = center + .025 * nn
    blade = lamp('04  /  reflected key', 'Blade', 'AREA', (1, 2, 4), (1, .703, .335), 118, 2.15, .19)
    lk.place_strip(blade, cam, pt, nn, 3.65, (0, 0, 1))
    print('REFERENCE', tuple(pt), tuple(nn), tuple(blade.location))
    blade['anchor_frame'] = 51
    blade['aim_at'] = list(pt)
    d = blade.location - pt
    for f, angle, ev in [(0, -.925, 2), (27, -.52, 26), (51, 0, 88), (83, .69, 125), (117, 1.16, 60), (191, 1.38, 31)]:
        key(blade, 'location', f, pt + polar(sqrt(d.x * d.x + d.y * d.y), atan2(d.y, d.x) + angle, d.z))
        lk.aim(blade, pt, (0, 0, 1))
        blade.keyframe_insert(data_path='rotation_euler', frame=f)
        key(blade.data, 'energy', f, ev)
    inner = lamp('05  /  wick bounce', 'Ember', 'POINT', (0, 0, .919), (1, .307, .055), 0, .188)
    for f, v in [(0, 0), (73, .041), (85, .75), (92, 31), (99, 67), (118, 40), (136, 51), (153, 44), (171, 49), (191, 45)]:
        key(inner.data, 'energy', f, v)
    rim = lamp('06  /  amber silk', 'Ember', 'AREA', (1.97, 1.27, 1.93), (1, .341, .071), 0, 1.65, .48)
    for f, v in [(0, 0), (86, 0), (108, 83), (130, 64), (191, 69)]:
        key(rim.data, 'energy', f, v)

    for i in range(5):
        a = TAU * i / 5 - .54
        bb = lamp('Recessed flame • ' + str(i), 'Ember', 'POINT',
                  polar(.572, a, .177), (1, .337, .048), 0, .095)
        for f, v in [(0, 0), (93 + i, 0), (113 + i, 3.2), (138 + i, 2.6), (191, 2.72)]:
            key(bb.data, 'energy', f, v)
    front = lamp('Gold return', 'Ember', 'AREA', (.53, -1.732, .131), (1, .386, .087), 0, 1.63, .25)
    for f, v in [(0, 0), (88, 0), (108, 28), (125, 25), (162, 28), (191, 22)]:
        key(front.data, 'energy', f, v)
    back = lamp('Lantern reflection', 'Shore', 'AREA', (3.25, 4.98, 1.82),
                (1, .368, .08), 102, .86, 1.42, (1.5, 0, 0))
    for f, v in [(0, .55), (89, 1.6), (144, 18), (191, 12.5)]:
        key(back.data, 'energy', f, v)


def marsh():
    leaf = metal('Pond • jade wax', [(.22, (.003, .021, .016)),
                 (.55, (.013, .056, .03)), (.72, (.053, .072, .023))], .07, .60, .038)
    stem = pbr('Pond • ribs', (.041, .113, .057), .09, .47)
    reed = pbr('Pond • reeds', (.023, .062, .029), .05, .47, .16)

    def pad(x, y, r, start, k):
        def ff(u, a):
            t = a + start
            b = r * u * (1 + .023 * sin(9 * t + k) + .011 * sin(22 * a))
            return V((x + b * cos(t), y + .86 * b * sin(t), .014 + r * (u**2 * (.031 + .045 * sin(3 * a + k)) + .09 * u**10 * (.54 + .39 * sin(5 * t) + .15 * sin(11 * a)) + .008 * u**12 * sin(31 * t))))
        pts = []
        faces = []
        n = 107
        for i in range(22):
            u = .008 + i * .992 / 21
            for j in range(n):
                a = .18 + (TAU - .36) * j / (n - 1)
                pts.append(ff(u, a))
                if i * j:
                    p = i * n + j
                    faces.append((p - n - 1, p - 1, p, p - n))
        ob = mesh('Leaf • ' + str(k), pts, faces, leaf, stage)
        strokes = []
        for j in range(18):
            a = .22 + j * (TAU - .46) / 17
            strokes.append([(*(ff(t, a + .036 * sin(t * 5 + j) * t) + V((0, 0, .001))),
                           1.2 - .96 * t) for t in np.linspace(.01, .985, 24)])
        spline('Veins', strokes, .0037 * r, stem, stage, bevel=1)
        for j in range(9):
            a = rng.uniform(.26, TAU - .26)
            u = rng.uniform(.18, .83)
            radius = r * rng.uniform(.006, .025) * (1.9 if j == 2 else 1)
            bead('Beaded dew', ff(u, a) + V((0, 0, radius * .34)),
                 (radius, radius, radius * .77), drop, stage, 3)
    for k, p in enumerate([(-2.93, .14, .87, -.13), (-2.59, 1.36, .63, -.73), (-2.06, 2.61, .68, -1.41),
                           (2.76, -.49, .763, 2.4), (2.2, 1.86, .871, 3.59), (2.93, .64, .4, -1.22),
                           (1.79, -2.29, .785, 1.61), (-2.18, -2.04, .79, 1.48), (-.4, 4.71, .57, 5.85),
                           (3.49, 2.85, 1.226, 4.12), (-3.74, 2.44, 1.115, 6.18), (1.25, 4.33, 1.05, 1.45),
                           (-2.63, 4.2, 1.03, 2.63), (-.11, 6.43, 1.1, .23)]):
        pad(*p, k)
    # Leaf blades cut across a corner. The shore remains soft in the lens.
    for x, y, color in [(-3.42, 2, reed), (3.85, 3.89, reed), (-3.76, 4.92, reed), (3.61, 1.74, reed),
                        (2.18, -2.42, reed), (-2.07, -2.36, reed), (-3.71, 6.6, reed), (2.74, 7.13, reed)]:
        for i in range(11):
            pos = V((x + rng.uniform(-.14, .14), y + rng.uniform(-.16, .16), -.066))
            h = rng.uniform(1.04, 3.3) * (.42 if y < 0 else 1)
            a = rng.uniform(0, TAU)
            w = rng.uniform(.018, .053)
            bend = rng.uniform(-.74, .91)
            pts = []
            faces = []
            for j in range(17):
                t = j / 16
                c = pos + polar(t * t * bend, a, h * t - .36 * t**3)
                for l in (-1, 0, 1):
                    u = w * l * (1 - t * t)
                    pts.append(c + polar(u, a + .85 + t, -abs(u) * .32))
                    p = len(pts) - 1
                    if l != -1 and j:
                        faces.append((p - 4, p - 1, p, p - 3))
            mesh('Reed', pts, faces, color, stage)
    ember, _ = emission('Distant banks', (1, .401, .072), 4.1)
    dim, _ = emission('Distant jade', (.243, .74, .67), 1.21)
    for j in range(37):
        x = rng.uniform(-5.6, 5.6)
        y = rng.uniform(3.8, 8.71)
        z = rng.uniform(.07, .96)
        r = rng.choice([.014, .026, .037, .066, .05])
        bead('Distant glimmer', (x, y, z), r, ember if j % 4 else dim, stage, 3, 'Shore')
    mote, _ = emission('Air • pollen', (1, .558, .113), 3.35)
    for j in range(41):
        x = rng.choice([-1, 1]) * rng.uniform(.99, 3.65)
        y = rng.uniform(-1.79, 3)
        z = rng.uniform(.09, 1.85)
        r = rng.uniform(.004, .013)
        q = bead('Motes', (x, y, z), r, mote, air, 2, 'Shore')
        for f in range(0, 211, 14):
            t = f / 24
            key(q, 'location', f, (x + .17 * sin(1.53 * t + j),
                y + .125 * cos(.7 * t + j), z + .137 * sin(1.2 * t + j)))
            key(q, 'scale', f, (r * (.64 + .33 * sin(t * 2.9 + j * 3.47)),) * 3)


def spark():
    mat, socket = emission('Spirit • spark', (1, .4, .044), 73)
    orb = bead('Path • light seed', (0, 0, 0), .026, mat, air, 4, 'Drift')
    lamp1 = lamp('Wandering warm key', 'Drift', 'POINT', (0, 0, 0), (1, .365, .045), 0, .103)
    # Catmull-Rom interpolation in physical time. An analytic path for both light
    # and its luminous body, no redraws or frame-dependent particle simulation.
    path = [(-12, 3.01, -.36, 1.44), (0, 2.64, -.32, 1.28), (16, 1.54, -.451, 1.119),
            (27, 1.21, -.796, 1.33), (37, .912, -1.26, 1.17), (49, .043, -1.553, .913),
            (61, -.738, -1.24, 1.022), (71, -.61, -.675, 1.433), (81, -.094, -.136, 1.533),
            (88, 0, 0, 1.232), (94, 0, 0, 1.06), (112, 0, 0, .93)]

    def xyz(f):
        ix = next(i for i in range(1, len(path) - 1) if path[i + 1][0] >= f)
        a, b, c, d = path[ix - 1:ix + 3]
        h = c[0] - b[0]
        t = (f - b[0]) / h
        m0 = (V(c[1:]) - V(a[1:])) * (h / (c[0] - a[0]))
        m1 = (V(d[1:]) - V(b[1:])) * (h / (d[0] - b[0]))
        return V(b[1:]) * (1 - smooth(t)) + V(c[1:]) * smooth(t) + t * (1 - t) * ((1 - t) * m0 - t * m1)
    for f in range(0, 95):
        t = f / 24
        v = xyz(f)
        key(orb, 'location', f, v)
        key(lamp1, 'location', f, v)
        key(lamp1.data, 'energy', f, (14.1 + 2.4 * sin(t * 6)) * (1 - smooth((f - 88) / 6)))
        key(socket, 'default_value', f, 122 * (1 - smooth((f - 89) / 5)))
    trail, _ = emission('Spirit • cinders', (1, .417, .069), 11.5)
    for i in range(22):
        size = rng.uniform(.0018, .0051)
        part = bead('Cinder ' + str(i), (0, 0, 0), size, trail, air, 2, 'Drift')
        for f in range(0, 103, 2):
            age = (i + 1) / 23
            v = xyz(min(94, max(.0, f - age * 7.5)))
            d = polar(.035 * age, i + f / 12, .04 * age * sin(i))
            key(part, 'location', f, v + d)
            key(part, 'scale', f, (size * (1 - .64 * age) * (1 - smooth((f - 92) / 9)),) * 3)
    # A few small rising embers accompany the widening light.
    for i in range(21):
        t0 = 94 + i * 3
        a = i * 2.39
        r = rng.uniform(.13, .6)
        dot = bead('Glow dust', (0, 0, 0), 0., trail, air, 2, 'Drift')
        for j in range(9):
            t = j / 8
            key(dot, 'location', t0 + j * 6, polar(.098 + r * t, a + t * 2, 1.1 + t * (1.03 + .214 * sin(i))))
            key(dot, 'scale', t0 + j * 6, (.0056 * sin(t * pi),) * 3)


def build():
    init()
    bronze()
    water()
    cam = camera()
    lighting(cam)
    marsh()
    spark()
    for f, title in [(0, '01   /   Dusk'), (51, '02   /   Glint'), (88, '03   /   Touch'), (100, '04   /   First ring'), (148, '05   /   Rest')]:
        s.timeline_markers.new(title, frame=f)
    s.frame_set(132)
    bpy.context.view_layer.update()
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                space = area.spaces.active
                space.region_3d.view_perspective = 'CAMERA'
                space.overlay.show_overlays = False
                space.shading.color_type = 'MATERIAL'
                space.shading.light = 'STUDIO'
    return s


if __name__ == '__main__':
    build()
    lk.mixer(s, s.view_layers[0], NAMES, glow=.62)
    bpy.ops.wm.save_as_mainfile(filepath=str(ROOT / 'samples/lotus/rig/LOTUS.blend'), compress=True)
