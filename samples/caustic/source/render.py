"""漱玉. Two identical camera moves. Linear EXR band composition before AgX."""
from pathlib import Path
import sys,time,json,os,subprocess as sp
import numpy as np
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[2]/'collections/lighting'),str(HERE.parents[2]/'collections')]
from runtime import find_python, find_tool
import caustics as c
from caustics_bench import DEST,Y

def box(s,obj,pad=14):
    from bpy_extras.object_utils import world_to_camera_view
    xy=np.array([tuple(world_to_camera_view(s,s.camera,obj.matrix_world@v.co))[:2] for v in obj.data.vertices])
    lo=np.floor(xy.min(0)*[1280,720]).astype(int)-pad
    hi=np.ceil(xy.max(0)*[1280,720]).astype(int)+pad
    if min(lo)<0 or max(hi-[1280,720])>0:raise ValueError('Gem outside frame')
    return tuple(int(x) for x in (*lo,*hi))
def cropped(s,path,selector,rect,base):
    r=s.render
    x0,y0,x1,y1=rect
    h,w=y1-y0,x1-x0
    # Fractions rounded inward/outward by int() in Blender. Nudge both just
    # above the boundary to avoid truncating a coordinate by one pixel.
    r.border_min_x,r.border_max_x=0.,1.
    r.border_min_y,r.border_max_y=0.,1.
    r.border_min_x,r.border_max_x=(x0+.02)/1280,(x1+.02)/1280
    r.border_min_y,r.border_max_y=(y0+.02)/720,(y1+.02)/720
    r.use_border=r.use_crop_to_border=True
    patch=base[720-y1:720-y0,x0:x1]
    result=patch.copy()
    # Same seed for every colour. Preserve the central render outside the gem.
    yy,xx=np.mgrid[:h,:w]
    a=np.clip(np.minimum.reduce([xx,w-1-xx,yy,h-1-yy])/10.,0.,1.)
    try:
        for channel in [0,2]:
            selector.inputs[0].default_value=c.BANDS[channel]
            im=c.plate(s,path)
            if im.shape==base.shape:im=im[720-y1:720-y0,x0:x1]
            if im.shape!=result.shape:raise ValueError(('Unexpected spectral crop',im.shape,result.shape))
            result[:,:,channel]+=a*(im[:,:,channel]-patch[:,:,channel])
    finally:
        r.use_border=r.use_crop_to_border=False
        selector.inputs[0].default_value=c.BANDS[1]
    patch[:]=result
def encode(dest,key):
    cmd=[find_tool('ffmpeg'),'-nostdin','-hide_banner','-v','error','-y','-xerror',
        '-framerate','24','-start_number','0','-i',str(dest/key/'%04d.png'),'-frames:v','48',
        '-vf','scale=in_range=full:out_range=tv:out_color_matrix=bt709:flags=lanczos+accurate_rnd+full_chroma_int,format=yuv420p,setsar=1',
        '-c:v','libx264','-preset','fast','-crf','11','-threads','5','-an','-color_primaries','bt709',
        '-color_trc','iec61966-2-1','-colorspace','bt709','-color_range','tv','-movflags','+faststart']
    tmp=dest/(key+'.part.mp4')
    sp.run(cmd+[str(tmp)],check=True)
    streams=json.loads(sp.check_output([find_tool('ffprobe'),'-v','error','-count_frames',
                       '-show_streams','-of','json',str(tmp)]))['streams']
    v=streams[0]
    if (v['width'],v['height'],v['avg_frame_rate'],v['nb_read_frames'])!=(1280,720,'24/1','48'):
        raise RuntimeError('Encoding timing')
    tmp.replace(dest/(key+'.mp4'))

def build(cpu=False):
    import bpy,dish
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s,device=c.setup(1280,720,cpu=cpu)
    # Water MNEE needs at least two diffuse bounces and enabled refraction.
    s.cycles.use_adaptive_sampling=True
    s.cycles.adaptive_min_samples=6
    s.cycles.adaptive_threshold=.055
    s.cycles.use_denoising=True
    s.cycles.denoiser='OPENIMAGEDENOISE'
    s.cycles.denoising_use_gpu=not cpu
    s.cycles.sample_clamp_indirect=9.
    a=dish.build(s)
    return s,device,a
def animate(s,a,f,on):
    import dish
    s.frame_set(f)
    c.update_wave(a['water'],a['points'],f/24.)
    if on:
        rot=np.array(a['gem'].rotation_quaternion.to_matrix(),float)
        if np.max(np.abs(rot-c.attitude(dish.spin(f))))>2e-5:raise ValueError('Rotation mismatch')
        tex,stats=c.spectrum(dish.spin(f),rotation=rot,position=dish.GEM,quality=4096)
        c.upload(a['texture'],tex)
        return stats
    return []
