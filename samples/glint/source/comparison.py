"""Actual movie frame pairs and same-centre crop enlargements. No synthetic overlays on samples."""
import json,sys
from pathlib import Path
from PIL import Image,ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'collections'))
from runtime import sheet_font
root=Path(sys.argv[1])
m=json.loads((root/'metrics.json').read_text(encoding="utf-8"))
shot,b=m['shot'],m['benchmark']
plate=Image.new('RGB',(1760,1468),'#11191d')
d=ImageDraw.Draw(plate)
gold='#edba76'
def text(x,y,msg,sz=22,col='#edece7'):
    d.text((x,y),msg,font=sheet_font('/System/Library/Fonts/STHeiti Medium.ttc',sz),fill=col)
text(50,31,'云 雷    /    青铜微纹',43)
text(1258,53,'STUDIO LAB      •      G05   +   P05',22,gold)
def get(k,f):
    with Image.open(root/k/f'{f:04}.png') as im:return im.convert('RGB')
for j,(key,title) in enumerate([('Raw','原始微纹'),('Filtered','斜率矩过滤')]):
    x=50+842*j
    text(x,116,f'{title}     /     F24',24,gold)
    plate.paste(get(key,24).resize((818,460),Image.Resampling.LANCZOS),(x,159))
    for i,f in enumerate((4,18,28,45)):
        u,v=[round(t) for t in shot['track'][f]['xy']]
        crop=get(key,f).crop((u-76,v-43,u+76,v+43))
        xx=50+416*i
        if not j:text(xx,659,f"F{f:02}    /    {shot['track'][f]['um_per_px']:.0f} μm/px",20)
        plate.paste(crop.resize((400,226),Image.Resampling.NEAREST),(xx,703+j*236))
text(50,1196,'局部放大     上排原始微纹      下排斜率矩过滤      同帧同位置   152 × 86 px',21)
d.line((50,1250,1710,1250),fill='#3c5355')
pct=shot['rms_reduction']
text(50,1283,'镜背跟踪区   /   帧间高频 RMS 降幅     '+(f'{pct:+.1%}' if pct is not None else '—'),26,gold)
text(942,1283,f"独立试片   /   线性相对 RMS 降幅     {b['relative_reduction']:+.1%}",26,gold)
for j,(k,name) in enumerate([('Raw','原始微纹'),('Naive','等方粗糙度'),('Filtered','斜率矩过滤')]):
    q=b['methods'][k]
    direction=f"角差 {q['angle_error_deg']:.1f}°" if q['direction_resolved'] else "近圆斑"
    text(50+j*552,1363,f"{name}     主轴比 {q['axis_ratio']:.2f}     {direction}",21)
plate.save(root/'comparison.jpg',quality=96,subsampling=0)
