"""Local review sheets. Uses Pillow. No scene inputs are changed."""
from pathlib import Path
from PIL import Image, ImageDraw
from functools import lru_cache
import sys, csv, json, math

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'collections'))
from runtime import sheet_font, find_tool


w = Path(sys.argv[1])
track = json.loads((w/'retime/trajectory.json').read_text(encoding="utf-8"))
hit = track['hit']
bg, text, grey, grid = '#09161c','#e6ebea','#99adb5','#29404a'
colors = dict(A='#ffd28a', B='#62d3cb', C='#fa896c')
files = dict(zh='STHeiti Medium.ttc', num='SFNSMono.ttf')
@lru_cache(None)
def font(size, face):
    return sheet_font('/System/Library/Fonts/'+files[face],size)
def put(x,y,s,size=24,color=text,face='zh',anchor='la'):
    draw.text((x,y),s,font=font(size,face),fill=color,anchor=anchor)
def header(title,right):
    put(68,42,title,42)
    put(im.width-65,55,right,22,grey,'num','ra')
    draw.line((68,120,im.width-65,120),grid,2)

im=Image.new('RGB',(2292,2090),bg)
draw=ImageDraw.Draw(im)
header('荷灯    /    掠光经过铜瓣','STUDIO LAB     01 A     /     24 FPS     /     F040 — F071')
for j,(version,label) in enumerate(zip('ABC',['基准','掠光增亮一档',f'掠光延至 F{hit}'])):
    x=122+j*721
    put(x,146,version,35,colors[version],'num')
    put(x+56,147,label,30)
    for k,f in enumerate([46,51,hit,63]):
        y=211+k*451
        if not j:
            put(22,y+3,f'F{f:02}',27,grey,'num')
        with Image.open(w/version/f'{f:04}.png') as source:
            im.paste(source.resize((700,350),Image.Resampling.LANCZOS),(x,y))
            u,v = track['samples'][str(f)]['uv']['anchor']
            cx,cy = round(1600*u),round(800*v)
            detail=source.crop((cx-175,cy-20,cx+175,cy+20))
            im.paste(detail.resize((700,80),Image.Resampling.LANCZOS),(x,y+354))
put(122,2028,'每格下沿为跟踪镶珠的局部放大。三版沿用同一摄影机、曝光与显示变换。',24,grey)
im.save(w/'comparison.png')

data={v:{} for v in 'ABC'}
for row in csv.DictReader((w/'curves.csv').open(encoding='utf-8', newline='')):
    data[row['take']][int(row['frame'])] = {k:float(z) for k,z in row.items() if k!='take'}
im=Image.new('RGB',(2240,1840),bg)
draw=ImageDraw.Draw(im)
header('荷灯    /    高光位置与亮度','G01  +  G03      /      1600 × 800     /     24 FPS')
for i,(version,label) in enumerate(zip('ABC',['A   基准','B   Blade +1 EV','C   延迟 '+str(track['delay'])+' 帧'])):
    x=70+i*355
    draw.line((x,171,x+56,171),colors[version],5)
    put(x+72,155,label,27)
put(2168,155,f'竖线标出几何目标帧 F51 和 F{hit}     ·     横轴为原工程帧号',24,grey,anchor='ra')

def plot(index,title,key,versions,lo,hi,decimals):
    x=68+index%2*1091
    y=234+index//2*506
    put(x,y,title,30)
    left,right,top,bottom=x+92,x+1002,y+76,y+416
    X=lambda f:left+(f-40)*(right-left)/31
    Y=lambda v:bottom-(v-lo)*(bottom-top)/(hi-lo)
    for i in range(5):
        v=lo+(hi-lo)*i/4
        draw.line((left,Y(v),right,Y(v)),grid if v else '#51676d',2)
        put(left-17,Y(v),f'{v:.{decimals}f}',20,grey,'num','rm')
    for f in (40,46,51,56,hit,66,71):
        put(X(f),bottom+18,str(f),21,grey,'num','ma')
    for f,c in [(51,'A'),(hit,'C')]:
        for yy in range(top,bottom,13):
            draw.line((X(f),yy,X(f),yy+5),colors[c],2)
    for variant in versions:
        pts=[(X(f),Y(data[variant][f][key])) for f in range(40,72)]
        if not all(top-1<=v<=bottom+1 for u,v in pts):
            raise ValueError((title,variant,min(pts,key=lambda p:p[1]),max(pts,key=lambda p:p[1])))
        draw.line(pts,colors[variant],4,joint='curve')
        for u,v in pts:
            draw.ellipse((u-3,v-3,u+3,v+3),colors[variant])

plot(0,'镶珠   /   Blade 亮斑中心横向偏移   ·   px','centroid_dx_px','AC',-2.5,2.5,2)
plot(1,'镶珠   /   流萤 Drift 的线性亮度','anchor_drift','AC',0,1.6,1)
plot(2,'镶珠   /   Blade 线性亮度','anchor_blade','BAC',0,2,1)
plot(3,'镶珠   /   合成前总线性亮度','anchor_total','BAC',0,3.6,1)
plot(4,'铜瓣   /   Blade 线性亮度','petal_blade','BAC',0,.04,2)
plot(5,'镶珠   /   播放文件解码后的亮度 Y′','anchor_display_Yprime','BAC',0,1,2)
put(70,1762,'逐帧原值，无时间平滑。亮斑中心取 17 × 15，镶珠亮度取 5 × 5，铜瓣取 31 × 13。上排 B 与 A 重合。',25,grey)
im.save(w/'curves.png')

# Reviewer-only synchronized strip. The three unlabelled source movies are untouched.
import subprocess
cmd = [find_tool('ffmpeg'),'-nostdin','-n','-v','error','-f','rawvideo','-pix_fmt','rgb24','-s','1920x720',
       '-r','24','-i','-','-i',str(w/'A.mp4'),'-map','0:v','-map','1:a','-c:a','copy',
       '-vf','scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p',
       '-c:v','libx264','-crf','12','-color_primaries','bt709','-color_trc','iec61966-2-1',
       '-colorspace','bt709','-color_range','tv','-movflags','+faststart',str(w/'comparison.mp4')]
with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
    for f in range(*track['frame_range']):
        im = Image.new('RGB',(1920,720),bg)
        draw=ImageDraw.Draw(im)
        for j,(t,label) in enumerate(zip('ABC',['基准','掠光增亮一档',f'掠光延至 F{hit}'])):
            x=24+j*632
            put(x,16,t,33,colors[t],'num')
            put(x+46,20,label,26)
            if j==2:
                put(1895,21,f'F{f:03}',26,grey,'num','ra')
            with Image.open(w/t/f'{f:04}.png') as source:
                im.paste(source.resize((608,304),Image.Resampling.LANCZOS),(x,71))
                u,v = track['samples'][str(f)]['uv']['anchor']
                cx,cy = u*1600,v*800
                detail=source.resize((608,256),Image.Resampling.BICUBIC,
                                     box=(cx-76,cy-32,cx+76,cy+32))
                im.paste(detail,(x,387))
        put(24,665,'荷灯    /    上排为完整构图，下排跟踪镶珠并放大至原始像素的四倍。',25,grey)
        put(1896,665,'STUDIO LAB    /    24 FPS',23,grey,'num','ra')
        proc.stdin.write(im.tobytes())
    proc.stdin.close()
    if proc.wait():
        raise RuntimeError('Comparison export failed')
