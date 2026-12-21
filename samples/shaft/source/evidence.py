"""Keep every input digest. Only actual archive files are dependencies of flow.py."""
from pathlib import Path
import json,hashlib,os
HERE=Path(__file__).resolve().parent
LAB=HERE.parents[2]
TAKES={'Stratified':0.,'Beam':.8}
HERO=(8,40,67,95)
CONTROLS=('0040-off','0040-uniform','0067-open','0040-repeat')
def sha(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for chunk in iter(lambda:f.read(4*1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def read(p):return json.loads(p.read_text(encoding="utf-8"))
def write(p,value):
    tmp=p.with_suffix(p.suffix+'.tmp')
    with tmp.open('x', encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False)
    os.replace(tmp,p)
def frames():
    for f in range(96):
        yield f'exr/{f:04}.exr'
        for name in TAKES:yield f'png/{name}/{f:04}.png'
    for tag in CONTROLS:
        yield 'exr/'+tag+'.exr'
        yield 'png/Controls/'+tag+'.png'
def record(w,rel):
    p=w/rel
    q=w/(rel+'.json')
    row=read(q)
    if not p.is_file() or row['sha256']!=sha(p):raise ValueError('Stale sidecar '+rel)
    return dict(sha256=row['sha256'],sidecar=row,sidecar_sha256=sha(q))
def verify(w,report):
    scene=read(w/'scene.json')
    if scene['rig_sha256']!=sha(w/'SHAFT.blend'):raise ValueError('Rig changed')
    for k,h in scene['sources'].items():
        if sha(LAB/k)!=h:raise ValueError('Render source changed '+k)
    paths=set(frames())
    if set(p.relative_to(w).as_posix() for folder in ['png','exr'] for p in (w/folder).rglob('*')
           if p.suffix in ('.exr','.png'))!=paths:raise ValueError('Incomplete or unexpected frame sequence')
    expected={'scene.json','SHAFT.blend','frames.csv','tracks.npz'}|paths|{k+'.json' for k in paths}
    if set(report['inputs'])!=expected:raise ValueError('Measurement coverage')
    for rel,h in report['inputs'].items():
        if sha(w/rel)!=h:raise ValueError('Measurement input changed '+rel)
    for k,h in report['sources'].items():
        if sha(LAB/k)!=h:raise ValueError('Measurement source changed '+k)
    return report['inputs']
