"""Blender background check on LOTUS.blend and existing passes. No Cycles tracing."""
import contextlib
import io
import json
import math
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import bpy
import numpy as np
from mathutils import Vector
import OpenImageIO as oiio

src = Path(__file__).resolve().parent
sys.path.insert(0, str(src.parents[2]/'collections/lighting'))
import lightkit as lk
import relight

s = bpy.context.scene
w = Path(sys.argv[sys.argv.index('--')+1]).resolve()
lk.device(s)


def arc():
    camera = s.camera
    cam = bpy.data.objects.new('test-camera', bpy.data.cameras.new('static'))
    s.collection.objects.link(cam)
    cam.location = (0, 0, 105)
    s.camera = cam
    mark = bpy.data.objects.new('target', None)
    s.collection.objects.link(mark)
    mark.location = (0, 0, 100)
    g = bpy.context.evaluated_depsgraph_get()
    point, normal = mark.location.copy(), Vector((0, 0, 1))
    anchor = lk.bind_surface(mark, g, point, normal)
    axis, roll = (1, 0, 0), .54
    for mode, distance in [('LINEAR', 3.), ('SMOOTH', 6.)]:
        lamp = bpy.data.objects.new('trial', bpy.data.lights.new('strip', 'AREA'))
        lamp.data.shape = 'RECTANGLE'
        s.collection.objects.link(lamp)
        speed = math.radians(120)
        def go():
            return lk.sweep_strip(s,g,lamp,anchor,(40,52,64),distance=distance,
                                  speed=speed,width=.05,length=.5,roll=roll,axis=axis,easing=mode)
        old = lamp.data.size, lamp.data.size_y, s.frame_current, len(bpy.data.actions)
        with patch.object(lk, '_trace_strip', side_effect=[{}, RuntimeError('stop')]):
            try:
                go()
            except RuntimeError as exc:
                assert str(exc)=='stop'
            else:
                raise AssertionError('Unexpected success')
        assert not lamp.animation_data and old == (lamp.data.size,lamp.data.size_y,s.frame_current,len(bpy.data.actions))
        report = go()
        assert report[0]['frame']==40 and report[-1]['frame']==64
        assert abs(lamp.data.size/distance-2*math.tan(.25))<1e-6
        assert abs(lamp.data.size_y/distance-2*math.tan(.025))<1e-6
        radial, angular = [], []
        for t in np.linspace(40,64,97):
            s.frame_set(int(t), subframe=float(t-int(t)))
            pos = lamp.matrix_world.translation
            u, v = lk.strip_offset(cam,point,normal,pos,axis,roll)
            phase = (t-40)/24
            if mode=='SMOOTH':
                phase = phase*phase*(3-2*phase)
            radial.append(abs((pos-point).length/distance-1))
            angular.append(abs(v-speed*(phase-.5)))
            assert abs(u)<1e-5
        print(mode, 'keys', len(report),'max radius error',max(radial),'max angle error rad',max(angular))
        assert max(radial)<.00036 and max(angular)<.001
    s.camera = camera


def compose(tmp):
    def snapshot():
        r=s.render
        return (s.compositing_node_group,s.frame_current,s.frame_subframe,r.filepath,
                r.use_compositing,r.resolution_x,r.resolution_y,r.resolution_percentage,
                r.image_settings.media_type,r.image_settings.file_format,r.image_settings.color_depth)
    t = s.compositing_node_group
    before = snapshot()
    extra = t.nodes.new('CompositorNodeRLayers')
    dst = tmp/'mix'
    for i, passes in enumerate([w/'rawA',src.parent/'plates', w/'rawA']):
        try:
            relight.compose_sequence(s,passes,[51],{dst:{}})
        except ValueError as exc:
            print('Rejected:',exc)
            assert i!=2 and not dst.exists()
        else:
            assert i==2
        assert snapshot()==before and not list(tmp.glob('.compose-*'))
        if i==0:
            t.nodes.remove(extra)
    def read(path):
        return oiio.ImageBuf(str(path)).get_pixels(oiio.FLOAT)
    error = abs(read(dst/'0051.png')-read(w/'A/0051.png'))*255
    print('F51 vs first composite',error.mean(),error.max())
    assert error.max()<=1.5 and error.mean()<=.05


def atomic(tmp):
    import os
    path = tmp/'0040.png'
    meta = tmp/'0040.png.json'
    def fake(**kwargs):
        Path(s.render.filepath).write_bytes(b'frame')
        return {'FINISHED'}
    def attempt(*options):
        args = ['test','--','--frames','40','--output',str(tmp), *options]
        with patch.object(sys,'argv',args),patch.object(bpy.ops,'render',SimpleNamespace(render=fake)):
            runpy.run_path(str(src/'render.py'))
    link = os.link
    def conflict(a,b):
        if b==meta:
            raise FileExistsError(b)
        link(a,b)
    with patch.object(os,'link',conflict):
        try:
            attempt()
        except FileExistsError:
            pass
        else:
            raise AssertionError('Expected link failure')
    assert not path.exists() and not meta.exists() and not list(tmp.glob('partial-*'))
    attempt()
    attempt('--resume')
    meta.write_text('{', encoding="utf-8")
    with contextlib.redirect_stderr(io.StringIO()) as error:
        try:
            attempt('--resume')
        except SystemExit as exc:
            assert exc.code==2 and 'incomplete frame metadata' in error.getvalue()
        else:
            raise AssertionError('Resumed truncated sidecar')


def reject_invalid_exports(tmp):
    # Minimal copies suffice: these failures must stop before reading/copying any video.
    (tmp/'retime').mkdir()
    (tmp/'curves.csv').write_bytes((w/'curves.csv').read_bytes())
    for issue in ('mae','max_abs','missing','watts','nan'):
        residuals = json.loads((w/'residuals.json').read_text(encoding="utf-8"))
        track = json.loads((w/'retime/trajectory.json').read_text(encoding="utf-8"))
        if issue=='missing':
            del residuals['0051']
        elif issue=='watts':
            track['samples'][str(track['hit'])]['delayed']['power'] += 1
        elif issue=='nan':
            residuals['0046']['mae'] = float('nan')
        else:
            residuals['0046'][issue] = 2.
        (tmp/'residuals.json').write_text(json.dumps(residuals), encoding="utf-8")
        (tmp/'retime/trajectory.json').write_text(json.dumps(track), encoding="utf-8")
        dst = tmp/'delivery'
        with patch.object(sys, 'argv', ['finish',str(tmp),'--publish',str(dst)]):
            try:
                runpy.run_path(str(src/'finish.py'),run_name='__main__')
            except ValueError as exc:
                assert 'power' in str(exc).lower() or 'residual' in str(exc).lower()
                print('Blocked',issue,exc)
            else:
                raise AssertionError('Published invalid evidence')
        assert not dst.exists()


with TemporaryDirectory(dir=w) as folder:
    compose(Path(folder))
    arc()
    reject_invalid_exports(Path(folder))
    atomic(Path(folder))
print('1A checks passed')
