"""G02 bench. Run via Blender background. Records linear EXR readings without display processing."""
import bpy, sys, time, json, math, argparse
from pathlib import Path
from mathutils import Vector
import numpy as np
import OpenImageIO as oi
sys.path.insert(0,str(Path(__file__).parent))
import barndoor as bd, lightkit as lk

parser=argparse.ArgumentParser()
parser.add_argument('out',type=Path)
parser.add_argument('--pilot',action='store_true')
parser.add_argument('--supplement',action='store_true',help='Only standalone gobo and 1B revision controls')
parser.add_argument('--controls-only',action='store_true',help='Quick diagnostic set without time trials')
parser.add_argument('--demo',action='store_true',help='save a small packed pattern wheel example in a separate directory')
parser.add_argument('--timing',choices=['fixed','matched','both','none'],default='both')
args=parser.parse_args(sys.argv[sys.argv.index('--')+1:])
root=args.out.resolve()
if root.exists() and any(root.iterdir()):
    raise FileExistsError('Use a new or empty directory for each measurement run: '+str(root))
root.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene
device=lk.device(s)
assert s.cycles.device=='GPU', 'No Cycles GPU device'
print('DEVICE',device,flush=True)
s.world=bpy.data.worlds.new('Black')
s.world.color=(0,0,0)
if s.world.node_tree:
    s.world.node_tree.nodes["Background"].inputs["Strength"].default_value=0.
r=s.render
r.resolution_x,r.resolution_y=640,400
r.resolution_percentage=100
r.use_persistent_data=True
r.image_settings.file_format='OPEN_EXR'
r.image_settings.color_depth='32'
r.image_settings.color_mode='RGB'
r.image_settings.exr_codec='NONE'
r.use_compositing=False
s.cycles.use_adaptive_sampling=False
s.cycles.use_denoising=False
s.cycles.max_bounces=0
s.cycles.use_light_tree=True
s.cycles.sample_clamp_direct=0.
s.cycles.sample_clamp_indirect=0.
s.cycles.light_sampling_threshold=0.
def obj(name,data=None):
    o=bpy.data.objects.new(name,data)
    s.collection.objects.link(o)
    return o

def diffuse(name,rgb):
    m=bpy.data.materials.new(name)
    m.use_nodes=True
    n=m.node_tree
    bs=n.nodes.new('ShaderNodeBsdfDiffuse')
    bs.inputs['Color'].default_value=(*rgb,1)
    n.links.new(bs.outputs[0],n.nodes['Material Output'].inputs[0])
    return m
white=diffuse('grey',(.55,)*3)
black=diffuse('flag',(.001,)*3)
wood=diffuse('oak',(.24,.092,.03))

def quad(name,lo,hi,mat):
    me=bpy.data.meshes.new(name)
    me.from_pydata([(lo,-2,0),(hi,-2,0),(hi,2,0),(lo,2,0)],[],[(0,1,2,3)])
    me.materials.append(mat)
    return obj(name,me)
left=quad('Receiver',-2,.18,white)
right=quad('Neighbour',.18,2,white)
receivers=bpy.data.collections.new('Receiver only')
receivers.objects.link(left)
cam=obj('Meter',bpy.data.cameras.new('orthographic'))
cam.data.type='ORTHO'
cam.data.ortho_scale=1.28
s.camera=cam
lamp=obj('Bench',bpy.data.lights.new('Strip','AREA'))
lamp.data.shape='RECTANGLE'
lamp.data.size=.04
lamp.data.size_y=.08
lamp.data.energy=100
atlas=[]
for name in ['Clear rectangle','Split']:
    im=bpy.data.images.new(name,512,512,alpha=True)
    im.colorspace_settings.name='Non-Color'
    data=np.ones((512,512,4),np.float32)
    if name=='Split':
        data[:,220:292,:3]=0
    im.pixels.foreach_set(data.ravel())
    im.pack()
    atlas.append(im)
