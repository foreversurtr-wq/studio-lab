"""Draw the decoded, frame-accurate comparison sheet using Pillow."""
import sys
from pathlib import Path
import json
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'collections'))
from runtime import sheet_font


def sheet(root):
    rows=json.loads((root/'metrics.json').read_text(encoding="utf-8"))['frames']
    picks=[(3,'灯芯全露'),(15,'木柱遮住灯芯'),(24,'灯芯重现'),(37,'灯芯完全出画'),(47,'余晕消退')]
    im=Image.new('RGB',(1376,128+len(picks)*412),'#10151a')
    draw=ImageDraw.Draw(im)
    def label(x,y,t,n,c='#e4e4dc'):
        face=sheet_font('/System/Library/Fonts/STHeiti Medium.ttc',n)
        draw.text((x,y),t,font=face,fill=c)
    label(38,19,'照 梅    /    窗 前 灯 火',33)
    label(963,25,'STUDIO LAB      G06   +   G07',19,'#c6aa79')
    label(39,75,'01     无晕基准',21)
    label(696,75,'02     乳剂散射、红晕与鬼影',21)
    for i,(f,txt) in enumerate(picks):
        row=rows[f]
        y=112+i*412
        for j,name in enumerate(['Clean','Optics']):
            with Image.open(root/'keys'/f'{name}-{f:02}.png') as plate:
                im.paste(plate.convert('RGB').resize((640,360),Image.Resampling.LANCZOS),(39+658*j,y))
        label(39,y+369,f'F{f:02}     {txt}     /     {f/24:.2f} s',18)
        label(696,y+369,f"柱外可见    {row['visible']:.0%}       灯心 x    {row['center'][0]:.0f} px       鬼影响应    {row['response']:.3f}",18,'#c6aa79')
    im.save(root/'comparison.jpg',quality=95,subsampling=0)


if __name__=='__main__':
    sheet(Path(sys.argv[1]))
