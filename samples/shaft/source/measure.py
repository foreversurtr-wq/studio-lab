"""Measure a frame archive with Blender Python, or run --test with NumPy alone."""
import sys,time,csv
from evidence import *
import numpy as np
sys.path.insert(0,str(LAB/'collections/lighting'))

def outer_ring(mask):
    # Square distance from the last foreground pixel. Exclude the post and
    # the first mixed pixel outside it. Edge extension avoids crop borders.
    return (box(mask,18)>0)&(box(mask,1)==0)

def check_outer(actual,expected,frame):
    error=float(np.max(np.abs(actual-expected)))*255.
    if not error<.1:
        raise ValueError(f"Outer silhouette fringe F{frame}: 2..18 px RGB error {error}/255")
    return error

def test_outer():
    # A flat field must stay flat up to an opaque edge, regardless of the
    # kernel or the hidden RGB. The expected image uses no filtering.
    x=np.arange(96)
    post=np.broadcast_to((x>=32)&(x<64),(48,96))
    outer=outer_ring(post)
    distance=np.maximum(32-x,x-63)
    np.testing.assert_array_equal(outer,np.broadcast_to((distance>=2)&(distance<=18),post.shape))
    field=np.empty((*post.shape,3),dtype=np.float32)
    field[:]=(.25,.5,.75)
    field[post]=4.
    expected=field[outer]
    real=filtered_air(field,post)
    error=check_outer(real[outer],expected,'flat')
    np.testing.assert_array_equal(real[post],0.)
    # Deliberately omit the visible-support normalization. Also exercise the
    # last ring pixel with a single-channel defect outside the filter radius.
    unnormalized=soft(np.where(post[...,None],0.,field),6)
    fringe=real.copy()
    fringe[24,63+18,2]+=1./255.
    for name,image in [('unnormalized',unnormalized),('injected',fringe)]:
        with np.testing.assert_raises_regex(ValueError,'Outer silhouette fringe'):
            check_outer(image[outer],expected,name)
    print(f'PASS outer 2..18 px pixels={outer.sum()} normalized_error_255={error:.8g} '
          'unnormalized=rejected injected=rejected')

if sys.argv[1:]==['--test']:
    # grade imports Blender I/O eagerly. Only its real NumPy filters run here.
    from unittest.mock import patch
    from types import SimpleNamespace
    with patch.dict(sys.modules,volume_io=SimpleNamespace(relight=None)):
        from grade import box,filtered_air,soft
        test_outer()
    raise SystemExit(0)
if len(sys.argv)<2:
    raise SystemExit('Usage: measure.py --test | ARCHIVE [--follow]')
import volume_io as vio
from grade import box,filtered_air,light_layers,soft
w=Path(sys.argv[1]).resolve()
meta=read(w/'scene.json')
sources={str(p.relative_to(LAB)):sha(p) for p in [*map(lambda k:HERE/k,
    ('evidence.py','track.py','measure.py','grade.py')),Path(vio.__file__),Path(vio.relight.__file__)]}
inputs={k:sha(w/k) for k in ('scene.json','SHAFT.blend','tracks.npz')}
if inputs['SHAFT.blend']!=meta['rig_sha256']:raise ValueError('Rig hash')
tracks=np.load(w/'tracks.npz')
assert tracks['rig']==inputs['SHAFT.blend'] and tracks['script']==sha(HERE/'track.py')
uv,edges=tracks['uv'],tracks['edge']
def take(key):
    p=w/key
    ttl=time.monotonic()+480
    while '--follow' in sys.argv and not (w/(key+'.json')).is_file():
        if time.monotonic()>ttl:raise TimeoutError(key)
        time.sleep(1.)
    x=record(w,key)
    inputs[key]=x['sha256']
    inputs[key+'.json']=x['sidecar_sha256']
    return x['sidecar']
