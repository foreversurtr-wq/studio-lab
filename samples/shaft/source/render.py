"""Blender -b -P render.py -- new-folder [--pilot 0 30 90]."""
import bpy,sys,time,json,hashlib,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import hall
from hall import fog, lk
args=sys.argv[sys.argv.index('--')+1:]
root=Path(args[0]).resolve()
root.mkdir(parents=True,exist_ok=False)
s,device,beam,domain,cfg,panel=hall.build()
r=s.render
c=s.cycles
if '--pilot' in args:
    r.resolution_percentage=60
    c.use_denoising=True
    c.denoiser='OPENIMAGEDENOISE'
    c.denoising_use_gpu=(s.cycles.device=='GPU')
    c.samples=16
    for f in map(int,args[2:]):
        s.frame_set(f)
        print(f,hall.coords(s,beam,panel),flush=True)
        r.filepath=str(root/f'{f}.png')
        bpy.ops.render.render(write_still=True)
    sys.exit(0)
def sha(p):
    with p.open('rb') as h:return hashlib.file_digest(h,'sha256').hexdigest()
def save(p,value):
    part=p.with_suffix('.tmp')
    with part.open('x', encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2)
    os.replace(part,p)
r.image_settings.media_type='MULTI_LAYER_IMAGE'
r.image_settings.file_format='OPEN_EXR_MULTILAYER'
r.image_settings.color_depth='32'
r.image_settings.exr_codec='ZIP'
rig=root/'SHAFT.blend'
bpy.ops.wm.save_as_mainfile(filepath=str(rig),compress=True,copy=True)
lib=hall.ROOT/'collections/lighting'
files=[Path(__file__).resolve(),Path(hall.__file__),Path(hall.sl.__file__),lib.parent/"runtime.py"]+[lib/k for k in ('lightkit.py','volume.py','barndoor.py')]
meta=dict(engine='CYCLES',backend=lk.device_backend(s),device=device,version=bpy.app.version_string,
          build=bpy.app.build_hash.decode(),rig_sha256=sha(rig),sources={p.relative_to(hall.ROOT).as_posix():sha(p) for p in files},
          medium=cfg,volume_biased=c.volume_biased,bounces=c.volume_bounces,seed=c.seed,
          samples=c.samples,adaptive_min=c.adaptive_min_samples,threshold=c.adaptive_threshold,
          exposure=s.view_settings.exposure,watts=beam.data.energy,shutter=r.motion_blur_shutter,
          size=[r.resolution_x,r.resolution_y],fps=24,range=[0,95],guides=True,denoise=False)
save(root/'scene.json',meta)
scene_hash=sha(root/'scene.json')
folder=root/'exr'
folder.mkdir()
key=[8,40,67,95]
r.image_settings.exr_codec='NONE'
def shot(f,ctrl=''):
    s.frame_set(f)
    path=folder/f'{f:04}{ctrl}.exr'
    tmp=path.with_suffix('.part.exr')
    if path.exists() or tmp.exists():raise FileExistsError(path)
    r.image_settings.exr_codec='ZIP' if ctrl or f in key else 'NONE'
    r.filepath=str(tmp)
    pose=hall.coords(s,beam,panel)
    st=time.monotonic()
    try:
        if 'FINISHED' not in bpy.ops.render.render(write_still=True):raise RuntimeError('No render')
        dt=time.monotonic()-st
        row=dict(scene_sha256=scene_hash,frame=f,control=ctrl,pose=pose,seconds=dt,
                 seed=c.seed,sha256=sha(tmp))
        os.link(tmp,path)
        save(path.with_suffix('.exr.json'),row)
        print('SHAFT',path.name,round(dt,3),flush=True)
    finally:tmp.unlink(missing_ok=True)
for f in key:shot(f)
beam.hide_render=True
shot(40,'-off')
beam.hide_render=False
for o in panel.children:o.hide_render=True
shot(67,'-open')
for o in panel.children:o.hide_render=False
mat=domain.data.materials[0]
domain.data.materials[0]=fog.material('Full distance',uniform=True,**cfg)[0]
# Uniform control must include the path between camera and post.
for v in domain.data.vertices:
    if v.co.y<0:v.co.y=-4.65
domain.data.update()
shot(40,'-uniform')
for v in domain.data.vertices:
    if v.co.y<0:v.co.y=-1.13
domain.data.update()
domain.data.materials[0]=mat
c.seed=8761
shot(40,'-repeat')
c.seed=meta['seed']
for f in range(96):
    if f not in key:shot(f)
