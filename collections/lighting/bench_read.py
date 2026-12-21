"""Read 24 central scanlines per EXR. Python 3 + numpy. Ratios are relative to open illumination."""
import csv, json, sys, math
from pathlib import Path
import numpy as np

root=Path(sys.argv[1])
data=root/'data'
revision=root/'supplement'
folders=[data,revision] if revision.exists() else [data]
files={path.stem:path for folder in folders for path in folder.glob('*.json')}
records=[json.loads(files[k].read_text(encoding="utf-8")) for k in sorted(files)]
if any(r.get('density')!=0. for r in records if r['method'] in ('gobo','gray','split')):
    raise ValueError('Old masked gobo record present. Run the complete supplement first.')
penumbrae={'physical','thin','wood'}
def family(m):
    return 'penumbra' if m in penumbrae else 'hard_edge_diagnostic'
methods=['analytic','physical','thin','wood','gobo','link']
def block(r):
    return np.load(files[r['name']].with_suffix('.npy')).astype('float64')

def key(r):
    return tuple(r[k] for k in ['method','depth','angle','category','budget','seed','dx'])
lookup={key(r): r for r in records}
if len(lookup)!=len(records):
    raise ValueError('Repeated measurement keys')
if len(records)!=538:
    raise ValueError('A full set of 538 records is required, found '+str(len(records)))
def fetch(m,z,a,cat='fixed',budget=0,seed=231):
    return lookup[m,z,a,cat,budget,seed,0.]
def norm(r):
    op=fetch('open',r['depth'],r['angle'])
    return block(r) / (block(op).mean(0)*r['power']/100)
def profile(r):
    return norm(r).mean(0)
def quantile(v,t):
    ix=np.flatnonzero(v[320:]<t)
    if not len(ix):return None
    j=ix[0]+320
    return j-320.5+(v[j-1]-t)/(v[j-1]-v[j])