def y(a):return a@vio.relight.LUMA
def png(key,side,name,ev):
    row=take(key)
    assert row['exr']==side['sha256'] and (row['edit'],row['EV'])==(name,ev)
    assert row['control']==side['control'] and row['frame']==side['frame']
    assert all(sources[k]==v for k,v in row['sources'].items())
    im=vio.oi.ImageBuf(str(w/key)).get_pixels(vio.oi.FLOAT)
    if im.shape!=(800,1600,3):raise ValueError(key)
    return im
def target(im,coords):
    # Bright, compact excursions above their immediate surround. No particle
    # IDs rendered in the picture. The detector may miss dim or occluded dust.
    x,y=np.rint(coords-.5).astype(int).T
    x=x.clip(7,1592)
    y=y.clip(7,792)
    dy,dx=np.mgrid[-6:7,-6:7]
    patch=im[y[:,None,None]+dy,x[:,None,None]+dx]
    R=dx*dx+dy*dy
    bg=np.percentile(patch[:,R>=22],90,axis=1)
    k=patch[:,R<=10]
    c=k.max(1)-bg
    weight=np.maximum(0.,k-bg[:,None])**2
    delta=weight@np.array([dx[R<=10],dy[R<=10]]).T/np.maximum(weight.sum(1,keepdims=True),1e-8)
    offset=np.linalg.norm(np.stack([x+.5,y+.5],1)+delta-coords,axis=1)
    return np.stack([c,offset],axis=1)
samples=[]
def tracks_report():
    a=np.array(samples)
    # Select candidates using F8 only. Evaluate F9 through F20 on the same list.
    ix=np.where((a[0,0,:,0]>.085)&(a[0,0,:,1]<1.3)&(tracks['scale']>.003)&
                (np.linalg.norm(uv[20]-uv[8],axis=1)>14))[0]
    pts=a[1:,0,ix,:]
    fixed=a[1:,1,ix,:]
    q=(pts[:,:,0]>.05)&(pts[:,:,1]<2.)
    hit=(fixed[:,:,0]>.05)&(fixed[:,:,1]<2.)
    ids=np.argsort(-q.sum(axis=0))[:6]
    return dict(candidates=len(ix),tests=int(q.size),world_hits=int(q.sum()),fixed_hits=int(hit.sum()),
        median_px=float(np.median(pts[:,:,1][q])) if q.any() else None,
        examples=[dict(name=str(tracks['labels'][ix[i]]),seen=int(q[:,i].sum()),
                   xy8=uv[8,ix[i]].tolist(),xy20=uv[20,ix[i]].tolist()) for i in ids],
        world_drift_m=tracks['drift'][-1].tolist())
def block(x):return x.reshape(50,16,100,16).mean((1,3))
def foreground_band(mask):
    # Inward offsets 2..24 from the last foreground pixel (offset 0).
    # Square erosions use edge extension, so a crop edge is not a silhouette.
    return (box(mask,2)==1)&(box(mask,25)<1)
def outer_error_255(a,mask,outer,images,dn,proc,frame):
    if not outer.any():return 0.
    # The background legitimately brightens at +0.8 EV. Keep the common
    # surface and reconstruct the graded PNG. The independent flat-field
    # control in --test checks the normalization itself.
    # the 6+6+5 px kernel loses exactly its weight on the occluding post.
    surface,_=light_layers(dn,a)
    visible_weight=1.-soft(mask,6)[outer,None]
    air=soft(np.where(mask[...,None],0.,a['Volume Direct']),6)[outer]/visible_weight
    height,width=mask.shape
    r,c=np.where(outer)
    fall=1.-.18*((r/(height-1)-.5)**2+(2*c/(width-1)-1)**2)
    air*=fall.astype(np.float32)[:,None]
    # Compare both decoded PNGs in RGB so isoluminant fringes also count.
    errors=[]
    for image,ev in zip(images,TAKES.values()):
        expected=(surface[outer]+air*np.float32(2.**ev))*np.float32(2.**meta['exposure'])
        proc.applyRGB(expected)
        errors.append(check_outer(image[outer],expected.clip(0,1),frame))
    return max(errors)
