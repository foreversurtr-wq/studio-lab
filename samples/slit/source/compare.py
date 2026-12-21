"""Review the two published versions using BT.709 luma decoded from the actual MP4s."""
from pathlib import Path
import json,math,subprocess as sp,sys
from PIL import Image,ImageDraw
import hashlib

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'collections'))
from runtime import sheet_font, find_tool

old,new=map(Path,sys.argv[1:3])
out=Path(sys.argv[3])
out.mkdir(parents=True,exist_ok=False)
frames=[('Early',36,'ridge'),('Early',42,'stile'),('Late',54,'stile'),('Late',60,'ridge')]
def centre(rays,f):
    u,v=rays[f]['uv']
    x,y=round(u*1600),round((1-v)*800)
    # Centre of the 79 mm stile projected on the moving camera's sensor.
    # The central 40 px stay inside the wood and clear of brass inlays.
    dx=round(1600*76/36*.818*math.cos(f*math.pi/96)/(2.91-.49*f/96-.324))
    return x,y,x+dx
def read_luma(src,name):
    rays=json.loads((src/(name+'.json')).read_text(encoding="utf-8"))['rays']
    proc=[find_tool('ffmpeg'),'-v','error','-nostdin','-xerror','-i',src/(name+'.mp4'),'-an',
          '-vf','trim=start_frame=36:end_frame=61,setpts=PTS-STARTPTS,extractplanes=y','-pix_fmt','gray','-f','rawvideo','-']
    a=sp.check_output(proc)
    assert len(a)==25*1600*800
    result={}
    for f in range(36,61):
        x,y,s=centre(rays,f)
        def mean(c,r,hw,hh):
            values=0
            for j in range(r-hh,r+hh):
                k=((f-36)*800+j)*1600+c
                values+=sum(a[k-hw:k+hw])
            return (values/(4*hw*hh)-16)/219
        result[f]=dict(sun=mean(x,y,16,35),ridge=mean(x,y+108,24,8),stile=mean(s,y,20,150))
    return result
metrics={}
for version,folder in [('original',old),('revision',new)]:
    readings={n:read_luma(folder,n) for n in ('Early','Late')}
    change=[abs(readings['Early'][f]['stile']-readings['Late'][f]['stile']) for f in range(36,61)]
    metrics[version]=dict(values=readings,max_stile_delta=max(change),stile_peak=36+change.index(max(change)),
        clips={n:hashlib.sha256((folder/(n+'.mp4')).read_bytes()).hexdigest() for n in readings})
    print(version,[(f,round(readings[n][f][region],5),round(readings[n][f]['sun'],5))
          for n,f,region in frames],max(change))
(out/'comparison.json').write_text(json.dumps(metrics,indent=2), encoding="utf-8")
im=Image.new('RGB',(1820,936),'#0c171c')
pen=ImageDraw.Draw(im)
def label(x,y,title,n=23,col='#c7d4d9'):
    pen.text((x,y),title,col,font=sheet_font('/System/Library/Fonts/STHeiti Medium.ttc',n))
label(45,29,'隙光    /    保留日轮上的光，收住山坳和木棂的反光',35,'#f5e0bb')
label(45,98,'原片 1:1 局部     ·     MP4 解码画面     ·     下方数字为指定区域的归一化亮度 Y′',23)
for i,(n,f,region) in enumerate(frames):
    x,yy,post=centre(json.loads((new/(n+'.json')).read_text(encoding="utf-8"))['rays'],f)
    left=(x if region=='ridge' else round((x+post)/2))-200
    xx=154+i*414
    label(xx,157,n+'   F'+str(f)+'    '+('山坳' if region=='ridge' else '木棂'),23,'#edba81')
    for row,(v,folder) in enumerate([('original',old),('revision',new)]):
        y=205+row*360
        if i==0:label(40,y+125,['初版','精修'][row],26)
        vf=f'trim=start_frame={f}:end_frame={f+1},setpts=PTS-STARTPTS,scale=in_color_matrix=bt709:out_range=full,format=rgb24,crop=400:298:{left}:{yy-145}'
        rgb=sp.check_output([find_tool('ffmpeg'),'-v','error','-i',folder/(n+'.mp4'),'-an','-vf',vf,
                                   '-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-'])
        im.paste(Image.frombytes('RGB',(400,298),rgb),(xx,y))
        data=metrics[v]['values'][n][f]
        label(xx,y+309,'%.4f'%data[region],21)
im.save(out/'comparison.jpg',quality=97,subsampling=0)
