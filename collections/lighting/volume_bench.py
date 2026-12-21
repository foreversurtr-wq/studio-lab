"""G08/G09/G16, Cycles 5.2 GPU. -- fresh-directory [--pilot]."""
import bpy,sys,time,math,json
from pathlib import Path
import numpy as np
from mathutils import Vector
sys.path.insert(0,str(Path(__file__).resolve().parent))
import lightkit as lk,volume as fog,volume_io as vio
argv=sys.argv[sys.argv.index('--')+1:]
root=Path(argv[0]).resolve()
root.mkdir(parents=True,exist_ok=False)
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene
device=lk.device(s)
assert s.cycles.device=='GPU', 'No Cycles GPU device'
s.world=bpy.data.worlds.new('Black')
s.world.color=(0,0,0)
s.world.node_tree.nodes['Background'].inputs['Strength'].default_value=0
s.world.lightgroup='Day'
r=s.render
r.resolution_x,r.resolution_y,r.resolution_percentage=640,360,100
r.use_persistent_data=True
r.image_settings.media_type='MULTI_LAYER_IMAGE'
r.image_settings.file_format='OPEN_EXR_MULTILAYER'
r.image_settings.color_depth='32'
r.image_settings.exr_codec='NONE'
c=s.cycles
c.use_adaptive_sampling=False
c.use_denoising=False
c.max_bounces=3
c.diffuse_bounces=1
c.glossy_bounces=1
c.sample_clamp_indirect=0
l=s.view_layers[0]
lk.groups(l,('Beam','Day'))
l.cycles.use_pass_volume_direct=l.cycles.use_pass_volume_indirect=True
l.cycles.pass_debug_sample_count=True
l.use_pass_object_index=True
def obj(k,data,at):
    ob=bpy.data.objects.new(k,data)
    s.collection.objects.link(ob)
    ob.location=at
    return ob
cam=s.camera=obj('Observer',bpy.data.cameras.new('40 mm'),(0,-6.4,1.45))
cam.data.lens=40.
def point(x=0,y=-6.4):
    cam.location=(x,y,1.45)
    lk.aim(cam,(0,0,1.45))
point()
def slab(name,loc,size,v,index):
    bpy.ops.mesh.primitive_cube_add(size=1,location=loc)
    o=bpy.context.object
    o.name=name
    o.scale=size
    o.pass_index=index
    m=bpy.data.materials.new(name)
    o.data.materials.append(m)
    t=m.node_tree
    bs=t.nodes.new('ShaderNodeBsdfDiffuse')
    bs.inputs[0].default_value=(v,v,v,1.)
    t.links.new(bs.outputs[0],t.nodes['Material Output'].inputs[0])
    return o
wall=slab('Far field',(0,3.8,1.55),(16,.1,6),.068,1)
ground=slab('Floor',(0,0,-.04),(20,22,.08),.086,2)
pillar=slab('Near black',(0,-3.15,1.8),(.31,.25,4),.009,3)
post=slab('Inner post',(0,.18,1.6),(.36,.28,3.3),.028,4)
flag=slab('Sliding shutter',(-1.67,1.04,1.8),(.12,.26,3.9),.012,5)
# A real split in the incident beam.
bar=slab('Window muntin',(-2.49,1.54,2.9),(.08,.09,4.1),.08,6)
slab('Neutral near target',(-1.29,-.45,1.1),(.43,.27,2.2),.28,7)
slab('Neutral far target',(2.1,2.17,1.18),(.61,.33,2.36),.28,8)
shaft=obj('Beam',bpy.data.lights.new('Beam','SPOT'),(-3.8,2.5,4.))
shaft.data.energy=3050
shaft.data.spot_size=.31
shaft.data.spot_blend=.12
shaft.data.shadow_soft_size=.045
shaft.data.color=(1.,.56,.24)
shaft.lightgroup='Beam'
lk.aim(shaft,(0,0,1.45))
fill=obj('Cold fill',bpy.data.lights.new('Day','AREA'),(1.45,-4.25,2.95))
fill.data.energy=190.
fill.data.size=3
fill.data.color=(.28,.58,1.)
fill.lightgroup='Day'
lk.aim(fill,(0,1,1.))
settings=dict(T=.36,Distance=10.,Albedo=.85,Anisotropy=.65)
mat,air=fog.material(**settings,Start=-2.5,Edge=.62,End=4.6,Top=4.2,Top_fade=.45,
                      Height_scale=4.5,Texture=.54,Frequency=2.4)
uniform,_=fog.material('Constant',uniform=True,**settings)
domain=fog.domain(s.collection,(-5.6,-6.2,-.24),(5.6,3.66,5.1),mat)
try:fog.domain(s.collection,(-1,0,0),(1,1,1),mat)
except ValueError:pass
else:raise AssertionError('overlap check failed')
def setair(**kw):
    for key,val in kw.items():air.inputs[key.replace('_',' ')].default_value=val
