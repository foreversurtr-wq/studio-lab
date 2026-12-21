"""Encode original-speed review takes or bind observed inputs to their SHA-256 receipts."""
import argparse
import csv
import math
import sys
from tempfile import TemporaryDirectory
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

src = Path(__file__).resolve().parent
lotus = src.parent
kit = lotus.parents[1]/'collections/lighting'
sys.path.insert(0, str(kit.parent))
from runtime import find_blender_python, find_tool
audio = lotus/'audio/Lotus.wav'
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('work', type=Path)
p.add_argument('--publish', type=Path, help='copy verified materials to a new local review folder')
p.add_argument('--prior', type=Path, help='previous receipt directory for unchanged review clips')
args = p.parse_args()
w = args.work.resolve()
frames = list(range(40, 72))
track = json.loads((w/'retime/trajectory.json').read_text(encoding="utf-8"))


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(2**20), b''):
            h.update(block)
    return h.hexdigest()


def inspect(path):
    cmd = [find_tool('ffprobe'),'-v','error','-count_frames','-show_streams','-of','json',str(path)]
    streams = json.loads(subprocess.check_output(cmd))['streams']
    v, a = streams
    if (v['width'],v['height'],v['pix_fmt'],v['avg_frame_rate'],v['nb_read_frames'],
        a['sample_rate'],a['channels']) != (1600,800,'yuv420p','24/1','32','48000',2):
        raise ValueError('Unexpected stream format or length')
    for s in streams:
        if abs(float(s['start_time']))>.001 or abs(float(s['duration'])-32/24)>.002:
            raise ValueError('Unexpected stream timing')
    pcm = subprocess.check_output([find_tool('ffmpeg'),'-v','error','-i',str(path),'-vn','-f','s16le','-'])
    return dict(count=int(v['nb_read_frames']),fps=v['avg_frame_rate'],pixel_format=v['pix_fmt'],
                duration_s=float(v['duration']),decoded_audio_sha256=hashlib.sha256(pcm).hexdigest())


def encode(take):
    folder = w/take
    if sorted(x.name for x in folder.glob('*.png')) != [f'{f:04d}.png' for f in frames]:
        raise ValueError(f'Incomplete or extra frames for {take}')
    candidate = w/f'{take}.mp4'
    cmd = [find_tool('ffmpeg'),'-v','error','-xerror','-nostdin','-n','-framerate','24','-start_number','40',
           '-i',f'{take}/%04d.png','-i',os.path.relpath(audio,w),'-map','0:v:0','-map','1:a:0',
           '-af','atrim=start_sample=80000:end_sample=144000,asetpts=PTS-STARTPTS',
           '-vf','scale=in_range=full:out_range=tv:out_color_matrix=bt709:flags=lanczos+accurate_rnd+full_chroma_int,format=yuv420p,setsar=1',
           '-c:v','libx264','-preset','slow','-crf','12','-threads','5','-profile:v','high',
           '-color_primaries','bt709','-color_trc','iec61966-2-1','-colorspace','bt709','-color_range','tv',
           '-c:a','aac','-b:a','256k','-ar','48000','-movflags','+faststart',candidate.name]
    subprocess.run(cmd, cwd=w, check=True)
    result = dict(encode=cmd,version=subprocess.check_output([find_tool('ffmpeg'),'-version'],text=True).splitlines()[0],
                  media=inspect(candidate), candidate_sha256=sha(candidate), audio=sha(audio),
                  frames={f'{f:04d}.png':sha(folder/f'{f:04d}.png') for f in frames})
    (w/f'encode-{take}.json').write_text(json.dumps(result,indent=2), encoding="utf-8")


LIMITS = dict(max_abs=1.5, mae=.05)


