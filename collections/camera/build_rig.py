"""Generate a portable, keyframed camera and four motion controls in Blender 5.2.
Use the command in collections/README.md in a fresh batch process.
"""
from pathlib import Path
import sys
import bpy
from math import pi

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "animation")]
from framing import ease, framing, reveal
from spacing import closure, NAMES


def marker(name, location, size, parent, style='CUBE'):
    ob = bpy.data.objects.new(name, None)
    ob.empty_display_type = style
    ob.empty_display_size = size
    ob.location = location
    parent.objects.link(ob)
    return ob


def key(ob, path, value, frame, channel):
    setattr(ob, path, value)
    ob.keyframe_insert(data_path=path, frame=frame, group=channel)


def collection(scene, name):
    c = bpy.data.collections.new(name)
    scene.collection.children.link(c)
    return c


def camera(name, parent, point):
    data = bpy.data.cameras.new(name)
    obj = bpy.data.objects.new(name, data)
    parent.objects.link(obj)
    obj.rotation_euler = (pi/2, 0., 0.)
    data.sensor_fit = 'HORIZONTAL'
    data.sensor_width = 36.
    data.dof.use_dof = True
    data.dof.focus_object = point
    data.dof.aperture_fstop = 4.
    return obj


def build():
    sc = bpy.context.scene
    sc.name = 'Studio Lab   |   Framing & Spacing'
    sc.render.fps = 24
    sc.frame_start, sc.frame_end = 0, 95
    a = collection(sc, '01   /   Constant size')
    target = marker('Target   /   0.5 m', (0, 0, 1), .25, a)
    marker('Distance reference  +3m', (0, 3, 1), .25, a)
    dolly = camera('Dolly   /   24 to 72 mm', a, target)
    sc.camera = dolly
    b = collection(sc, '02   /   Occlusion timing')
    anchor = marker('Crossing   /   sightline', (6, 0, 1), .25, b)
    post = marker('Pillar guide   /   width 1m', (6, -6, 1), .5, b)
    post.scale = (1, .001, 2)
    rails = []
    for tag, start in [('Early', .2), ('Late', 1.55)]:
        cam = camera(tag, b, anchor)
        cam.data.lens = 40.
        rails.append((cam, start))
        sc.timeline_markers.new(tag + '   /   clear center', frame=int(reveal(start)*24)+1)
    c = collection(sc, '03   /   Travel 1m • F000–047')
    drives = {name: marker(name, (i-1.5, 0, 0), .18, c, 'SPHERE')
              for i, name in enumerate(NAMES)}
    for f in range(96):
        depth = 2 + 4*ease(f/95.)
        key(dolly, 'location', (0., -depth, 1.), f, 'Rail')
        key(dolly.data, 'lens', framing(2, 24, depth)[0], f, 'Lens')
        for cam, start in rails:
            x = 2.5 * ease((f/24.-start)/1.5)
            key(cam, 'location', (6.+x, -10., 1.), f, 'Phase')
        if f < 48:
            for name, ob in drives.items():
                ob.location.z = -closure(name, f)
                ob.keyframe_insert(data_path='location', index=2, frame=f, group='Travel')
    # Curves sample the analytical functions at integer frames. No drivers or
    # callbacks needed. Linear segments retain bounds between neighboring keys.
    for action in bpy.data.actions:
        for layer in action.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    for curve in bag.fcurves:
                        for p in curve.keyframe_points:
                            p.interpolation = 'LINEAR'
                        curve.update()
    sc.frame_set(0)


if __name__ == '__main__':
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('Start in a fresh factory batch process')
    out = Path(sys.argv[sys.argv.index('--')+1]).resolve()
    if out.exists() or out.suffix.lower() != '.blend':
        raise FileExistsError('Choose a new .blend file')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build()
    for screen in bpy.data.screens:
        for area in screen.areas:
            for space in area.spaces:
                params = getattr(space, 'params', None)
                if params is not None and hasattr(params, 'directory'):
                    params.directory = b'' if isinstance(params.directory, bytes) else ''
    bpy.ops.wm.save_as_mainfile(filepath=str(out), compress=True)
