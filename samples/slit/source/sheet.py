"""Review sheets. Source PNGs and raw light-group thumbnails only, never fed back to the film."""
import sys,numpy as np,csv
from pathlib import Path
from PIL import Image,ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'collections'))
from runtime import sheet_font
root=Path(sys.argv[1])
colors=['#ffc687','#89d0da']
bg='#10181e'
def text(x,y,words,size=24,color='#e8dfc9'):
    font=sheet_font('/System/Library/Fonts/STHeiti Medium.ttc',size)
    pen.text((x,y),words,fill=color,font=font)
im=Image.new('RGB',(1990,1340),bg)
pen=ImageDraw.Draw(im)
text(41,34,'隙光      /      同一扇窗，两次掠光',41)
text(1170,48,'24 fps      •      76 mm      •      4 秒      •      F00 – F95',25)
for i,f in enumerate([36,48,60]):
    x=44+i*638
    text(x,120,['F36    早到','F48    木棂经过','F60    晚到'][i],26,colors[0])
    for j,name in enumerate(['Early','Late']):
        y=170+j*376
        text(x,y+322,f'{name}    /    {f/24:.2f} s',21,colors[j])
        img=Image.open(root/'png'/name/f'{f:04}.png')
        im.paste(img.resize((624,312),Image.Resampling.LANCZOS),(x,y))
text(44,938,'日轮中心随镜头跟踪的 32 × 70 像素区域     /     显示编码亮度均值',24)
with (root/'sun.csv').open(encoding='utf-8', newline='') as f:
    rows=list(csv.DictReader(f))
for k in [0,.5,1]:
    y=1251-int(k*228)
    pen.line([(104,y),(1923,y)],'#2c3f48')
    text(43,y-13,'%g'%k,21)
for f in [0,12,24,36,48,60,72,84,95]:
    x=104+f/95*1819
    pen.line([(x,1023),(x,1251)],'#2c3f48' if f!=48 else '#927e69')
    text(x-18,1270,'F%02d'%f,20)
for i,name in enumerate(['Early','Late']):
    pts=[(104+f/95*1819,1251-float(r[name])*228) for f,r in enumerate(rows)]
    pen.line(pts,colors[i],width=5-i*2)
im.save(root/'contact.jpg',quality=96,subsampling=0)
p=np.load(root/'groups.npz')
im=Image.new('RGB',(1770,1330),bg)
pen=ImageDraw.Draw(im)
text(41,41,'隙光      /      四组灯的原始贡献',38)
text(41,110,'线性 EXR 缩图，统一显示映射。下排右图只显示铜饰区域内木材反弹差值的正分量，放大 75 倍。',22)
for i,k in enumerate(['Full','Glint','Lattice','Courtyard']):
    text(50+i*420,182,k,24,colors[0])
    for j,key in enumerate(['Early-0036','Early-0048','Late-0060']):
        y=230+j*257
        x=50+i*420
        im.paste(Image.fromarray(p[key+'-'+k]),(x,y))
        if i==0:text(x,y+210,key,20)
for i,k in enumerate(['Early-0048-Inlay','Early-0048-Full','Early-0048-black-Full','heat']):
    im.paste(Image.fromarray(p[k]),(50+i*420,1070))
    text(50+i*420,1020,['Inlay    F48','木格栅','吸光材质对照','间接光差值   ×75'][i],22,colors[0])
im.save(root/'lightgroups.jpg',quality=96,subsampling=0)
