"""Track Lotus surface points in raw light groups and decoded playback. Blender Python."""
from pathlib import Path
import csv, json, subprocess, sys
import numpy as np
import OpenImageIO as oiio

sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'collections/lighting'))
import relight

w = Path(sys.argv[1])
track = json.loads((w/'retime/trajectory.json').read_text(encoding="utf-8"))
frames = range(*track['frame_range'])
# Radius on each side, in pixels at the review resolution.
radii = {'anchor':(2,2), 'bead':(1,1), 'petal':(15,6)}
Y = relight.LUMA

def patch(uv, rx, ry):
    x, y = int(uv[0]*1600), int(uv[1]*800)
    return np.s_[y-ry:y+ry+1, x-rx:x+rx+1]

def linear(take):
    rows = []
    for f in frames:
        sample = track['samples'][str(f)]
        path = w/('raw'+take)/f'{f:04d}.exr'
        groups, noisy, beauty, guides = relight.load_exr(path, with_beauty=True, with_guides=True)
        assert set(guides)=={'Denoising Albedo','Denoising Normal'}
        assert set(groups)=={'Blade','Silk','Drift','Dusk','Shore','Ember'}
        # render.py explicitly disables the render denoiser on EXRs.
        ref = beauty if noisy is None else noisy
        assert ref.shape==(800,1600,3)
        error = relight.error(groups, ref)['relative_l2']
        if error > 1e-5:
            raise ValueError((f, error))
        moment = sample['original' if take=='A' else 'delayed']
        coord = sample['uv']
        roi = patch(coord['anchor'], 8, 7)
        local = groups['Blade'][roi] @ Y
        # Subpixel horizontal energy centroid relative to the projected optical target.
        x = coord['anchor'][0]*1600
        dx = np.arange(-8,9) + int(x) + .5 - x
        mean_x = float((local*dx).sum()/max(1e-9,local.sum()))
        for version in ('AB' if take=='A' else 'C'):
            row = dict(take=version, frame=f, mp4_frame=f-frames.start,
                       time_s=(f-frames.start)/24, watts=moment['power'],
                       blade_gain=2 if version=='B' else 1, short_offset_rad=moment['offset'][1],
                       centroid_dx_px=mean_x, raw_relative_l2=error)
            for key, radius in radii.items():
                area = patch(coord[key], *radius)
                blade = float((groups['Blade'][area] @ Y).mean())
                row[key+'_blade'] = row['blade_gain'] * blade
                row[key+'_drift'] = float((groups['Drift'][area] @ Y).mean())
                row[key+'_total'] = float((ref[area] @ Y).mean()) + (row['blade_gain']-1)*blade
            rows.append(row)
        print(f, take, error, flush=True)
    (w/f'measures-{take}.json').write_text(json.dumps(rows,indent=2), encoding="utf-8")

def decoded():
    data = sum([json.loads((w/f'measures-{t}.json').read_text(encoding="utf-8")) for t in 'AC'], [])
    records = {(r['take'],r['frame']):r for r in data}
    for t in 'ABC':
        cmd = ['ffmpeg','-v','error','-i',str(w/f'{t}.mp4'),'-an','-vf',
               'scale=in_color_matrix=bt709:out_range=full','-pix_fmt','rgb24','-f','rawvideo','-']
        video = np.frombuffer(subprocess.check_output(cmd),np.uint8).reshape(len(frames),800,1600,3)
        for f, im in zip(frames, video):
            coords=track['samples'][str(f)]['uv']
            for name, radius in radii.items():
                area = patch(coords[name], *radius)
                records[t,f][name+'_display_Yprime'] = float((im[area] @ Y).mean()/255)
    with (w/'curves.csv').open('x', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle,fieldnames=data[0].keys())
        writer.writeheader()
        writer.writerows(records[k] for k in sorted(records))
    (w/'residuals.json').write_text(json.dumps(residuals(),indent=2,allow_nan=False), encoding="utf-8")


def residuals():
    comparison = {}
    for path in sorted((w/'native').glob('*.png')):
        a = oiio.ImageBuf(str(path)).get_pixels(oiio.FLOAT)
        b = oiio.ImageBuf(str(w/'A'/path.name)).get_pixels(oiio.FLOAT)
        if a is None or b is None or a.shape != b.shape or a.shape[:2] != (800,1600):
            raise ValueError(f'Incompatible native reference or comparison image {path}')
        delta = (a.astype(np.float64)-b)*255
        comparison[path.stem] = dict(mae=float(abs(delta).mean()),rmse=float(np.sqrt((delta**2).mean())),
                                     max_abs=float(abs(delta).max()), p99=float(np.quantile(abs(delta),.99)))
    if not comparison:
        raise ValueError('Missing direct --grade reference frames')
    return comparison


if sys.argv[2] in ('A','C'):
    linear(sys.argv[2])
elif sys.argv[2]=='residuals':
    print(json.dumps(residuals(),allow_nan=False))
elif sys.argv[2]=='decoded':
    decoded()
else:
    raise SystemExit('Expected A, C, residuals or decoded')
