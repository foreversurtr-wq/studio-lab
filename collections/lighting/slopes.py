"""G05. Compute slope moments from a linear height map in object space.

Each tile reports (E[x], E[y], E[xx], E[xy], E[yy]) for the two slopes x,y
and a principal RMS pair and angle. Anisotropy here describes *slope* spread;
a renderer needs its own tangent convention, BRDF and footprint integration.
"""
from pathlib import Path
import argparse
import numpy as np


def moments(height, tile=8, pitch=(1.,1.)):
    h = np.asarray(height, dtype='float64')
    if h.ndim != 2 or min(h.shape) < 2 or min(pitch) <= 0 or tile < 1 or not np.isfinite(h).all():
        raise ValueError('Expected finite 2D height map, positive tile and pixel pitch')
    dy, dx = np.gradient(h, pitch[1],pitch[0])
    src = np.stack([dx,dy,dx*dx,dx*dy,dy*dy], axis=-1)
    # Partial tiles get their true area; no zero padding or wrap at the rim.
    ys = np.arange(0,h.shape[0],tile)
    xs = np.arange(0,h.shape[1],tile)
    areas = np.outer(np.minimum(tile,len(h)-ys),np.minimum(tile,h.shape[1]-xs))
    data = np.add.reduceat(np.add.reduceat(src,ys,axis=0),xs,axis=1)/areas[...,None]
    return data, areas


def distribution(data):
    x,y,xx,xy,yy = np.moveaxis(data,-1,0)
    a,b,d = xx-x*x,xy-x*y,yy-y*y
    delta = np.hypot(a-d,2*b)
    major = np.sqrt(np.maximum(0.,(a+d+delta)*.5))
    minor = np.sqrt(np.maximum(0.,(a+d-delta)*.5))
    angle = np.where(delta > 1.e-12, .5*np.arctan2(2*b,a-d), 0.)
    return major,minor,angle


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('height', type=Path, nargs='?', help='2D linear heights, .npy')
    p.add_argument('--tile', type=int, default=8)
    p.add_argument('--pitch', nargs=2, type=float, default=(1.,1.))
    p.add_argument('--out', type=Path, help='new .npz with moments and principal spread')
    args = p.parse_args()
    y,x = np.mgrid[:64,:64]
    h = np.load(args.height, allow_pickle=False) if args.height else np.cos(x*np.pi/2)*.2
    data, areas = moments(h,args.tile,args.pitch)
    major,minor,angle = distribution(data)
    i,j = (s//2 for s in major.shape)
    print('tiles',major.shape,'central slope',data[i,j,:2],
          'RMS major/minor',major[i,j],minor[i,j],'direction (rad)',angle[i,j])
    if args.out:
        with args.out.open('xb') as out:
            np.savez_compressed(out,moments=data,area=areas,major=major,minor=minor,angle=angle)
