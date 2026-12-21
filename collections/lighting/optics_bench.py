"""13 compact G06/G07 measurements. --unit runs the first ten with NumPy only."""
import argparse
import json
import math
from pathlib import Path
import tempfile
import numpy as np

import optics as op


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def chart():
    """Two pixels of copper and an unrelated bright specular line near a black patch."""
    y, x = np.ogrid[:360,:640]
    beauty = np.full((360,640,3), (.0013,.0011,.001), np.float32)
    beauty[62:298,393:395] = (2.1, .73, .21)
    beauty[48:307,446:459] = (8.7, 6.1, 3.2)
    emission = np.zeros_like(beauty)
    emission[(x-157)**2+(y-178)**2<17**2] = (20.,7.2,1.65)
    return beauty+emission, emission


def unit():
    result = {}
    plate, emit = chart()
    clean = plate.copy()
    z = op.film(plate,emit)
    require(np.array_equal(plate, clean) and np.array_equal(z.image(bypass=True), clean)
            and z.image().dtype == np.float32, 'bypass or precision')
    require(z.image().max()>18., 'HDR clipped')
    result['01_HDR'] = dict(peak=float(z.image().max()),exact_bypass=True)
    impulse = np.zeros((320,320,3),np.float32)
    impulse[160,160] = 20
    film = op.film(impulse.copy(), impulse, op.Film(reference_width=320))
    energy = film.image().sum((0,1),dtype=np.float64)
    require(max(abs(energy-20))<1e-5,'normalization')
    result['02_unit_area'] = energy.tolist()
    far = film.halation[160,192]
    require(far[0]>far[1]>far[2]>0 and abs(film.diffusion[160,192,0])<1e-9, 'PSF separation')
    result['03_tail_32px'] = far.tolist()
    side = np.roll(impulse, -160, axis=1)
    edge = op.film(side.copy(), side).image()
    require(abs(edge[:,-4:]).max()==0 and edge.sum() < impulse.sum(), 'edge wrapped')
    result['04_edge'] = dict(opposite_max=float(abs(edge[:,-4:]).max()))
    signed = plate - .1
    require(np.array_equal(op.film(signed,np.zeros_like(plate)).image(),signed),'leak')
    for invalid in [np.nan, -1.,2.]:
        try:op.Film(diffusion=invalid)
        except ValueError:continue
        raise AssertionError('invalid energy')
    result['05_empty_emission'] = 'signed plate unchanged'
    size = (1280,720)
    iris = op.FlareState(level=1.)
    curve = []
    for x in [405,420,435,450,465,480,500,520,535,550,565,580,595]:
        v = op.disk_visibility(x,30.,450.,550.)
        val = iris.step((x,310),size,v,1/24)
        curve.append([x,v,val])
    require(curve[3][1]==.5 and curve[6][1:]==[0.,0.] and curve[-1][-1]>.96,'pillar')
    require([1.-op.disk_visibility(x,30.,0.,1280.) for x in (-48,0,550)]==[0.,.5,1.],'gate coverage')
    result['06_occlusion'] = curve
    iris = op.FlareState(level=1.)
    trail = [iris.step((x,310),size,1.,1/24) for x in range(0,-400,-20)]
    require(trail[2]>.7 and trail[-1]<1e-4 and np.all(np.diff(trail)<=0),'outside')
    result['07_off_gate'] = trail
    def replay(fps):
        s=op.FlareState(tau=.083)
        # Left-end samples of identical held exposures, with changes on the shared grid.
        v=[1.,.35,.0,.6,1.,.2]
        return np.array([s.step((200,360),size,v[i*6//fps],1/fps) for i in range(fps)])
    err=float(abs(replay(24)-replay(48)[1::2]).max())
    require(err<1.e-4,'time step')
    result['08_fps_max_abs'] = err
    iris = op.FlareState(level=1.)
    require(iris.step((10,10),size,1.,1/24,cut=True)==iris.level==0,'history survived cut')
    result['09_cut'] = iris.level
    v = op.ghosts(size,(-46,304),30,(20,7,2),trail[2])
    blocked = op.ghosts(size,(400,304),30,(20,7,2),0.)
    require(v[:,780:].max()>.001 and not blocked.any(),'unable to separate full shadow from offscreen')
    result['10_ghost'] = dict(outside_peak=float(v[:,780:].max()),blocked_peak=0.)
    return result


def bench(root):
    import relight
    import optics_video as video
    r = unit()
    beauty,e = chart()
    names = ['ViewLayer.'+k+'.'+c for k in ('Combined','Emit') for c in 'RGB']
    processor = relight.processor()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        p=tmp/'lamp.exr'
        relight._store(p,np.concatenate((beauty,e),axis=2),names)
        b,em = op.load_exr(p)
        require(np.array_equal(e,em) and np.array_equal(b,beauty),'EXR Emit')
        p=tmp/'groups.exr'
        relight.pack(p,{'Core':e,'Fill':beauty-e},beauty,beauty=beauty)
        bg,eg=op.load_exr(p,group='Core')
        require(np.array_equal(bg,b) and np.array_equal(em,eg),'EXR groups')
        try:op.load_exr(p)
        except KeyError:pass
        else:raise AssertionError('missing Emit accepted')
        r['11_EXR'] = dict(emit_peak=float(em.max()),group_peak=float(eg.max()),missing_emit_rejected=True)
        # The last input is intentionally wrong, for the negative control only.
        edits = [b,op.film(b,em).image(),op.film(b,b.copy()).image()]
        wire,black = (394,182),(437,182)
        plates = [video.display(a,processor) for a in edits]
        tags = ('clean','isolated','whole_frame')
        pre = {k:video.detail(video.luma(a),wire,black) for k,a in zip(tags,plates)}
        r['12_targeting'] = pre
        require(pre['isolated']==pre['clean'] and pre['whole_frame']['contrast']<pre['clean']['contrast']
                and pre['whole_frame']['black']>pre['clean']['black']+1,'isolated vs global')
        p = tmp/'chart.mp4'
        with video.Encoder(p,(640,360)) as enc:
            for a in plates:
                for _ in range(4):enc.put(a)
        frames = [video.detail(y,wire,black) for y in video.decode(p,(640,360),12)]
        post = {k:frames[i*4+2] for i,k in enumerate(tags)}
        x,y=post['clean'],post['isolated']
        retention=y['contrast']/x['contrast']
        dark=abs(y['black']-x['black'])
        require(retention>.97 and dark<1.5 and y['contrast']/pre['isolated']['contrast']>.95,'4:2:0')
        r['13_yuv420p'] = dict(regions=post,retention=retention,black_delta_255=dark)
    root.mkdir(parents=True,exist_ok=True)
    (root/'bench.json').write_text(json.dumps(r,indent=2,allow_nan=False), encoding="utf-8")
    return r


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--unit',action='store_true')
    ap.add_argument('out',type=Path,nargs='?',default=Path('.work/g06'))
    args=ap.parse_args()
    report=unit() if args.unit else bench(args.out)
    print(len(report),'passed. 24/48 max:',report['08_fps_max_abs'])
    if not args.unit:print(args.out/'bench.json',report['13_yuv420p'])
