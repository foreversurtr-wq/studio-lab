"""Render a rig pair, or the fixed-sample EXR and bounce controls. Blender Python."""
import argparse,bpy,json,hashlib,sys,os,time,uuid
from pathlib import Path
src=Path(__file__).resolve().parent
sys.path.insert(0,str(src.parents[2]/'collections/lighting'))
import lightkit as lk

parser=argparse.ArgumentParser()
parser.add_argument('root',type=Path)
parser.add_argument('--plates',action='store_true')
parser.add_argument('--resume',action='store_true')
args=parser.parse_args(sys.argv[sys.argv.index('--')+1:])
root=args.root.resolve()
def sha(p):
    with p.open('rb') as h:
        return hashlib.file_digest(h,'sha256').hexdigest()

def save(s,name,path,config):
    meta=path.with_suffix(path.suffix+'.json')
    if meta.exists() or path.exists():
        if (args.resume and meta.exists() and path.exists() and
            (old:=json.loads(meta.read_text(encoding="utf-8")))['render']==config and old['sha256']==sha(path)):
            return
        raise FileExistsError('Unexpected or unmatched file '+str(path))
    tmp=path.with_name('partial-'+uuid.uuid4().hex+path.suffix)
    side=tmp.with_suffix(tmp.suffix+'.json')
    start=time.monotonic()
    try:
        s.render.filepath=str(tmp)
        assert 'FINISHED' in bpy.ops.render.render(write_still=True)
        elapsed=time.monotonic()-start
        result=dict(sha256=sha(tmp),seconds=elapsed,render=config)
        side.write_text(json.dumps(result,indent=2), encoding="utf-8")
        os.link(tmp,path)
        try:
            os.link(side,meta)
        except BaseException:
            path.unlink()
            raise
    finally:
        tmp.unlink(missing_ok=True)
        side.unlink(missing_ok=True)
    print('RENDER',name,path.name,round(elapsed,3),flush=True)

for name in ['Early','Late']:
    rig=root/(name+'.blend')
    bpy.ops.wm.open_mainfile(filepath=str(rig),load_ui=False,use_scripts=False)
    s=bpy.context.scene
    backend,device=lk.configure_device(s)
    s.cycles.denoising_use_gpu=(backend!='CPU')
    l=s.view_layers[0]
    d=root/('exr' if args.plates else 'png')/name
    d.mkdir(parents=True,exist_ok=args.resume)
    if args.plates:
        for key in ('diffuse_direct','diffuse_indirect','diffuse_color','glossy_direct',
                    'glossy_indirect','glossy_color','object_index'):
            setattr(l,'use_pass_'+key,True)
        r=s.render.image_settings
        r.media_type='MULTI_LAYER_IMAGE'
        r.file_format='OPEN_EXR_MULTILAYER'
        r.color_depth='32'
        r.exr_codec='ZIP'
        s.cycles.use_denoising=False
        l.cycles.denoising_store_passes=False
        s.cycles.use_adaptive_sampling=False
        s.cycles.samples=64
    base=dict(rig_sha256=sha(rig),script=sha(Path(__file__)),engine=s.render.engine,
              device=device,backend=backend,version=bpy.app.version_string,build=bpy.app.build_hash.decode(),
              samples=s.cycles.samples,seed=s.cycles.seed,adaptive=s.cycles.use_adaptive_sampling,
              denoise=s.cycles.use_denoising,view=s.view_settings.view_transform,look=s.view_settings.look,
              exposure=s.view_settings.exposure,shutter=s.render.motion_blur_shutter)
    for f in ([36,48,60] if args.plates else range(96)):
        s.frame_set(f)
        path=d/(f'{f:04}.'+('exr' if args.plates else 'png'))
        save(s,name,path,dict(base,frame=f))
    if args.plates and name=='Early':
        # Only change wood on screen timbers. Keep visibility, normals, path sampling
        # settings, camera, brass, lights and the case behind them unchanged.
        s.frame_set(48)
        absorber=bpy.data.materials.new('Control • black')
        t=absorber.node_tree
        bs=t.nodes.new('ShaderNodeBsdfDiffuse')
        bs.inputs[0].default_value=(0.,0.,0.,1.)
        t.links.new(bs.outputs[0],t.nodes['Material Output'].inputs[0])
        changed=[]
        for o in bpy.data.collections['03 • Openwork'].objects:
            for slot in o.material_slots:
                if slot.material and slot.material.name.startswith('Timber'):
                    changed.append(o.name)
                    slot.material=absorber
        assert len(changed)>=9
        save(s,name,d/'0048-black.exr',dict(base,frame=48,black_screen=changed))