def stats(key):
    f=int(key[:4])
    ctrl=key[4:]
    name='exr/'+key+'.exr'
    side=take(name)
    if (side['frame'],side['control'],side['scene_sha256'])!=(f,ctrl,inputs['scene.json']):
        raise ValueError('Stale frame '+key)
    a=vio.layers(w/name)
    if {k for k in a if k.startswith('Combined_')}!={'Combined_Beam','Combined_Practical','Combined_Sky'}:
        raise ValueError('Required light groups')
    group=vio.check(a)['relative_l2']
    if group>1e-5 or np.any(a['Volume Indirect']) or not np.array_equal(vio.trim(a,0),a['Combined']):
        raise ValueError('Linear reconstruction')
    v=y(a['Volume Direct'])
    beam=y(a['Combined_Beam'])
    pose=side['pose']
    mask=a['Object Index']==31
    band=foreground_band(mask)
    outer=outer_ring(mask)
    # Keep the 32 px core for raw radiometry only. In the boundary band
    # shutter and AA can give a foreground ID nonzero raw Volume Direct.
    # Post is vertical through this central 400-line band. Exclude clipped ends.
    core=mask&np.roll(mask,32,1)&np.roll(mask,-32,1)
    core[:200]=False
    core[600:]=False
    core[:,:32]=False
    core[:,-32:]=False
    row=dict(frame=f,control=ctrl,sec=side['seconds'],group=group,
        vd=float(v.mean(dtype=float)),beam=float(beam.mean(dtype=float)),vd_sum=float(v.sum(dtype=float)),
        pillar_n=int(core.sum()),pillar_vd_max=float(v[core].max(initial=0)),
        band_n=int(band.sum()),band_vd_max=float(v[band].max(initial=0)),
        outer_n=int(outer.sum()),outer_vd_max=float(v[outer].max(initial=0)),
        outer_delta_255=None,outer_error_255=None,
        band_delta_255=None,post_delta_255=None,
        pillar_raw=float(y(a['Combined'])[core].mean()) if core.any() else None,
        leaf_y=pose['leaf_y'],lamp_x=pose['lamp'][0],lamp_y=pose['lamp'][1],post_u=pose['post'][0],
        frame_y=None,remix_y=None,pillar_delta=None,edge_error=None,probe_x=None,probe_y=None,
        probe_a=None,probe_b=None)
    if ctrl:
        plate=y(png('png/Controls/'+key+'.png',side,'Controls',0.))
    else:
        images=[png(f'png/{k}/{key}.png',side,k,e) for k,e in TAKES.items()]
        plate,edit=map(y,images)
        row['remix_y']=float(edit.mean())
        delta=abs(plate-edit)*255.
        row['pillar_delta']=float(delta[core].max(initial=0))
        row['band_delta_255']=float(delta[band].max(initial=0))
        row['outer_delta_255']=float(delta[outer].max(initial=0))
        row['outer_error_255']=outer_error_255(a,mask,outer,images,dn,proc,f)
        row['post_delta_255']=float(delta[mask].max(initial=0))
        if not row['post_delta_255']<.1 or not row['band_delta_255']<.1:
            raise ValueError(f"Foreground leakage F{f}: 2..24 px {row['band_delta_255']}, full post {row['post_delta_255']}")
        if 8<=f<=20:samples.append([target(plate,uv[f]),target(plate,uv[8])])
        ids=np.where(mask[400])[0]
        if ids.size and 0<ids[0] and ids[-1]<1599:
            row['edge_error']=float(max(abs(np.array([ids[0],ids[-1]+1])-edges[f])))
        # Decoded Y consistency on a 48 x 48 patch of high direct volume energy.
        # Keep grid away from first and last blocks so the patch always fits.
        y0,x0=np.unravel_index(np.argmax(block(v)[1:-1,1:-1]),(48,98))
        x,z=int(x0*16+24),int(y0*16+24)
        row.update(probe_x=x,probe_y=z,probe_a=float(plate[z-24:z+24,x-24:x+24].mean()),
                   probe_b=float(edit[z-24:z+24,x-24:x+24].mean()))
    row['frame_y']=float(plate.mean())
    if key in ('0040','0040-repeat'):
        crops[key]=(plate,v,y(filtered_air(a['Volume Direct'],mask)))
    return row