def table(path,rows):
    with path.open('w',newline='') as f:
        wr=csv.DictWriter(f,fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
def seconds(code):
    a,b=code.split(':')[-2:]
    return 60*float(a)+float(b)

rows=[]
for r in records:
    m,z,a,cat,budget,seed,dx=key(r)
    if m not in methods or cat=='rigid':continue
    pix=.002/math.cos(math.radians(a))
    x=(np.arange(640)-319.5)*pix
    projected=dx*z/.6
    target=.09*z/.6+projected
    penumbra=.04*(z-.6)/.6
    v=profile(r)
    p90,p50,p10=[quantile(v,t) for t in (.9,.5,.1)]
    if p90 is None or p10 is None:raise ValueError(r['name'])
    baseline=profile(fetch(m,z,a))
    shift_region=(x>.095)&(x<.52)
    # Integrated displacement is more stable than thresholding one moving pixel.
    actual=float(np.sum((v-baseline)[shift_region]))
    expected=projected/pix
    leak=abs(x-projected)>.09*z/.6+penumbra/2+4*pix
    drift=float(np.abs(v[leak]).mean())
    noise=None
    if cat in ('matched','fixed') and seed==231:
        other=lookup.get((m,z,a,cat,budget,947,0.))
        if other is not None:
            band=np.abs(x-(.18 if m=='link' else target))<=penumbra*.56
            dif=(norm(r)-norm(other))[:,band]
            noise=float(np.sqrt(np.mean(dif*dif)/2))
    rows.append(dict(method=m,noise_group=family(m),source=files[r['name']].parent.name,depth_m=z,view_deg=a,yaw_deg=r['tilt'],condition=cat,
                  budget_s=budget,spp_fixed=None if budget else r['samples'],seed=seed,
                  requested_w=r['power'],center_linear=r['center'],
                  center_ratio=r['center']/fetch('open',z,a)['center'],
                  edge1090_mm=(p10-p90)*pix*1000,edge50_mm=p50*pix*1000,
                  bias_vs_gate_mm=(p50*pix-target)*1000,
                  outside_ratio=drift,noise_rms_pair=noise,
                  requested_shift_px=expected if cat=='shift' else None,
                  measured_shift_px=actual if cat=='shift' else None,
                  shift_error_px=actual-expected if cat=='shift' else None,
                  render_s=seconds(r['header']['cycles.ViewLayer.render_time']),wall_s=r['wall'],name=r['name']))
table(root/'metrics.csv',rows)
table(root/'profiles.csv',[dict(method=m,depth_m=z,angle=a,x_px=float(x-319.5),
     relative_light=float(v)) for m in methods for z in (1.2,2.4) for a in (0,28)
     for x,v in enumerate(profile(fetch(m,z,a)))])
def mean(rr,k):
    return float(np.mean([r[k] for r in rr]))
summary={}
for m in methods:
    rr=[r for r in rows if r['method']==m]
    spp=[r for r in rr if r['budget_s']==0 and r['condition']=='fixed']
    shifts=[r for r in rr if r['condition']=='shift']
    qual={}
    for z in (1.2,2.4):
        sub=[r for r in spp if r['depth_m']==z]
        front=[r for r in sub if not r['view_deg']]
        qual[z]=dict(w1090_normal_mm=mean(front,'edge1090_mm'),
                     w1090_oblique_mm=mean([r for r in sub if r['view_deg']],'edge1090_mm'),
                     bias_mm=mean(sub,'bias_vs_gate_mm'),spill=mean(sub,'outside_ratio'))
    times={}
    for t in (0,.5,2.,5.):
        for cat in ['fixed','matched']:
            sub=[r for r in rr if r['budget_s']==t and r['condition']==cat]
            paired=[r for r in sub if r['noise_rms_pair'] is not None]
            if len(paired)==4:
                times[f'{cat}-{t:g}']=dict(mean_render_s=mean(sub,'render_s'),mean_wall_s=mean(sub,'wall_s'),
                    noise_mean=mean(paired,'noise_rms_pair'),cases=len(sub),center_mean=mean(sub,'center_linear'))
    summary[m]=dict(optics=qual,noise_group=family(m),timing=times,
                    shift_rmse_px=float(np.sqrt(np.mean([r['shift_error_px']**2 for r in shifts]))) if shifts else None)
print('cases',len(rows))
for m,v in summary.items():
    print(m,[round(v['optics'][z]['w1090_normal_mm'],3) for z in (1.2,2.4)],
          v['shift_rmse_px'],[round(r['noise_mean'],6) for r in v['timing'].values()])
if ('front',.4,0,'guard',0.,231,0.) in lookup:
    guard=block(fetch('front',.4,0,'guard'))
    unocc=block(fetch('open',.4,0,'guard'))
    summary['guard_relative_l2']=float(np.linalg.norm(guard-unocc)/np.linalg.norm(unocc))
summary['noise_interpretation']={
    'penumbra':'Compare physical, thin and wood only. Band width is 1.12 times the theoretical full penumbra.',
    'hard_edge_diagnostic':'Mostly flat lit/dark pixels in this band. No cross-family efficiency ranking.'}
# All measurements in the receiver's coordinates, corrected for orthographic tilt.
def edges(p,pitch):
    right=quantile(p,.5)
    left=-quantile(p[::-1],.5)
    return np.array([(quantile(p,.1)-quantile(p,.9))*pitch,
                     (right+left)*pitch/2,right*pitch])
pairs=[]
for z in (1.2,2.4):
    for a in (0,28):
        pitch=2/math.cos(math.radians(a))
        opened=block(fetch('open',z,a,'rigid')).mean(0)
        for m in ('analytic','physical','gobo'):
            zero=fetch(m,z,a)
            turned=fetch(m,z,a,'rigid')
            first=edges(profile(zero),pitch)
            after=edges(block(turned).mean(0)/opened,pitch)
            dw,dc,dr=after-first
            pairs.append(dict(method=m,depth_m=z,view_deg=a,width_mm=after[0],zero_width_mm=first[0],
                width_error_mm=dw,center_error_mm=dc,right_edge_error_mm=dr,
                center_relative=turned['center']/zero['center']-1))
table(root/'rigid.csv',pairs)
api=json.loads((folders[-1]/'api-checks.txt').read_text(encoding="utf-8"))
summary['api']=api
summary['rigid']=dict(pairs=pairs,**{'max_abs_'+k:max(abs(r[k]) for r in pairs) for k in
                    ('width_error_mm','center_error_mm','right_edge_error_mm','center_relative')})
gray=fetch('gray',1.2,0,'gray')
ratio=gray['center']/fetch('gobo',1.2,0)['center']
summary['gray']=dict(source=128,expected=128/255,ratio=ratio,abs_error=abs(ratio-128/255))
unguarded=block(fetch('unguarded',.4,0,'guard'))
x=np.abs((np.arange(640)-319.5)*.002)
inside=x<.025
outside=x>.1
def transmission(b,idx):return float(b[:,idx].mean()/unocc[:,idx].mean())
summary['protect']=dict(depth_m=.4,on_inside=transmission(guard,inside),on_outside=transmission(guard,outside),
                        off_inside=transmission(unguarded,inside),off_outside=transmission(unguarded,outside))
summary['record_sources']={folder.name:sum(f.parent==folder for f in files.values()) for folder in folders}
assert len(rows)==512 and len(pairs)==12
assert summary['gray']['abs_error']<.001 and summary['protect']['off_outside']<.001
assert summary['protect']['on_outside']>.999 and summary['protect']['off_inside']>.999
assert summary['rigid']['max_abs_width_error_mm']<1 and summary['rigid']['max_abs_center_error_mm']<1
summary['counts']={k:sum(r['condition']==k for r in rows) for k in ['fixed','matched','shift','yaw']}
summary['total_images']=len(records)
summary['device']=(data/'device.txt').read_text(encoding="utf-8")
(root/'results.json').write_text(json.dumps(summary,indent=2,allow_nan=False), encoding="utf-8")
