"""Assemble the review folder from one native pair. Run after EXR and picture measurements."""
from pathlib import Path
import csv,hashlib,json,sys,shutil,subprocess as sp,os,secrets,tempfile
from evidence import sha,verify_measurement,render_manifest
src=Path(__file__).resolve().parent
lib=src.parents[2]/'collections/lighting'
sys.path.insert(0, str(lib.parent))
from runtime import VALID_CYCLES_DEVICES, find_tool
w=Path(sys.argv[1]).resolve()
dst=Path(sys.argv[2]).resolve()
def read(p):
    return json.loads(p.read_text(encoding="utf-8"))
def write(p,v):
    p.write_text(json.dumps(v,ensure_ascii=False,indent=2), encoding="utf-8")
def encode(name,path):
    cmd=[find_tool('ffmpeg'),'-v','error','-nostdin','-xerror','-n','-framerate','24','-start_number','0',
        '-i',f'png/{name}/%04d.png','-i','audio/Slit.wav','-map','0:v:0','-map','1:a:0','-map_metadata','-1',
        '-vf','scale=in_range=full:out_range=tv:out_color_matrix=bt709:flags=lanczos+accurate_rnd+full_chroma_int,format=yuv420p,setsar=1',
        '-c:v','libx264','-preset','slow','-crf','12','-threads','5','-profile:v','high',
        '-color_primaries','bt709','-color_trc','iec61966-2-1','-colorspace','bt709','-color_range','tv',
        '-c:a','aac','-b:a','256k','-ar','48000','-movflags','+faststart']
    sp.run(cmd+[path],cwd=w,check=True)
    return cmd
def inspect(path):
    streams=json.loads(sp.check_output([find_tool('ffprobe'),'-v','error','-count_frames','-show_streams',
                                        '-of','json',path]))['streams']
    v,a=streams
    assert (v['width'],v['height'],v['pix_fmt'],v['avg_frame_rate'],v['nb_read_frames'],
            a['sample_rate'],a['channels'])==(1600,800,'yuv420p','24/1','96','48000',2)
    for track in streams:
        assert abs(float(track['start_time']))<.001 and abs(float(track['duration'])-4)<.001
    pcm=sp.check_output([find_tool('ffmpeg'),'-v','error','-xerror','-i',path,'-vn','-f','s16le','-'])
    return dict(fps=24,frames=96,width=1600,height=800,seconds=4,
                audio='AAC stereo 48000',audio_sha256=hashlib.sha256(pcm).hexdigest(),
                pix_fmt=v['pix_fmt'],matrix=v['color_space'],transfer=v['color_transfer'])
def playback(path,pose,rows,name):
    # Read the encoded, limited-range BT.709 Y plane without an RGB round trip.
    cmd=[find_tool('ffmpeg'),'-v','error','-nostdin','-xerror','-i',path,'-an','-vf','extractplanes=y',
         '-pix_fmt','gray','-f','rawvideo','-']
    values=[]
    with sp.Popen(cmd,stdout=sp.PIPE) as proc:
        for f in range(96):
            frame=proc.stdout.read(1600*800)
            assert len(frame)==1600*800
            u,v=pose['rays'][f]['uv']
            x,y=round(u*1600),round((1-v)*800)
            mean=sum(sum(frame[j*1600+x-16:j*1600+x+16]) for j in range(y-35,y+35))/(70*32)
            values.append((mean-16)/219)
        assert not proc.stdout.read(1) and proc.wait()==0
    error=max(abs(float(row[name])-v) for row,v in zip(rows,values))
    assert error<.025,error
    return values,error