crops={}
rows=[]
proc=vio.relight.processor()
dn=vio.Denoise()
try:
    for f in range(96):
        rows.append(stats(f'{f:04}'))
        if f==20:print('TRACK',tracks_report(),flush=True)
        if f%12==0:print(f,rows[-1]['pillar_vd_max'],rows[-1]['edge_error'],flush=True)
    controls={tag:stats(tag) for tag in CONTROLS}
finally:dn.close()
def repeat():
    a,v,s=crops['0040']
    b,u,t=crops['0040-repeat']
    diff=abs(block(a-b))*255.
    raw=abs(block(v-u))
    filt=abs(block(s-t))
    return dict(full_mae=float(abs(a-b).mean()*255.),block_mae=float(diff.mean()),
            block_p95=float(np.percentile(diff,95)),raw_vd=float(raw.mean()),filtered_vd=float(filt.mean()))
probe=repeat()
with (w/'frames.csv').open('w',encoding='utf-8',newline='') as f:
    writer=csv.DictWriter(f,fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows+list(controls.values()))
inputs['frames.csv']=sha(w/'frames.csv')
first_out=next(i for i,r in enumerate(rows) if not (0<=r['lamp_x']<1 and 0<=r['lamp_y']<1))
out=dict(inputs=inputs,sources=sources,frames=96,controls=controls,dust=tracks_report(),repeat=probe,
         first_outside=first_out,post_centre=min(range(96),key=lambda i:abs(rows[i]['post_u']-.5)),
         shutter_cut=1-rows[67]['vd']/controls['0067-open']['vd'],
         group_relative_l2_max=max(r['group'] for r in rows+list(controls.values())),
         max_post_edge_px=max(r['edge_error'] or 0 for r in rows),
         post_frames=sum(r['pillar_n']>0 for r in rows),
         post_vd_max=max(r['pillar_vd_max'] for r in rows),post_delta_255=max(r['post_delta_255'] for r in rows),
         band_px=[2,24],band_frames=sum(r['band_n']>0 for r in rows),band_pixels=sum(r['band_n'] for r in rows),
         band_delta_255=max(r['band_delta_255'] for r in rows),
         outer_px=[2,18],outer_frames=sum(r['outer_n']>0 for r in rows),outer_pixels=sum(r['outer_n'] for r in rows),
         outer_delta_255=max(r['outer_delta_255'] for r in rows),
         outer_error_255=max(r['outer_error_255'] for r in rows),
         probe_gain=float(np.mean([r['probe_b']-r['probe_a'] for r in rows])),
         trim_ev=TAKES,zero_ev_equal=True,render_seconds=sum(r['sec'] for r in rows))
if not (controls['0040-off']['vd']==0 and out['post_frames']>60 and out['post_vd_max']<1e-6
        and out['band_frames']>60 and out['band_delta_255']<.1 and out['probe_gain']>.015
        and out['outer_frames']>60 and out['outer_error_255']<.1
        and out['post_delta_255']<.1 and out['shutter_cut']>.4 and rows[95]['vd']>0):
    raise ValueError('Optical control check '+repr({k:v for k,v in out.items() if k!='inputs'}))
write(w/'measurements.json',out)
print('Done',out['post_frames'],out['max_post_edge_px'],out['repeat'])
