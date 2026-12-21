"""Archive the exact inputs for a technical review. No approval or external upload."""
import csv,hashlib,sys,subprocess as sp,shutil,secrets,tempfile
from evidence import *
sys.path.insert(0, str(LAB / 'collections'))
from runtime import VALID_CYCLES_DEVICES, find_tool
w,dst,bench=[Path(arg).resolve() for arg in sys.argv[1:4]]
def encode(name,path):
    cmd=[find_tool('ffmpeg'),'-v','error','-nostdin','-xerror','-n','-framerate','24','-start_number','0',
        '-i',f'png/{name}/%04d.png','-i','audio/Hall.wav','-map','0:v:0','-map','1:a:0','-map_metadata','-1',
        '-vf','scale=in_range=full:out_range=tv:out_color_matrix=bt709:flags=lanczos+accurate_rnd+full_chroma_int,format=yuv420p,setsar=1',
        '-c:v','libx264','-preset','medium','-crf','12','-threads','5','-profile:v','high',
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
def playback(path,rows,name):
    cmd=[find_tool('ffmpeg'),'-v','error','-nostdin','-xerror','-i',path,'-an','-vf','extractplanes=y',
         '-pix_fmt','gray','-f','rawvideo','-']
    values=[]
    column='probe_a' if name=='Stratified' else 'probe_b'
    with sp.Popen(cmd,stdout=sp.PIPE) as proc:
        for row in rows:
            frame=proc.stdout.read(1600*800)
            if len(frame)!=1600*800:raise ValueError('Truncated')
            x,y=int(row['probe_x']),int(row['probe_y'])
            avg=sum(sum(frame[j*1600+x-24:j*1600+x+24]) for j in range(y-24,y+24))/(48*48)
            values.append((avg-16)/219)
        assert not proc.stdout.read(1) and not proc.wait()
    error=max(abs(v-float(row[column])) for v,row in zip(values,rows))
    if error>.025:raise ValueError('Playback luma mismatch '+str(error))
    return values,error
def freeze(stage,inputs):
    manifest={}
    for key in frames():
        meta=read(w/(key+'.json'))
        if meta['sha256']!=inputs[key] or sha(w/(key+'.json'))!=inputs[key+'.json']:
            raise ValueError('Sidecar mismatch '+key)
        manifest[key]=dict(sha256=inputs[key],sidecar_sha256=inputs[key+'.json'],sidecar=meta)
        if key.startswith('exr/') and (meta['control'] or meta['frame'] in HERO):
            (stage/'exr').mkdir(exist_ok=True)
            for k in (key,key+'.json'):shutil.copyfile(w/k,stage/k)
    write(stage/'render-manifest.json',dict(frames=manifest,archive='All frame digests. Selected raw plates stored under exr/.'))
    for k in ('scene.json','SHAFT.blend','tracks.npz','frames.csv','measurements.json','contact.jpg','controls.jpg'):
        shutil.copyfile(w/k,stage/k)
    shutil.copytree(w/'audio',stage/'audio')
    for k in inputs:
        if (stage/k).exists() and sha(stage/k)!=inputs[k]:raise ValueError('Input changed '+k)
    lighting=LAB/'collections/lighting'
    sources=[*HERE.glob('*.py'),LAB/'samples/slit/source/slit.py',lighting.parent/'runtime.py',*lighting.glob('volume*.py')]
    sources.extend(lighting/k for k in ('lightkit.py','relight.py','barndoor.py'))
    for src in sources:
        target=stage/'source'/src.relative_to(LAB)
        target.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(src,target)
        if sha(src)!=sha(target):raise ValueError('Source changed')
    for k in ['probe/probe.json','data/runs.jsonl','results.json','metrics.csv','bench.jpg']:
        q=stage/'bench'/Path(k).name
        q.parent.mkdir(exist_ok=True)
        shutil.copyfile(bench/k,q)
    return manifest
def publish(stage):
    report=read(w/'measurements.json')
    inputs=verify(w,report)
    manifest=freeze(stage,inputs)
    assert len(manifest)==296 and report==read(stage/'measurements.json')
    scene=read(stage/'scene.json')
    for k,h in {**scene['sources'],**report['sources']}.items():assert sha(stage/'source'/k)==h
    assert scene['backend'] in VALID_CYCLES_DEVICES and not scene['volume_biased'] and scene['range']==[0,95]
    assert report['frames']==96 and report['zero_ev_equal'] and report['trim_ev']==TAKES
    assert report['post_vd_max']<1e-6 and report['post_delta_255']<.1 and report['post_frames']>=60
    assert report['shutter_cut']>.4 and report['controls']['0040-off']['vd']==0
    assert report['group_relative_l2_max']<1.e-5 and report['dust']['world_hits']>report['dust']['fixed_hits']
    assert report['first_outside'] in range(1,95)
    stats=read(stage/'bench/results.json')
    assert stats['count']==79 and stats['off']==0 and stats['max_group']<1.e-5
    for k in ('probe/probe.json','data/runs.jsonl'):
        assert sha(stage/'bench'/Path(k).name)==stats['inputs'][k]
    with (stage/'frames.csv').open(encoding='utf-8', newline='') as f:rows=[r for r in csv.DictReader(f) if not r['control']]
    assert [int(r['frame']) for r in rows]==list(range(96))
    decoded={}
    media={}
    cmds={}
    for name in TAKES:
        path=stage/(name+'.mp4')
        cmds[name]=encode(name,path)
        media[name]=inspect(path)
        decoded[name],media[name]['max_patch_y_error']=playback(path,rows,name)
    assert len(set(v['audio_sha256'] for v in media.values()))==1
    delta=[b-a for a,b in zip(decoded['Stratified'],decoded['Beam'])]
    assert sum(delta)/96>.015
    write(stage/'playback.json',dict(decoded_y=decoded,delta=delta,media=media,patch='48 px grid, selected on raw VD'))
    refs={p.relative_to(stage).as_posix():sha(p) for p in sorted(stage.rglob('*')) if p.is_file() and p.suffix!='.mp4'}
    if any('.work' in k or k.startswith('/') or '..' in Path(k).parts for k in refs):raise ValueError('External path')
    if verify(w,report)!=inputs or report!=read(w/'measurements.json'):raise ValueError('Inputs changed')
    for name,ev in TAKES.items():
        clip=stage/(name+'.mp4')
        receipt=dict(candidate_sha256=sha(clip),tester='Shaft 02 / raw groups, direct volume, occlusion, screen motion, playback',
            files=refs,result='pass',take=name,delta_EV=ev,pass_name='Volume Direct',render=scene,
            display='Separate surface OIDN and linear spatial volume filter, AgX Medium High Contrast, sRGB',
            compute_api=scene['backend'],native_start=0,native_end_inclusive=95,media=media[name],command=cmds[name],
            ffmpeg=sp.check_output([find_tool('ffmpeg'),'-version'],text=True).splitlines()[0],review='pending')
        write(stage/(name+'-receipt.json'),receipt)
    blind=stage/'blind'
    blind.mkdir()
    takes=list(TAKES)
    secrets.SystemRandom().shuffle(takes)
    for i,name in enumerate(takes,1):
        target=blind/f'{i:02d}.mp4'
        shutil.copyfile(stage/(name+'.mp4'),target)
        assert sha(target)==sha(stage/(name+'.mp4'))
    write(stage/'review-key.json',{f'{i:02d}':name for i,name in enumerate(takes,1)})
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Assertions required')
    if dst.exists():raise FileExistsError(dst)
    dst.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=dst.parent,prefix='.verify-') as scratch:
        stage=Path(scratch)
        publish(stage)
        stage.rename(dst)
    print(dst)
