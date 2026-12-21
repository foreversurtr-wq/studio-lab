"""16 shared subpixel moves and one finish coupon. Run inside Blender or use --test with NumPy."""
import sys,json,time,math
from pathlib import Path
import numpy as np
LIB=Path(__file__).resolve().parent
sys.path.insert(0,str(LIB))
import microsurface as ms
LAB=LIB.parents[1]
DEST=LAB/'samples/glint/candidates/04'
METHODS=('Raw','Naive','Filtered')
PANEL=256
STEP=.12/PANEL
LUMA=np.array([.2126,.7152,.0722])
def angular_error(a,b):return float(abs((a-b+90)%180-90))
def lobe(y,x,z):
    """Energy-weighted axes. +z goes up in the picture. Same circular aperture for all plates."""
    w=y.clip(min=0)*((x*x+z*z)<100**2)
    total=w.sum()
    if total<=0:raise ValueError('Black coupon')
    w=w/total
    u=x-(w*x).sum()
    v=z-(w*z).sum()
    cov=np.array([[(w*u*u).sum(),(w*u*v).sum()],[(w*u*v).sum(),(w*v*v).sum()]])
    ev,e=np.linalg.eigh(cov)
    return float(np.sqrt(ev[1]/max(ev[0],1.e-16))),float(np.degrees(np.arctan2(e[1,1],e[0,1]))%180)
def sample(a,u,v):
    x,y=np.floor(u).astype(int),np.floor(v).astype(int)
    if x.min()<0 or y.min()<0 or x.max()+1>=a.shape[1] or y.max()+1>=a.shape[0]:
        raise ValueError('Tracking region leaves image')
    s,t=u-x,v-y
    return (a[y,x]*(1-s)+a[y,x+1]*s)*(1-t)+(a[y+1,x]*(1-s)+a[y+1,x+1]*s)*t
def quantify(images,drift,truth):
    y,x=np.mgrid[:PANEL,:PANEL].astype(float)
    c=(PANEL-1)/2
    roi=(x-c)**2+(y-c)**2<42**2
    ys,xs=y[roi],x[roi]
    data=[]
    for img,(du,dv) in zip(images,drift):
        data.append(lobe(img,x-c-du,c+dv-y))
    # Warp both members by half the translation so interpolation cost is symmetric.
    pairs=[]
    for a,b,u,v in zip(images,images[1:],drift,drift[1:]):
        dx,dy=(np.asarray(v)-u)*.5
        p=sample(a,xs-dx,ys-dy)
        q=sample(b,xs+dx,ys+dy)
        pairs.append([np.mean((q-p)**2),np.mean((p*p+q*q)*.5)])
    diff,energy=np.mean(pairs,axis=0)
    ratio,deg=np.array(data).T
    theta=float(np.degrees(np.angle(np.exp(2j*np.deg2rad(deg)).mean()))/2%180)
    return dict(temporal_rms=float(np.sqrt(diff)),relative_rms=float(np.sqrt(diff/energy)),
        axis_ratio=float(np.mean(ratio)),angle_deg=theta,angle_error_deg=angular_error(theta,truth),
        direction_resolved=bool(np.mean(ratio)>1.1),
        mean_Y=float(np.mean(images)),pair_rms=np.sqrt(np.array(pairs)[:,0]).tolist())
def setup(w,h):
    import bpy,lightkit
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s=bpy.context.scene
    device=lightkit.device(s)
    if s.cycles.device!='GPU':raise RuntimeError('Cycles GPU not available. No CPU fallback.')
    s.world=bpy.data.worlds.new('Dark room')
    s.world.node_tree.nodes['Background'].inputs['Strength'].default_value=0.
    r=s.render
    r.resolution_x,r.resolution_y,r.resolution_percentage=w,h,100
    r.fps=24
    r.fps_base=1.
    r.use_persistent_data=True
    r.use_motion_blur=False
    r.use_compositing=False
    s.view_settings.view_transform='AgX'
    s.view_settings.look='AgX - Medium High Contrast'
    c=s.cycles
    c.samples=16
    c.use_adaptive_sampling=False
    c.use_denoising=False
    c.seed=501
    c.use_animated_seed=False
    c.max_bounces=0
    c.caustics_reflective=c.caustics_refractive=False
    return s,dict(device=device,backend=lightkit.device_backend(s),version=bpy.app.version_string,
                  build=bpy.app.build_hash.decode(),spp=c.samples,seed=c.seed)