def validate():
    hit = track['hit']
    if (type(hit) is not int or hit not in frames or hit <= 51 or track['delay'] != hit-51
            or track['frame_range'] != [40,72]):
        raise ValueError('Invalid trajectory timing')
    samples = track['samples']
    def power(f, name):
        value = samples[str(f)][name]['power']
        if type(value) not in (float,int) or not math.isfinite(value) or value<=0:
            raise ValueError(f'Invalid {name} power at {f}')
        return value
    with (w/'curves.csv').open(encoding='utf-8', newline='') as handle:
        measured = {(r['take'],int(r['frame'])):float(r['watts']) for r in csv.DictReader(handle)}
    for f in frames:
        original, delayed = power(f,'original'), power(f,'delayed')
        if not math.isclose(delayed,power(f,'source'),abs_tol=.001):
            raise ValueError(f'Delayed power mismatch at {f}')
        for t, watts in [('A',original), ('B',original), ('C',delayed)]:
            if not math.isclose(measured[t,f],watts,abs_tol=.001):
                raise ValueError(f'Measured power mismatch at {t} {f}')
    watts = dict(A=power(51,'original'), B=power(51,'original'), C=power(hit,'delayed'))
    if not math.isclose(watts['A'],watts['C'],abs_tol=.001):
        raise ValueError('Unequal arrival power')
    measured_errors = json.loads((w/'residuals.json').read_text(encoding="utf-8"))
    required = {f'{f:04d}' for f in (46,51,hit,63)}
    if not required.issubset(measured_errors):
        raise ValueError('Missing required residual frames')
    for frame, metrics in measured_errors.items():
        for k, limit in LIMITS.items():
            v = metrics.get(k)
            if type(v) not in (int,float) or not 0<=v<=limit:
                raise ValueError(f'Residual {k} out of range at {frame}: {v}')
    # Independently reread the four archived PNG pairs. A stale, low JSON
    # residual alone cannot authorize new receipts.
    executable = find_blender_python() or sys.executable
    actual = json.loads(subprocess.check_output([executable,'-B',src/'measure.py',w,'residuals']))
    if measured_errors.keys()!=actual.keys():
        raise ValueError('Incomplete native reference set')
    for frame, metrics in actual.items():
        if any(not math.isclose(measured_errors[frame][k], v, abs_tol=1e-8)
               for k,v in metrics.items()):
            raise ValueError(f'Stale residuals at {frame}')
        if any(not 0<=metrics[k]<=limit for k,limit in LIMITS.items()):
            raise ValueError(f'Native comparison failed at {frame}')
    return watts, actual


