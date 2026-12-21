"""Count RGB changes beyond a proposed patch. Still images only. Requires FFmpeg."""
import argparse
from pathlib import Path
import subprocess

CD = Path(__file__).resolve().parents[2]/'studies/private/experiments/CD'
CASES = ('material','light','camera','mechanics','lowspp','repeat')
BOX = (36,22,24,40)


def rgb(path):
    """Decode one frame without resizing, auto-rotation or color grading."""
    data = subprocess.check_output(['ffmpeg','-nostdin','-v','error','-noautorotate',
                                    '-i',str(Path(path).resolve(strict=True)),'-map','0:v:0',
                                    '-frames:v','1','-pix_fmt','rgb24','-c:v','ppm',
                                    '-f','image2pipe','-'])
    magic, dims, peak, pixels = data.split(b'\n',3)
    w,h = map(int,dims.split())
    if magic != b'P6' or peak != b'255' or len(pixels)!=w*h*3:
        raise ValueError('Expected one RGB24 image')
    return w,h,pixels


def changes(a,b,box=BOX):
    """Histogram by max absolute channel difference, split inside/outside a half-open box."""
    width,height,p = a
    if b[:2] != a[:2]:
        raise ValueError('Registration requires matching image sizes')
    q = b[2]
    x,y,w,h = box
    if min(x,y)<0 or min(w,h)<1 or x+w>width or y+h>height:
        raise ValueError('The box must lie inside the image')
    total,outside = [0]*256,[0]*256
    for row in range(height):
        i = row*width*3
        for col in range(width):
            d = max(abs(p[i]-q[i]),abs(p[i+1]-q[i+1]),abs(p[i+2]-q[i+2]))
            total[d] += 1
            if not (x<=col<x+w and y<=row<y+h):
                outside[d] += 1
            i += 3
    return total,outside


def above(histograms,threshold):
    if not 0<=threshold<=255:
        raise ValueError('Threshold must be between 0 and 255')
    return [sum(h[threshold+1:]) for h in histograms]


def examples():
    base = rgb(CD/'CYCLES_base.png')
    return {key:changes(base,rgb(CD/f'CYCLES_{key}.png')) for key in CASES}


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images',nargs='*',type=Path)
    parser.add_argument('--box',type=int,nargs=4,metavar=('X','Y','W','H'))
    parser.add_argument('--threshold',type=int,default=4)
    args = parser.parse_args()
    if not args.images and not args.box:
        cases = examples()
    elif len(args.images)==2 and args.box:
        cases = {'custom':changes(rgb(args.images[0]),rgb(args.images[1]),args.box)}
    else:
        parser.error('Use two image paths with --box X Y W H, or omit both for the examples')
    for name,hist in cases.items():
        total,outside = above(hist,args.threshold)
        print(f'{name:12} total={total:>7}  inside={total-outside:>7}  outside={outside:>7}')