def obj(s,name,data,pt):
    import bpy
    o=bpy.data.objects.new(name,data)
    s.collection.objects.link(o)
    o.location=pt
    return o
def patch(s,name,x,y,m,profile,n=120):
    import bpy
    coords=np.linspace(-.056,.056,n+1)
    vs=[(u,v,profile(u,v)) for v in coords for u in coords]
    ids=[i+j*(n+1) for j in range(n) for i in range(n)]
    data=bpy.data.meshes.new(name)
    data.from_pydata(vs,[],[(a,a+1,a+n+2,a+n+1) for a in ids])
    data.update()
    data.polygons.foreach_set('use_smooth',[True]*len(ids))
    uv=data.uv_layers.new(name='UVMap')
    uv.data.foreach_set('uv',[c for l in data.loops for c in vs[l.vertex_index][:2]])
    data.materials.append(m)
    return obj(s,name,data,(x,y,0.))
def diagnostic(mat,channels):
    """Show numerical shader outputs directly as linear RGB. Camera and geometry unchanged."""
    m=mat.copy()
    t=m.node_tree
    n=t.nodes.new('ShaderNodeCombineXYZ')
    for q,k in zip(n.inputs,channels):
        t.links.new(t.nodes['Controls'].outputs[k],q)
    em=t.nodes.new('ShaderNodeEmission')
    t.links.new(n.outputs[0],em.inputs['Color'])
    t.links.new(em.outputs[0],next(a for a in t.nodes if a.type=='OUTPUT_MATERIAL').inputs['Surface'])
    m.cycles.emission_sampling='NONE'
    return m
def p05(s,tile):
    import bpy
    timber=ms.timber()
    bronze=ms.bronze(tile)
    ms.calibrate(bronze,s)
    for i,y in enumerate((.06,-.06)):
        wood=diagnostic(timber,['End grain','Growth','Roughness']) if i else timber
        alloy=diagnostic(bronze,['Wear','Base roughness','Oxide coverage']) if i else bronze
        for j,x in enumerate((-.12,0.)):
            bpy.ops.mesh.primitive_cube_add(size=.112,location=(x,y,-.056))
            o=bpy.context.object
            o.rotation_euler.x=j*math.pi/2
            o.data.materials.append(wood)
        patch(s,'Flutes',.12,y,alloy,lambda u,v:.003*math.cos(2*math.pi*u/.024),144)
def p05_read(rgb):
    q=rgb[272:496]
    end,side,b=[q[:,i*256+16:(i+1)*256-16] for i in range(3)]
    t=np.arange(-111.5,112)*STEP
    wave=np.cos(2*np.pi*t/.024)
    def avg(m):return b[:,m].mean(axis=(0,1),dtype=float)
    top,base=avg(wave>.87),avg(wave<-.87)
    return dict(end_factor=float(end[:,:,0].mean()),side_factor=float(side[:,:,0].mean()),
                end_roughness=float(end[:,:,2].mean()),side_roughness=float(side[:,:,2].mean()),
                ridge_roughness=float(top[1]),valley_roughness=float(base[1]),
                ridge_wear=float(top[0]),valley_wear=float(base[0]),ridge_oxide=float(top[2]),valley_oxide=float(base[2]))
