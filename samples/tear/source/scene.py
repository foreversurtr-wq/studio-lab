"""Clean Tear. Pin once with system Python, then build a script-free Cycles shot.

All construction dimensions below are mm. Local +Z faces the corridor. The
adhesive, printed staff, crest and press share the world-space origin.
"""
from __future__ import annotations

import hashlib
import json
from math import cos, pi, sin, sqrt
from pathlib import Path
import random
import subprocess
import sys

HERE = Path(__file__).resolve().parent
VENDOR = Path('vendor/studio_lab')
MANIFEST = VENDOR / 'BORROW_MANIFEST.json'
BORROW = ('runtime', 'animation.motion', 'animation.spacing', 'lighting.lightkit',
          'lighting.microsurface', 'edit.timeline', 'review.qc', 'post.color_audit')
PAPER = .68
RADIUS = 9.5
SMOKE = (12, 48, 66, 90)


def sha(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def pin(root):
    """Only this setup step needs access to the collection checkout."""
    tool = [sys.executable, '-B', str(HERE.parents[2] / 'tools/borrow.py')]
    if not (root / MANIFEST).exists():
        for name in BORROW:
            subprocess.run([*tool, 'borrow', '--module', name, '--dest', str(root),
                            '--note', 'Clean Tear / locked board, two out-points'], check=True)
    subprocess.run([*tool, 'verify', '--manifest', str(root / MANIFEST)], check=True)
    mount(root)


def mount(root):
    """Fail closed on project drift even when the original Lab is unavailable."""
    vendor = (root / VENDOR).resolve()
    pins = {}
    for entry in json.loads((root / MANIFEST).read_text(encoding="utf-8"))['files']:
        name = entry['dest_relpath']
        file = vendor / name
        if (name in pins or file.resolve() != file or vendor not in file.parents
                or entry['source_relpath'] != 'collections/' + name
                or file.stat().st_size != entry['bytes'] or sha(file) != entry['sha256']):
            raise ValueError(f'Invalid project pin: {name}')
        pins[name] = entry['sha256']
    for name in BORROW:
        if name.replace('.', '/') + '.py' not in pins:
            raise ValueError(f'Incomplete borrow: {name}')
    sys.path.insert(0, str(vendor))
    return pins


def link(name, data=None, parent=None):
    ob = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(ob)
    ob.parent = parent
    return ob


def metres(xyz):
    return tuple(v * .001 for v in xyz)


def mesh(name, pts, faces, mat, parent=None, smooth=False):
    data = bpy.data.meshes.new(name)
    data.from_pydata([metres(p) for p in pts], [], faces)
    data.materials.append(mat)
    if smooth:
        data.polygons.foreach_set('use_smooth', np.ones(len(faces), bool))
    data.update()
    return link(name, data, parent)


def block(name, centre, dims, mat, bevel=0, parent=None):
    pts = [(x*dims[0]/2, y*dims[1]/2, z*dims[2]/2)
           for z in (-1, 1) for x, y in ((-1,-1), (1,-1), (1,1), (-1,1))]
    ob = mesh(name, pts, [(3,2,1,0), (4,5,6,7)] +
              [(i, (i+1)%4, (i+1)%4+4, i+4) for i in range(4)], mat, parent)
    ob.location = metres(centre)
    if bevel:
        mod = ob.modifiers.new('Worn edge', 'BEVEL')
        mod.width, mod.segments = bevel*.001, 3
    return ob


def turned(name, profile, mat, parent=None, n=56):
    """Closed lathe, in ascending (z, radius) order."""
    pts = [(r*cos(2*pi*i/n), r*sin(2*pi*i/n), z) for z, r in profile for i in range(n)]
    faces = [(j+i, j+(i+1)%n, j+(i+1)%n+n, j+i+n)
             for j in range(0, len(pts)-n, n) for i in range(n)]
    faces.extend((tuple(reversed(range(n))), tuple(range(len(pts)-n, len(pts)))))
    return mesh(name, pts, faces, mat, parent, True)


def stock(name, base, rough=.6, grain=850, relief=.038, metal=0, ink=None):
    """A fibrous substrate with independent relief and printing in sheet UVs."""
    mat = bpy.data.materials.new(name)
    tree = mat.node_tree
    tree.nodes.clear()

    def add(kind, x, y):
        node = tree.nodes.new('ShaderNode' + kind)
        node.location = x, y
        return node

    wire = tree.links.new
    shader = add('BsdfPrincipled', 440, 200)
    wire(shader.outputs[0], add('OutputMaterial', 730, 200).inputs[0])
    shader.inputs['Roughness'].default_value = rough
    shader.inputs['Metallic'].default_value = metal
    coord = add('TexCoord', -1100, 0)
    fine = add('TexNoise', -850, -40)
    wire(coord.outputs['UV' if ink else 'Object'], fine.inputs['Vector'])
    fine.inputs['Scale'].default_value = grain * (.16 if ink else 1)
    fine.inputs['Detail'].default_value = 3.
    fine.inputs['Roughness'].default_value = .71
    bump = add('Bump', 170, -120)
    wire(fine.outputs['Fac'], bump.inputs['Height'])
    bump.inputs['Distance'].default_value = relief*.001
    bump.inputs['Strength'].default_value = .55
    wire(bump.outputs[0], shader.inputs['Normal'])
    ramp = add('ValToRGB', -550, -30)
    wire(fine.outputs['Fac'], ramp.inputs[0])
    lo, hi = ramp.color_ramp.elements
    lo.position, hi.position = .33, .65
    cork = name == 'Cork'
    lo.color = (*[v*(.15 if cork else .81) for v in base], 1)
    hi.color = (*base, 1)
    color = ramp.outputs[0]
    if cork or ink:
        mix = add('MixRGB', -70, 260)
        mix.blend_type = 'MULTIPLY'
        mix.inputs[0].default_value = 1
        wire(color, mix.inputs[1])
        if ink:
            art = add('TexImage', -540, 330)
            art.image = ink
            wire(coord.outputs['UV'], art.inputs['Vector'])
            wire(art.outputs['Color'], mix.inputs[2])
        else:
            cells = add('TexVoronoi', -840, 500)
            cells.distance = 'CHEBYCHEV'
            cells.inputs['Scale'].default_value = 425.
            wire(coord.outputs['Object'], cells.inputs['Vector'])
            chips = add('ValToRGB', -480, 340)
            chips.color_ramp.elements[0].color = (.26,.22,.18,1)
            wire(cells.outputs['Color'], chips.inputs[0])
            wire(chips.outputs[0], mix.inputs[2])
        color = mix.outputs[0]
    wire(color, shader.inputs['Base Color'])
    return mat


def print_plate(photo=False):
    """Draw two original pieces of print in linear RGB. No photos or image files."""
    # Coordinates remain attached to the cloth even through the turning edge.
    w, h = (156, 100) if photo else (144, 180)
    x, y = np.meshgrid((np.arange(w*9)+.5)/9, (np.arange(h*9)+.5)/9)
    rgba = np.ones((*x.shape, 4), dtype=np.float32)
    rgb = rgba[:, :, :3]
    if photo:
        # A cropped silver print. Only the steps and school windows survive the crop.
        rgb[:] = (.81,.73,.56)
        mask = (x>6) & (x<w-6) & (y>11) & (y<h-6)
        rgb[mask] = (.22,.29,.28)
        rgb[mask & ((y-20)%18<12) & (x%15<11)] = (.039,.078,.085)
        rgb[mask & ((y-20)%18<11) & (x%15<4.6)] = (.076,.144,.15)
        rgb[mask & (y<20)] = (.37,.4,.35)
        rgb[mask & (y<20) & (y%2.6<1.2)] = (.085,.105,.104)
        rng = np.random.default_rng(913)
        rgb[mask] *= rng.uniform(.74, 1.16, (mask.sum(), 1))
    else:
        # Two-ink music club broadside. Five lines cross the glue, unbroken.
        blue, red = (.012,.071,.105), (.86,.075,.025)
        rgb[:] = (.97,.89,.705)
        sun = ((x-107)**2+(y-73)**2) < 31**2
        rgb[sun] = red
        for i in range(5):
            line = 37 + i*2.05 + 5.2*np.sin((x-65)/21) + .002*(x-65)**2
            rgb[(abs(y-line)<.24) & (x>8) & (x<136)] = blue
        for a,b,length in [(19,44,12), (32,41,14), (92,50,21), (106,54,20), (125,52,11)]:
            dx, dy = x-a, y-b
            rgb[((dx+.5*dy)/3.55)**2+(dy/2.23)**2<1] = blue
            rgb[(abs(dx-3.4)<.49) & (dy>=0) & (dy<length)] = blue
        rgb[(x>95)&(x<110)&(abs(y-71-(x-95)*.22)<1.7)] = blue
        rgb[(x>8) & (x<136) & (abs(y-22)<.23)] = blue
        for a,b in [(53,66), (120,31), (71,56)]:
            rgb[(abs(x-a)**.68+abs(y-b)**.68)<2.35] = red
    im = bpy.data.images.new('Silver print' if photo else 'Concert inks',
                             width=w*9, height=h*9, float_buffer=True, alpha=False)
    im.colorspace_settings.name = 'Non-Color'  # already linear reflectance
    im.pixels.foreach_set(rgba.ravel())
    im.update()
    im.pack()
    return im


def paper(name, mat, xs, ys, height):
    pts = [(x, y, height(x,y)) for y in ys for x in xs]
    n = len(xs)
    faces = [(i, i+1, i+n+1, i+n) for i in range(len(pts)-n) if (i+1)%n]
    ob = mesh(name, pts, faces, mat, smooth=True)
    uv = ob.data.uv_layers.new(name='Print')
    uvs = [(i%n/(n-1), i//n/(len(ys)-1)) for i in range(len(pts))]
    uv.data.foreach_set('uv', np.asarray([uvs[i] for face in faces for i in face], 'f').ravel())
    mod = ob.modifiers.new('Stock thickness', 'SOLIDIFY')
    mod.thickness, mod.offset = .000135, -1
    ob.shape_key_add(name='Flat')
    return ob, pts


def type_line(parent, text, x, y, size, mat, tracking=1.):
    # The imprint occupies the planar bottom margin below the deformation.
    curve = bpy.data.curves.new(text, 'FONT')
    curve.body, curve.size, curve.space_character = text, size*.001, tracking
    curve.materials.append(mat)
    ob = link(text, curve, parent)
    ob.location = metres((x, y, .012))
    return ob


def old_print(material):
    photo, pts = paper('Leaving print', material, range(-136,21), range(-20,81), lambda x,y: 0)
    # Bend the diagonal corner along a cylinder, retaining arc length.
    for index, angle in enumerate((1.38, 2.98)):
        key = photo.shape_key_add(name=('Lift', 'Peel')[index])
        for vert, (x,y,_) in zip(key.data, pts):
            d = max(0, (x-y+9)/sqrt(2))
            r = 35/angle
            move = (d-r*sin(d/r))/sqrt(2)
            vert.co = metres((x-move, y+move, r*(1-cos(d/r))))
    lift, peel = list(photo.data.shape_keys.key_blocks)[1:]
    for f in range(25):
        p = smooth(f/16)
        away = smooth((f-12)/12)
        lift.value, peel.value = 1-p, p
        for key in (lift, peel):
            key.keyframe_insert('value', frame=f)
        photo.location = metres((-140*away, 44*away, .56 + 18*away))
        photo.keyframe_insert('location', frame=f)


def height(f):
    """Rise, squeeze, dwell and slow rebound, in mm at the old glue mark."""
    return 5.6*smooth((f-40)/18)*(1-smooth((f-63)/3)) + 4.8*smooth((f-72)/23)


def broadside(material, navy, vermilion):
    sheet, pts = paper('June concert', material, range(-64,81), range(-40,141), lambda x,y: 0)
    bubble = sheet.shape_key_add(name='Trapped air')
    wave = sheet.shape_key_add(name='Landing bow')
    for i, (x,y,_) in enumerate(pts):
        a, b = x-.34*y-1.4*sin(y/6), y+.17*x
        dist = (a/15)**2 + (b/21)**2
        bubble.data[i].co.z = .0056 * max(0, 1-dist)**2.35
        wave.data[i].co.z = .009 * smooth((y+21)/95) * (1+.35*sin(x/28))
    type_line(sheet, '06.18', -56, -34, 16.6, vermilion)
    type_line(sheet, 'SCHOOL CONCERT', -4, -29, 6.6, navy, 1.14)
    type_line(sheet, 'MUSIC CLUB     /     HALL  B     /     17.30', -3.6, -34.9, 2.83, navy, 1.16)
    for f in range(96):
        down = 1-smooth((f-24)/21)
        sheet.location = metres((7*down, 117*down, PAPER+11*(1-smooth((f-32)/10))))
        sheet.rotation_euler.z = -.023+.047*down
        sheet.keyframe_insert('location', frame=f)
        sheet.keyframe_insert('rotation_euler', frame=f)
        bubble.value, wave.value = height(f)/5.6, 1-smooth((f-34)/18)
        for key in (bubble, wave):
            key.keyframe_insert('value', frame=f)
    return sheet


def fingertip(wood, brass, dark):
    root = link('Press')
    axis = Vector((.82,-.53,.34)).normalized()
    root.rotation_euler = axis.to_track_quat('Z','Y').to_euler()
    cap = [(RADIUS*sin(i*pi/40), RADIUS*cos(i*pi/40)) for i in range(-19,1)]
    turned('Maple fingertip', cap+[(10,9.6),(20,9.1),(22,8.7),(23,8.1),(24,6.8)], wood, root)
    for d in (18.3, 20.1):
        turned('Turning mark', [(d,9.24), (d+.3,9.28), (d+.55,9.2)], dark, root)
    turned('Knuckle', [(21,6),(25,8.3),(30,8.45),(34,7.6),(36,5.7)], dark, root)
    turned('Middle phalanx', [(32,6.4),(34,8.6),(36,9.4),(76,10.1),(125,10.3)], wood, root)
    for name, rad, depth, mat in [('Pivot',4.55,8.6,brass),('Pin',2.3,9.,dark)]:
        ob = turned(name, [(-depth,rad-.28), (-depth+.35,rad),
                           (depth-.35,rad), (depth,rad-.28)], mat, root)
        ob.location.z = .028
        ob.rotation_euler.x = pi/2
    for f in range(96):
        reach = 1-smooth((f-58)/5) + smooth((f-67)/4)
        # Sphere centre follows the crest until it meets the flat paper on F66.
        z = PAPER+RADIUS+height(f)+39*reach
        root.location = metres((139*reach, -72*reach, z))
        root.keyframe_insert('location', frame=f)


def board(brass, dark, red):
    rng = random.Random(619)
    uniform = rng.uniform
    cork = stock('Cork', (.58,.284,.102), .86, 1120, .46)
    block('Noticeboard', (0,0,-6), (330,220,12), cork)
    enamel = stock('Bottle green enamel', (.024,.13,.113), .4, 480, .09, .22)
    block('Cill', (0,-55,-1), (330,17,10), enamel, 1.45)
    block('Lip', (0,-49,4), (330,1.6,1.2), brass, .4)
    for _ in range(68):
        x,y = uniform(-96,96), uniform(-45,58)
        r = uniform(.18,.58)
        hole = turned('Pin hole', [(-.06,r),(.025,r*.84),(.046,r*.67)], dark, n=9)
        hole.location = metres((x,y,0))
    # A pinned offcut of a ruled attendance sheet, below the old print.
    tag = link('Class register')
    tag.location = metres((-92,-34,0))
    tag.rotation_euler.z = -.096
    scrap = stock('Old ledger', (.66,.668,.48))
    block('Tally', (0,0,.14), (44,21,.23), scrap, parent=tag)
    for i in range(4):
        block('Rule', (0, -8+4*i, .27), (43,.13,.01), enamel, parent=tag)
    for i in range(5):
        block('Column', (6-5*i, -2, .28), (.12,15,.01), enamel, parent=tag)
    type_line(tag, '4B', 8,-6, 7, dark).location.z = .00032
    for i in range(8):
        x, y = 3.5-(i%4)*5, 2-4*(i//4)
        line = block('Roll call', (x, y, .30), (.37, 3.3,.012), red, parent=tag)
        line.rotation_euler.z = -.52+uniform(-.21,.21)
    pin = turned('Red drawing pin', [(0,1.4),(.7,4.6),(1.2,4.8),(1.8,4.51),(2.5,3),(2.85,.8)], red)
    pin.location = metres((-76,-29,.33))
    tack = turned('Spare tack', [(0,1.8),(.32,4),(.64,4.1),(1.5,3.7),(1.98,1.9)], brass)
    tack.location = metres((89,31,.05))

    glue = stock('PVA skin', (.91,.86,.71), .23, 1650, .08)
    fibre = stock('Paper fibres', (.91,.91,.81), .84, 1750, .125)
    # Ragged relief, shiny torn skin and islands of paper still stuck to it.
    for i in range(50):
        x,y = (3,-2) if not i else (uniform(-7,14),uniform(-12,6))
        r = 9 if not i else uniform(.15,2.9)
        pts = [(x,y,uniform(.29,.4))]
        for j in range(32):
            a = 2*pi*j/32
            d = r*uniform(.71,1.17)
            pts.append((x + d*cos(a), y + d*.87*sin(a)-.3*d*cos(a), uniform(.05,.2)))
        mesh('Residue', pts, [(0,j+1,1+(j+1)%32) for j in range(32)], glue if i%3 else fibre)
    for i in range(22):
        x,y = uniform(-4,12),uniform(-12,1)
        tuft = block('Frayed edge', (x,y,.32), (uniform(.5,3.6),uniform(.06,.42),.13), fibre, .04)
        tuft.rotation_euler.z = uniform(-.46,1.13)


def set_camera_and_lights(s, aim):
    cam = link('Cam_Board', bpy.data.cameras.new('80 mm'))
    cam.location = (.046,-.055,.414)
    cam.data.lens, cam.data.clip_start = 80, .015
    cam.data.dof.use_dof = True
    cam.data.dof.focus_distance = cam.location.length
    cam.data.dof.aperture_fstop = 11
    aim(cam, (0,0,0), long_axis=(1,0,0))
    s.camera = cam
    s.world = bpy.data.worlds.new('Corridor')
    s.world.color = (.058,.075,.102)

    def window(name, xyz, sx, sy, power, color):
        data = bpy.data.lights.new(name, 'AREA')
        data.shape, data.size, data.size_y = 'RECTANGLE', sx, sy
        data.energy, data.color = power, color
        lamp = link(name, data)
        lamp.location = xyz
        aim(lamp, (0,0,0), long_axis=(0,1,0))

    window('Afternoon sidelight', (-.465,.179,.145), .24,.065, 12.5, (1,.784,.541))
    window('Hall return', (.22,-.12,.36), .44,.31, 1.72, (.62,.81,1))


def build(root):
    global bpy, np, Vector, smooth
    import bpy
    import numpy as np
    from mathutils import Vector
    from animation.spacing import smooth
    from lighting import microsurface, lightkit

    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.name = 'Clean Tear'
    s.frame_start, s.frame_end = 0, 95
    s.render.fps, s.render.fps_base = 24, 1.
    s.render.engine = 'CYCLES'
    s.render.resolution_x, s.render.resolution_y = 1280, 720
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = 'PNG'
    s.render.image_settings.color_mode, s.render.image_settings.color_depth = 'RGB', '16'
    s.render.filepath = '//renders/'
    s.cycles.samples, s.cycles.max_bounces = 24, 3
    s.cycles.use_adaptive_sampling = False
    s.cycles.use_denoising, s.cycles.denoiser = True, 'OPENIMAGEDENOISE'
    s.cycles.use_animated_seed = False
    s.view_settings.view_transform = 'AgX'
    s.view_settings.look = 'AgX - Medium High Contrast'
    s['manifest_sha256'] = sha(root / MANIFEST)
    s['scene_sha256'] = sha(Path(__file__))
    wood = microsurface.timber()
    controls = wood.node_tree.nodes['Controls'].inputs
    controls['Spring growth'].default_value = (.68,.367,.132)
    controls['Late growth'].default_value = (.245,.078,.016)
    controls['Ring pitch'].default_value = .0027
    brass = stock('Tack brass', (.65,.304,.069), .29, 1110, .055, .88)
    dark = stock('Oxide', (.03,.017,.009), .65)
    red = stock('Vermilion', (.72,.042,.012), .42)
    board(brass, dark, red)
    old_print(stock('Silver gelatin', (1,1,1), .32, ink=print_plate(True)))
    broadside(stock('Uncoated paper', (1,1,1), .73, 1490, .055, ink=print_plate()),
              stock('Prussian blue', (.011,.066,.107)), red)
    fingertip(wood, brass, dark)
    set_camera_and_lights(s, lightkit.aim)
    for f, label in [(0,'Peel'),(24,'Next notice'),(40,'Lift'),(58,'Reach'),
                     (66,'Contact'),(72,'Out B'),(90,'Return')]:
        s.timeline_markers.new(label, frame=f)
    return s


def preflight(s, root, pins):
    import bpy
    from animation import motion

    for mod in ('animation.motion', 'animation.spacing', 'lighting.microsurface',
                'lighting.lightkit', 'slopes', 'runtime'):
        path = Path(sys.modules[mod].__file__).resolve()
        if pins.get(path.relative_to(root / VENDOR).as_posix()) != sha(path):
            raise RuntimeError(f'Unpinned module: {mod}')
    sheet, press, photo = [s.objects[n] for n in ('June concert','Press','Leaving print')]
    crest = sheet.data.shape_keys.key_blocks['Trapped air']
    centre = 40*145+64
    zs = {}

    def snapshot(f):
        s.frame_set(f)
        # Evaluate the actual deformed paper, before the back face from Solidify.
        deps = bpy.context.evaluated_depsgraph_get()
        evaluated = sheet.evaluated_get(deps)
        point = evaluated.matrix_world @ evaluated.data.vertices[centre].co
        zs[f] = point.z * 1000
        row = [v for ob in (sheet, press, photo, s.camera) for r in ob.matrix_world for v in r]
        return row + list(point) + [key.value for ob in (sheet,photo)
                                    for key in ob.data.shape_keys.key_blocks[1:]]

    drift = motion.seek_error(snapshot, range(96))
    if drift != 0:
        raise ValueError(f'Seek drift {drift}')
    # At local (0,0), the landing bow still contributes until F52.
    errors = {}
    for f in range(45,96):
        bow = 9*smooth(21/95)*(1-smooth((f-34)/18))
        errors[f] = abs(zs[f]-PAPER-height(f)-bow)
    if max(errors.values()) > .005:
        raise ValueError(f'Unexpected crest error (mm): {max(errors.items(), key=lambda e: e[1])}')
    if not (zs[48] > 2 and zs[58] > 6 and zs[66] == zs[72] and zs[90] > 5):
        raise ValueError('Invalid press trajectory')
    s.frame_set(66)
    pad = s.objects['Maple fingertip']
    lowest = min((pad.matrix_world @ v.co).z for v in pad.data.vertices)*1000
    gap = lowest - zs[66]
    if not -.001 <= gap < .04 or crest.value != 0:
        raise ValueError(f'F66 clearance {gap} mm')
    s.frame_set(71)
    if press.location.x < .13:
        raise ValueError('Fingertip still on board at the short out')
    s.frame_set(90)
    return dict(seek_drift=drift, seeks=288, press_gap_mm=round(gap,5), crest_error_mm=max(errors.values()),
                lift_mm={str(f):round(zs[f]-PAPER,4) for f in (45,48,58,66,71,72,90,95)})


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pin', type=Path, required=True)
    pin(parser.parse_args().pin.resolve())
