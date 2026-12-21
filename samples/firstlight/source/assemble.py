"""First Light • same negatives, two cuts, one sound-only revision. No Blender dependency."""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import os
import shutil
import subprocess as sp
import sys

sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
LAB=HERE.parents[2]
sys.path[:0]=[str(HERE),str(LAB),str(LAB/'collections')]
from runtime import add_flow_options, resolve_flow, find_tool
import numpy as np
import soundfile as sf
import sound
from edit.timeline import BT709_TAGS,SRGB_TO_BT709,Segment,Timeline,analyze,h264_args
from review import qc,region
from tools.borrow import native_sources
from tools.job_guard import job_guard

MECH,DIAL='Cam_Mech','Cam_Dial'
A,B,LATE='CutA_Mechanism','CutB_MorningLight','CutB_LateLock7f'
FF = find_tool('ffmpeg')
os.environ.setdefault('FFMPEG_BIN', FF)
os.environ.setdefault('FFPROBE_BIN', find_tool('ffprobe'))
CMD=[FF,'-hide_banner','-loglevel','error','-nostdin','-xerror']
RATE,N=48000,240000
# Keep edit sources playable while minimizing generation loss before the CRF 16 cut.
ROLL_ARGS=h264_args(crf=8)


def require(ok,msg):
    if not ok:raise ValueError(msg)


def save(path,data):
    path=Path(path)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
    return path


def probe_png(source,w,h):
    raw=sp.check_output(CMD+['-i',str(source),'-vframes','1','-pix_fmt','rgb24','-f','rawvideo','-'])
    return np.frombuffer(raw,np.uint8).reshape(h,w,3).copy()