def graph():
    s,_,a=build(True)
    for f in [0,24,47]:
        animate(s,a,f,True)
        print('Graph',f,box(s,a['gem']),len(a['water'].data.polygons))
def run():
    import bpy,dish
    bench=json.loads((DEST/'bench/metrics.json').read_text(encoding="utf-8"))
    if not all(bench['observed'][k] for k in ('mnee_plane','mnee_steps')):
        raise RuntimeError('No positive Shadow Caustics signal. Check bench/metrics.json before full shots.')
    start=time.monotonic()
    path=DEST/'rolling.exr'
    records=[]
    for key,on in [('NoCaustic',False),('Caustics',True)]:
        s,device,a=build()
        (DEST/key).mkdir(parents=True,exist_ok=True)
        c.shadow(a['key'],[a['water']],[a['bed']],on)
        a['selector'].inputs[0].default_value=c.BANDS[1] if on else c.D
        c.upload(a['texture'],np.zeros((256,256,3),np.float32))
        for f in range(48):
            t=time.monotonic()
            stats=animate(s,a,f,on)
            rect=box(s,a['gem'])
            rgb=c.plate(s,path)
            if rgb.shape!=(720,1280,3):raise ValueError('Invalid plate')
            if on:cropped(s,path,a['selector'],rect,rgb)
            c.display(DEST/key/f'{f:04}.png',rgb,s.view_settings.exposure)
            x0,y0,x1,y1=rect
            x,y=(x0+x1)//2,720-(y0+y1)//2
            radius=int(min(y1-y0,x1-x0)*.24)
            patch=rgb[y-radius:y+radius,x-radius:x+radius].clip(min=0)
            mean=float(Y(patch).mean())
            fire=float(np.ptp(patch,axis=-1).sum()/max(patch.max(2).sum(),1e-9))
            row=dict(take=key,frame=f,spin=dish.spin(f),gem_xy=[x,y],crop=rect,
                     white_Y=mean,chroma=fire,seconds=time.monotonic()-t,
                     bed_Y=float(Y(rgb[307:437,239:469]).mean()),receiver=stats)
            records.append(row)
            if f%6==0:print(key,f,round(row['seconds'],2),'s',flush=True)
            if on and f==24:
                # Freeze exactly this plate. Procedural waves and the spectral bake
                # are refreshed by this script, never by an automatic file handler.
                s.render.filepath='//frames/'
                for screen in bpy.data.screens:
                    for ar in screen.areas:
                        if ar.type=='VIEW_3D':ar.spaces.active.region_3d.view_perspective='CAMERA'
                # Pack a copy only: retain a writable floating image for later frames.
                original=a['texture']
                packed=original.copy()
                pixels=np.empty(256*256*4,np.float32)
                original.pixels.foreach_get(pixels)
                packed.pixels.foreach_set(pixels)
                packed.update()
                packed.pack()
                node=next(n for n in a['tray_obj'].active_material.node_tree.nodes if n.type=='TEX_IMAGE')
                node.image=packed
                bpy.ops.wm.save_as_mainfile(filepath=str(DEST/'Basin-F24.blend'),compress=True,copy=True)
                node.image=original
        encode(DEST,key)
    path.unlink(missing_ok=True)
    results={}
    for key in ('NoCaustic','Caustics'):
        rows=[r for r in records if r['take']==key]
        means=np.array([r['white_Y'] for r in rows])
        results[key]=dict(gem_mean=float(means.mean()),chroma=float(np.mean([r['chroma'] for r in rows])),
             mean_luma_delta_rms=float(np.mean(np.diff(means)**2)**.5),
             median_frame_s=float(np.median([r['seconds'] for r in rows])))
    results.update(device=device,samples_max=32,resolution=[1280,720],fps=24,frames=48,
                   wavelengths=c.BANDS,seconds=time.monotonic()-start,trace=records)
    (DEST/'metrics.json').write_text(json.dumps(dict(benchmark=bench,film=results),indent=2,allow_nan=False), encoding="utf-8")
    env={k:v for k,v in os.environ.items() if k not in ('PYTHONPATH','PYTHONHOME','PYTHONNOUSERSITE')}
    sp.run([find_python(),'-B',str(HERE/'comparison.py'),str(DEST)],env=env,check=True)
    print('Done',DEST,round(results['seconds'],1),'s')
if __name__=='__main__':
    if '--graph' in sys.argv:graph()
    else:run()