# An actual 8-bit PNG loaded with Blender's default colour interpretation.
gray=root/'transmission-128.png'
png=oi.ImageOutput.create(str(gray))
assert png.open(str(gray),oi.ImageSpec(128,128,3,oi.UINT8))
assert png.write_image(np.full((128,128,3),128,dtype=np.uint8))
png.close()
loaded=bpy.data.images.load(str(gray))
initial_space=loaded.colorspace_settings.name
atlas.append(loaded)
barn,wheel=bd.install(lamp,images=atlas,replace=True)
assert loaded.colorspace_settings.name=='Non-Color'
loaded.pack()
emit=lamp.data.node_tree.nodes.get('Emission')
if not emit:
    emit=next(n for n in lamp.data.node_tree.nodes if n.type=='EMISSION')
wheel_out=emit.inputs['Strength'].links[0].from_socket
frame=obj('Door')
boards=[]
for x,y,a,b in [(-.545,0,.91,2),(.545,0,.91,2),(0,.53,.18,.94),(0,-.53,.18,.94)]:
    bpy.ops.mesh.primitive_cube_add(size=1)
    board=bpy.context.object
    board.parent=frame
    board.location=(x,y,0)
    board.scale=(a,b,.001)
    board.data.materials.append(black)
    board.visible_camera=False
    boards.append(board)
methods=['analytic','physical','thin','wood','gobo','link']
def configure(method,z,view,dx=0.,tilt=0.):
    rad=math.radians(view)
    cam.rotation_euler=(0,rad,0)
    cam.location=Vector((0,0,-z))+Vector((math.sin(rad),0,math.cos(rad)))*3.4
    left.location.z=right.location.z=-z
    lamp.light_linking.receiver_collection=receivers if method=='link' else None
    frame.location=(dx,0,-.6)
    frame.rotation_euler.y=math.radians(tilt)
    for o in boards:
        o.hide_render=method not in ('thin','wood')
        o.scale.z=.036 if method=='wood' else .001
        o.data.materials[0]=wood if method=='wood' else black
    nt=lamp.data.node_tree
    for link in list(emit.inputs['Strength'].links):
        nt.links.remove(link)
    emit.inputs['Strength'].default_value=1
    pattern=method in ('gobo','split','gray')
    barn.inputs['Density'].default_value=0. if pattern else 1.
    barn.inputs['Protect'].default_value=float(method!='unguarded')
    if pattern or method in ('analytic','physical','rounded','front','unguarded'):
        nt.links.new(wheel_out if pattern else barn.outputs[0],emit.inputs['Strength'])
    barn.inputs['Physical'].default_value=float(method!='analytic' and not pattern)
    barn.inputs['Shift X'].default_value=dx
    barn.inputs['Round'].default_value=.6 if method=='rounded' else 0
    for name,value in zip(('Soft L','Soft B','Soft R','Soft T'),(.005,.024,.018,.008)):
        barn.inputs[name].default_value=value if method=='rounded' else 0
    wheel.inputs['Slot'].default_value=float({'split':1,'gray':2}.get(method,0))
    wheel.inputs['Index'].default_value=.48 if method=='split' else 0

def render(label,seed=231,power=100.,spp=64,limit=0.,keep=False):
    start=time.monotonic()
    lamp.data.energy=power
    s.cycles.seed=seed
    s.cycles.samples=spp if not limit else 65536
    s.cycles.time_limit=limit
    path=root/(label+'.exr' if keep else 'scratch.exr')
    r.filepath=str(path)
    assert 'FINISHED' in bpy.ops.render.render(write_still=True)
    wall=time.monotonic()-start
    im=oi.ImageInput.open(str(path))
    hdr={attr.name:str(attr.value) for attr in im.spec().extra_attribs
         if any(k in attr.name.lower() for k in ('time','sample','cycles'))}
    arr=im.read_image(oi.FLOAT)[:,:,0].copy()
    im.close()
    assert np.isfinite(arr).all() and arr.max()>0
    center=float(arr[192:208,312:328].mean())
    row=dict(name=label,seed=seed,power=power,wall=wall,budget=limit,samples=s.cycles.samples,
             center=center,header=hdr)
    print(label,round(wall,3), round(center,6),hdr if label.startswith('warm') else '',flush=True)
    return arr,row

