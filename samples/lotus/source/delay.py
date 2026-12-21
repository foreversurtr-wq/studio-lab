"""Transfer the authored Lotus sweep in reflection coordinates. Run on LOTUS.blend."""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lotus import lk

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('destination', type=Path)
p.add_argument('--hit', type=int, default=61)
args = p.parse_args(sys.argv[sys.argv.index('--')+1:])
folder = args.destination.resolve()
folder.mkdir(parents=True, exist_ok=True)
rig = folder/'delay.blend'
if not 52 <= args.hit < 71 or rig.exists() or (folder/'trajectory.json').exists():
    p.error('Use a new output and a hit between F52 and F70')
scene = bpy.context.scene
lamp = scene.objects['04  /  reflected key']
drift = scene.objects['Wandering warm key']
scene.frame_set(51)
graph = bpy.context.evaluated_depsgraph_get()
centre = Vector(lamp['aim_at'])
boss = scene.objects['Cabochon.026']
anchor = lk.bind_surface(boss, graph, centre, centre - boss.matrix_world.translation)
# Two independent patches beside the exact optical target. Pick once, then reproject.
patches = {'anchor': anchor}
for name, x, y in [('bead', 544, 334), ('petal', 530, 323)]:
    obj, point, normal = lk.pick(scene, graph, ((x+.5)/1120, (y+.5)/560))
    patches[name] = lk.bind_surface(obj, graph, point, normal)
assert patches['bead']['object'] == boss.name and patches['petal']['object'] == 'Blade 2 / 07'
shift = args.hit - 51
interval = range(40, 72)
# Guard keys beyond both cut points isolate the edit from automatic end easing.
poses = sorted({args.hit, *range(args.hit-5, 24, -5), *range(args.hit+5, 88, 5)})
def sample():
    target, n = lk.surface_pose(scene, graph, anchor)
    return lk.strip_offset(scene.camera.evaluated_get(graph), target, n, lamp.matrix_world.translation)

def project(pt):
    u, v, z = world_to_camera_view(scene, scene.camera, pt)
    return [u, 1-v]

original, rows, offsets = {}, {}, {}
for f in range(poses[0]-shift, poses[-1]+1):
    scene.frame_set(f)
    original[f] = dict(power=lamp.data.energy, offset=sample())
    if f in interval:
        coords = {k:project(lk.surface_pose(scene, graph, b)[0]) for k,b in patches.items()}
        rows[f] = dict(uv=coords, original=original[f], drift_uv=project(drift.matrix_world.translation),
                       drift_distance=(drift.matrix_world.translation-centre).length)
for f in poses:
    offsets[f] = (0., 0.) if f == args.hit else original[f-shift]['offset']

# Edit in memory only. The saved copy is a shot extract, not a whole-film replacement.
lamp.animation_data_clear()
ad = lamp.data.animation_data
curves = ad.action.layers[0].strips[0].channelbag(ad.action_slot).fcurves
curve = curves.find('energy')
for key in reversed(list(curve.keyframe_points)):
    key.co_ui = key.co.x + shift, key.co.y
curve.update()
width = 2*math.atan(.19/(2*3.65))
diagnostics = lk.sweep_strip(scene, graph, lamp, anchor, (poses[0],args.hit,poses[-1]),
                             distance=3.65, width=width, offsets=offsets)
for f in interval:
    scene.frame_set(f)
    delayed = dict(power=lamp.data.energy, offset=sample())
    source = original[f-shift]
    rows[f].update(delayed=delayed, source=source)
    if abs(delayed['power'] - source['power']) > .001:
        raise ValueError((f, delayed, source))
if any(abs(v) > 1e-5 for v in rows[args.hit]['delayed']['offset']):
    raise ValueError('Missed target')
scene.frame_start, scene.frame_end = 40, 71
scene.timeline_markers.get('02   /   Glint').frame = args.hit
scene.frame_set(args.hit)
scene.render.resolution_x, scene.render.resolution_y = 1600, 800
scene.cycles.samples = 32
scene.cycles.use_denoising = False
lk.device(scene)
record = dict(frame_range=[40,72], hit=args.hit, delay=shift, binding=patches,
              width=width, distance=3.65, controls=offsets, diagnostics=diagnostics, samples=rows)
print('HIT', rows[args.hit], 'DIAGNOSTICS',next(item for item in diagnostics if item['frame']==args.hit))
print('MAX offset difference rad', max(abs(v-w) for row in rows.values()
      for v,w in zip(row['delayed']['offset'],row['source']['offset'])))
if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(rig),compress=True,copy=True):
    raise RuntimeError('save failed')
(folder/'trajectory.json').write_text(json.dumps(record,indent=2), encoding="utf-8")
