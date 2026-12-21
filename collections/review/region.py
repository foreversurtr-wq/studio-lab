"""P06/D03. Locate differences in a decoded display RGB crop without sparse seeking.

In single-input mode compare adjacent frames. In paired mode enforce equal
presentation timestamps and dimensions. This is a locator, not a quality metric.
"""
from contextlib import contextmanager, ExitStack
from fractions import Fraction
import argparse
import json
import os
import subprocess

import numpy as np


def probe(path):
    cmd = [os.getenv('FFPROBE_BIN', 'ffprobe'), '-v','error','-select_streams','v:0',
           '-show_entries','stream=width,height,time_base:frame=best_effort_timestamp',
           '-of','json',str(path)]
    raw = json.loads(subprocess.check_output(cmd))
    s = raw['streams'][0]
    base = Fraction(s['time_base'])
    pts = [int(f['best_effort_timestamp'])*base for f in raw['frames']]
    if not pts or any(i >= j for i,j in zip(pts,pts[1:])):
        raise ValueError('Need monotonically increasing presentation times')
    return s['width'], s['height'], pts


@contextmanager
def decoded(path, rect):
    x,y,w,h = rect
    ffmpeg = os.getenv('FFMPEG_BIN', 'ffmpeg')
    help_text = subprocess.check_output([ffmpeg, '-hide_banner', '-h', 'full'], stderr=subprocess.STDOUT)
    sync = ['-fps_mode', 'passthrough'] if b'-fps_mode' in help_text else ['-vsync', '0']
    cmd = [ffmpeg, '-v','error','-xerror','-nostdin','-noautorotate',
           '-i',str(path),'-map','0:v:0','-vf',f'format=rgb24,crop={w}:{h}:{x}:{y}',
           *sync,'-f','rawvideo','pipe:1']
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        try:
            yield proc.stdout
        finally:
            proc.stdout.close()
            if proc.wait():
                raise RuntimeError('FFmpeg decode failed')


def compare(media, reference=None, crop=None):
    width,height,pts = probe(media)
    if reference and probe(reference) != (width,height,pts):
        raise ValueError('First align dimensions and absolute video timestamps')
    rect = crop or (0,0,width,height)
    x,y,w,h = rect
    if min(x,y)<0 or min(w,h)<1 or x+w>width or y+h>height:
        raise ValueError('Crop outside source frame')
    size = w*h*3
    prev = None
    with ExitStack() as stack:
        a = stack.enter_context(decoded(media,rect))
        b = stack.enter_context(decoded(reference,rect)) if reference else None
        for i,t in enumerate(pts):
            curr = np.frombuffer(a.read(size),dtype='uint8')
            if b:
                prev = np.frombuffer(b.read(size),dtype='uint8')
            if curr.size != size or (prev is not None and prev.size != size):
                raise EOFError('Missing frame')
            if prev is not None:
                d = np.abs(curr.astype('int16')-prev)
                yield i,t,float(d.mean()),int(d.max())
            prev = curr
        if a.read(1) or (b and b.read(1)):
            raise ValueError('Unexpected extra frame')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('video')
    p.add_argument('--reference')
    p.add_argument('--crop', type=int, nargs=4, metavar=('X','Y','W','H'))
    p.add_argument('--top', type=int, default=8)
    args = p.parse_args()
    rows = sorted(compare(args.video,args.reference,args.crop),key=lambda row:-row[2])
    print('frame,pts_seconds,mean_abs_rgb,max_abs_channel')
    for i,t,mae,peak in rows[:args.top]:
        print(f'{i},{float(t):.9f},{mae:.5f},{peak}')
