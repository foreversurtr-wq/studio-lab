"""Run real Video Studio checks. Never accept the independent review here."""
from pathlib import Path
import sys, os, json, subprocess as sp, tempfile
from evidence import sha,frames as image_paths
import argparse
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "collections"))
from runtime import add_flow_options, resolve_flow

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("archive", type=Path)
parser.add_argument("scratch", type=Path, nargs="?")
add_flow_options(parser)
args = parser.parse_args()
d = args.archive.resolve()
flow = resolve_flow(args)
if flow:
    tmp = Path(tempfile.mkdtemp(prefix="flow-", dir=args.scratch))
plan=dict(intent='独立观看同一段四秒镜头的两个版本',fps='24',width=1600,height=800,
          cfr=True,rotation=0,frames=96,audio=True,
          shots=[{'id':'S01','in':0,'out':96,'check':'描述实际所见和动作顺序',
          'require_evidence':True,'required_reviewer':'independent','blind_first':True}])
result = (dict(flow_sha256=sha(flow)) if flow else
          dict(flow_verification="skipped (--skip-flow)" if args.skip_flow else "skipped (no external flow script)"))
def check(name,folder,tag,negative=None):
    if not flow:
        return
    path=tmp/(tag+'.json')
    path.write_text(json.dumps(plan,ensure_ascii=False), encoding="utf-8")
    cmd=[sys.executable,'-B',str(flow),str(path),'check','S01',str(folder/(name+'.mp4')),
         '--evidence',str(folder/(name+'-receipt.json'))]
    proc=sp.run(cmd,stdout=sp.PIPE,stderr=sp.STDOUT,text=True)
    if negative:
        assert proc.returncode and 'evidence file changed:' in proc.stdout and negative in proc.stdout,proc.stdout
        status='rejected'
    else:
        assert not proc.returncode,proc.stdout
        status=json.loads(proc.stdout.splitlines()[0])['state']
        assert status=='watch'
    print(tag,proc.returncode,status,flush=True)
    result[tag]=dict(exit=proc.returncode,state=status,detail=negative or "watch",expected_rejection=negative)

if not __debug__:
    raise RuntimeError('Validation requires assertions')
frames=json.loads((d/'render-manifest.json').read_text(encoding="utf-8"))['frames']
inputs=json.loads((d/'measurements.json').read_text(encoding="utf-8"))['inputs']
assert set(frames)==set(image_paths())
for key,row in frames.items():
    assert row['sha256']==inputs[key]==row['sidecar']['sha256']
    assert row['sidecar_sha256']==inputs[key+'.json'] and len(row['sidecar_sha256'])==64
for name in ['Stratified','Beam']:
    receipt=json.loads((d/(name+'-receipt.json')).read_text(encoding="utf-8"))
    assert sha(d/(name+'.mp4'))==receipt['candidate_sha256']
    assert receipt['review']=='pending'
    check(name,d,name)
# Move each package in isolation. Resolve only receipt-local files and never
# edit an original file or a hard-linked copy during a negative test.
with tempfile.TemporaryDirectory(dir=d.parent,prefix='.detached-') as scratch:
    target=Path(scratch)
    for name in ('Stratified','Beam'):
        receipt=name+'-receipt.json'
        refs=json.loads((d/receipt).read_text(encoding="utf-8"))['files']
        assert {'measurements.json','render-manifest.json','playback.json'}<=refs.keys()
        for rel in [*refs,receipt,name+'.mp4']:
            path=Path(rel)
            if path.is_absolute() or '..' in path.parts or '.work' in path.parts:
                raise ValueError('External evidence dependency '+rel)
            if rel in refs and sha(d/rel)!=refs[rel]:raise ValueError('Archive mismatch '+rel)
            if not flow:
                continue
            p=target/path
            if not p.exists():
                p.parent.mkdir(exist_ok=True,parents=True)
                os.link(d/path,p)
        check(name,target,name+'-detached')
    if flow:
        for key in ('scene.json','render-manifest.json'):
            p=target/key
            obj=json.loads(p.read_text(encoding="utf-8"))
            if key=='scene.json':
                obj['watts']+=1
            else:
                obj['frames']['png/Stratified/0040.png']['sha256']='0'*64
            temp=p.with_suffix('.changed')
            temp.write_text(json.dumps(obj,ensure_ascii=False), encoding="utf-8")
            temp.replace(p)
            check('Stratified',target,'changed-'+p.stem,key)
            p.unlink()
            os.link(d/key,p)
(d/'flow-results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2), encoding="utf-8")
