"""Blender bundled Python: volume_read.py work-directory (containing probe/ and data/)."""
import sys,csv,json,hashlib
from pathlib import Path
import numpy as np
import volume_io as vio
base=Path(sys.argv[1]).resolve()
d=base/'data'
files={}
def bind(path):
    files[str(path.relative_to(base))]=hashlib.sha256(path.read_bytes()).hexdigest()
bind(d/'runs.jsonl')
bind(base/'probe/probe.json')
runs=[json.loads(x) for x in (d/'runs.jsonl').read_text(encoding="utf-8").splitlines()]
by={r['name']:r for r in runs}
if len(runs)!=79 or len(by)!=79:raise ValueError('Incomplete benchmark')
def read(k):
    p=d/(k+'.exr')
    bind(p)
    a=vio.layers(p)
    if abs(vio.check(a)['relative_l2']-by[k]['group_error'])>1e-10:raise ValueError(k)
    return a
def y(a):return a @ np.array([.2126,.7152,.0722])
def spot(a,i):
    q=a['Object Index']==i
    m=np.logical_and.reduce([np.roll(q,(u,v),(0,1)) for u in (-4,0,4) for v in (-4,0,4)])
    if not m.any():raise ValueError('Missing target')
    return m
def vol(k):
    a=read(k)
    return y(a['Volume Direct']+a['Volume Indirect'])
def norm(x):return np.sqrt(np.sum(x*x))
def block(x,n=8):
    return x.reshape(360//n,n,640//n,n).mean((1,3))
rows=[]
for g in (0.,.65):
    for b in (0,1):
        ref=vol(f'ref-{g}-{b}')
        for cost in ([0,1,3] if (g,b)==(.65,0) else [0]):
            for mode in ['null','fine','normal','coarse']:
                k=f'budget-{mode}-{cost}' if cost else f'fixed-{mode}-{g}-{b}'
                pair=[k+'-'+str(i) for i in [71,319]]
                a,h=[vol(i) for i in pair]
                avg=(a+h)*.5
                rows.append(dict(mode=mode,g=g,bounces=b,budget=cost,spp=None if cost else 24,
                   wall=np.mean([by[i]['wall'] for i in pair]),mean=avg.mean(),ref=ref.mean(),
                   bias=avg.sum()/ref.sum()-1,noise=norm(a-h)/np.sqrt(2)/norm(ref),
                   noise8=norm(block(a-h))/np.sqrt(2)/norm(block(ref)),
                   err8=norm(block(avg-ref))/norm(block(ref))))
dolly={}
previews={}
for i in range(3):
    for mode in ['dry','uniform','zone','sphere']:
        k=f'dolly-{mode}-{i}'
        a=read(k)
        q=spot(a,3)
        v=y(a['Volume Direct'])[q]
        lum=y(a['Combined'])[q].mean()
        if mode=='dry':dry=lum
        dolly[k]=dict(vol=v.mean(),p99=np.percentile(v,99),pillar=lum,delta=lum-dry)
        if i==0:previews[mode]=a['Combined']
colour={}
for k in ['neutral','tinted']:
    a=read(k)
    previews[k]=a['Combined']
    colour[k]=[a['Combined'][spot(a,i)].mean(axis=0,dtype=float).tolist() for i in [7,8]]
def centre(a):
    return (a.sum(0) @ np.arange(a.shape[1]))/a.sum()
cards={}
for v in ['front','near','inside','cut','side','reverse']:
    a=read('real-'+v)
    b=read('card-'+v)
    t=a['Volume Direct']
    f=b['Combined']
    previews[v]=t
    previews[v+'Card']=f
    u,h=y(t),y(f)
    cards[v]=dict(real=u.mean(),card=h.mean(),delta=h.sum()/u.sum()-1,
        centre_delta=centre(h)-centre(u),l1_8=abs(block(u-h)).sum()/block(u).sum())
    if v in ['near','inside']:
        mask=spot(a,3 if v=='near' else 4)
        cards[v].update(real_post=u[mask].mean(),card_post=h[mask].mean())
off=float(abs(read('off')['Volume Direct']).max())
assert len(files)==81 and off==0
with (base/'metrics.csv').open('w',newline='') as out:
    writer=csv.DictWriter(out,fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
report=dict(inputs=files,count=len(runs),max_group=max(r['group_error'] for r in runs),
            time=sum(r['wall'] for r in runs),off=off,pairs=rows,dolly=dolly,colour=colour,cards=cards)
(base/'results.json').write_text(json.dumps(report,indent=2,allow_nan=False), encoding="utf-8")
for k,x in previews.items():
    vio.relight._store(base/(k+'.png'),vio.relight.view(x,2.),('R','G','B'),vio.oi.UINT8)