def synthetic(plate,path,w,h,cam):
    """Clearly flagged stills. A seven-bit source-frame ruler identifies trim errors."""
    image=probe_png(plate,w,h)
    badge=np.array([[int(c) for c in row] for row in
        ('111101110011101111','011001000010000110','011001110011100110',
         '011001000000100110','011001110011100110')],bool)
    scale=max(1,h//145)
    glyph=badge.repeat(scale,axis=0).repeat(scale,axis=1)
    bh,bw=glyph.shape
    image[:bh+4*scale,:bw+4*scale]=(21,23,27)
    image[2*scale:2*scale+bh,2*scale:2*scale+bw][glyph]=(255,193,93)
    cmd=CMD+['-f','rawvideo','-pix_fmt','rgb24','-video_size',f'{w}x{h}','-framerate','24',
             '-i','pipe:0','-an','-vf',SRGB_TO_BT709,*ROLL_ARGS,str(path)]
    with sp.Popen(cmd,stdin=sp.PIPE) as proc:
        for frame in range(120):
            for i,value in enumerate([cam==DIAL]+[frame>>j&1 for j in range(7)]):
                image[-h//40:,i*w//8:(i+1)*w//8]=(237,185,92) if value else (18,23,28)
            proc.stdin.write(image.tobytes())
        proc.stdin.close()
        require(proc.wait()==0,'Placeholder encode failed')


def render_spec(spec, path, reference=None, *, allow_mixed_devices=False):
    """Return one shared contract, also across the cut between the two cameras."""
    fields = ('blend', 'res', 'spp', 'device', 'version')
    for key in fields:
        require(key in spec, f'Missing render setting {key} in {path}')
        if key == 'device' and allow_mixed_devices:
            continue  # Only the equality check is optional. Validate the backend below.
        if reference is not None and spec[key] != reference[key]:
            raise ValueError(f'Mixed render settings in {path}: {key}={spec[key]!r}, '
                             f'expected {reference[key]!r}')
    require(type(spec['spp']) is int and spec['spp'] > 0, f'Invalid spp in {path}')
    for key in ('device', 'version'):
        require(isinstance(spec[key], str) and spec[key].strip(), f'Invalid {key} in {path}')
    return {key: spec[key] for key in fields}


def sources(root,dry,*,allow_mixed_devices=False):
    expected=qc.sha256(root/'FirstLight.blend')
    inputs=[root/'FirstLight.blend']
    record={}
    shared=None
    devices=set()
    cameras=((MECH,46),(DIAL,92))
    source=root/('smoke' if dry else 'frames')
    # Preflight both cameras before encoding either one.
    for cam,probe in cameras:
        for f in ([probe] if dry else range(120)):
            png=source/cam/f'{f:04d}.png'
            meta=png.with_suffix('.json')
            data=json.loads(meta.read_text(encoding="utf-8"))
            spec=data['spec']
            shared=render_spec(spec,meta,shared,allow_mixed_devices=allow_mixed_devices)
            devices.add(spec['device'])
            require(spec['smoke']==dry and spec['camera']==cam and spec['frame']==f
                    and spec['blend']==expected and data['sha256']==qc.sha256(png),
                    f'Frame does not match its render: {png}')
            record[f'{cam}/{png.name}']=dict(data,sidecar_sha256=qc.sha256(meta))
            inputs.extend((png,meta))
    resolution=shared['res']
    Path('media').mkdir()
    for cam,probe in cameras:
        folder=source/cam
        dest=Path('media')/(cam+'.mp4')
        if dry:synthetic(folder/f'{probe:04d}.png',dest,*resolution,cam)
        else:
            sp.run(CMD+['-framerate','24','-start_number','0','-i',str(folder/'%04d.png'),
                        '-frames:v','120','-an','-vf',SRGB_TO_BT709,*ROLL_ARGS,
                        '-fps_mode','passthrough',str(dest)],check=True)
        w,h,pts=region.probe(dest)
        require([w,h]==resolution and len(pts)==120 and all(t*24==i for i,t in enumerate(pts)),cam)
    if len(devices)>1:
        shared['device']='MIXED'
    save('render-manifest.json',dict(blend_sha256=expected,placeholder=dry,render_spec=shared,
         allow_mixed_devices=allow_mixed_devices,devices=sorted(devices),inputs=record))
    return resolution,inputs


def samples(p):
    data,rate=sf.read(p,dtype='float32',always_2d=True)
    require(data.shape==(N,2) and rate==RATE and np.isfinite(data).all(),str(p))
    return data


def bus(f):
    return Path('sound')/f'F{f:02d}'


def score(f):
    d=bus(f)
    m=sound.render_firstlight_audio(d,latch_frame=f,cadence='resolve',use_sidechain=True)
    require(m['samples']==N and m['rate']==RATE and m['extra']['latch_sample']==f*2000
            and m['sidechain'],m['extra'])
    for name,digest in m['files'].items():
        require(qc.sha256(d/name)==digest,name)
    return {p.stem:samples(p) for p in d.glob('*.wav')}


def sound_check(start):
    a,b=score(start),score(start+7)
    dry=('Wood','Shutter','Room','Music_Chime','Music_Drone_unkeyed_neutral',
         'Music_NoMelody','Music_Space')
    for key in dry:
        # Compare the decoded float32 bits, including the sign of zero, not WAV headers.
        require(np.array_equal(a[key].view(np.uint32),b[key].view(np.uint32)),key+' changed')
    def peak_idx(x):return int(np.argmax(np.max(np.abs(x),axis=1)))
    offset=peak_idx(b['Latch'])-peak_idx(a['Latch'])
    require(offset==14000 and np.allclose(a['Latch'][:-offset],b['Latch'][offset:],atol=1e-6),'Latch drift')
    pre=max(0,start*2000-1000)  # strictly before bronze_contact (start - 0.5f)
    changes={}
    for name in ('Space','Music_Drone'):
        delta=np.abs(a[name]-b[name])
        changes[name]=dict(before=float(delta[:pre].max()),after=float(delta[pre:].max()))
        require(changes[name]['before']<1e-6 and changes[name]['after']>1e-4,changes)
    return dict(sample_delay=offset,unchanged=list(dry),responses=changes)


def timeline(name,res,latch):
    shots=([(MECH,0,54),(DIAL,54,120)] if name==A else
           [(DIAL,0,34),(MECH,34,62),(DIAL,62,120)])
    video=[Segment(f'S{i+1}',Path('media')/(cam+'.mp4'),(0,120),a,b,a)
           for i,(cam,a,b) in enumerate(shots)]
    # Real independent source regions, not a roll between identical copies of a master.
    # Wood leads the mechanism picture. The latch tail survives its exit. Shutter
    # anticipates the second dial shot. All zero trims are checked against the master.
    spans=[('Wood',6,46),('Latch',max(0,latch-1),120),('Shutter',54,88),('Room',0,120),
           ('Music_Chime',0,120),('Music_Drone',0,120),('Space',0,120)]
    audio=[[Segment(key,bus(latch)/(key+'.wav'),(0,120),a,b,a)] for key,a,b in spans]
    cues=[dict(id='latch_hit',domain='audio',frame=latch,beat=3,offset=latch-45),
          dict(id='strain',domain='audio',frame=6),dict(id='part',domain='visual',frame=54),
          dict(id='reading',domain='visual',frame=76)]
    return Timeline(video,audio,'24',RATE,cues,dict(bpm=96,origin=0),*res,name)


def master_check(tl,latch):
    total=np.zeros((N,2),np.float64)
    for lane in tl.audio:
        for seg in lane:
            total[tl.sample(seg.at):tl.sample(seg.stop)]+=samples(seg.source)[tl.sample(seg.start):tl.sample(seg.end)]
    ref=bus(latch)/'FirstLight.wav'
    err=float(np.abs(total-samples(ref)).max())
    require(err<1.e-6,('Stem reconstruction',err))
    return ref,err


def video_hash(path):
    return sp.check_output(CMD+['-i',str(path),'-map','0:v:0','-c:v','copy','-f','hash',
                               '-hash','sha256','-'],text=True).strip().split('=')[-1]


def mux(silent,master,dest):
    sp.run(CMD+['-i',str(silent),'-i',str(master),'-map','0:v:0','-map','1:a:0','-c:v','copy',
                '-c:a','alac','-movie_timescale','48000',*BT709_TAGS,str(dest)],check=True)
    pcm=sp.check_output(CMD+['-i',str(dest),'-map','0:a:0','-f','f32le','-'])
    require(np.array_equal(samples(master),np.frombuffer(pcm,'<f4').reshape(-1,2)),'ALAC differs from master')
    code=video_hash(dest)
    require(code==video_hash(silent),'Video was re-encoded')
    return code


def thumbnail_stream(path):
    raw=sp.check_output(CMD+['-i',str(path),'-an','-vf','scale=96:54:flags=area',
                             '-pix_fmt','rgb24','-fps_mode','passthrough','-f','rawvideo','-'])
    return np.frombuffer(raw,np.uint8).reshape(120,54,96,3).astype(np.int16)


def review(path,tl,plates,dry):
    scan=qc.scan(path,tl,cut=22,coverage=.20)
    av=qc.av_report(path)
    require(scan['frames']==scan['scanned']==120 and scan['comparison']['ok'],scan['comparison'])
    require(av['sync'] and av['rate']==RATE and av['samples']==N and not av['silent']
            and not av['clipped_samples'],av)
    unexpected=[]
    for e in scan['events']:
        if dry and e['kind']=='freeze':continue
        if e['kind']=='luma_jump' and e['frame'] in tl.cuts:continue
        unexpected.append(e)
    require(not unexpected,unexpected)
    actual=thumbnail_stream(path)
    reference=np.concatenate([plates[s.source][s.start:s.end] for s in tl.video])
    mae=np.abs(actual-reference).mean(axis=(1,2,3))
    require(mae.max()<3.0,('Picture conform',float(mae.max())))
    pts=region.probe(path)[2]
    require(len(pts)==120 and all(t*24==i for i,t in enumerate(pts)),'Non-CFR cut')
    if dry:
        for f,row in enumerate(actual):
            bits=row[-1,6::12].mean(axis=1)>100
            wanted=next(s for s in tl.video if s.at<=f<s.stop)
            require(bits[0]==(Path(wanted.source).stem==DIAL) and
                    sum(int(v)<<j for j,v in enumerate(bits[1:]))==f,('Ruler',f))
    return dict(decoded=scan,av=av,max_thumbnail_mae=float(mae.max()),placeholder=dry)


def comparison(dry,start):
    py = os.getenv("STUDIO_LAB_PYTHON") or sys.executable
    info=dict(dry=dry,files=[A+'.mp4',B+'.mp4'],ffmpeg=FF,waves={})
    for latch in (start,start+7):
        data=samples(bus(latch)/'Latch.wav')
        info['waves'][str(latch)]=np.abs(data.reshape(1200,200,2)).max(axis=(1,2)).tolist()
    sp.run([py,'-B','-c',SHEET],input=json.dumps(info),text=True,check=True)


SHEET=r"""
from PIL import Image, ImageDraw, ImageFont
import json,sys,subprocess
info=json.load(sys.stdin)
out=Image.new('RGB',(1580,770),'#10191e')
draw=ImageDraw.Draw(out)
def text(x,y,msg,size=18,color='#eedcc0'):
    for face in ('/System/Library/Fonts/Supplemental/Arial Bold.ttf','DejaVuSans.ttf','arial.ttf'):
        try:
            f=ImageFont.truetype(face,size)
            break
        except OSError:
            continue
    else:
        f=ImageFont.load_default()
    draw.text((x,y),msg,font=f,fill=color)
text(30,22,'FIRST LIGHT    /    24 FPS',26)
text(1020,26,'SMOKE TEST     /     TWO STILLS ONLY' if info['dry'] else 'PICTURE CONFORM     /     120 FRAMES',19,'#e7ae64')
for row,media in enumerate(info['files']):
    y=80+row*254
    text(30,y,['A    MECHANISM    /    54','B    MORNING LIGHT    /    34   +   62'][row],16,'#9cd5d3')
    for col,f in enumerate([20,46,58,92]):
        x=30+380*col
        buf=subprocess.check_output([info['ffmpeg'],'-v','error','-i',media,'-vf',
            'select=eq(n\\,%d),scale=368:207'%f,'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-'])
        out.paste(Image.frombytes('RGB',(368,207),buf),(x,y+29))
        text(x+318,y+2,'F%02d'%f,15)
text(30,615,'LATCH  /  FIXED PICTURE',15)
text(30,641,'+7 FRAMES',22,'#e7ae64')
text(30,676,'+14,000 SAMPLES',18)
for j,(f,wave) in enumerate(info['waves'].items()):
    y=630+65*j
    x0=333
    tint=['#e7ae64','#9cd5d3'][j]
    text(264,y-8,'F'+f,16,tint)
    for i,val in enumerate(wave):
        v=round(val*55)
        draw.line((x0+i,y-v,x0+i,y+v),tint)
    x=x0+int(f)*10
    draw.line((x,y-26,x,y+26),tint,2)
out.save('comparison.jpg',quality=94,subsampling=0)
"""


def evidence(tl,dry,flow,latch,summary,inputs):
    base=tl.name
    plan=save(base+'.flow.json',dict(intent='First Light / '+('smoke conform' if dry else 'picture and sound'),
        width=tl.width,height=tl.height,fps='24',frames=120,audio=True,cfr=True,rotation=0,
        grid=tl.grid,cues=list(tl.cues),shots=[dict(id='EDIT',**{'in':0,'out':120},
        check='Check five-second conform and latch timing',require_evidence=True)]))
    media=Path(base+'.mp4')
    receipt=Path(base+'.receipt.json')
    deps=[plan,Path('render-manifest.json'),Path('comparison.jpg'),Path('revision.json'),
          Path(base+'.qc.json'),Path('media')/('A_silent.mp4' if base==A else 'B_silent.mp4')]
    deps.extend(sorted(Path('media').glob('Cam_*.mp4')))
    deps.extend(sorted(Path('timelines').glob(base+'.*')))
    # Late sound verification compares both sessions. Include both sets of stems.
    deps.extend(sorted(p for p in Path('sound').rglob('*') if p.is_file()))
    deps.extend(os.path.relpath(path,receipt.parent) for path in inputs)
    qc.write_receipt(receipt,media,deps,tester='Studio Lab First Light 3A / 1.3',
                     metadata=dict(scope='placeholder-conform' if dry else 'render-conform',
                                   frames=[0,120],fps='24',rate=RATE,bpm=96,latch=latch,
                                   cuts=tl.cuts,video_sha256=summary['video_sha256']))
    digest=qc.sha256(receipt)
    qc.verify_receipt(receipt,media,receipt_sha256=digest)
    if flow is None:
        return dict(receipt_sha256=digest,flow='skipped',candidate_sha256=qc.sha256(media))
    cmd=[sys.executable,'-B',str(flow),str(plan),'check','EDIT',str(media),'--evidence',str(receipt)]
    run=sp.run(cmd,capture_output=True,text=True)
    require(run.returncode==0,'Flow: '+(run.stderr+run.stdout)[-1500:])
    event=json.loads(next((Path('.video-studio')/plan.name).glob('event-*.json')).read_text(encoding="utf-8"))
    require(event['state']=='watch' and event['job']=='EDIT' and event['proof'][receipt.name]==digest,event)
    return dict(receipt_sha256=digest,flow=event['state'],candidate_sha256=qc.sha256(media))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=LAB/'.work/firstlight')
    parser.add_argument('--out',type=Path)
    parser.add_argument('--dry-run',action='store_true')
    parser.add_argument('--allow-mixed-devices',action='store_true',
                        help='Allow different render backends only. Blend, resolution, spp and version must match.')
    parser.add_argument('--latch-frame',type=int,default=46)
    add_flow_options(parser)
    args = parser.parse_args()
    flow = resolve_flow(args)
    start=args.latch_frame
    require(0<=start<=112,'Latch and +7f must fall in the film')
    dry=args.dry_run
    root=args.root.resolve(strict=True)
    out=(args.out or root/('dry-run' if dry else 'edits')).resolve()
    with job_guard(work_dir=out):
        assemble(root,out,dry,start,flow,args.allow_mixed_devices)


def assemble(root,out,dry,start,flow,allow_mixed_devices):
    require(shutil.which(FF) and shutil.which(os.environ['FFPROBE_BIN']),'Need FFmpeg and FFprobe')
    # An archived cut may stay in place during reassembly. Never overwrite a live edit.
    out.mkdir(parents=True,exist_ok=True)
    if any(p.name != '.previous' for p in out.iterdir()):
        raise FileExistsError(f'Choose an empty output directory: {out}')
    os.chdir(out)
    res,inputs=sources(root,dry,allow_mixed_devices=allow_mixed_devices)
    inputs.extend(native_sources(HERE))
    print('CONFORM',out,res,flush=True)
    diff=sound_check(start)
    print('AUDIO',json.dumps(diff),flush=True)
    cuts=[timeline(A,res,start),timeline(B,res,start),timeline(LATE,res,start+7)]
    shifted=cuts[1].move_audio('latch_hit',start+7)
    require(shifted.cues==cuts[2].cues,'Cue and score disagree')
    states=analyze(cuts[1],cuts[2])
    require(all(v['state']==('stale' if k=='@final' else 'valid') for k,v in states.items()),states)
    save('revision.json',dict(audio=diff,changes=states,base=start,late=start+7))
    plates={str(p):thumbnail_stream(p) for p in Path('media').glob('Cam_*.mp4')}
    reports={}
    for tl in cuts:
        name=tl.name
        files=tl.export(Path('timelines')/name)
        require(Timeline.load(files['json']).project()==tl.project(),name+' round trip')
        latch=start+7 if name==LATE else start
        master,err=master_check(tl,latch)
        silent=Path('media')/('A_silent.mp4' if name==A else 'B_silent.mp4')
        if name!=LATE:replace(tl,audio=()).render(silent)
        dest=Path(name+'.mp4')
        video=mux(silent,master,dest)
        report=review(dest,tl,plates,dry)
        report.update(video_sha256=video,stem_sum_max=err,latch_frame=latch)
        save(name+'.qc.json',report)
        reports[name]=report
        print('QC',name,tl.cuts,report['av']['samples'],video,flush=True)
    require(reports[B]['video_sha256']==reports[LATE]['video_sha256'],'B picture changed')
    comparison(dry,start)
    results={tl.name:evidence(tl,dry,flow,reports[tl.name]['latch_frame'],reports[tl.name],inputs)
             for tl in cuts}
    save('verification.json',dict(placeholder=dry,results=results))
    print('FLOW',json.dumps(results),flush=True)


if __name__=='__main__':main()
