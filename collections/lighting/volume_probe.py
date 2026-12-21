"""P1–P6. Blender 5.2 background -- fresh-directory. No production fog code needed."""
from pathlib import Path
import bpy,sys,math,json,time
import numpy as np
import OpenImageIO as oi
sys.path.insert(0,str(Path(__file__).resolve().parent))
import lightkit as lk,relight as rel
out=Path(sys.argv[sys.argv.index('--')+1]).resolve()
out.mkdir(parents=True,exist_ok=False)
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene
dev=lk.device(s)
assert s.cycles.device=='GPU'
s.world=bpy.data.worlds.new('Night')
s.world.color=(0,0,0)
s.world.node_tree.nodes['Background'].inputs[1].default_value=0
r=s.render
r.resolution_x,r.resolution_y,r.resolution_percentage=192,120,100
r.use_persistent_data=True
r.image_settings.media_type='MULTI_LAYER_IMAGE'
r.image_settings.file_format='OPEN_EXR_MULTILAYER'
r.image_settings.color_depth='32'
r.image_settings.exr_codec='NONE'
c=s.cycles
c.use_adaptive_sampling=c.use_denoising=False
c.samples=32
c.seed=487
c.max_bounces=3
c.volume_bounces=0
l=s.view_layers[0]
lk.groups(l,('Ray','Fill'))
l.cycles.denoising_store_passes=False
for tag in ['direct','indirect','scatter','transmit','majorant']:
    setattr(l.cycles,'use_pass_volume_'+tag,True)
l.use_pass_diffuse_direct=True
def obj(name,data,at):
    o=bpy.data.objects.new(name,data)
    s.collection.objects.link(o)
    o.location=at
    return o
cam=s.camera=obj('Eye',bpy.data.cameras.new('Lens'),(0,-5,1.6))
cam.data.lens=40
lk.aim(cam,(0,3,1.6))
def cube(name,at,size):
    bpy.ops.mesh.primitive_cube_add(size=1,location=at)
    o=bpy.context.object
    o.name=name
    for v in o.data.vertices:
        v.co.x*=size[0]; v.co.y*=size[1]; v.co.z*=size[2]
    m=bpy.data.materials.new(name)
    o.data.materials.append(m)
    t=m.node_tree
    t.nodes.clear()
    return o,t,t.nodes.new('ShaderNodeOutputMaterial')
wall,w,wo=cube('Screen',(0,3.05,1.6),(14,.1,9))
em=w.nodes.new('ShaderNodeEmission')
w.links.new(em.outputs[0],wo.inputs[0])
wall.lightgroup='Fill'
diff=w.nodes.new('ShaderNodeBsdfDiffuse')
diff.inputs[0].default_value=(.18,.18,.18,1)
obs,t,to=cube('Blocker',(0,-3.5,1.6),(.32,.1,5))
t.links.new(t.nodes.new('ShaderNodeBsdfDiffuse').outputs[0],to.inputs[0])
obs.hide_render=True
dom,nt,mo=cube('Air',(0,-1,1.6),(14,6,9))
add=nt.nodes.new
link=nt.links.new
co=add('ShaderNodeVolumeCoefficients')
print('PINS',[(k.name,k.identifier,k.type,k.enabled) for k in co.inputs],flush=True)
link(co.outputs[0],mo.inputs['Volume'])
def rgb(pin,v):
    pin.default_value=(*v,1) if pin.type=='RGBA' else v
absorb,scatter=co.inputs['Absorption Coefficients'],co.inputs['Scatter Coefficients']
print(absorb.identifier,scatter.identifier,flush=True)
rgb(absorb,(.14,)*3)
rgb(scatter,(0,)*3)
lamp=obj('Meter',bpy.data.lights.new('Fill','POINT'),(.75,-4.8,1.6))
lamp.data.energy=400
lamp.data.shadow_soft_size=0.
lamp.lightgroup='Fill'
lamp.hide_render=True
g=add('ShaderNodeNewGeometry')
v=add('ShaderNodeVectorTransform')
v.vector_type='POINT'
v.convert_from='WORLD'
v.convert_to='CAMERA'
link(g.outputs['Position'],v.inputs[0])
dist=add('ShaderNodeVectorMath')
dist.operation='LENGTH'
link(v.outputs[0],dist.inputs[0])
cut=add('ShaderNodeMath')
cut.operation='GREATER_THAN'
link(dist.outputs[1],cut.inputs[0])
cut.inputs[1].default_value=3.
mul=add('ShaderNodeMath')
mul.operation='MULTIPLY'
mul.inputs[1].default_value=.14
link(cut.outputs[0],mul.inputs[0])
def unlink(pin):
    for edge in list(pin.links):nt.links.remove(edge)
