"""Contact print of actual measured channels, one display transform for all cells."""
import json,sys
from pathlib import Path
from PIL import Image,ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime import sheet_font
w=Path(sys.argv[1])
r=json.loads((w/'results.json').read_text(encoding="utf-8"))
bg='#10181c'
warm='#edbc77'
dim='#a3b9bc'
white='#f4f0e8'
im=Image.new('RGB',(1680,1656),bg)
d=ImageDraw.Draw(im)
def label(x,y,txt,size=22,c=white):
    d.text((x,y),txt,font=sheet_font('/System/Library/Fonts/STHeiti Medium.ttc',size),fill=c)
label(48,35,'穿廊     /     雾与遮挡',43)
label(1130,51,'STUDIO LAB       G08   G09   G16      /      02',21,warm)
label(50,112,'01    正视标定后，贴片何时失效？',27,warm)
label(950,118,'上排  体积直射     下排  透明片     数值为线性 Y 总量偏差',20,dim)
for col,(k,name) in enumerate(zip(['front','near','cut','side'],['正视标定','近柱挡住视线','移门切入光路','侧移 1.30 m'])):
    x=48+col*400
    for j,t in enumerate((k,k+'Card')):
        im.paste(Image.open(w/(t+'.png')).resize((384,216),Image.Resampling.LANCZOS),(x,168+222*j))
    label(x,624,name,22)
    label(x+273,624,f"{r['cards'][k]['delta']:+.1%}",23,warm)
label(48,707,'02    近柱黑位',27,warm)
label(1135,710,'相机 y = −6 m     /     数值为柱内体积直射 Y',20,dim)
for col,(k,name) in enumerate(zip(['dry','uniform','zone','sphere'],['干净底图','全程均匀雾','世界分区','相机球形清场'])):
    x=48+400*col
    im.paste(Image.open(w/(k+'.png')).resize((384,216),Image.Resampling.LANCZOS),(x,762))
    label(x,994,name,22)
    label(x+248,994,f"{r['dolly']['dolly-'+k+'-0']['vol']:.6f}",22,warm)
label(48,1084,'03    同采样下的偏差和耗时',27,warm)
label(860,1084,'04    RGB 吸收    /    中性与有色',27,warm)
for j,(name,x) in enumerate(zip(['积分方式','秒 / 帧','能量偏差','分块误差'],[50,343,494,664])):
    label(x,1151,name,19,dim)
pairs=[z for z in r['pairs'] if z['g']==.65 and z['bounces']==0 and not z['budget']]
for i,(z,n) in enumerate(zip(pairs,['Null scattering','Biased   × 0.25','Biased   × 1','Biased   × 4'])):
    yy=1204+i*65
    d.line((48,yy-15,788,yy-15),fill='#324048')
    for x,value in zip([50,343,494,664],[n,f"{z['wall']:.2f}",f"{z['bias']:+.2%}",f"{z['err8']:.2%}"]):
        label(x,yy,value,22,warm if i==3 else white)
for i,k in enumerate(['neutral','tinted']):
    im.paste(Image.open(w/(k+'.png')).resize((376,212),Image.Resampling.LANCZOS),(860+i*389,1150))
for i,txt in enumerate(['近柱','远柱']):
    a,b=[r['colour'][k][i] for k in ['neutral','tinted']]
    label(860,1388+i*41,txt+'     '+ '       '.join(f'{k}   {v/u-1:+.2%}' for k,u,v in zip('RGB',a,b)),22)
d.line((48,1500,1632,1500),fill='#435056',width=2)
label(48,1533,'Cycles GPU    /    640 × 360    /    24 spp 双种子均值    /    g = 0.65    /    单散射    /    参考为 256 spp Null    /    分块误差按 8 × 8 相对 L2',20,dim)
label(48,1580,'图像统一 AgX +2 EV，保留原始噪声。计时包含写盘。亮度从原始线性 EXR 计算，透明片只比较光束层。',20,dim)
im.save(w/'bench.jpg',quality=94,subsampling=0)
