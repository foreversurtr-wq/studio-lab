"""云雷 | 48-frame matched pair, measured in the same patch of *object space*."""
from pathlib import Path
import json,math,sys,time,subprocess,os
import numpy as np
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[2]/'collections/lighting'),str(HERE.parents[2]/'collections')]
from runtime import find_python, find_tool
import microsurface as ms
import microsurface_bench as bench

def projection(s,o,X):
    import bpy
    camera=s.camera.evaluated_get(bpy.context.evaluated_depsgraph_get())
    vp=camera.calc_matrix_camera(bpy.context.evaluated_depsgraph_get(),x=1280,y=720)
    mat=np.array(vp@camera.matrix_world.inverted()@o.matrix_world)
    p=X@mat.T
    if np.min(p[...,3])<=0:raise ValueError('Behind camera')
    return (p[...,:2]/p[...,3:]+(1.,-1.))*(640.,-360.)-.5

def grid(info):
    x,_,z=info['focus']
    h=info['patch_radius']*.68
    uu,vv=np.meshgrid(np.linspace(x-h,x+h,65),np.linspace(z+h,z-h,65))
    return np.stack([uu,-.019+uu**2+vv**2,vv,np.ones_like(uu)],axis=-1)
def detail(a):
    # Fixed material-space high pass. Record both trend and residual.
    a=np.asarray(a,dtype=float)
    if a.ndim!=3 or len(a)<2 or min(a.shape[1:])<9 or not np.isfinite(a).all():
        raise ValueError('Need finite tracked patch frames with a 4 px border')
    t=np.pad(a,((0,0),(4,3),(4,3)),mode='reflect').cumsum(1).cumsum(2)
    low=(t[:,7:,7:]-t[:,:-7,7:]-t[:,7:,:-7]+t[:,:-7,:-7])/49.
    residual=(a-low)[:,4:-4,4:-4]
    d=np.diff(residual,axis=0)
    # Center each frame independently so temporal drift is not spatial detail.
    contrast=255*residual.std(axis=(1,2))
    return dict(rms_255=float(255*np.sqrt((d*d).mean())),contrast_255=float(np.sqrt(np.mean(contrast**2))),
                frame_contrast_255=contrast.tolist(),
                patch_luma=a.mean((1,2)).tolist(),pair_rms_255=(255*np.sqrt((d*d).mean((1,2)))).tolist())

def encode(dest,key):
    encoder=find_tool('ffmpeg')
    temp=dest/(key+'.part.mp4')
    subprocess.run([encoder,'-hide_banner','-v','error','-y','-nostdin','-xerror','-framerate','24',
        '-start_number','0','-i',str(dest/key/'%04d.png'),'-frames:v','48','-map_metadata','-1','-an',
        '-vf','scale=in_range=full:out_range=tv:out_color_matrix=bt709:flags=lanczos+accurate_rnd+full_chroma_int,format=yuv420p,setsar=1',
        '-c:v','libx264','-preset','fast','-crf','11','-threads','5','-color_primaries','bt709',
        '-color_trc','iec61966-2-1','-colorspace','bt709','-color_range','tv','-movflags','+faststart',str(temp)],check=True)
    probe=find_tool('ffprobe')
    row=json.loads(subprocess.check_output([probe,'-v','error','-select_streams','v:0','-count_frames','-show_streams','-of','json',str(temp)]))['streams'][0]
    if (row['nb_read_frames'],row['avg_frame_rate'],row['width'],row['height'])!=('48','24/1',1280,720):
        raise ValueError('Unexpected encoded timing')
    temp.replace(dest/(key+'.mp4'))

def scene():
    import bpy,mirror
    s,env=bench.setup(1280,720)
    s.name='云雷  /  Cloud key'
    s.frame_start,s.frame_end=0,47
    s.world.node_tree.nodes['Background'].inputs[0].default_value=(.39,.52,.68,1.)
    s.world.node_tree.nodes['Background'].inputs[1].default_value=.16
    s.view_settings.exposure=-.28
    c=s.cycles
    c.max_bounces=2
    c.diffuse_bounces=c.glossy_bounces=1
    c.sample_clamp_indirect=4.
    c.use_denoising=True
    c.denoiser='OPENIMAGEDENOISE'
    c.denoising_use_gpu=True
    r=s.render
    r.image_settings.file_format='PNG'
    r.image_settings.color_mode='RGB'
    r.image_settings.color_depth='16'
    r.image_settings.compression=10
    tile=ms.assets()
    mats={key:ms.bronze(tile,key) for key in ('Raw','Filtered')}
    info=mirror.build(s,mats['Filtered'],ms.timber())
    # Relief curves are not metric UV surfaces. Retain the oxide, contact and base
    # roughness nodes on them, bypass both the UV normal map and anisotropy.
    relief=mats['Raw'].copy()
    relief.name='SL • Unmapped cast relief'
    g=relief.node_tree.nodes['Controls']
    g.node_tree=g.node_tree.copy()
    nt=g.node_tree
    bs=next(n for n in nt.nodes if n.bl_idname=='ShaderNodeBsdfPrincipled')
    for k in ('Normal','Tangent'):
        for link in list(bs.inputs[k].links):nt.links.remove(link)
    for o in s.objects:
        if o.type=='CURVE' and o.active_material==mats['Filtered']:o.data.materials[0]=relief
    for m in mats.values():
        pixel=ms.calibrate(m,s)
        m.use_fake_user=True
    if info['mirror'].data.uv_layers.get('UVMap') is None:raise ValueError('Missing metric UV')
    return s,env,mats,info,tile,pixel