def draw(tag,*,samples=32,seed=71,limit=0.,**meta):
    path=root/(tag+'.exr')
    if path.exists():raise FileExistsError(path)
    r.filepath=str(path)
    c.seed=seed
    c.samples=65536 if limit else samples
    c.time_limit=limit
    t=time.monotonic()
    assert 'FINISHED' in bpy.ops.render.render(write_still=True)
    seconds=time.monotonic()-t
    a=vio.layers(path)
    error=vio.check(a)['relative_l2']
    row=dict(name=tag,device=device,backend=lk.device_backend(s),build=bpy.app.build_hash.decode(),seed=seed,
             spp=None if limit else samples,budget=limit,wall=seconds,group_error=error,
             biased=c.volume_biased,step=c.volume_step_rate if c.volume_biased else None,
             bounces=c.volume_bounces,g=float(air.inputs['Anisotropy'].default_value),
             mean=float(a['Volume Direct'].mean()),**meta)
    if 'Debug Sample Count' in a:row['sample_count_raw']=float(a['Debug Sample Count'].mean())
    print(tag,round(seconds,3),row['mean'],error,flush=True)
    if tag!='warm':
        with (root/'runs.jsonl').open('a', encoding='utf-8') as log:log.write(json.dumps(row)+'\n')
    return a
for o in [pillar,post,flag]:o.hide_render=True
fog.sampling(s)
draw('warm',samples=4)
if '--pilot' in argv:
    draw('pilot',samples=24)
    sys.exit(0)
modes=dict(null=1.,fine=.25,normal=1.,coarse=4.)
for g in (0.,.65):
    setair(Anisotropy=g)
    for b in (0,1):
        fog.sampling(s,bounces=b)
        draw(f'ref-{g}-{b}',samples=256,family='reference')
        for mode,step in modes.items():
            fog.sampling(s,biased=mode!='null',step=step,bounces=b)
            for seed in [71,319]:
                draw(f'fixed-{mode}-{g}-{b}-{seed}',seed=seed,samples=24,family='fixed',mode=mode)
for limit in (1,3):
    for mode,step in modes.items():
        fog.sampling(s,biased=mode!='null',step=step)
        for seed in (71,319):
            draw(f'budget-{mode}-{limit}-{seed}',limit=limit,seed=seed,family='budget',mode=mode)
fog.sampling(s)
pillar.hide_render=False
for i,y in enumerate([-6.,-5.42,-4.78]):
    point(y=y)
    for kind in ['dry','uniform','zone','sphere']:
        domain.hide_render=kind=='dry'
        domain.data.materials[0]=uniform if kind=='uniform' else mat
        setair(Start=-7 if kind=='sphere' else -2.5,Camera_clear=2.38 if kind=='sphere' else 0.)
        draw(f'dolly-{kind}-{i}',samples=48,family='dolly',camera_y=y)
setair(Start=-2.5,Camera_clear=0.)
pillar.hide_render=True
point()
for v,tint in [('neutral',(1.,1.,1.)),('tinted',(.16,.95,3.4))]:
    setair(Absorb_RGB=tint)
    draw(v,samples=128,family='colour')
setair(Absorb_RGB=(1.,1.,1.))
# Negative baseline: an additive card baked from the actual front volume pass.
# It has exact central framing, real Z occlusion, and no invented side-view data.
fill.visible_volume_scatter=False
def pose(name):
    point(x={'side':1.3,'reverse':-1.1}.get(name,0.))
    pillar.hide_render=name!='near'
    post.hide_render=name!='inside'
    flag.hide_render=name!='cut'
views=['front','near','inside','cut','side','reverse']
for name in views:
    pose(name)
    a=draw('real-'+name,samples=80,family='volume')
    if name=='front':bake=a['Volume Direct']
pose('front')
shaft.hide_render=True
draw('off',samples=48,family='off')
fill.hide_render=domain.hide_render=True
c.max_bounces=0
bpy.ops.mesh.primitive_plane_add(size=1,location=(0,0,1.45),rotation=(math.pi/2,0,0))
card=bpy.context.object
card.scale=(5.76,3.24,1.)
card.lightgroup='Beam'
image=bpy.data.images.new('Only front rays',640,360,float_buffer=True,alpha=True)
image.colorspace_settings.name='Non-Color'
rgba=np.ones((360,640,4),np.float32)
rgba[:,:,:3]=bake[::-1]
image.pixels.foreach_set(rgba.ravel())
image.update()
m=bpy.data.materials.new('Blade • additive alpha')
card.data.materials.append(m)
nt=m.node_tree
add=nt.nodes.new
link=nt.links.new
tex=add('ShaderNodeTexImage')
tex.image=image
link(add('ShaderNodeTexCoord').outputs['UV'],tex.inputs[0])
emit=add('ShaderNodeEmission')
link(tex.outputs[0],emit.inputs[0])
both=add('ShaderNodeAddShader')
link(emit.outputs[0],both.inputs[0])
link(add('ShaderNodeBsdfTransparent').outputs[0],both.inputs[1])
link(both.outputs[0],nt.nodes['Material Output'].inputs[0])
for name in views:
    pose(name)
    draw('card-'+name,samples=16,family='card')
