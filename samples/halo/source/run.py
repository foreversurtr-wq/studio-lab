"""One external-terminal entry point. Use Blender's bundled Python, not bpy, to launch."""
import argparse
from contextlib import ExitStack
from dataclasses import asdict
import json
import os
import shutil
from pathlib import Path
import subprocess as sp
import sys
import tempfile

import numpy as np
import OpenImageIO as oiio

HERE=Path(__file__).resolve().parent
LAB=HERE.parents[2]
LIB=LAB/'collections/lighting'
sys.path[:0] = [str(LIB), str(LIB.parent)]
from runtime import find_blender
import optics
import optics_video as video
import relight

BLENDER=find_blender() or 'blender'
SIZE=(1280,720)
FPS=24
N=48
TAKES=('Clean','Optics')


def edit(root,shot,out):
    """Both prints share the same EXR, camera and display processor."""
    proc=relight.processor()
    settings=optics.Film()
    state=optics.FlareState(level=1.)
    rows=[]
    if (tuple(shot['size']),shot['fps'],shot['samples'])!=(SIZE,FPS,16):
        raise ValueError('Wrong render settings')
    if [p['frame'] for p in shot['poses']]!=list(range(N)):
        raise ValueError('Wrong frame order')
    with ExitStack() as stack:
        enc={name:stack.enter_context(video.Encoder(out/(name+'.mp4'),SIZE,FPS)) for name in TAKES}
        for pose in shot['poses']:
            f=pose['frame']
            path=root/'exr'/f'{f:04}.exr'
            if video.sha(path)!=pose['sha256']:
                raise ValueError(f'EXR changed at F{f}')
            plate,source=optics.load_exr(path,layer=shot['layer'])
            layers=optics.film(plate,source,settings)
            center,radius=pose['center'],pose['radius']
            response=state.step(center,SIZE,pose['visible'],1/FPS)
            ghost=optics.ghosts(SIZE,center,radius,pose['color'],response)
            row=dict(pose,gate=optics.gate(center,SIZE,state.reach),response=response,history=state.level,
                     emit_peak=float(source.max()),emit_red=float(source[:,:,0].sum(dtype=float)),
                     ghost_peak=float(ghost.max()),pre={})
            for name,rgb in zip(TAKES,(layers.clean,layers.image(ghost))):
                display=video.display(rgb,proc,shot['exposure'])
                enc[name].put(display)
                row['pre'][name]=video.detail(video.luma(display),pose['wire'],pose['black'])
            rows.append(row)
            if f%12==11: print(f'Optics   {f+1}/{N}',flush=True)
    # Measure radiometric coverage separately from silhouette, even through the
    # edge of the gate. On this level shot the post and the left edge never
    # truncate the disc simultaneously.
    for r in rows:
        x=r['center'][0]
        gate_area=1.-optics.disk_visibility(x,r['radius'],0.,SIZE[0])
        r['expected_area']=gate_area*r['visible']
        r['measured_area']=r['emit_red']/(np.pi*r['radius']**2*r['color'][0])
    return dict(film=asdict(settings),tau=state.tau,reach=state.reach,frames=rows)


def playback(out,rows):
    for name in TAKES:
        for f,plane in enumerate(video.decode(out/(name+'.mp4'),SIZE,N)):
            r=rows[f]
            m=video.detail(plane,r['wire'],r['black'])
            # Meter the centre of the opposite off-axis ghost, including when
            # there is no source radiance left in the EXR's image gate.
            x,y=[round(.5*w+.48*(.5*w-z)) for w,z in zip(SIZE,r['center'])]
            m['ghost_roi']=float(plane[y-34:y+34,x-34:x+34].mean(dtype=float))
            r.setdefault('decoded',{})[name]=m
    for r in rows:
        a,b=(r['decoded'][k] for k in TAKES)
        r['ghost_delta_255']=b['ghost_roi']-a['ghost_roi']
        r['black_delta_255']=b['black']-a['black']
    def series(stage,k):return np.array([r[stage][k]['contrast'] for r in rows])
    c,o=[series('decoded',k) for k in TAKES]
    # Pool positive contrast, and separately keep per-frame losses in metrics.
    def ratio(a,b):return float(a.sum()/max(1.e-8,b.sum()))
    blocked=[r for r in rows if r['visible']<1.e-6]
    off=next(r for r in rows if r['center'][0]+r['radius']<0)
    return dict(wire_retention=ratio(o,c),wire_clean_mean_255=float(c.mean()),
        wire_optics_mean_255=float(o.mean()),wire_max_loss_255=float((c-o).max()),
        encode_retention={k:ratio(series('decoded',k),series('pre',k)) for k in TAKES},
        black_max_delta_255=max(abs(r['black_delta_255']) for r in rows),
        max_area_error=max(abs(r['measured_area']-r['expected_area']) for r in rows),
        hidden_frames=[r['frame'] for r in blocked],
        hidden_emit_peak=max(r['emit_peak'] for r in blocked),
        hidden_ghost_peak=max(r['ghost_peak'] for r in blocked),
        hidden_decoded_max_abs_255=max(abs(r['ghost_delta_255']) for r in blocked),
        offscreen_first=off['frame'],offscreen_response=off['response'],
        offscreen_delta_255=off['ghost_delta_255'],end_response=rows[-1]['response'],
        end_delta_255=rows[-1]['ghost_delta_255'])


