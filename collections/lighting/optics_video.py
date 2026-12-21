"""Shared H.264 proof path. RGB display values in, decoded Rec.709 luma out."""
from pathlib import Path
import hashlib
import json
import sys
import subprocess as sp

import numpy as np


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime import find_tool as program


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def display(rgb, processor, exposure=0.):
    """The first range limit in the pipeline is applied after OCIO, for delivery."""
    x = np.ascontiguousarray(rgb*np.float32(2.**exposure))
    processor.applyRGB(x)
    if not np.isfinite(x).all():
        raise ValueError('Nonfinite output from display transform')
    return np.rint(x.clip(0., 1.)*65535).astype('<u2')


class Encoder:
    def __init__(self, path, size, fps=24):
        w, h = size
        if w % 2 or h % 2:
            raise ValueError('4:2:0 requires an even gate')
        self.shape = (h, w, 3)
        self.cmd = [program('ffmpeg'), '-v', 'error', '-nostdin', '-n',
                    '-f', 'rawvideo', '-pixel_format', 'rgb48le', '-video_size', f'{w}x{h}',
                    '-framerate', str(fps), '-i', 'pipe:0', '-an', '-map_metadata', '-1',
                    '-vf', 'scale=in_range=full:out_range=tv:out_color_matrix=bt709:'
                           'flags=lanczos+accurate_rnd+full_chroma_int,format=yuv420p,setsar=1',
                    '-c:v', 'libx264', '-threads', '3', '-preset', 'medium', '-crf', '12',
                    '-color_range', 'tv', '-colorspace', 'bt709', '-color_primaries', 'bt709',
                    '-color_trc', 'iec61966-2-1', '-movflags', '+faststart', str(path)]

    def __enter__(self):
        self.proc = sp.Popen(self.cmd, stdin=sp.PIPE)
        return self

    def put(self, x):
        if x.shape != self.shape or x.dtype != np.dtype('<u2'):
            raise ValueError('Expected display RGB16 at output dimensions')
        self.proc.stdin.write(x.tobytes())

    def __exit__(self, kind, value, tb):
        try:
            self.proc.stdin.close()
        finally:
            status = self.proc.wait()
        if status and kind is None:
            raise RuntimeError('FFmpeg exited with status '+str(status))


def decode(path, size, count, fps=24):
    """Yield the encoded Y plane in 0..255-equivalent units without RGB conversion."""
    w, h = size
    stream = json.loads(sp.check_output([program('ffprobe'), '-v', 'error', '-show_streams',
                                        '-select_streams', 'v:0', '-of', 'json', str(path)]))['streams'][0]
    if (stream['width'], stream['height'], stream['pix_fmt'], stream['avg_frame_rate'],
        stream['color_range'], stream['color_space']) != (w,h,'yuv420p',f'{fps}/1','tv','bt709'):
        raise ValueError('Unexpected H.264 format')
    cmd = [program('ffmpeg'), '-v', 'error', '-xerror', '-i', str(path),
           '-vf', 'extractplanes=y', '-pix_fmt', 'gray', '-f', 'rawvideo', '-']
    with sp.Popen(cmd, stdout=sp.PIPE) as p:
        for _ in range(count):
            b = p.stdout.read(w*h)
            if len(b) != w*h:
                raise ValueError('Truncated video')
            yield (np.frombuffer(b, np.uint8).reshape(h,w).astype(np.float32)-16.)*(255./219.)
        if p.stdout.read(1) or p.wait():
            raise ValueError('Unexpected extra frames or decode failure')


def luma(rgb):
    return rgb @ np.array([.2126, .7152, .0722], np.float32) / 257.


def detail(y, wire, black):
    """Projected 2 px vertical wire vs adjacent wood. No global contrast normalization."""
    x, v = map(round, wire)
    u, b = map(round, black)
    h, w = y.shape
    if not (11 <= x <= w-11 and 15 <= v <= h-15 and 7 <= u <= w-7 and 7 <= b <= h-7):
        raise ValueError('Meter outside frame')
    profile = y[v-14:v+14,x-10:x+10].mean(axis=0, dtype=np.float64)
    peak = max(.5*(profile[i]+profile[i+1]) for i in range(7,12))
    base = .5*(profile[:5].mean()+profile[-5:].mean())
    dark = y[b-6:b+6,u-6:u+6].mean(dtype=np.float64)
    return dict(contrast=float(peak-base), wire=float(peak), surround=float(base), black=float(dark))
