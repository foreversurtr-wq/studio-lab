"""Display-referred contact prints. Production and diagnostic frames kept separate."""
from PIL import Image,ImageDraw
from evidence import *
import sys

sys.path.insert(0, str(LAB / 'collections'))
from runtime import sheet_font
w=Path(sys.argv[1])
def label(d,x,y,t,size,c='#efece4'):
    d.text((x,y),t,font=sheet_font('/System/Library/Fonts/STHeiti Medium.ttc',size),fill=c)
def frame(name,tag):
    return Image.open(w/'png'/name/(tag+'.png')).convert('RGB').resize((800,400),Image.Resampling.LANCZOS)
def sheet(pairs,path,title,legend):
    im=Image.new('RGB',(1704,152+457*len(pairs)),'#11191e')
    d=ImageDraw.Draw(im)
    label(d,44,30,'穿 廊    /    '+title,42)
    label(d,1206,48,'STUDIO LAB      •      G08   +   G09',23,'#f2ba71')
    label(d,46,97,legend,22,'#aec4ca')
    for j,pair in enumerate(pairs):
        for i,(name,k,note) in enumerate(pair):
            y=148+j*457
            x=44+816*i
            im.paste(frame(name,k),(x,y))
            label(d,x,y+409,'F'+str(int(k[:4])).zfill(2)+'     '+note,22)
    im.save(w/path,quality=95,subsampling=0)
sheet([[('Stratified',f'{f:04}',note),('Beam',f'{f:04}','体积直射  +0.8 EV')] for f,note in
       zip(HERO,['初见窗光','近柱过镜','移门切光','光源出画后'])],
       'contact.jpg','同一底片的两次曝光','左侧为原始分层雾，右侧只调空气中的直射光。灯笼、地面光斑与铜件反射共用同一表面层。')
sheet([[('Stratified','0040','世界分层'),('Controls','0040-uniform','全程均匀雾')],
       [('Controls','0040-off','关闭窗外主光'),('Controls','0040-repeat','保留主光，独立种子')],
       [('Stratified','0067','移门位于入射光路'),('Controls','0067-open','移除门板与门框饰件')]],
      'controls.jpg','物理对照','同一机位和显示变换。近柱前方没有直射窗光，均匀雾的亮度变化还包括消光。')