def record(log,method,z,angle,category,seed,power=100.,spp=64,limit=0.,dx=0.,tilt=0.,keep=False):
    label=f'{method}-{int(z*100)}-{angle}-{category}-{seed}-{limit:g}-{dx:g}-{tilt:g}'
    if (root/(label+'.json')).exists():
        raise FileExistsError('Duplicate measurement '+label)
    configure(method,z,angle,dx,tilt)
    data,row=render(label,seed,power,spp,limit,keep)
    row.update(method=method,depth=z,angle=angle,category=category,dx=dx,tilt=tilt)
    row.update(density=barn.inputs['Density'].default_value,protect=barn.inputs['Protect'].default_value,
               slot=wheel.inputs['Slot'].default_value)
    np.save(root/(label+'.npy'),data[188:212])
    (root/(label+'.json')).write_text(json.dumps(row), encoding="utf-8")
    log.write(json.dumps(row)+'\n')
    log.flush()
    return row['center']

def verify_api():
    # Invalid schedules must leave both socket and animation data untouched.
    pin=wheel.inputs['Phase']
    initial=pin.default_value
    for bad in ([],[(0,.2),(12,.1),(12,0)],[(1,.2),(0,.3)],[(1,.4),(3,math.nan)]):
        try:
            bd.phase_keys(s,wheel,bad)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)
        assert pin.default_value==initial and not wheel.id_data.animation_data
    s.render.fps=24
    s.render.fps_base=1.001
    bd.phase_keys(s,wheel,[(0,.7),(24,-.7),(48,0)])
    phase=[]
    for f,expected in [(0,0.),(12,.35035),(24,.7007),(36,.35035),(48,0.)]:
        s.frame_set(f)
        phase.append(float(pin.default_value))
        assert abs(phase[-1]-expected)<1.e-5
    wheel.id_data.animation_data_clear()
    pin.default_value=initial
    s.render.fps_base=1.
    s.frame_set(1)
    parent=obj('Non-rigid test')
    parent.scale=(1.,2.,1.)
    lamp.parent=parent
    try:
        bd.install(lamp,replace=True)
    except ValueError as exc:
        assert 'world transform' in str(exc)
    else:
        raise AssertionError('Inherited non-unit scale accepted')
    lamp.parent=None
    bpy.data.objects.remove(parent,do_unlink=True)
    return dict(fps_base=1.001,phase=phase,invalid_schedules_rejected=4,scaled_parent_rejected=True,
                gray_initial=initial_space,gray_sampled=loaded.colorspace_settings.name)

def controls(log):
    # Transform the complete rig, including receiver, emitters and camera, in one step.
    audit=verify_api()
    record(log,'unguarded',.4,0,'guard',231,keep=True)
    record(log,'gray',1.2,0,'gray',231,keep=True)
    common=obj('Common pose')
    for ob in (cam,left,right,frame,lamp):
        ob.parent=common
    common.location=(1.23,-.76,.52)
    common.rotation_euler=tuple(math.radians(v) for v in (23,-31,17))
    bpy.context.view_layer.update()
    audit['matrix_world']=[list(v) for v in lamp.matrix_world]
    for z in (1.2,2.4):
        for a in (0,28):
            for m in ('open','analytic','physical','gobo'):
                record(log,m,z,a,'rigid',231,keep=True)
    (root/'api-checks.txt').write_text(json.dumps(audit,indent=2), encoding="utf-8")
    print('CHECKS',audit,flush=True)
    for ob in (cam,left,right,frame,lamp):
        ob.parent=None
    bpy.data.objects.remove(common,do_unlink=True)