def run(dest=DEST):
    import bpy,OpenImageIO as oi,relight
    folder=dest/'bench'
    folder.mkdir(parents=True,exist_ok=True)
    s,env=setup(3*PANEL,PANEL)
    r=s.render
    r.image_settings.file_format='OPEN_EXR'
    r.image_settings.color_depth='32'
    r.image_settings.color_mode='RGB'
    r.image_settings.exr_codec='ZIP'
    cam=s.camera=obj(s,'Telecentric',bpy.data.cameras.new('Orthographic'),(0,0,.42))
    cam.data.type='ORTHO'
    cam.data.ortho_scale=.36
    sun=obj(s,'Round source',bpy.data.lights.new('Sun','SUN'),(0,0,1))
    sun.data.energy=1.2
    sun.data.angle=.028
    tile=ms.assets()
    theta=math.degrees(float(ms.slopes.distribution(tile['mean'])[2]))%180
    objs=[]
    for i,key in enumerate(METHODS):
        m=ms.bronze(tile,key,coupon=True)
        ms.calibrate(m,s)
        objs.append(patch(s,key,(i-1)*.12,0,m,lambda u,v:-(u*u+v*v)/.19))
    def draw(name):
        p=folder/(name+'.exr')
        r.filepath=str(p)
        if 'FINISHED' not in bpy.ops.render.render(write_still=True):raise RuntimeError(name)
        rgb=oi.ImageBuf(str(p)).get_pixels(oi.FLOAT)[:,:,:3]
        if rgb.shape!=(r.resolution_y,r.resolution_x,3) or not np.isfinite(rgb).all():
            raise ValueError('Invalid plate '+name)
        return rgb
    def print_plate(name,x,ev=0):
        config=Path(bpy.utils.resource_path('LOCAL'))/'datafiles/colormanagement/config.ocio'
        if not config.exists():config=Path(bpy.utils.system_resource('DATAFILES',path='colormanagement/config.ocio'))
        relight._store(folder/(name+'.png'),relight.view(x,ev,str(config)),('R','G','B'),oi.UINT8)
    views={k:[] for k in METHODS}
    drift=[]
    start=time.monotonic()
    for f in range(16):
        s.frame_set(f)
        dx,dy=(f-7.5)*.37,(f-7.5)*.23
        cam.location=(dx*STEP,dy*STEP,.42)
        drift.append((-dx,dy))
        rgb=draw(f'{f:02}')
        if f==8:print_plate('lobes',rgb,-1.8)
        for key,a in zip(METHODS,np.split(rgb,3,axis=1)):views[key].append(a@LUMA)
    measures={k:quantify(v,drift,theta) for k,v in views.items()}
    for o in objs:o.hide_render=True
    r.resolution_y=PANEL*2
    cam.location=(0,0,.42)
    p05(s,tile)
    rgb=draw('finish')
    print_plate('finish',rgb)
    p=p05_read(rgb)
    raw,blur,flt=[measures[k] for k in METHODS]
    res=dict(engine=env,renders=17,seconds=time.monotonic()-start,truth_deg=theta,pitch_m=tile['pitch'],
             texels_per_pixel=STEP/tile['pitch'],drift_pixels=drift,methods=measures,materials=p,
             rms_reduction=1-flt['temporal_rms']/raw['temporal_rms'],
             relative_reduction=1-flt['relative_rms']/raw['relative_rms'],
             direction_separation=flt['axis_ratio']-blur['axis_ratio'])
    res['observed']=dict(flicker_lower=res['relative_reduction']>0,elongated=res['direction_separation']>.2,
          aligned=flt['angle_error_deg']<12,wood=p['end_factor']>.9 and p['side_factor']<.1,
          wear=p['ridge_roughness']<p['valley_roughness'] and p['ridge_wear']>p['valley_wear'])
    (folder/'metrics.json').write_text(json.dumps(res,indent=2,allow_nan=False), encoding="utf-8")
    print('G05 / P05',res['observed'],res['relative_reduction'],res['materials'],flush=True)
    return res

if __name__=='__main__':
    if '--test' in sys.argv:
        from microsurface_test import test
        test()
    else:run()
