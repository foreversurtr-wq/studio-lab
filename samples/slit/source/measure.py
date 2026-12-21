"""Read native multilayer EXR and sRGB picture frames with Blender's bundled Python."""
from pathlib import Path
import numpy as np, OpenImageIO as oi
import sys,json,csv
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'collections/lighting'))
import relight as rel
from evidence import fingerprint,analysis_hashes,sha
root=Path(sys.argv[1]).resolve()
def read_rgb(p):
    inp=oi.ImageInput.open(str(p))
    im=inp.read_image(oi.FLOAT)
    inp.close()
    assert im.shape[:2]==(800,1600) and np.isfinite(im).all()
    return im[:,:,:3]
def read_layers(p):
    handle=oi.ImageInput.open(str(p))
    out={}
    i=0
    while handle.seek_subimage(i,0):
        names=handle.spec().channelnames
        needed={'Object Index','Diffuse Indirect','Diffuse Direct','Diffuse Color','Glossy Indirect','Glossy Direct','Glossy Color'}
        if any(name.split('.')[1] in needed for name in names):
            data=handle.read_image(i,0,0,len(names),oi.FLOAT)
            for key in needed:
                indices=[j for j,v in enumerate(names) if v.split('.')[1]==key]
                if not indices:continue
                if len(indices)>1:indices=[names.index(f'ViewLayer.{key}.{c}') for c in 'RGB']
                out[key]=data[:,:,indices].copy()
        i+=1
    handle.close()
    assert out.keys()==needed,out.keys()
    return out
def indirect(d):
    return d['Diffuse Indirect']*d['Diffuse Color']+d['Glossy Indirect']*d['Glossy Color']
def direct(d):
    return d['Diffuse Direct']*d['Diffuse Color']+d['Glossy Direct']*d['Glossy Color']
def mask(d):
    valid=d['Object Index'][:,:,0]==1
    return np.logical_and.reduce([np.roll(valid,(y,x),(0,1)) for x in [-18,0,18] for y in [-8,0,8]])
def wood_test():
    source=root/'exr/Early'
    a=read_layers(source/'0048.exr')
    b=read_layers(source/'0048-black.exr')
    neutral=read_layers(source/'0048-neutral.exr')
    ok=mask(a)&mask(b)&mask(neutral)
    assert ok.sum()>50000
    def avg(x):return x[ok].mean(0,dtype=np.float64)
    diff=indirect(a)-indirect(b)
    delta=avg(diff)
    # Equal pixels and seed. Direct changes should be small compared with the bounce difference.
    stats=dict(pixels=int(ok.sum()),red_delta=float(delta[0]),blue_delta=float(delta[2]),
        wood_rgb=avg(indirect(a)).tolist(),black_rgb=avg(indirect(b)).tolist(),
        neutral_rgb=avg(indirect(neutral)).tolist(),
        wood_minus_neutral=avg(indirect(a)-indirect(neutral)).tolist(),
        wood_minus_neutral_direct=avg(direct(a)-direct(neutral)).tolist(),
        indirect_delta=delta.tolist(),direct_delta=avg(direct(a)-direct(b)).tolist(),
        diffuse_delta=avg(a['Diffuse Indirect']*a['Diffuse Color']-b['Diffuse Indirect']*b['Diffuse Color']).tolist(),
        glossy_delta=avg(a['Glossy Indirect']*a['Glossy Color']-b['Glossy Indirect']*b['Glossy Color']).tolist())
    heat=np.where(ok[:,:,None],diff,0)
    return stats,heat
def thumb(a,scale=1.):
    a=a.reshape(200,4,400,4,3).mean((1,3))*scale
    return (255*(1-np.exp(-np.maximum(a,0)))**.5).astype('uint8')
plates_only='--plates' in sys.argv
inputs=fingerprint(root,plates_only)
names=['Early','Late']
poses={name:json.loads((root/(name+'.json')).read_text(encoding="utf-8"))['rays'] for name in names}
def crop(name,f,img):
    u,v=poses[name][f]['uv']
    x,y=round(u*1600),round((1-v)*800)
    return img[y-35:y+35,x-16:x+16]
report=dict(inputs=inputs,analysis=analysis_hashes())
plates={}
errors={}
for path in sorted((root/'exr').glob('*/*.exr')):
    name=path.parent.name
    f=int(path.stem[:4])
    groups,ref,raw=rel.load_exr(path,with_beauty=True)
    assert set(groups)=={'Courtyard','Inlay','Lattice','Glint'}
    key=name+'-'+path.stem
    errors[key]=rel.error(groups,raw if ref is None else ref)
    errors[key]['glint_y']=float((crop(name,f,groups['Glint'])@rel.LUMA).mean())
    for label,arr in dict(groups,Full=raw).items():
        plates[key+'-'+label]=thumb(arr)
report['passes']=errors
report['max_group_relative_l2']=max(r['relative_l2'] for r in errors.values())
report['wood'],heat=wood_test()
plates['heat']=thumb(heat,75)
np.savez(root/'groups.npz',**plates)
print(json.dumps(report,indent=2),flush=True)
if plates_only:sys.exit(0)
rows=[]
for f in range(96):
    row=dict(frame=f)
    for name in names:
        frame=read_rgb(root/'png'/name/f'{f:04}.png')
        pix=crop(name,f,frame)
        row[name]=float((pix@rel.LUMA).mean())
        row[name+'_watts']=poses[name][f]['watts']
        row[name+'_camera']=poses[name][f]['camera_blocker']
    row['Early_minus_Late']=row['Early']-row['Late']
    rows.append(row)
with (root/'sun.csv').open('w',encoding='utf-8',newline='') as file:
    writer=csv.DictWriter(file,fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
delta=np.asarray([r['Early_minus_Late'] for r in rows])
report['display_peak']=dict(Early=int(delta.argmax()),Late=int(delta.argmin()))
report['peak_delta']=dict(Early=float(delta.max()),Late=float(-delta.min()))
report['common_max_delta']=float(abs(delta[np.r_[0:24,73:96]]).max())
report['camera_occluded']=[i for i,r in enumerate(rows) if r['Early_camera']]
print(report['display_peak'],report['peak_delta'],report['common_max_delta'])
if fingerprint(root)!=inputs:
    raise RuntimeError('Files changed during measurement')
report['sun_csv_sha256']=sha(root/'sun.csv')
tmp=root/'measurements.json.tmp'
tmp.write_text(json.dumps(report,indent=2,allow_nan=False), encoding="utf-8")
tmp.replace(root/'measurements.json')
