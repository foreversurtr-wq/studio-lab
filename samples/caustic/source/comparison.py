"""Compare matched film regions. Numerical values come from linear plates, never the JPEG."""
from pathlib import Path
import json,sys
from PIL import Image,ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'collections'))
from runtime import sheet_font
w=Path(sys.argv[1])
data=json.loads((w/'metrics.json').read_text(encoding="utf-8"))
film,bench=data['film'],data['benchmark']
canvas=Image.new('RGB',(1736,1750),'#101a1c')
draw=ImageDraw.Draw(canvas)
gold='#ecba73'
def label(x,y,msg,size=22,color='#f6f2e6'):
    draw.text((x,y),msg,font=sheet_font('/System/Library/Fonts/STHeiti Medium.ttc',size),fill=color)
def cell(p,xy,wh):
    canvas.paste(p.convert('RGB').resize(wh,Image.Resampling.LANCZOS),xy)
label(48,35,'漱 玉      /      水纹与火彩',44)
label(1265,58,'STUDIO LAB     •     G10   +   G11',22,gold)
for i,(name,note) in enumerate([('NoCaustic','单折射率   /   关闭阴影焦散和宝石落光'),('Caustics','三波段   /   水面 MNEE 与宝石曲面落光')]):
    x=48+832*i
    label(x,123,'F24     '+note,23,gold)
    im=Image.open(w/name/'0024.png')
    cell(im,(x,168),(808,455))
    cell(im.crop((152,191,612,467)),(x,640),(394,236))
    u,v=film['trace'][24]['gem_xy']
    cell(im.crop((u-162,v-68,u+198,v+148)),(x+414,640),(394,236))
label(48,897,'同机位局部     /     左为水底，右为宝石与曲面石托。下排为独立正交基准。',22)
for j,(k,note) in enumerate([('plane-on','平底'),('steps-on','阶梯弧底'),('steps-off','关闭 MNEE'),('mirror-only','只留水面倒影')]):
    x=48+j*416
    label(x,980,note,22,gold)
    cell(Image.open(w/'bench'/(k+'.png')),(x,1025),(392,392))
for i in range(3):
    x=48+294*i
    cell(Image.open(w/'bench'/f'gem-{i}.png'),(x,1451),(272,272))
    label(x+15,1460,str([0,11,23][i])+'°',19)
label(965,1460,'宝石静机位试验',27,gold)
label(965,1524,f"白场 RGB      "+'    '.join(f'{v:.3f}' for v in bench['white_rgb']))
label(965,1579,f"亮度图案变化 RMS      {bench['scintillation_rms']:.4f}")
label(965,1634,f"三角度平均色度     {sum(k['fire'] for k in bench['gem'])/3:.3f}")
label(965,1689,'放大图仅供定位，数值来自线性 EXR。',20,'#adc4c3')
canvas.save(w/'comparison.jpg',quality=95,subsampling=0)