if args.demo:
    configure('split',1.2,0)
    s.frame_start,s.frame_end=0,48
    s.render.fps=24
    s.cycles.samples=64
    s.render.filepath='//renders/'
    wheel.inputs['Index'].default_value=0.
    bd.phase_keys(s,wheel,[(0,.72),(24,-.72),(48,0)])
    # Widen the surrounding iris to keep all four rotated corners on the film.
    for key in ['Top','Bottom','Left','Right']:
        barn.inputs[key].default_value=.125
    for f,expected in [(0,0.),(12,.36),(24,.72),(36,.36),(48,0.)]:
        s.frame_set(f)
        value=wheel.inputs['Phase'].default_value
        assert abs(value-expected)<1.e-5,(f,value)
        if f in (0,24,48):
            s.timeline_markers.new(f'{expected:.2f} rad',frame=f)
    s.frame_set(12)
    out=root/'G02.blend'
    if out.exists():raise FileExistsError(out)
    bpy.ops.wm.save_as_mainfile(filepath=str(out),compress=True,copy=True)
    check=[]
    for f in (0,24,48):
        s.frame_set(f)
        pix,metric=render(f'phase-{f}',spp=32,keep=True)
        check.append(pix)
    assert np.mean(abs(check[0]-check[1]))>.015
    assert np.mean(abs(check[0]-check[2]))<.0001
    (root/'phase.json').write_text(json.dumps(dict(
        mid_mean_change=float(abs(check[1]-check[0]).mean()),
        end_mean_change=float(abs(check[2]-check[0]).mean())),indent=2), encoding="utf-8")
    sys.exit(0)

configure('physical',1.2,0)
render('warm-1',spp=8)
render('warm-2',limit=.5)
(root/'device.txt').write_text(f'{bpy.app.version_string} {bpy.app.build_hash.decode()} {device} {lk.device_backend(s)}', encoding="utf-8")
calibration={}
if args.supplement or args.controls_only:
    methods=['gobo']
with (root/'run.jsonl').open('x', encoding='utf-8') as log:
    if args.controls_only:
        controls(log)
        sys.exit(0)
    for z in (1.2,2.4):
        for view in (0,28):
            for m in (methods if args.supplement else ['open']+methods):
                calibration[m,z,view]=record(log,m,z,view,'fixed',231,keep=True)
            if args.pilot:
                break
    if args.pilot:
        for m in ['rounded','split']:
            record(log,m,1.2,0,'shape',231,keep=True)
    else:
        record(log,'split',1.2,0,'shape',231,keep=True)
        if not args.supplement:
            record(log,'rounded',1.2,0,'shape',231,keep=True)
            for m in ['open','front']:
                record(log,m,.4,0,'guard',231,keep=True)
        controls(log)
        for z in (1.2,2.4):
            for view in (0,28):
                for m in methods:
                    baseline=calibration[m,z,view]
                    for seed in (231,947):
                        if seed!=231:
                            record(log,m,z,view,'fixed',seed)
                        record(log,m,z,view,'matched',seed,power=100*.5/baseline)
                    for shift in (.25,.5,1.,2.,4.):
                        dx=.002*shift*.6/z/math.cos(math.radians(view))
                        record(log,m,z,view,'shift',231,dx=dx)
                    if m in ('thin','wood'):
                        record(log,m,z,view,'yaw',231,tilt=25.,keep=True)
        for limit in (.5,2.,5.):
            for z in (1.2,2.4):
                for view in (0,28):
                    for m in methods:
                        baseline=calibration[m,z,view]
                        for cat,power in [('fixed',100.),('matched',100*.5/baseline)]:
                            if args.timing not in ('both',cat):
                                continue
                            for seed in (231,947):
                                record(log,m,z,view,cat,seed,power=power,limit=limit)
