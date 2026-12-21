"""Last Warm Light • metres, +Z up, shop looks towards -Y. No handlers or simulations."""
import json
import os
from colorsys import rgb_to_hsv
import sys
from dataclasses import replace
from functools import lru_cache
from math import cos, dist, pi, sin
from pathlib import Path
from random import Random

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
WORK = ROOT / ".work/konbini"
sys.path[:0] = [str(ROOT / "collections"), str(ROOT)]

from animation import expressive, motion
from art import architecture, dressing
from camera import cine, moves
from directing import attention, techniques

SIZE = 1280, 720
CAMERAS = ("Cam_01_Approach", "Cam_02_RainWindow", "Cam_03_WarmCoffee", "Cam_04_BeaconPullback")
SMOKE = (24, 120, 168, 264, 312, 408, 456, 552)
STOPS = (3.2, 4., 3.2, 3.5)
SCRIPT = dressing.ColorScript(shot="Last Warm Light", dominant=(.032, .135, .212),
                              accent=(1., .36, .065), shadow=(.005, .017, .032))
# The two illuminated suns share artwork and angular diameter at the splice.
SUN = (.0, .035, 1.714)
R_CAN, R_SIGN = .0155, .205
NEAR = .545
FAR = NEAR * 40 * R_SIGN / (65 * R_CAN)
CAN = (.39, 1.32, 1.22)
COLD = (-.07, 3.02, 1.146)
POLE = (-5.16, -14.62, 1.45)
LIFT = expressive.expressive_move(0., .054, 71, weight=.88, anticipation=.065,
                                  overshoot=.085, settle_cycles=1.3)
SWING = expressive.secondary_response(lambda f: LIFT(f-340).acceleration, 1.18, .16,
                                       frames=576)
ease = moves.ease_in_out


def prop(f):
    dz = LIFT(f-340).position
    return (CAN[0], CAN[1]-.75*dz, CAN[2]+dz), .055+SWING(f).position*14


def emblem(f):
    x, y, z = prop(f)[0]
    return x, y-.0344, z+.008


@lru_cache(None)
def approach():
    # Direct the occluder pass with the actual cross-street pole, then crane down.
    recipe = techniques.instantiate_technique(
        'foreground_occlusion_reveal', frames=144, res=SIZE, start=(-6., -17., 1.45),
        end=(-1.75, -11.8, 1.45), occluder_pos=POLE, occluder_radius=.14,
        target=(0, 0, 1.45), focal_mm=30., speed_fn=moves.slow_out_revelation)
    if not recipe.passed or recipe.move.entry_frame != 0:
        raise ValueError(recipe.failures)
    return moves.compound_move(
        recipe.move, boom_fn=lambda f: -.36*ease(f/143),
        pan_offset_fn=lambda f: (-.55+.61*ease(f/143), 0, 1.65-1.38*ease(f/143)),
        lens_fn=lambda f: 30+4*ease(f/143)), recipe.move.exit_frame


TRACK = moves.ArcLengthPath([(-3.91, -.83, 1.35), (-3.09, -.66, 1.39),
                             (-1.94, -.59, 1.43), (-.745, -.79, 1.72)],
                            speed_fn=lambda t: .64*t+.36*ease(t))