def publish(d):
    if d.exists():
        raise FileExistsError(d)
    watts, actual = validate()
    copies = {Path(name).name:w/name for name in
              ('curves.csv','residuals.json','comparison.png','comparison.mp4','curves.png',
               'retime/delay.blend','retime/trajectory.json','A.mp4','B.mp4','C.mp4')}
    expected_copies = {name:sha(path) for name,path in copies.items()}
    receipts = {}
    sound = set()
    for take in 'ABC':
        original = 'A' if take=='B' else take
        raw = w/('raw'+original)
        movie = w/f'{take}.mp4'
        enc = w/f'encode-{take}.json'
        log = json.loads(enc.read_text(encoding="utf-8"))
        media = inspect(movie)
        if media!=log['media'] or sha(movie)!=log['candidate_sha256'] or sha(audio)!=log['audio']:
            raise ValueError("Changed encode inputs or outputs")
        sound.add(media['decoded_audio_sha256'])
        if len(sound)>1:
            raise ValueError("Audio mismatch")
        comp = w/take/'composition.json'
        params = json.loads(comp.read_text(encoding="utf-8"))
        if (params['frames']!=frames or params['gains']!=({'Blade':2.} if take=='B' else {})
                or (comp.parent/params['source']).resolve()!=raw):
            raise ValueError('Unexpected composite')
        files = {}
        def bind(path, expected=None):
            digest = expected_copies[path.name] if path.parent == d else sha(path)
            if expected is not None and digest!=expected:
                raise ValueError('Changed input '+str(path))
            files[os.path.relpath(path,d)] = digest
        config = None
        for f in frames:
            meta = raw/f'{f:04d}.exr.json'
            result = json.loads(meta.read_text(encoding="utf-8"))
            if result['frame']!=f or (config and config!=result['config']):
                raise ValueError('Wrong frame or render settings')
            config = result['config']
            bind(meta)
            bind(raw/f'{f:04d}.exr',result['sha256'])
            name = f'{f:04d}.png'
            bind(w/take/name,log['frames'][name])
        for name,digest in config['inputs'].items():
            if name=='rig':
                bind(lotus/'rig/LOTUS.blend' if original=='A' else w/'retime/delay.blend',digest)
            else:
                path = (kit if name=='lightkit.py' else src)/name
                source = next((q for q in (path,w/'base-src'/name,w/'v1-src'/name)
                               if q.is_file() and sha(q)==digest),None)
                if not source:
                    raise ValueError('Missing matching render source '+name)
                bind(source,digest)
        for path in (audio,comp,enc,kit/'relight.py',kit/'lightkit.py',src/'compose.py',
                     src/'finish.py',src/'measure.py',d/'curves.csv',d/'residuals.json',d/'trajectory.json'):
            bind(path)
        if args.prior:
            old = args.prior/f'{take}.json'
            prior = json.loads(old.read_text(encoding="utf-8"))
            if prior['candidate_sha256']!=log['candidate_sha256']:
                raise ValueError('Prior receipt belongs to another take')
            bind(old)
            for name,digest in prior['files'].items():
                path = (args.prior/name).resolve()
                if path.suffix=='.py' and sha(path)!=digest:
                    path = w/'v1-src'/path.name
                if path.name in expected_copies and expected_copies[path.name]!=digest:
                    raise ValueError('Changed evidence '+path.name)
                if os.path.relpath(path,d) not in files or files[os.path.relpath(path,d)]!=digest:
                    bind(path,digest)
        for frame in actual:
            sidecar = w/'native'/f'{frame}.png.json'
            native = json.loads(sidecar.read_text(encoding="utf-8"))
            if native['frame']!=int(frame) or not native['config']['grade']:
                raise ValueError('Wrong native reference')
            bind(sidecar)
            bind(sidecar.with_suffix(''),native['sha256'])
        if take=='C':
            bind(src/'delay.py')
            bind(lotus/'rig/LOTUS.blend')
            bind(d/'delay.blend',config['inputs']['rig'])
        receipt = dict(candidate_sha256=sha(movie),tester='Lotus 1A export 1.1 / native residuals + watts + media + hashes',
                       thresholds_8bit=LIMITS, residuals_8bit=actual, files=files, take=take, render=config, composite=params, media=media,
                       original_frames=frames, native_start=40, movie_start=0, audio_samples=[80000,144000],
                       compute_api=config['backend'],
                       light=dict(name='04  /  reflected key', group='Blade', distance=track['distance'],
                                  angular_width_rad=track['width'],target=track['binding']['anchor']),
                       hit=track['hit'] if take=='C' else 51, arrival_watts=watts[take],
                       power_shift_frames=track['delay'] if take=='C' else 0,
                       trim='isolated shot extract, no simulation pre-roll',review='pending')
        receipts[take] = receipt
    # Only a complete, rechecked set becomes visible at the destination.
    d.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=d.parent,prefix='.lotus-') as tmp:
        stage = Path(tmp)
        for name, path in copies.items():
            shutil.copyfile(path, stage/name)
            if sha(stage/name)!=expected_copies[name]:
                raise ValueError(f'Changed during copy: {name}')
        for take, receipt in receipts.items():
            if receipt['candidate_sha256']!=expected_copies[take+'.mp4']:
                raise ValueError('Changed candidate')
            receipt['result']='pass'
            (stage/f'{take}.json').write_text(json.dumps(receipt,indent=2,ensure_ascii=False,allow_nan=False), encoding="utf-8")
        if d.exists():
            raise FileExistsError(d)
        stage.rename(d)
    for take, receipt in receipts.items():
        print(take, receipt['candidate_sha256'], len(receipt['files']), 'files')


if __name__ == '__main__':
    if args.publish:
        publish(args.publish.resolve())
    else:
        for t in 'ABC':
            encode(t)
