"""Project a point in camera space. Pinhole, square pixels, no lens shift, camera faces -Z."""
import argparse
from math import isfinite


def project(point=(.5,.25,-2), size=(1920,1080), lens=36, sensor=(36,24), fit='horizontal'):
    x,y,z = point
    w,h = size
    sw,sh = sensor
    if not all(map(isfinite, (*point,w,h,sw,sh,lens))) or min(w,h,sw,sh,lens,-z)<=0:
        raise ValueError('Expected positive dimensions, focal length and depth in front of camera')
    if fit not in ('horizontal','vertical'):
        raise ValueError('Choose horizontal or vertical fit')
    scale = lens * (w/sw if fit=='horizontal' else h/sh) / -z
    return w/2 + x*scale, h/2 - y*scale


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--point',type=float,nargs=3,default=(.5,.25,-2))
    p.add_argument('--size',type=int,nargs=2,default=(1920,1080))
    p.add_argument('--lens',type=float,default=36)
    p.add_argument('--sensor',type=float,nargs=2,default=(36,24))
    args=vars(p.parse_args())
    for fit in ('horizontal','vertical'):
        print(fit,*project(**args,fit=fit))