def key(f):
    shot = int(f//144)
    t = (f-shot*144)/143
    if shot == 0:
        return moves.camera_key(approach()[0], f, SIZE)
    if shot == 1:
        eye = TRACK(t)
        aim = eye[0]+.68-.28*t, .6, 1.36+.33*t+.17*ease((f-216)/49)
        window = tuple(a+(.144-eye[1])*(b-a)/(aim[1]-eye[1]) for a, b in zip(eye, aim))
        shelf = (aim[0], .57, aim[2])
        focus = cine.pull_focus(f, 165, 211, cine.look_at(eye, aim), window, shelf)
        # Land on the hanging fabric beyond the last raindrops.
        focus = (1-ease((f-232)/39))*focus + ease((f-232)/39)*dist(eye, (aim[0], .30, aim[2]))
        return cine.Key(f, eye, aim, cine.Pinhole(SIZE, 40), focus)
    if shot == 2:
        u = ease(t)
        x, y, z = emblem(431)
        eye = x-.068*(1-u), y-NEAR-.094*(1-u), z+.074*(1-u)
        aim = x-.054*(1-u), y, z-.032*(1-ease((f-354)/62))
        focus = cine.pull_focus(f, 308, 330, cine.look_at(eye, aim), COLD, emblem(f))
        return cine.Key(f, eye, aim, cine.Pinhole(SIZE, 65), focus)
    u = moves.slow_out_revelation(t)
    eye = 4.2*u, SUN[1]-FAR-19.6*u, SUN[2]-.78*u
    aim = -.88*u, SUN[1], SUN[2]+2.64*u
    return cine.Key(f, eye, aim, cine.Pinhole(SIZE, 40-11*u), dist(eye, aim))


def motif(k, center, radius):
    p = k.optics.project(center, k.world)[:2]
    q = k.optics.project((center[0]+radius, *center[1:]), k.world)[:2]
    return dict(centroid=p, radius=dist(p, q), hue_deg=360*rgb_to_hsv(*SCRIPT.accent)[0])


def validate():
    def pose(f):
        k = key(f)
        can, tag = prop(f)
        return (*k.eye, *k.aim, k.optics.lens, k.focus, *can, tag)

    drift = motion.seek_error(pose, range(576))
    cuts = attention.graphic_match_cut(motif(key(431), emblem(431), R_CAN),
                                       motif(key(432), SUN, R_SIGN), SIZE)
    rows = []
    for f in range(288, 432):
        k = key(f)
        row = []
        for name, point in (("cooler", COLD), ("coffee", emblem(f))):
            x, y, depth = k.optics.project(point, k.world)
            assert 0 < x < SIZE[0] and 0 < y < SIZE[1] and depth > 0, (f, name, x, y)
            prev = key(max(288, f-1))
            last = prev.optics.project(point if name == "cooler" else emblem(f-1), prev.world)
            # Normalised directing cues. Sharpness and speed use the actual rail and rack.
            gain = ease((f-308)/22)
            if name == "cooler":
                gain = 1-gain
            row.append(attention.AttentionCue.from_key(
                name, k, point, luminance=.35+.47*gain, chroma=.42+.39*gain,
                audio=.23+.44*gain, speed_px_s=24*dist((x, y), last[:2]), fstop=STOPS[2]))
        rows.append(row)
    shift = attention.evaluate_attention_shift(rows, "cooler", "coffee",
                                               early=(0, 21), late=(42, 144))
    dz = [p.position for p in LIFT]
    assert min(dz) < -.003 and max(dz) > dz[-1] > .05
    assert .035 < max(abs(v.position*14) for v in SWING) < .5
    assert drift == 0 and cuts["passed"] and SCRIPT.hue_separation > 120
    assert shift["passed"], shift["winners"]
    assert 0 < approach()[1] < 24
    assert all(key(f).focus > .1 for f in range(576))
    for f in range(144):
        k = key(f)
        for point in ((2.45, -.73, 2.1), (2.45, -.73, .02), SUN, (0., -4.6, -.15)):
            x, y, z = k.optics.project(point, k.world)
            assert z > 0 and 0 < x < SIZE[0] and 0 < y < SIZE[1]
    for f in range(144, 288):
        k = key(f)
        assert k.eye[1] < 0 < k.aim[1] and (f == 144 or k.eye[0] > key(f-1).eye[0])
    heights = [key(f).optics.intrinsics()[0]/key(f).focus for f in range(432, 576)]
    assert all(a > b for a, b in zip(heights, heights[1:])) and heights[0] > 5*heights[-1]
    return dict(seek_drift=drift, frames=576, cameras=CAMERAS, color_deg=SCRIPT.hue_separation,
                pole_exit=approach()[1], attention_handoff=288+shift["handoff_frame"],
                graphic_match=cuts, lift_m=[min(dz), max(dz), dz[-1]],
                swing_rad=max(abs(s.position*14) for s in SWING))



# Native set construction. Small hardware shares datablocks even on the macro set.
M = {}
HALF = pi/2
FACE = (HALF, 0, 0)


def finish(name, rgb, rough=.36, metal=0., power=0.):
    m = bpy.data.materials.new(name)
    p = m.node_tree.nodes['Principled BSDF']
    for socket, val in (('Base Color', (*rgb, 1)), ('Roughness', rough), ('Metallic', metal),
                        ('Emission Color', (*rgb, 1)), ('Emission Strength', power)):
        p.inputs[socket].default_value = val
    M[name] = m
    return m


def patina(m, scale, stretch, depth, rough=None):
    tree = m.node_tree
    link = tree.links.new
    p = tree.nodes['Principled BSDF']
    xyz = tree.nodes.new('ShaderNodeTexCoord')
    mul = tree.nodes.new('ShaderNodeVectorMath')
    mul.operation = 'MULTIPLY'
    mul.inputs[1].default_value = stretch
    link(xyz.outputs['Generated'], mul.inputs[0])
    tex = tree.nodes.new('ShaderNodeTexNoise')
    tex.inputs['Scale'].default_value = scale
    tex.inputs['Detail'].default_value = 4.
    link(mul.outputs[0], tex.inputs['Vector'])
    bump = tree.nodes.new('ShaderNodeBump')
    bump.inputs['Distance'].default_value = depth
    bump.inputs['Strength'].default_value = .48
    link(tex.outputs[0], bump.inputs['Height'])
    link(bump.outputs[0], p.inputs['Normal'])
    if rough:
        ramp = tree.nodes.new('ShaderNodeMapRange')
        for socket, value in zip(ramp.inputs[1:5], (.35, .68, *rough)):
            socket.default_value = value
        link(tex.outputs[0], ramp.inputs[0])
        link(ramp.outputs[0], p.inputs['Roughness'])


def palette():
    finish('ink', (.007, .011, .015), .32, .4)
    finish('jade', (.013, .146, .14), .32, .38)
    finish('rust', (.51, .045, .009), .48)
    finish('plum', (.094, .016, .011), .32)
    finish('paper', (.88, .72, .44), .56)
    finish('brass', (.79, .36, .088), .23, .81)
    finish('chrome', (.64, .68, .68), .21, .9)
    finish('tile', (.13, .14, .135), .19, .12)
    finish('porcelain', (.68, .77, .76), .28)
    finish('iron', (.037, .061, .069), .26, .72)
    finish('tower', (.076, .115, .145), .6)
    finish('dark', (.007, .015, .026), .17, .32)
    finish('shutter', (.081, .112, .125), .44, .5)
    finish('stripe', (.003, .094, .096), .26, .45)
    finish('lightbox', (1., .502, .175), .42, 0, 2.12)
    finish('sun', SCRIPT.accent, .31, 0, 1.65)
    finish('lamp', (1., .488, .138), .34, 0, 5.8)
    finish('heat', (1., .185, .016), .21, .3, 4.6)
    finish('ice', (.13, .668, 1.), .3, .1, 1.65)
    finish('kiri', (.029, .186, .23), .3, 0, .072)
    finish('stop', (1., .038, .007), .4, 0, 2.2)
    finish('letters', (.016, .015, .009), .47)
    finish('road', (.019, .031, .044), .14, .21)
    finish('saffron', (1., .46, .05), .54)
    finish('coffee', (.31, .051, .009), .27, .56)
    finish('felt', (.009, .016, .027), .76)
    finish('denim', (.012, .037, .049), .75)
    for name, scale, stretch, depth, rough in (
            ('road', 145, (1., 3.4, 1.), .0087, (.035, .42)),
            ('coffee', 120, (1., 1., 2.), .000035, (.19, .36)),
            ('felt', 56, (1., 1., 1.), .00048, None),
            ('denim', 94, (1., 1., 1.), .00033, None),
            ('paper', 165, (1., 1., 1.), .00012, None),
            ('tower', 22, (1., 1., .35), .018, (.32, .71))):
        patina(M[name], scale, stretch, depth, rough)
    for name in ('denim', 'felt'):
        p = M[name].node_tree.nodes['Principled BSDF']
        p.inputs['Sheen Weight'].default_value = .21
        p.inputs['Sheen Tint'].default_value = (.077, .138, .19, 1.)
        p.inputs['Specular IOR Level'].default_value = .12
    M['glass'] = dressing.steamed_rain_glass()
    M['stucco'] = dressing.aged_stucco_grime()
    M['asphalt'] = dressing.wet_asphalt_puddle()
    for name, params in [('glass', {'Steam': .13, 'Bead height': .0012}),
                         ('stucco', {'Paint': (.16, .21, .22)}),
                         ('asphalt', {'Waterline': .002, 'Ripple height': .00047})]:
        for node in M[name].node_tree.nodes:
            if node.type == 'GROUP':
                for socket, val in params.items():
                    node.inputs[socket].default_value = val


def group(name):
    global collection
    collection = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(collection)


def obj(name, data, xyz, rot=(0, 0, 0), parent=None):
    o = bpy.data.objects.new(name, data)
    collection.objects.link(o)
    o.location, o.rotation_euler, o.parent = xyz, rot, parent
    return o


def mesh(name, v, faces, mat, smooth=False):
    data = bpy.data.meshes.new(name)
    data.from_pydata(v, [], faces)
    if smooth:
        for p in data.polygons:
            p.use_smooth = len(p.vertices) <= 4
    data.materials.append(M[mat])
    data.update()
    return data


@lru_cache(None)
def unit(shape, mat):
    if shape == 'box':
        v, faces, _ = architecture._geometry('box')
    else:
        lat = 16 if shape == 'orb' else 1
        v, faces, _ = architecture._lathe(
            [(-.5*cos(pi*i/lat), .5*max(.0001, sin(pi*i/lat)) if lat > 1 else .5, 0)
             for i in range(lat+1)], 48)
    return mesh(shape, v, faces, mat, shape != 'box')


def part(name, pos, size, mat, rot=(0, 0, 0), shape='box', parent=None, bevel=0):
    data = unit(shape, mat)
    if bevel:
        data = data.copy()
        for v in data.vertices:
            v.co = tuple(a*b for a, b in zip(v.co, size))
    o = obj(name, data, pos, rot, parent)
    if bevel:
        mod = o.modifiers.new("Edge catch", 'BEVEL')
        mod.width, mod.segments = bevel, 3
        o.modifiers.new("Normals", 'WEIGHTED_NORMAL')
    else:
        o.scale = size
    return o


def rod(name, a, b, r, mat, parent=None):
    d = Vector(b)-Vector(a)
    return part(name, (Vector(a)+Vector(b))*.5, (2*r, 2*r, d.length), mat,
                d.to_track_quat('Z', 'Y').to_euler(), 'round', parent)


def wire(name, pts, r, mat, parent=None, closed=False):
    data = bpy.data.curves.new(name, 'CURVE')
    data.dimensions, data.bevel_depth, data.bevel_resolution = '3D', r, 2
    poly = data.splines.new('POLY')
    poly.points.add(len(pts)-1)
    for p, xyz in zip(poly.points, pts):
        p.co = *xyz, 1
    poly.use_cyclic_u = closed
    data.materials.append(M[mat])
    return obj(name, data, (0, 0, 0), parent=parent)


def hoop(pos, radius, r, mat, parent=None, face=False):
    x, y, z = pos
    pts = []
    for i in range(80):
        a = i*pi/40
        d = radius*sin(a)
        pts.append((x+radius*cos(a), y if face else y+d, z+d if face else z))
    return wire('Rolled edge', pts, r, mat, parent, True)


@lru_cache(None)
def lettering(body, mat, weight):
    # Bake system fonts to outlines. No linked font, bitmap or texture in the rig.
    path = os.getenv("STUDIO_LAB_CJK_FONT") or next(
        (p for p in (*Path("/System/Library/Fonts").glob(f"*角* W{weight}.ttc"),
                     Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
                     Path("C:/Windows/Fonts/meiryo.ttc")) if p.is_file()), None)
    if not path:
        raise FileNotFoundError("Set STUDIO_LAB_CJK_FONT to a Japanese font file")
    font = bpy.data.fonts.load(str(path), check_existing=True)
    data = bpy.data.curves.new("Type", 'FONT')
    data.font, data.body, data.align_x, data.align_y = font, body, 'CENTER', 'CENTER'
    data.resolution_u = 5
    o = obj("Typesetter", data, (0, 0, 0))
    dg = bpy.context.evaluated_depsgraph_get()
    result = bpy.data.meshes.new_from_object(o.evaluated_get(dg))
    bpy.data.objects.remove(o, do_unlink=True)
    bpy.data.curves.remove(data)
    if not result.vertices:
        raise RuntimeError('Empty letter outlines for '+body)
    result.materials.append(M[mat])
    return result


def label(body, pos, size, mat='ink', parent=None, weight=6, rot=FACE):
    o = obj(body, lettering(body, mat, weight), pos, rot, parent)
    o.scale = (size,)*3
    return o


def area(name, pos, target, wh, rgb, watts):
    d = bpy.data.lights.new(name, 'AREA')
    d.shape, d.size, d.size_y, d.color, d.energy = 'RECTANGLE', *wh, rgb, watts
    return obj(name, d, pos, (Vector(target)-Vector(pos)).to_track_quat('-Z', 'Y').to_euler())


def logo(xyz, radius, parent=None):
    # Same sun through both lenses, with three curls and a saucer cut into the disc.
    p = obj('Night shift / seal', None, xyz, parent=parent)
    p.scale = (radius,)*3
    for h, r, mat in ((.06, 1.09, 'plum'), (.032, 1.04, 'brass'), (.012, 1., 'sun')):
        part('Enamel', (0, h, 0), (2*r, 2*r, .026), mat, FACE, 'round', p)
    for x in (-.27, 0., .27):
        wire('Steam mark', [(x+.066*sin(i*pi/10), -.009, .025+i*.027)
                            for i in range(21)], .043, 'plum', p)
    wire('Cup', [(.52*cos(pi*i/36), -.009, -.1-.37*sin(pi*i/36))
                 for i in range(37)], .061, 'plum', p)
    wire('Saucer', [(-.47, -.01, -.57), (.47, -.01, -.57)], .045, 'plum', p)
    return p


def shop():
    group('01 • Night shift')
    layout = architecture.generate_facade_layout(architecture.BuildingSpec(bays=3, stories=6))
    skip = {'Clock sign', 'Roundel', 'Road', 'Recessed mullion'}
    pieces = []
    for p in layout.instances:
        if p.name in skip:
            continue
        if p.name == 'Wet walk':
            p = replace(p, size=(54, 3.4, .014))
        if p.name == 'Curb':
            p = replace(p, size=(54, .18, .152))
        pieces.append(p)
    stock = []
    for i, (x, y, z, width, levels) in enumerate([
            (-2.64, .55, .465, 2.14, 5), (-2.42, 2.82, .41, 2.1, 6),
            (0., 3., .5, 2.18, 6), (2.55, 2.89, .44, 2.03, 6)]):
        stock.extend(dressing.layout_konbini_shelves((x, y, z), width=width, levels=levels,
                                                      floor_z=.02, seed=24+97*i))
    kit = architecture.build_facade_blender(replace(layout, instances=tuple(pieces)),
                                             dressing=stock, materials=M)
    # Price cards and colour-specific caps in the wet-glass closeup.
    for i, p in enumerate(stock):
        x, y, z = p.center
        if y <= .85 and p.name in ('Price rail', 'Deck'):
            if p.name == 'Price rail':
                for n in range(8):
                    cx = x+(n-3.5)*.257
                    part('Price tab', (cx, y-.012, z), (.109, .004, .037), 'paper')
                    label(('¥138', '¥128', '¥168', '¥110')[n % 4], (cx, y-.0143, z), .031)
            else:
                part('Shelf LED', (x, y-.115, z-.018), (2.06, .034, .009), 'lamp')
        if 2.98 < y < 3.102 and p.shape in ('bottle', 'can'):
            label(('水', '茶', '柚')[i % 3], (x, y-.036, z), .031,
                  'jade' if p.shape == 'bottle' else 'paper')
            if p.shape == 'can':
                part('Citrus', (x, y-.033, z+.025), (.036, .036, .004), 'rust', FACE, 'round')
        if y > .68:
            continue
        if p.shape == 'bottle':
            part('Cap', (x, y, z+.103), (.037, .037, .021), 'rust' if i % 3 else 'jade',
                 shape='round')
            label(('水', '茶', '柚')[i % 3], (x, y-.035, z-.018), .032, 'jade')
        if p.shape == 'can':
            label(('珈琲', 'ラムネ', '梅')[i % 3], (x, y-.034, z+.009), .016, 'paper')
        if p.shape == 'bento':
            part('Obi', (x+.021, y, z), (.034, .139, .058), 'rust')
    for o in kit.objects:
        if o.name.startswith(('Storefront pane', 'Sliding door', 'Sidelight')):
            o.visible_shadow = False
    group('02 • Yoru Mart')
    label('夜 灯 商 店', (0, -.078, 3.182), .388, 'letters', weight=8)
    label('Y O R U   M A R T', (-2.63, -.078, 3.183), .159, 'jade')
    label('24  時間営業', (2.68, -.078, 3.184), .193, 'letters', weight=8)
    for x in (-1.55, 1.55):
        part('Fascia sun', (x, -.086, 3.18), (.245, .245, .024), 'rust', FACE, 'round')
    logo(SUN, R_SIGN)
    for x in (-.095, .095):
        rod('Pendant flex', (x, .06, 1.89), (x, .06, 2.62), .006, 'ink')
    for x in (-3.22, -1.65, -.65, .71, 1.85, 3.44):
        rod('Flex', (x, .375, 2.24), (x, .375, 2.96), .005, 'ink')
        part('Collar', (x, .375, 2.29), (.118, .118, .15), 'brass', shape='round')
        part('Opal shade', (x, .375, 2.154), (.218, .218, .222), 'lamp', shape='orb')
    # Short noren at the top of the glass. The split flags leave a sight line to the seal.
    for i, char in enumerate('おでん'):
        x = -.995+.22*i
        part('Noren', (x, .302, 1.975), (.211, .007, .445), 'plum', (.053, 0, .022*i))
        label(char, (x, .286, 1.936), .162, 'paper', weight=8)
        part('Stitch', (x, .281, 1.784), (.205, .003, .008), 'saffron')
    for z in (.84, .95):
        part('Door chevron', (2.65, .139, z), (1.12, .005, .046), 'rust')
    label('◀  自 動  ▶', (2.65, .137, 1.05), .08, 'paper')
    for x, z, words in [(-1.845, 1.79, '新 発 売'), (-.88, 1.07, 'おでん'), (1.74, 1.48, 'おにぎり')]:
        part("Notice", (x, .137, z), (.405, .004, .164), 'rust')
        label(words, (x, .134, z+.012), .081, 'paper', weight=8)
        label('YORU     •     MART', (x, .134, z-.048), .019, 'saffron')
    # A low uninterrupted run of products, separated from the rear cooler by the aisle.
    for x in (-.59, .55):
        part('Register', (x, 1.65, .512), (1.138, .74, 1.), 'plum')
        part('Veneer', (x, 1.65, 1.03), (1.138, .79, .055), 'paper', bevel=.012)
    part('Warmer', (.39, 1.44, 1.102), (.71, .368, .091), 'iron', bevel=.011)
    for z in (.65, .74, .83, .92):
        part('Fluting', (0, 1.275, z), (2.19, .025, .026), 'brass')
    for n in range(3):
        x = -1.08+.267*n
        part('Lacquer case', (x, 1.49, 1.229), (.253, .407, .345), 'saffron' if n == 1 else 'rust')
        label(('肉まん', 'おでん', '珈琲')[n], (x, 1.284, 1.24), .069, 'paper')
    # Condensation on the cold case and a row of reflected pinlights.
    for x in (-.546, .546):
        pane = part('Chiller glass', (x, 2.902, 1.4), (1.065, .005, 2.15), 'glass')
        pane.visible_shadow = False
    for x in (-.99, .04, .99):
        part('Cooler uprights', (x, 2.91, 1.31), (.045, .09, 2.58), 'chrome')
        part('Cooler bar', (x, 2.845, 1.31), (.024, .02, 2.48), 'ice')
    part('Cold cabinet', (0., 3.41, 1.39), (2.21, .05, 2.69), 'kiri')
    for z in (.512, .832, 1.152, 1.472, 1.792, 2.112, 2.4):
        part('Cold rail', (0., 2.96, z), (2.09, .021, .009), 'ice')
    for i in range(17):
        x = (i-8)*.1106
        for z in (.812, 1.136, 1.456, 1.776):
            part('Thermostat', (x, 2.934, z), (.019, .012, .009), 'ice', FACE, 'round')
    for x in (-2.52, 0, 2.51):
        for y in (.95, 2.16):
            part('Ceiling tube', (x, y, 2.92), (2.09, .16, .048), 'lamp')
        area('Lantern', (x, 1.31, 2.8), (x, 1.98, .7), (2.18, .61), (1., .386, .095), 82 if x else 21)
        area('Soffit', (x, -.32, 2.55), (x, -1.02, 0), (2.13, .33), SCRIPT.accent, 60)
        part('Warm strip', (x, -.88, 2.489), (2.49, .036, .025), 'lamp')
    area('Sundries', (-2.64, .236, 1.91), (-2.64, .68, 1.05),
         (2.03, .22), (1., .597, .246), 10)
    area('Fridge', (0., 2.948, 1.612), (0., 3.3, 1.35), (1.75, 1.74), (.12, .58, 1.), 17)


def street():
    group('03 • Across the tracks')
    rng = Random(72)
    part('Standing water', (0, -15.57, -.19), (54, 24, .08), 'road')
    for i in range(-7, 8):
        part('Worn marking', (3.2*i, -6.2, -.149), (1.34, .096, .001), 'tile')
        part('Curb joint', (1.7*i, -3.582, -.077), (.018, .011, .152), 'iron')
    for side in (-1, 1):
        for j in range(3):
            x = side*(7.93+8*j)
            y = rng.uniform(-.51, .15)
            part('Apartments', (x, y+3.5, 9), (7.88, 7., 18), 'tower')
            for k in range(4):
                sx = x+(k-1.5)*1.885
                part('Shops closed', (sx, y-.116, 1.42), (1.78, .24, 2.82), 'shutter')
                for n in range(22):
                    part('Roller', (sx, y-.241, .1+.126*n), (1.79, .023, .022), 'iron')
                for level in range(4):
                    z = 4.07+level*2.88
                    tint = rng.choice(('dark',)*6+('kiri',))
                    part('Unlit', (sx, y-.075, z), (1.35, .17, 1.73), tint)
                    part('Muntin', (sx, y-.22, z), (.065, .2, 1.8), 'iron')
                    part('Sill', (sx, y-.24, z-.89), (1.64, .42, .068), 'shutter')
                part('Service riser', (sx-.89, y-.28, 6), (.084, .084, 12), 'iron', shape='round')
            for level in range(4):
                z = 2.98+level*2.88
                part('Balcony', (x, y-.46, z), (7.83, 1., .186), 'tower')
                for h in (.35, .82):
                    part('Handrail', (x, y-.93, z+h), (7.83, .032, .03), 'iron')
                for i in range(34):
                    part('Railing', (x+(i-16.5)*.23, y-.93, z+.437), (.021, .023, .86), 'iron')
    for x in (-3.98, -1.325, 1.325, 3.98):
        for h in (4.2, 7.28, 10.42):
            part('Water feed', (x, -.31, h+1.21), (.036, .036, 3.11), 'iron', shape='round')
            for d in (0., 1.91):
                part('Bracket', (x, -.22, h+d), (.084, .25, .056), 'iron')
    for x in (-2.65, 0, 2.65):
        for level in range(3):
            z = 4.46+3.1*level
            for i in range(10):
                part('Security bar', (x+(i-4.5)*.18, -.127, z+.256), (.012, .013, .534), 'iron')
            part('Balustrade', (x, -.127, z+.51), (1.839, .036, .037), 'shutter')
            for j in range(6):
                part('Louver', (x, .168, z+1.2+j*.053), (1.734, .033, .023), 'shutter')
    for x, y, z, width in ((*POLE[:2], 12, .28), (6.52, -3.22, 10., .25),
                           (-10., -3., 11., .255), (8.86, -14., 12., .32)):
        rod('Power', (x, y, -.17), (x, y, z), width/2, 'iron')
        for h in (.52, .82, 1.12, 1.42, 2.5, 4.8, 5.01, 5.94, 6.85):
            part('Pole ferrule', (x, y, h), (width+.024, width+.024, .118),
                 'ink' if h > 2 else 'brass', shape='round')
        part('Transformer', (x+.247, y, 4.208), (.484, .5, .847), 'shutter', bevel=.05)
        for h in (5.2, 6.45):
            part('Crossarm', (x, y, h), (1.57, .088, .11), 'ink')
    for i in range(17):
        h = rng.choice([4.88, 6.4, 8.8])+rng.uniform(-.36, .32)
        end = h+rng.uniform(-1.06, 1.73)
        sag = rng.uniform(.32, 1.49)
        y = -3.08+.048*i
        wire('Catenary', [(-15+30*t, y, h+(end-h)*t-abs(sin(pi*(t+.1)*2))*sag)
                          for t in [a/80 for a in range(81)]], rng.uniform(.006, .024), 'ink')
    for x in (-8.86, 6.47):
        rod('Arm', (x, -3, 4.1), (x, -4.6, 4.64), .04, 'iron')
        part('Streetlight', (x, -4.58, 4.61), (.43, .75, .087), 'ice')
        area('Pool', (x, -4.58, 4.57), (x, -3.38, 0), (.52, .56), (.18, .655, 1.), 285)
    area('Storm', (-6., -7., 11.), (0, 0, 4.), (14., 4.), (.22, .63, 1.), 740)
    area('Sky return', (11., -5., 7.), (0, -3., 2.), (6., 8.), (.087, .48, .72), 428)
    # Slim perpendicular sign and a vending machine tucked into the neighbouring alley.
    part('Blade bracket', (-4.21, -.66, 3.37), (.105, 1.24, .09), 'ink')
    part('Blade', (-4.21, -1.11, 2.7), (.53, .178, 1.85), 'rust', bevel=.044)
    for i, char in enumerate("夜灯商店"):
        label(char, (-4.21, -1.206, 3.3-.378*i), .33, 'lamp', weight=8)
    part('Machine', (4.72, -.83, .96), (1.16, .84, 1.86), 'rust', bevel=.061)
    part('Vend', (4.72, -1.256, 1.328), (1., .017, .74), 'kiri')
    for i in range(9):
        for j in range(3):
            x, z = 4.28+.11*i, 1.12+.23*j
            part('Vend can', (x, -1.27, z), (.069, .069, .141),
                 rng.choice(('saffron', 'paper', 'rust', 'jade')), shape='round')
            part('Vend button', (x, -1.279, z-.09), (.024, .024, .007), 'ice')
    part('Hatch', (4.72, -1.263, .39), (.85, .025, .219), 'ink')
    part('Coin', (5.054, -1.265, .81), (.184, .024, .183), 'iron')
    label('つめたい', (4.72, -1.264, 1.775), .08, 'ice')
    area('Alley', (4.7, -1.38, 1.38), (4.5, -3., .1), (.95, .64), (.236, .78, 1.), 22)


def passerby():
    group('04 • Waiting out the rain')
    p = obj('Last customer', None, (2.45, -.73, .02), (0, 0, -.27))
    for side in (-1, 1):
        x = side*.112
        y = side*.112
        part('Boot', (x, y+.04, .063), (.138, .273, .125), 'ink', shape='orb', parent=p)
        rod('Trouser', (x, y, .097), (x, .012, .813), .065, 'felt', p)
        rod('Arm', (side*.194, 0., 1.344), (side*.261, .045, 1.034), .078, 'denim', p)
    for j in range(3):
        part('Wool scarf', (0, 0, 1.388+j*.035), (.394, .375, .095), 'rust',
             (.05, j*.041, 0), 'orb', p)
    part('Hood', (0, 0, 1.548), (.31, .318, .35), 'felt', shape='orb', parent=p)
    part('Shoulders', (0, 0, 1.285), (.514, .348, .304), 'denim', shape='orb', parent=p)
    v, faces, _ = architecture._lathe([(.616, .281, 0), (.81, .241, 0), (1.04, .207, 0),
                                       (1.297, .229, 0), (1.422, .097, 0)], 28)
    coat = obj('Raincoat', mesh('Coat', v, faces, 'denim', True), (0, 0, 0), parent=p)
    coat.scale.y = .76
    part('Bag', (-.041, -.169, 1.03), (.341, .15, .385), 'felt', parent=p, bevel=.073)
    for side in (-1, 1):
        wire('Strap', [(side*.131, .075, 1.367), (side*.132, -.039, 1.425),
                       (side*.13, -.162, 1.365), (side*.106, -.215, 1.172)], .02, 'ink', p)
    part('Buckle', (-.041, -.278, 1.03), (.057, .033, .047), 'brass', parent=p)
    part('Flap', (-.041, -.226, 1.12), (.337, .086, .186), 'ink', parent=p, bevel=.04)
    rod('Wrist', (.259, .045, 1.034), (.24, .15, 1.25), .065, 'denim', p)
    rod('Umbrella', (.24, .15, 1.14), (.092, .026, 2.104), .012, 'chrome', p)
    verts, faces = [], []
    for n in range(6):
        for j in range(64):
            a = j*pi/32
            r = .129*n
            verts.append((.12+r*cos(a), .03+r*sin(a),
                          2.078-r*r*.694+.022*(n/5)**2*cos(a*8)))
            i = n*64+j
            k = n*64+(j+1) % 64
            if n:
                faces.append((i-64, i, k, k-64))
    obj('Parasol', mesh('Umbrella', verts, faces, 'plum', True), (0, 0, 0), parent=p)
    for j in range(8):
        a = j*pi/4
        wire('Umbrella rib', [(.12+r*cos(a), .03+r*sin(a), 2.08-r*r*.642)
                              for r in (.003, .121, .268, .393, .517, .644)], .003, 'rust', p)
    # A parked step-through bicycle, dark wheels broken against the shop spill.
    b = obj('Last train', None, (-2.86, -1.63, .008), (.1, 0, .375))
    for x in (-.548, .548):
        hoop((x, 0., .331), .315, .019, 'ink', b, True)
        hoop((x, 0., .331), .291, .008, 'chrome', b, True)
        for i in range(14):
            rod('Spoke', (x, 0, .331), (x+.301*cos(i*pi/7), 0., .331+.301*sin(i*pi/7)),
                .0022, 'iron', b)
    for a, c in [((-.548,.331),(-.19,.846)), ((-.548,.331),(-.107,.312)),
                 ((-.24,.945),(-.107,.312)), ((-.107,.312),(.397,.731)),
                 ((.548,.331),(.34,1.01)), ((-.19,.846),(.39,.73))]:
        rod('Frame', (a[0], 0, a[1]), (c[0], 0, c[1]), .018, 'jade', b)
    part('Saddle', (-.234, 0, .936), (.266, .16, .082), 'ink', shape='orb', parent=b)
    rod('Bars', (.34, -.28, 1.01), (.34, .28, 1.01), .018, 'chrome', b)
    hoop((-.107, -.032, .312), .103, .011, 'iron', b, True)


def rain():
    group('05 • Squall')
    rng = Random(413)
    # An oblique cyan edge catches a few rain rings across the gold reflection.
    for i in range(94):
        x, y = rng.uniform(-6., 6.), rng.uniform(-9.6, -3.7)
        a = rng.uniform(.031, .157)
        for r in (a, .74*a):
            hoop((x, y, -.1499), r, .0016, 'tile')
    # Each vertically tiled curtain advances by exactly one tile in its own period.
    for i, period in enumerate((21, 27, 32)):
        v, faces = [], []
        for _ in range(4900):
            x, y, z = rng.uniform(-14, 14), rng.uniform(-23., -.96), rng.uniform(0, 6.)
            h = rng.uniform(.045, .16)
            dx = h*(.144-.027*i)
            w = rng.uniform(.00067, .0025)
            for tile in range(4):
                k = len(v)
                a = z+tile*6.
                v.extend(((x-w, y, a), (x+w, y, a), (x+w*.3+dx, y, a+h), (x-w*.3+dx, y, a+h)))
                faces.append((k, k+1, k+2, k+3))
        name = 'Streaks %d' % i
        m = finish(name, (.286, .62, .82), .38, 0, (1.12, .56, .18)[i])
        m.node_tree.nodes['Principled BSDF'].inputs['Alpha'].default_value = .48
        m.cycles.emission_sampling = 'NONE'
        o = obj(name, mesh(name, v, faces, name), (0, 0, 0))
        o.visible_shadow = o.visible_diffuse = o.visible_glossy = False
        for f in range(576):
            o.location.z = -6*(f % period)/period
            o.keyframe_insert('location', frame=f)
    # Tiny catches on the *outside* of the glass. The BSDF underneath refracts the labels.
    for i in range(400):
        r = rng.uniform(.001, .005)
        x, z = rng.uniform(-3.92, 1.14), rng.uniform(.99, 1.95)
        if abs(x+1.325) < .095 or abs(x) < .25:
            continue
        o = part('Condensation', (x, .143, z), (r*2, r*1.2, r*rng.uniform(2, 4)),
                 'glass', shape='orb')
        o.visible_shadow = False
        if i % 13 == 0:
            for f, d in ((144, .14), (181, .13), (202, .06), (242, .052), (287, -.21)):
                o.location.z = z+d
                o.keyframe_insert('location', frame=f)


def steam():
    # Curling translucent wisps with a continuous, feathered cross section. No cached sim.
    m = finish('Misty', (1., .74, .56), .61, 0, 1.04)
    tree = m.node_tree
    p = tree.nodes['Principled BSDF']
    tex = tree.nodes.new('ShaderNodeTexCoord')
    noise = tree.nodes.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = 3.
    noise.inputs['Detail'].default_value = 3.
    tree.links.new(tex.outputs['Generated'], noise.inputs[0])
    facing = tree.nodes.new('ShaderNodeLayerWeight')
    opacity = tree.nodes.new('ShaderNodeMath')
    opacity.operation = 'MULTIPLY'
    # Fade the rim instead of outlining each filament.
    rim = tree.nodes.new('ShaderNodeMath')
    rim.operation = 'SUBTRACT'
    rim.inputs[0].default_value = 1.
    tree.links.new(facing.outputs['Facing'], rim.inputs[1])
    tree.links.new(rim.outputs[0], opacity.inputs[0])
    tree.links.new(noise.outputs[0], opacity.inputs[1])
    strength = tree.nodes.new('ShaderNodeMath')
    strength.operation = 'MULTIPLY'
    strength.inputs[1].default_value = .125
    tree.links.new(opacity.outputs[0], strength.inputs[0])
    tree.links.new(strength.outputs[0], p.inputs['Alpha'])
    for n in range(5):
        verts, faces = [], []
        for j in range(111):
            t = j/110
            r = .012*sin(t*pi)**.83
            for i in range(9):
                a = 2*pi*i/9
                verts.append((.012*sin(t*(12+n)+n*1.7)+.004*sin(t*28+n)+r*sin(a), .009*cos(t*9)+r*cos(a), .267*t))
                k = len(verts)-1
                l = j*9+(i+1) % 9
                if j:
                    faces.append((k-9, l-9, l, k))
        o = obj('Vapour', mesh('Condensation', verts, faces, 'Misty', True), CAN)
        o.visible_shadow = False
        for f in range(288, 432):
            a = (f-288)*.054+n
            o.location = CAN[0]+(-.058 if n < 2 else .057)+.006*sin(a), 1.352, 1.061+.00067*(f-288)
            o.rotation_euler.z = a
            o.keyframe_insert('location', frame=f)
            o.keyframe_insert('rotation_euler', frame=f)


def coffee():
    group('06 • One left')
    can = obj('Hot blend', None, CAN)
    tag = obj('Swing ticket', None, (.295, 1.294, 1.303))
    # The glove takes the weight after pressing the spring-loaded hot plate.
    glove = obj('Knitted glove', None, (0, 0, 0), parent=can)
    for f in range(288, 432):
        can.location, tag.rotation_euler.y = prop(f)
        glove.location = (.176*(1-ease((f-314)/30)), .004, 0)
        for o, path in ((can, 'location'), (tag, 'rotation_euler'), (glove, 'location')):
            o.keyframe_insert(path, frame=f)
    # Cut away from the completed lift. Nothing floats above the empty hotplate in S04.
    for o, frames in [(glove, ((287, 0.), (288, 1.))), (can, ((431, 1.), (432, 0.)))]:
        for f, value in frames:
            o.scale = (value,)*3
            o.keyframe_insert('scale', frame=f)
    part('Gusset', (.053, -.01, -.015), (.046, .045, .041), 'felt',
         (0, -.6, -.17), 'orb', glove)
    for i in range(4):
        z = .038-.022*i
        part("Finger", (.036, .011, z), (.033, .059, .0225), 'felt',
             (0, -.03, -.49), 'orb', glove)
    part("Thumb", (.033, -.025, -.005), (.025, .024, .047), 'denim',
         (0, -.73, -.14), 'orb', glove)
    part('Palm', (.073, .022, .001), (.093, .085, .096), 'felt', (0, .18, 0), 'orb', glove)
    rod('Cuff', (.086, .018, -.007), (.146, .021, -.021), .045, 'denim', glove)
    for i in range(11):
        x = .094+i*.0041
        rod('Rib', (x, .017, .017-.29*x), (x+.002, .017, .016-.29*x), .046, 'denim', glove)
    rod('Sleeve', (.128, .018, -.017), (.61, .072, -.22), .052, 'felt', glove)
    # Necked aluminium tin, rolled seams, recessed lid, offset ring pull.
    profile = [(-.061, .028), (-.058, .03), (-.054, .0327), (-.05, .033),
               (.044, .033), (.048, .0325), (.055, .0294), (.058, .0294)]
    v, faces, _ = architecture._lathe([(z, r, 0) for z, r in profile], 96)
    obj('Roasted enamel', mesh('Demitasse', v, faces, 'coffee', True), (0, 0, 0), parent=can)
    for z, radius, gauge, mat in ((-.059, .0285, .0018, 'chrome'), (.058, .0295, .0016, 'chrome'),
                                   (.059, .024, .00041, 'iron'), (.044, .033, .00061, 'brass'),
                                   (.0415, .033, .00025, 'brass'), (-.046, .033, .0014, 'brass'),
                                   (-.043, .033, .00033, 'paper')):
        hoop((0, 0, z), radius, gauge, mat, can)
    part('Lid', (0, 0, .058), (.0584, .0584, .0012), 'chrome', shape='round', parent=can)
    hoop((0, .0064, .0597), .0068, .00118, 'chrome', can)
    logo((0, -.0344, .008), R_CAN, can)
    label('夜 灯 珈 琲', (0, -.0333, -.0171), .0088, 'paper', can, 8)
    label('MIDNIGHT  BLEND', (0, -.0333, -.0263), .0034, 'paper', can)
    label('微 糖   •   190 g', (0, -.03314, -.0356), .003, 'paper', can)
    label('Y O R U', (0, -.03321, .0339), .005, 'paper', can)
    for i in range(2):
        hoop((.39, 1.32, 1.151), .038+i*.005, .002, 'heat' if not i else 'brass')
    spring = part('Spring', (.39, 1.32, 1.1535), (.069, .069, .011), 'chrome', shape='round')
    for f in range(340, 411):
        spring.location.z = 1.1535+min(0, LIFT(f-340).position)
        spring.keyframe_insert('location', frame=f)
    for x in (.218, .574):
        rod('Upright', (x, 1.34, 1.13), (x, 1.34, 1.383), .005, 'brass')
    rod('Clip rail', (.218, 1.34, 1.307), (.298, 1.29, 1.307), .0025, 'brass')
    hoop((.295, 1.294, 1.302), .006, .0008, 'brass', face=True)
    part('Ticket', (0, 0, -.045), (.051, .00052, .083), 'paper', parent=tag)
    part('Vermilion', (0, -.00034, -.021), (.051, .0001, .014), 'rust', parent=tag)
    part('Punch', (0, -.00036, -.008), (.004, .004, .00022), 'brass', FACE, 'round', tag)
    label('あたたかい', (0, -.00046, -.021), .00766, 'paper', tag)
    label('夜灯珈琲', (0, -.00046, -.037), .009, 'ink', tag)
    label('¥140', (0, -.00046, -.056), .0162, 'plum', tag, 8)
    label('税込    190 g', (0, -.00046, -.074), .0055, 'ink', tag)
    area('Hot plate', (.39, 1.245, 1.155), (.39, 1.318, 1.204), (.136, .008),
         (1., .258, .038), .27)
    area('Halo', (.333, 1.426, 1.322), (.42, 1.307, 1.23), (.025, .155), (1., .517, .12), .79)
    area('Cuff edge', (.546, 1.384, 1.36), (.49, 1.27, 1.271), (.05, .056),
         (.106, .611, 1.), .235)
    area('Long return', (.269, 1.199, 1.235), (.39, 1.32, 1.22), (.028, .224),
         (1., .647, .416), .38)
    steam()


def rig(s):
    group('07 • Picture')
    s.timeline_markers.clear()
    for i, name in enumerate(CAMERAS):
        cam = cine.camera(collection, name, [key(f) for f in range(144*i, 144*(i+1))],
                          fstop=STOPS[i])
        cam.data.clip_start = .01
        cam.data.dof.aperture_blades = 9
        s.timeline_markers.new(name, frame=144*i).camera = cam
    s.camera = bpy.data.objects[CAMERAS[0]]
    for f, name in ((252, 'J / A5'), (330, 'Heat'), (355, 'Contact'), (431, 'Sun')):
        s.timeline_markers.new(name, frame=f)
    s.frame_set(0)


def baked_seek(s):
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    animated = [o for o in s.objects if o.animation_data]
    cameras = [bpy.data.objects[name] for name in CAMERAS]

    def state(f):
        s.frame_set(f)
        if s.camera != cameras[f//144]:
            raise ValueError(f'Wrong camera at {f}')
        return [v for o in animated for row in o.matrix_world for v in row] + [
            v for c in cameras for v in (c.data.lens, c.data.dof.focus_distance)]

    delta = motion.seek_error(state, range(576))
    if delta != 0:
        raise ValueError(f'Baked seek drift {delta}')
    # Check the baked mesh parents and active cameras independently of the CPU marks.
    shapes = []
    for f in (431, 432):
        s.frame_set(f)
        seal = next(o for o in s.objects if o.name.startswith('Night shift / seal')
                    and bool(o.parent) == (f == 431))
        def project(x):
            uv = world_to_camera_view(s, s.camera, seal.matrix_world @ Vector((x, 0, 0)))
            return SIZE[0]*uv.x, SIZE[1]*(1-uv.y)
        center = project(0)
        shapes.append(dict(centroid=center, radius=dist(center, project(1)),
                           hue_deg=360*rgb_to_hsv(*SCRIPT.accent)[0]))
    match = attention.graphic_match_cut(*shapes, SIZE)
    if not match['passed']:
        raise ValueError(match)
    return dict(baked_seek_drift=delta, animated=len(animated), baked_match=match)


def build():
    global bpy, Vector
    import bpy
    from mathutils import Vector
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.name = 'Last Warm Light'
    s.frame_start, s.frame_end = 0, 575
    cfg = s.render
    cfg.engine, cfg.fps, cfg.fps_base = 'CYCLES', 24, 1.
    cfg.resolution_x, cfg.resolution_y, cfg.resolution_percentage = *SIZE, 100
    cfg.image_settings.file_format = 'PNG'
    cfg.image_settings.color_mode = 'RGB'
    cfg.image_settings.color_depth = '8'
    cfg.filepath = '//frames/'
    s.view_settings.view_transform = 'AgX'
    s.view_settings.look = 'AgX - Medium High Contrast'
    c = s.cycles
    c.device, c.shading_system, c.samples = 'GPU', False, 24
    c.max_bounces, c.diffuse_bounces, c.glossy_bounces, c.transmission_bounces = 6, 2, 3, 5
    c.use_adaptive_sampling, c.use_denoising, c.seed = False, True, 172
    c.sample_clamp_indirect = 6.
    s.world = bpy.data.worlds.new('After midnight')
    bg = s.world.node_tree.nodes['Background']
    bg.inputs['Color'].default_value = (.041, .106, .216, 1.)
    bg.inputs['Strength'].default_value = .195
    tree = bpy.data.node_groups.new('Fine mist', 'CompositorNodeTree')
    s.compositing_node_group = tree
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    src = tree.nodes.new('CompositorNodeRLayers')
    glow = tree.nodes.new('CompositorNodeGlare')
    glow.inputs['Type'].default_value = 'Fog Glow'
    glow.inputs['Strength'].default_value = .29
    glow.inputs['Size'].default_value = .81
    glow.inputs['Threshold'].default_value = .92
    out = tree.nodes.new('NodeGroupOutput')
    src.location.x, out.location.x = -316, 320
    tree.links.new(src.outputs['Image'], glow.inputs['Image'])
    tree.links.new(glow.outputs['Image'], out.inputs['Image'])
    palette()
    shop()
    street()
    passerby()
    rain()
    coffee()
    rig(s)
    # new_from_object has baked all the lettering. Drop the orphan font data,
    # including transient users held by the dependency graph until save.
    assert not any(o.type == 'FONT' for o in s.objects)
    for font in list(bpy.data.fonts):
        if font.filepath and font.filepath != '<builtin>':
            bpy.data.fonts.remove(font, do_unlink=True)
    assert not bpy.data.libraries and not any(im.filepath for im in bpy.data.images)
    assert not any(n.type == 'SCRIPT' for m in bpy.data.materials if m.node_tree for n in m.node_tree.nodes)
    return s


def save():
    from tools.job_guard import job_guard
    WORK.mkdir(parents=True, exist_ok=True)
    with job_guard(work_dir=WORK) as job:
        info = validate()
        s = build()
        info.update(baked_seek(s))
        print('RIG', json.dumps(info), flush=True)
        s['seek_drift'] = info['baked_seek_drift']
        s['animated_objects'] = info['animated']
        s.frame_set(0)
        dest = WORK / 'Konbini.blend'
        tmp = job.temp_path(dest)
        bpy.context.preferences.filepaths.save_version = 0
        if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(tmp), compress=True):
            raise RuntimeError('Save cancelled')
        tmp.replace(dest)


if __name__ == '__main__':
    if '--test' in sys.argv:
        print(json.dumps(validate(), indent=2))
    else:
        save()