def compare(out):
    keys=out/'keys'
    keys.mkdir()
    for name in TAKES:
        cmd=[video.program('ffmpeg'),'-v','error','-xerror','-i',str(out/(name+'.mp4')),
             '-vf',r'select=eq(n\,3)+eq(n\,15)+eq(n\,24)+eq(n\,37)+eq(n\,47),scale=in_color_matrix=bt709:in_range=tv:out_range=full',
             '-fps_mode','passthrough','-f','rawvideo','-pix_fmt','rgb24','-']
        images=np.frombuffer(sp.check_output(cmd),np.uint8).reshape(5,720,1280,3)
        for f,img in zip((3,15,24,37,47),images):
            relight._store(keys/f'{name}-{f:02}.png',img.astype(np.float32)/255.,('R','G','B'),oiio.UINT8)
    # This launcher itself runs under Blender Python, which may lack Pillow.
    host = os.getenv('STUDIO_LAB_PYTHON') or shutil.which('python3') or shutil.which('python') or sys.executable
    sp.run([host,'-B',str(HERE/'sheet.py'),str(out)],check=True)


def publish(out,root):
    """Install the verified set, rolling back earlier renames on a later I/O error."""
    with ExitStack() as rollback:
        for name in ('Clean.mp4','Optics.mp4','comparison.jpg','metrics.json'):
            dest=root/name
            backup=out/('prior-'+name)
            # Scratch is on the same filesystem. Keep the old inode until all four succeed.
            if dest.exists() or dest.is_symlink():
                os.link(dest,backup,follow_symlinks=False)
                (out/name).replace(dest)
                rollback.callback(backup.replace,dest)
            else:
                (out/name).replace(dest)
                rollback.callback(dest.unlink,missing_ok=True)
        rollback.pop_all()


def finish(root):
    shot=json.loads((root/'shot.json').read_text(encoding="utf-8"))
    if video.sha(root/'HALO.blend')!=shot['rig_sha256']:
        raise ValueError('Rig hash mismatch')
    # Decode and judge the staged files. A rejected reprint leaves the prior set intact.
    with tempfile.TemporaryDirectory(prefix='.print-',dir=root) as scratch:
        out=Path(scratch)
        report=edit(root,shot,out)
        m=playback(out,report['frames'])
        checks=dict(native=bool(shot['native']['connected']),
            area=m['max_area_error']<.045,unclipped=report['frames'][0]['emit_peak']>18.,
            occlusion=m['hidden_emit_peak']<1.e-4 and m['hidden_ghost_peak']==0.,
            tail=m['offscreen_response']>.45 and m['offscreen_delta_255']>.4
                 and m['end_response']<.001 and abs(m['end_delta_255'])<1.5,
            detail=m['wire_clean_mean_255']>8. and m['wire_retention']>.94
                   and min(m['encode_retention'].values())>.90,
            black=m['black_max_delta_255']<2.)
        failed=[key for key,ok in checks.items() if not ok]
        if failed:
            raise AssertionError(f'Halo rejected ({", ".join(failed)}): '
                                 f'{json.dumps(m)} native={shot["native"]}')
        report.update(render={k:v for k,v in shot.items() if k!='poses'},summary=m,checks=checks,
                      codec='H.264 yuv420p limited BT.709, sRGB transfer',result='pass')
        report['sha256']={k:video.sha(out/k) for k in ('Clean.mp4','Optics.mp4')}
        report['sha256']['shot.json']=video.sha(root/'shot.json')
        report['sources']={q.relative_to(LAB).as_posix():video.sha(q) for q in
            [*sorted(HERE.glob('*.py')),*sorted(LIB.glob('optics*.py')),LIB/'relight.py',LIB/'lightkit.py',LIB.parent/'runtime.py',
             LAB/'samples/slit/source/slit.py']}
        p=out/'metrics.json'
        p.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False), encoding="utf-8")
        compare(out)
        report['sha256']['comparison.jpg']=video.sha(out/'comparison.jpg')
        p.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False), encoding="utf-8")
        publish(out,root)
    print(root, json.dumps(m,indent=2), checks,flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,help='New destination for one Cycles run')
    p.add_argument('--post-only',type=Path,help='Reprint existing verified EXRs. No Blender launch')
    args=p.parse_args()
    if args.post_only:
        if args.out:p.error('Pick --out or --post-only')
        root=args.post_only.resolve()
    else:
        root=(args.out or HERE.parent/'candidates/03').resolve()
        if not args.out and root.exists():
            root=next(q for i in range(2,1000) if not (q:=root.with_name('03-r'+str(i))).exists())
        root.mkdir(parents=True,exist_ok=False)
        print('Output:',root,flush=True)
        sp.run([BLENDER,'-b','--factory-startup','--disable-autoexec','-noaudio',
                '--python-exit-code','1','-P',str(HERE/'render.py'),'--',str(root)],check=True)
    finish(root)


if __name__=='__main__':main()
