"""Same spatial treatment on both edits. No adjacent frames, optical flow or history buffer."""
import sys,os,time
from pathlib import Path
from evidence import *
sys.path.insert(0,str(LAB/'collections/lighting'))
import volume_io as vio, numpy as np
REL=vio.relight
def box(a,r):
    for axis in [1,0]:
        pad=[(0,0)]*a.ndim
        pad[axis]=(r+1,r)
        t=np.pad(a,pad,mode='edge').cumsum(axis=axis,dtype=np.float64)
        n=2*r+1
        a=((t[:,n:]-t[:,:-n] if axis==1 else t[n:]-t[:-n])/n).astype(np.float32)
    return a
def soft(a,r):
    return box(box(box(a,r),r),max(1,r-1))
def filtered_air(v,post):
    # Radius 6+6+5 = 17 px. Never import light from behind the near post.
    # Normalize by visible support so the holdout casts no dark fringe outside.
    if not post.any():return soft(v,6)
    visible=~post[...,None]
    taps=soft(np.concatenate((v*visible,visible),axis=2),6)
    return np.divide(taps[...,:3],taps[...,3:],out=np.zeros_like(v),where=visible)
def light_layers(dn,a,*,uniform=False):
    # Denoise irradiance separately from suspended matter. The filter on
    # direct scattering is linear and finite, never sharpen a noisy ratio.
    v=a['Volume Direct']
    surface=dn(np.maximum(a['Combined']-v,0.),a)
    # Object 31 lies entirely in front of the zoned volume. The ID holdout
    # also excludes mixed shutter samples assigned to it. The uniform control
    # deliberately has real scatter between the post and the camera.
    post=a['Object Index']==31
    # This rig records a Practical group (including reflections), not a
    # separate emission pass. Limit it to denoised highlights in that group.
    h,w=surface.shape[:2]
    hot=np.maximum(np.minimum(surface,a['Combined_Practical'])-1.2,0)
    hot[post]=0
    high=hot.reshape(h//4,4,w//4,4,3).mean((1,3))
    low=soft(high,6)*.076+soft(high,15)*.038
    buf=vio.oi.ImageBuf(low)
    bloom=vio.oi.ImageBufAlgo.resize(buf,filtername='triangle',roi=vio.oi.ROI(0,w,0,h,0,1,0,3)).get_pixels()
    bloom[post]=0
    surface+=bloom
    # Optical falloff measured from the centre of the cropped gate.
    yy,xx=np.ogrid[-.5:.5:h*1j,-1:1:w*1j]
    fall=(1.-.18*(xx**2+yy**2))[:,:,None].astype(np.float32)
    air=soft(v,6) if uniform else filtered_air(v,post)
    return surface*fall,air*fall
def develop(w,key,dn,scene,proc):
    p=w/'exr'/(key+'.exr')
    info=record(w,p.relative_to(w).as_posix())
    side=info['sidecar']
    if side['scene_sha256']!=sha(w/'scene.json'):raise ValueError('Wrong rig')
    a=vio.layers(p)
    group=vio.check(a)['relative_l2']
    if group>=1.e-5 or np.any(a['Volume Indirect']):raise ValueError((key,group))
    if not np.array_equal(vio.trim(a,0.),a['Combined']):raise ValueError('0 EV failed')
    surface,v=light_layers(dn,a,uniform=side['control']=='-uniform')
    for name,ev in ({'Controls':0.} if side['control'] else TAKES).items():
        q=w/'png'/name/(key+'.png')
        q.parent.mkdir(exist_ok=True,parents=True)
        if q.exists():raise FileExistsError(q)
        img=(surface+v*np.float32(2.**ev))*np.float32(2.**scene['exposure'])
        proc.applyRGB(img)
        tmp=q.with_suffix('.part.png')
        try:
            REL._store(tmp,img.clip(0,1),('R','G','B'),vio.oi.UINT16)
            os.link(tmp,q)
        finally:tmp.unlink(missing_ok=True)
        write(q.with_suffix('.png.json'),dict(frame=side['frame'],control=side['control'],edit=name,EV=ev,
              sha256=sha(q),exr=side['sha256'],group_relative_l2=group,
              sources={str(Path(x).resolve().relative_to(LAB)):sha(x) for x in [__file__,vio.__file__,REL.__file__]}))
    print(key,round(group*1.e8,3),flush=True)
if __name__=='__main__':
    w=Path(sys.argv[1]).resolve()
    scene=read(w/'scene.json')
    proc=REL.processor()
    dn=vio.Denoise()
    try:
        for key in sys.argv[2:] or [f'{f:04}' for f in range(96)]+list(CONTROLS):
            if '--follow'==key:
                order=[*HERO]+[i for i in range(96) if i not in HERO]
                for tag in [f'{f:04}' for f in order]+list(CONTROLS):
                    timeout=time.monotonic()+600
                    while not (w/'exr'/(tag+'.exr.json')).exists():
                        if time.monotonic()>timeout:raise TimeoutError(tag)
                        time.sleep(2.)
                    if (w/'png'/('Controls' if '-' in tag else 'Stratified')/(tag+'.png.json')).exists():
                        continue
                    develop(w,tag,dn,scene,proc)
            else:develop(w,key,dn,scene,proc)
    finally:dn.close()
