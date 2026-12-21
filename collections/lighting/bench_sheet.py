"""Technical montages. Run with Blender's Python to read EXR, system Python for Pillow."""
from pathlib import Path
import sys,json
import numpy as np
root=Path(sys.argv[1])
data=root/'data'
if '--read' in sys.argv:
    import OpenImageIO as oi
    plates={}
    for file in [*data.glob('*.exr'),*(root/'supplement').glob('*.exr')]:
        if file.stem=='scratch':
            continue
        image=oi.ImageInput.open(str(file))
        a=image.read_image(oi.FLOAT)[:,:,0]
        image.close()
        plates[file.stem]=a
    np.savez(root/'plates.npz',**plates)
    sys.exit(0)

from PIL import Image,ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime import sheet_font
plates=np.load(root/'plates.npz')
stats=json.loads((root/'results.json').read_text(encoding="utf-8"))
ink='#efe8d9'
muted='#adbdc8'
gold='#f0b474'
bg='#0b1319'
def label(x,y,txt,n=23,col=ink):
    pen.text((x,y),txt,col,font=sheet_font('/System/Library/Fonts/STHeiti Medium.ttc',n))
def card(m,z,a,yaw=0,shape=False):
    key=f'{z}-{a}-fixed-231-0-0-0'
    tag=f'{m}-{key}'
    if yaw:tag=f'{m}-{z}-{a}-yaw-231-0-0-25'
    if shape:tag=f'{m}-{z}-{a}-shape-231-0-0-0'
    t=np.clip(plates[tag]/plates['open-'+key],0,1)
    rgb=(np.array([10,17,22])+(np.array([245,230,203])-[10,17,22])*t[:,:,None])
    return Image.fromarray(rgb.round().astype('uint8')).resize((320,200),Image.Resampling.LANCZOS)

im=Image.new('RGB',(1670,1738),bg)
pen=ImageDraw.Draw(im)
label(44,35,'隙光     /     六种控光方式的实际投影',39)
label(44,99,'G02     •     100 W      /      64 spp      /      除以同机位无遮挡照度      /      线性比例      /      右侧 10–90% 边缘过渡',23,muted)
for j,title in enumerate(['1.2 m     正视','1.2 m     偏轴 28°','2.4 m     正视','2.4 m     偏轴 28°']):
    label(316+j*331,158,title,23,gold)
methods=['analytic','physical','thin','wood','gobo','link']
names=['解析遮扉','物理遮扉','薄挡板    1 mm','厚木格栅    36 mm','独立透明图案片','灯光关联']
for i,(method,name) in enumerate(zip(methods,names)):
    y=201+i*214
    label(44,y+44,name,26)
    a,b=stats[method]['optics'].values()
    label(44,y+94,'%.2f  /  %.2f mm'%(a['w1090_normal_mm'],b['w1090_normal_mm']),20,muted)
    label(44,y+132,method.upper(),18,gold)
    for j,(z,v) in enumerate([(120,0),(120,28),(240,0),(240,28)]):
        im.paste(card(method,z,v),(316+j*331,y))
label(44,1540,'补充工况',26)
label(44,1595,'图案与物理偏转',21,muted)
for j,(m,title) in enumerate(zip(['rounded','split','thin','wood'],['非对称羽化','独立双缝图案片','薄挡板转 25°','厚木格栅转 25°'])):
    label(316+j*331,1498,title,21,gold)
    im.paste(card(m,120 if j<2 else 240,0,j>=2,j<2),(316+j*331,1534))
im.save(root/'control.png')

im=Image.new('RGB',(1650,1260),bg)
pen=ImageDraw.Draw(im)
label(51,40,'看边缘如何消失',38)
label(51,106,'相对透光率     /     64 spp     /     正视     /     右侧投影边界向外为正     /     中央 24 行平均',23,muted)
palette=['#e1d0ff','#75dde2','#f9e18d','#ee8954','#bfefb8','#8194aa']
for j,(z,span) in enumerate([(120,40),(240,91)]):
    x0=82+j*805
    label(x0,182,f'{z/100:g} m',29,gold)
    for k in [0,10,50,90,100]:
        y=583-3.18*k
        pen.line([(x0,y),(x0+690,y)],'#34404b')
        label(x0-43,y-10,str(k),17,muted)
    for dx in (-.8,-.4,0,.4,.8):
        label(x0+345*(1+dx)-22,598,'%+d'%round(span*dx),18,muted)
    label(x0+654,598,'mm',18,muted)
    for i in [5,4,0,3,2,1]:
        m=methods[i]
        k=f'{z}-0-fixed-231-0-0-0'
        t=(plates[m+'-'+k][188:212]/plates['open-'+k][188:212].mean(0)).mean(0)
        points=[]
        for x,v in enumerate(t):
            off=(x-319.5)*2-.15*z*10
            if abs(off)<=span:
                points.append((x0+345*(1+off/span),583-318*float(v)))
        pen.line(points,palette[i],width=3 if i!=2 else 7)
label(51,686,'正视边缘宽度  /  mm',24)
label(660,686,'平移误差  /  px',24)
label(952,686,'噪声 RMS  /  %    同功率，双种子',24)
label(51,793,'真实半影    /    同一带宽内比较三种方法',23,gold)
label(51,1016,'硬边诊断    /    带宽内以全亮和全暗区为主，噪声数值不参与半影组效率比较',23,gold)
for n,i in enumerate([1,2,3,0,4,5]):
    m,name=methods[i],names[i]
    y=845+n*47+(81 if n>=3 else 0)
    pen.line([(52,y+10),(88,y+10)],palette[i],width=5)
    label(110,y,name,21)
    rec=stats[m]
    vals=[x['w1090_normal_mm'] for x in rec['optics'].values()]+[rec['shift_rmse_px']]
    vals.extend([100*rec['timing']['fixed-'+k]['noise_mean'] for k in ['0','0.5','2','5']])
    for k,(x,title,val) in enumerate(zip([355,491,664,957,1122,1287,1452],
                            ['1.2 m','2.4 m','RMSE','64 spp','0.5 s','2 s','5 s'],vals)):
        if n==0:label(x,742,title,20,muted)
        label(x,y,('%.2f' if k<2 else '%.4f')%val,22,ink)
im.save(root/'profiles.png')