def publish(stage):
    report=read(w/'measurements.json')
    inputs=verify_measurement(w,report)
    manifest=render_manifest(w,inputs)
    write(stage/'render-manifest.json',manifest)
    # Freeze actual source versions. A later library edit cannot silently invalidate
    # a published receipt and the review package can move without the checkout.
    sources=[src/k for k in ('build.py','slit.py','render.py','neutral.py','sound.py','finish.py',
                             'measure.py','evidence.py','sheet.py','check.py','compare.py')]
    sources.append(lib.parent/'runtime.py')
    sources.extend([lib/k for k in ('barndoor.py','lightkit.py','relight.py')])
    archive=stage/'source'
    for path in sources:
        target=archive/path.relative_to(lib.parents[1])
        target.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(path,target)
    for file in ['Early.blend','Late.blend','Early.json','Late.json','audio','exr',
                 'measurements.json','sun.csv','contact.jpg','lightgroups.jpg']:
        if (w/file).is_dir():
            shutil.copytree(w/file,stage/file)
        else:
            shutil.copyfile(w/file,stage/file)
    if read(stage/'measurements.json')!=report or sha(stage/'sun.csv')!=report['sun_csv_sha256']:
        raise ValueError('Measurement changed during staging')
    assert report['max_group_relative_l2']<.0001 and report['wood']['red_delta']>0
    assert report['wood']['red_delta']>report['wood']['blue_delta']
    common=list((stage/'audio').glob('*.wav'))+list((stage/'exr').glob('*/*'))
    common.extend([stage/f for f in ('measurements.json','sun.csv','contact.jpg','lightgroups.jpg')])
    common.extend(archive.rglob('*.py'))
    common.append(stage/'render-manifest.json')
    for take in ('Early','Late'):
        common.extend([stage/(take+t) for t in ('.json','.blend')])
    refs={os.path.relpath(p,stage):sha(p) for p in common}
    for key,digest in inputs.items():
        if not key.startswith('png/') and refs[key]!=digest:
            raise ValueError('Staged input mismatch: '+key)
    assert report['wood']['wood_minus_neutral'][0]>0>report['wood']['wood_minus_neutral'][2]
    assert max(map(abs,report['wood']['wood_minus_neutral_direct']))<.00001
    assert report['common_max_delta']<.005
    with (stage/'sun.csv').open(encoding='utf-8', newline='') as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==96
    audio=set()
    decoded={}
    takes=['Early','Late']
    for name,hit in zip(takes,[36,60]):
        bind=read(stage/(name+'.json'))
        assert bind['hit']==hit
        for path,digest in bind['inputs'].items():
            p=next(p for p in common if p.name==path)
            assert sha(p)==digest
        sight=bind['rays'][hit]
        assert sight['watts']>0 and not any(sight['light'].values()) and not sight['camera_blocker']
        assert bind['rays'][48]['camera_blocker'] and abs(report['display_peak'][name]-hit)<=3
        files=refs.copy()
        seq=w/'png'/name
        shots=sorted(seq.glob('*.png'))
        assert [p.stem for p in shots]==[f'{i:04}' for i in range(96)]
        exrs=sorted((stage/'exr'/name).glob('*.exr'))
        assert {p.stem for p in exrs}==({'0036','0048','0060','0048-black','0048-neutral'} if name=='Early' else {'0036','0048','0060'})
        for path in shots+exrs:
            side=path.with_suffix(path.suffix+'.json')
            rel=path.relative_to(w if path in shots else stage).as_posix()
            original=manifest['frames'][rel]
            if sha(side)!=original['sidecar_sha256'] or sha(path)!=original['sha256']:
                raise ValueError('Image or metadata changed: '+rel)
            data=original['sidecar']
            cfg=data['render']
            assert cfg['script']==sha(src/('neutral.py' if path.stem=='0048-neutral' else 'render.py'))
            assert cfg['rig_sha256']==sha(stage/(name+'.blend')) and cfg['frame']==int(path.stem[:4])
            if path in shots:
                assert cfg['denoise'] and cfg['backend'] in VALID_CYCLES_DEVICES
                if path==shots[0]:
                    base={k:v for k,v in cfg.items() if k!='frame'}
                assert all(cfg[k]==v for k,v in base.items())
            else:
                assert not cfg['denoise'] and cfg['samples']==64
        clip=stage/(name+'.mp4')
        cmd=encode(name,clip)
        media=inspect(clip)
        decoded[name],media['max_center_y_error']=playback(clip,bind,rows,name)
        audio.add(media['audio_sha256'])
        assert len(audio)==1
        receipt=dict(candidate_sha256=sha(clip),tester='Slit 1B r2 / hashes, light groups, occlusion, timing, audio',
            files=files,result='pass',take=name,hit=hit,arrival_watts=sight['watts'],light=bind['parameters'],
            render=base,glint_receiver=bind['glint_receiver'],compute_api=base['backend'],native_start=0,native_end_inclusive=95,media=media,
            command=cmd,ffmpeg=sp.check_output([find_tool('ffmpeg'),'-version'],text=True).splitlines()[0],
            review='pending',note='Technical export only. Perceptual order awaits a blind viewer.')
        write(stage/(name+'-receipt.json'),receipt)
    delta=[a-b for a,b in zip(decoded['Early'],decoded['Late'])]
    peaks=[delta.index(max(delta)),delta.index(min(delta))]
    assert abs(peaks[0]-36)<=3 and abs(peaks[1]-60)<=3 and max(delta)>.1 and min(delta)<-.1
    write(stage/'playback.json',dict(peaks=peaks,delta=delta,decoded_y=decoded))
    for name in takes:
        path=stage/(name+'-receipt.json')
        receipt=read(path)
        receipt['files']['playback.json']=sha(stage/'playback.json')
        write(path,receipt)
    # Recheck the bytes that fed the encoder before publishing.
    if verify_measurement(w,report)!=inputs or render_manifest(w,inputs)!=manifest:
        raise ValueError('Render changed during export')
    for source in sources:
        if sha(source)!=sha(archive/source.relative_to(lib.parents[1])):
            raise ValueError('Export source changed during export')
    for p,digest in refs.items():
        assert sha(stage/p)==digest
    blind=stage/'blind'
    blind.mkdir()
    secrets.SystemRandom().shuffle(takes)
    for i,name in enumerate(takes,1):
        target=blind/f'{i:02d}.mp4'
        shutil.copyfile(stage/(name+'.mp4'),target)
        assert sha(target)==sha(stage/(name+'.mp4'))
    write(stage/'review-key.json',{f'{i:02d}':name for i,name in enumerate(takes,1)})
if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Validation requires assertions')
    if '--verify-inputs' in sys.argv:
        verify_measurement(w,read(w/'measurements.json'))
        print('Matched all EXR, PNG and pose inputs')
        sys.exit(0)
    if dst.exists():
        raise FileExistsError(dst)
    dst.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=dst.parent,prefix='.verify-') as tmp:
        stage=Path(tmp)
        publish(stage)
        stage.rename(dst)
    print(dst)
