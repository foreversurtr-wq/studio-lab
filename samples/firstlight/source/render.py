"""First Light • run via Blender 5.2 -b -P render.py -- ... . Portable with the packed blend."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
import os
import uuid

sys.dont_write_bytecode=True
import bpy
import numpy as np
import OpenImageIO as oi

HERE=Path(__file__).resolve().parent
CAMERAS=('Cam_Mech','Cam_Dial')


def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(1<<20),b''):h.update(block)
    return h.hexdigest()


def device(s,wanted):
    pref=bpy.context.preferences.addons['cycles'].preferences
    if wanted!='CPU':
        order=('OPTIX','CUDA','METAL','HIP','ONEAPI') if wanted=='AUTO' else (wanted,)
        for kind in order:
            try:
                pref.compute_device_type=kind
                pref.refresh_devices()
            except (TypeError,ValueError,RuntimeError):
                continue
            cards=[d for d in pref.devices if d.type==kind]
            if cards:
                for d in pref.devices:d.use=d.type==kind
                s.cycles.device='GPU'
                return kind,[d.name for d in cards]
        if wanted!='AUTO':raise RuntimeError(f'{wanted} unavailable. No implicit CPU fallback.')
    s.cycles.device='CPU'
    return 'CPU',['CPU']


def arguments():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--build-blend',type=Path)
    mode.add_argument('--blend',type=Path)
    p.add_argument('--out',type=Path)
    p.add_argument('--device',choices=('AUTO','METAL','CUDA','OPTIX','HIP','ONEAPI','CPU'),default='AUTO')
    p.add_argument('--frames',type=int,nargs=2,metavar=('IN','OUT'))
    p.add_argument('--cameras',nargs='+',choices=CAMERAS,default=list(CAMERAS))
    p.add_argument('--samples',type=int,default=32)
    p.add_argument('--res',type=int,nargs=2,default=(1280,720))
    p.add_argument('--smoke',action='store_true')
    p.add_argument('--resume',action='store_true',help='Skip only hash- and settings-matched frames')
    argv=sys.argv[sys.argv.index('--')+1:]
    # The packed --blend renderer stays independent of the source checkout.
    if '--blend' not in argv and (HERE/'scene.py').is_file():
        sys.path.insert(0,str(HERE))
        import scene
        scene.add_build_options(p)
    args=p.parse_args(argv)
    if getattr(args,'no_stylized_sweep',False) and not args.build_blend:
        p.error('--no-stylized-sweep requires --build-blend')
    w,h=args.res
    if min(w,h)<64 or w%2 or h%2 or w<h or args.samples<=0:p.error('Use even landscape dimensions and positive spp')
    if args.frames and not 0<=args.frames[0]<args.frames[1]<=120:p.error('Use [in,out) within [0,120)')
    if args.smoke and (args.frames or set(args.cameras)!=set(CAMERAS)):p.error('Smoke uses both cameras and fixed frames')
    if len(set(args.cameras))!=len(args.cameras):p.error('Repeated camera')
    if not args.build_blend and not args.smoke and not args.frames:p.error('Select --smoke or --frames')
    return args


def build(path,args):
    if path.exists():raise FileExistsError(f'Preserve the existing blend: {path}')
    sys.path.insert(0,str(HERE))
    import scene
    s=scene.build(*args.res,args.samples,stylized_sweep=not args.no_stylized_sweep)
    report=scene.preflight(s)
    print('PREFLIGHT',json.dumps(report),flush=True)
    s['preflight']=json.dumps(report)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':area.spaces.active.region_3d.view_perspective='CAMERA'
    text=bpy.data.texts.new('FirstLight_render.py')
    text.write(Path(__file__).read_text(encoding="utf-8"))
    text.use_module=False
    path.parent.mkdir(parents=True,exist_ok=True)
    if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(path),compress=True,copy=True):
        raise RuntimeError('Save failed')


def inspect(path,w,h):
    a=oi.ImageBuf(str(path)).get_pixels(oi.FLOAT)
    if a.shape!=(h,w,3) or not np.isfinite(a).all():raise ValueError(str(path))
    y=a@np.array([.2126,.7152,.0722],dtype=np.float32)
    mean,std,white,black=map(float,(y.mean(),y.std(),(y>=.985).mean(),(y<=.005).mean()))
    if not .022<mean<.88 or std<.025 or white>.08 or black>.80:
        raise ValueError(f'Exposure failure {path}: {mean,std,white,black}')
    return dict(mean_Y=mean,std_Y=std,white=white,black=black,p99_Y=float(np.percentile(y,99)))


def run():
    args=arguments()
    path=(args.build_blend or args.blend).resolve()
    if path.suffix!='.blend':raise ValueError('Expected .blend')
    if args.build_blend:build(path,args)
    bpy.ops.wm.open_mainfile(filepath=str(path),load_ui=False,use_scripts=False)
    s=bpy.context.scene
    maps=[i for i in bpy.data.images if i.name.startswith(('SL Mean ','SL Products '))]
    if s.get('firstlight_version')!=1 or len(maps)!=14 or not all(i.packed_file for i in maps):
        raise ValueError('Not a portable First Light scene')
    identity=sha(path)
    print('PACKED',path,identity,len(maps),'maps',flush=True)
    if not args.smoke and not args.frames:return
    kind,devices=device(s,args.device)
    w,h=args.res
    spp=args.samples
    if args.smoke:
        if w>896:
            h=2*round(448*h/w)
            w=896
        spp=min(spp,16)
    s.render.resolution_x,s.render.resolution_y=w,h
    s.cycles.samples=spp
    s.render.use_persistent_data=True
    # Scale the four isolated-emission radii once after reopening.
    for node in s.compositing_node_group.nodes:
        if node.type!='GROUP':continue
        for b in node.node_tree.nodes:
            if b.type=='BLUR':
                socket=b.inputs['Size']
                if socket.type=='VECTOR':socket.default_value=[v*w/s['table_width'] for v in socket.default_value]
                else:socket.default_value*=w/s['table_width']
    root=(args.out or path.parent).resolve()/('smoke' if args.smoke else 'frames')
    tasks=([(CAMERAS[0],46),(CAMERAS[1],92)] if args.smoke else
           [(cam,f) for cam in args.cameras for f in range(*args.frames)])
    record=dict(blend=identity,engine='CYCLES',version=bpy.app.version_string,device=kind,
                hardware=devices,res=[w,h],spp=spp,smoke=args.smoke)
    print('RENDER',json.dumps(record),flush=True)
    for name,f in tasks:
        folder=root/name
        folder.mkdir(parents=True,exist_ok=True)
        dst=folder/f'{f:04d}.png'
        info=dst.with_suffix('.json')
        spec=dict(record,frame=f,camera=name)
        if dst.exists() or info.exists():
            if args.resume and info.is_file() and dst.is_file():
                meta=json.loads(info.read_text(encoding="utf-8"))
                if meta['spec']==spec and sha(dst)==meta['sha256']:continue
            raise FileExistsError(f'Existing or stale candidate: {dst}')
        s.camera=s.objects[name]
        s.frame_set(f)
        pin=bpy.data.materials[s['lab_bronze']].node_tree.nodes['Controls'].inputs['Pixel scale']
        pin.default_value=s.camera['pixel_scale'][f]*s['table_width']/w
        tmp=folder/f'.{uuid.uuid4().hex}.png'
        side=tmp.with_suffix('.json')
        try:
            start=time.monotonic()
            s.render.filepath=str(tmp)
            if 'FINISHED' not in bpy.ops.render.render(write_still=True):raise RuntimeError('Render failed')
            meta=dict(spec=spec,sha256=sha(tmp),seconds=round(time.monotonic()-start,3),**inspect(tmp,w,h))
            side.write_text(json.dumps(meta,indent=2,allow_nan=False)+'\n', encoding="utf-8")
            os.link(tmp,dst)
            try:os.link(side,info)
            except BaseException:
                dst.unlink()
                raise
            print('FRAME',json.dumps(meta),flush=True)
        finally:
            tmp.unlink(missing_ok=True)
            side.unlink(missing_ok=True)


if __name__=='__main__':run()
