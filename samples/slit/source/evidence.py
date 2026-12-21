"""File identities shared by the linear measurements and portable publication."""
from pathlib import Path
import hashlib,json

TAKES=('Early','Late')
KEYS=('0036','0048','0060')
def sha(path):
    with Path(path).open('rb') as handle:
        return hashlib.file_digest(handle,'sha256').hexdigest()

def image_paths(plates_only=False):
    for name in TAKES:
        keys=KEYS+(('0048-black','0048-neutral') if name=='Early' else ())
        for frame in keys:
            yield f'exr/{name}/{frame}.exr'
        if not plates_only:
            for f in range(96):
                yield f'png/{name}/{f:04}.png'

def fingerprint(root,plates_only=False):
    paths=set(image_paths(plates_only))
    kinds=['exr'] if plates_only else ['exr','png']
    actual={p.relative_to(root).as_posix() for ext in kinds for p in (root/ext).rglob('*.'+ext)}
    if actual!=paths:
        raise ValueError(f'Unexpected image set, missing {sorted(paths-actual)}, extra {sorted(actual-paths)}')
    return {k:sha(root/k) for k in sorted(paths|{n+'.json' for n in TAKES})}

def verify_measurement(root,report):
    actual=fingerprint(root)
    recorded=report.get('inputs',{})
    if actual!=recorded:
        changed=[k for k in sorted(set(actual)|set(recorded)) if actual.get(k)!=recorded.get(k)]
        raise ValueError(f'Stale measurement inputs: {changed[:4]}. Rerun measure.py.')
    if report.get('sun_csv_sha256')!=sha(root/'sun.csv'):
        raise ValueError('Trajectory readings changed since measurement')
    if report.get('analysis')!=analysis_hashes():
        raise ValueError('Measurement code changed, rerun measure.py')
    return actual

def analysis_hashes():
    src=Path(__file__).resolve().parent
    return {p.name:sha(p) for p in (src/'measure.py',src/'evidence.py',
                                    src.parents[2]/'collections/lighting/relight.py')}

def render_manifest(root,inputs):
    """Keep the complete sidecar metadata as well as both original file digests."""
    records={}
    for key in sorted(image_paths()):
        path=root/key
        meta=path.with_suffix(path.suffix+'.json')
        body=meta.read_bytes()
        data=json.loads(body)
        if inputs[key]!=data['sha256']:
            raise ValueError('Render and sidecar disagree: '+key)
        records[key]=dict(sha256=inputs[key],sidecar_sha256=hashlib.sha256(body).hexdigest(),sidecar=data)
    return dict(version=1,algorithm='SHA-256',frames=records)