stats=dict(device=dev,version=bpy.app.version_string,build=bpy.app.build_hash.decode())
def take(tag):
    path=out/(tag+'.exr')
    r.filepath=str(path)
    start=time.monotonic()
    bpy.ops.render.render(write_still=True)
    dt=time.monotonic()-start
    h=oi.ImageInput.open(str(path))
    a={}
    i=0
    while h.seek_subimage(i,0):
        channels=h.spec().channelnames
        for field in set(n.split('.')[1] for n in channels):
            labels=[n for n in channels if n.split('.')[1]==field]
            if len(labels)>=3:
                ix=[channels.index('ViewLayer.'+field+'.'+k) for k in 'RGB']
                data=h.read_image(i,0,0,len(channels),oi.FLOAT)
                a[field]=data[:,:,ix]
        i+=1
    h.close()
    raw=a['Combined']
    assert np.isfinite(raw).all()
    groups={k[9:]:x for k,x in a.items() if k.startswith('Combined_')}
    box=np.s_[54:66,90:102]
    VD=a['Volume Direct']
    row=dict(wall=dt,spp=c.samples,mean=float(raw.mean()),center=float(raw[box].mean()),
             lg=rel.error(groups,raw)['relative_l2'],vd=float(VD.mean()),vi=float(a['Volume Indirect'].mean()),
             pillar=float(VD[box].mean()),beam=float(groups['Ray'].mean()),
             beam_vd_error=float(abs(groups['Ray']-VD).mean()),
             step=c.volume_step_rate,biased=c.volume_biased,bounces=c.volume_bounces)
    if 'Volume Scatter' in a and 'Volume Transmit' in a:
        row['debug_pair_l2']=rel.error({k:a[k] for k in ('Volume Scatter','Volume Transmit')},raw)['relative_l2']
    print(tag,row,flush=True)
    stats[tag]=row
    return raw
c.samples=128
take('absorb')
link(mul.outputs[0],absorb)
take('ball-primary')
w.links.new(diff.outputs[0],wo.inputs[0])
lamp.hide_render=False
take('ball-both')
dom.hide_render=True
take('clear-wall')
dom.hide_render=False
# Exact on-axis path. Shadow segment starts at the far face of the box.
R=math.sqrt(7.8**2+.75**2)
u=(7.8/R,-.75/R)
shadow=(8*u[0]-math.sqrt(3**2-(8*u[1])**2))-R/7.8
stats['optics']=dict(T6=math.exp(-.14*6),T4=math.exp(-.14*4),shadow_m=shadow,
    Tshadow=math.exp(-.14*shadow),Tshadow_measured=stats['ball-both']['center']/stats['clear-wall']['center']/stats['ball-primary']['center'])
print(stats['optics'],flush=True)
lamp.visible_volume_scatter=False
shaft=obj('Ray',bpy.data.lights.new('Slit','SPOT'),(-2.5,1,3.6))
shaft.data.spot_size=.34
shaft.data.spot_blend=.12
shaft.data.energy=1700
shaft.lightgroup='Ray'
lk.aim(shaft,(.45,-1,.15))
co.inputs['Anisotropy'].default_value=.55
unlink(absorb)
rgb(absorb,(.012,)*3)
rgb(scatter,(.11,)*3)
c.samples=32
take('homogeneous')
noise=add('ShaderNodeTexNoise')
noise.inputs['Scale'].default_value=4
link(g.outputs['Position'],noise.inputs['Vector'])
link(noise.outputs['Fac'],mul.inputs[0])
mul.inputs[1].default_value=.22
link(mul.outputs[0],scatter)
for b in (False,True):
    c.volume_biased=b
    pair=[]
    for k in (.25,1.,4.):
        c.volume_step_rate=k
        pair.append(take(('march' if b else 'null')+str(k)))
    repeat=take(('march' if b else 'null')+'-repeat4')
    stats[('march' if b else 'null')+'_repeat_delta']=float(abs(repeat-pair[-1]).mean())
    stats['march_delta' if b else 'null_delta']=float(abs(pair[0]-pair[-1]).mean())
c.volume_biased=False
c.volume_step_rate=1.
c.volume_bounces=1
take('bounce1')
c.volume_bounces=0
for a in ['diffuse','glossy','transmission','camera']:
    setattr(shaft,'visible_'+a,False)
take('volume-only')
obs.hide_render=False
take('foreground')
link(cut.outputs[0],mul.inputs[0])
take('protected')
shaft.hide_render=True
take('off')
(out/'probe.json').write_text(json.dumps(stats,indent=2,allow_nan=False), encoding="utf-8")