def run(dest=bench.DEST):
    import bpy,OpenImageIO as oi
    metrics=dest/'bench/metrics.json'
    if not metrics.is_file():raise FileNotFoundError('Run microsurface_bench.py first')
    bench_result=json.loads(metrics.read_text(encoding="utf-8"))
    s,env,mats,info,tile,pixel=scene()
    body=info['mirror']
    X=grid(info)
    pos=[]
    values={}
    started=time.monotonic()
    for key,mat in mats.items():
        body.data.materials[0]=mat
        folder=dest/key
        folder.mkdir(parents=True,exist_ok=True)
        stack=[]
        for f in range(48):
            s.frame_set(f)
            # Per-frame calibration also handles an edited, keyed focal length.
            ms.calibrate(mat,s)
            xy=projection(s,body,X)
            if key=='Raw':
                dxy=np.diff(xy[32],axis=0)
                scale=float((X[32,-1,0]-X[32,0,0])/np.linalg.norm(dxy,axis=1).sum())
                pos.append(dict(f=f,xy=xy[32,32].tolist(),um_per_px=scale*1.e6,texels=scale/tile['pitch']))
            elif np.linalg.norm(xy[32,32]-pos[f]['xy'])>.01:raise ValueError('Camera mismatch')
            path=folder/f'{f:04}.png'
            s.render.filepath=str(path)
            if 'FINISHED' not in bpy.ops.render.render(write_still=True):raise RuntimeError(path.name)
            frame=oi.ImageBuf(str(path)).get_pixels(oi.FLOAT)
            if frame.shape!=(720,1280,3):raise ValueError(str(path))
            patch=sum(k*bench.sample(frame[:,:,i],xy[:,:,0],xy[:,:,1]) for i,k in enumerate(bench.LUMA))
            stack.append(patch)
            if not f%8:print(key,f,'of 48',round(time.monotonic()-started,1),'s',flush=True)
        values[key]=detail(np.array(stack))
        encode(dest,key)
    s.frame_set(24)
    s.render.filepath='//renders/'
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':area.spaces.active.region_3d.view_perspective='CAMERA'
    for pair in tile['maps'].values():
        for im in pair:
            if not im.packed_file:im.pack()
    bpy.ops.wm.save_as_mainfile(filepath=str(dest/'CloudKey.blend'),compress=True,copy=True)
    tradeoff=ms.detail_tradeoff(values['Raw'],values['Filtered'])
    summary=dict(benchmark=bench_result,shot=dict(engine=env,width=1280,height=720,fps=24,frames=48,
          denoise='single-frame OpenImageDenoise',display='AgX Medium High Contrast / sRGB',
          measurement='16-bit PNG Y, object-tracked 65x65, 7x7 high-pass, unencoded. Temporal RMS reduction = 1 - Filtered/Raw. Detail retention = Filtered/Raw RMS of per-frame spatial standard deviations.',
          surface_xyz=list(info['focus']),track=pos,edits=values,
          **tradeoff,
          elapsed_s=time.monotonic()-started))
    (dest/'metrics.json').write_text(json.dumps(summary,indent=2,allow_nan=False), encoding="utf-8")
    print(f"Cloud key {dest} | temporal RMS reduction {tradeoff['rms_reduction']:+.2%} | "
          f"spatial contrast retained {tradeoff['detail_retention']:.2%} | "
          f"softened {tradeoff['detail_softened']} | coupon {bench_result['observed']}",flush=True)
    # Run the Pillow comparison outside Blender.
    env2={k:v for k,v in os.environ.items() if k not in ('PYTHONHOME','PYTHONPATH','PYTHONNOUSERSITE')}
    subprocess.run([find_python(),'-B',str(HERE/'comparison.py'),str(dest)],env=env2,check=True)
def test_detail():
    # A fixed texture and a flat edit both eliminate shimmer. Only one
    # preserves the contrast of a pattern that flips polarity each frame.
    y,x=np.indices((65,65))
    pattern=np.where((x+y)%2,1.,-1.)
    flicker=np.array([.125,-.125,.125,-.125])[:,None,None]*pattern
    raw=detail(.5+flicker)
    half=detail(.5+.5*flicker)
    stable=detail(.5+np.broadcast_to(flicker[0],flicker.shape))
    flat=detail(np.full((4,65,65),.5))
    pair=ms.detail_tradeoff(raw,half)
    np.testing.assert_allclose([pair['rms_reduction'],pair['detail_retention']],[.5,.5])
    fixed=ms.detail_tradeoff(raw,stable)
    np.testing.assert_allclose([fixed['rms_reduction'],fixed['detail_retention']],[1.,1.])
    erased=ms.detail_tradeoff(raw,flat)
    if erased!=dict(rms_reduction=1.,detail_retention=0.,detail_softened=True):
        raise AssertionError(erased)
    print('G05 half contrast',pair,'stable',fixed,'flat',erased)

if __name__=='__main__':
    if '--test' in sys.argv:test_detail()
    else:run()
