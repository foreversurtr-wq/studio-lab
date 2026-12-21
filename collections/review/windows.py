"""R09/P07. Minimal read and write ranges for a finite temporal filter.

All ranges are [start, end) within one continuous shot. A frame at i
can use source frames [i-history, i+future] inclusive. A cut resets state.
"""
from typing import NamedTuple
import subprocess
import os


class Window(NamedTuple):
    read: tuple
    replace: tuple


def revision(shot, changed, history=0, future=0):
    start, end = shot
    a, b = changed
    if any(type(x) != int for x in (start, end, a, b, history, future)):
        raise ValueError("Expected integer frame boundaries")
    if not 0 <= start <= a < b <= end or min(history, future) < 0:
        raise ValueError("Check the shot, changed interval and filter radius")
    left, right = max(a-future, start), min(b+history, end)
    return Window((max(left-history, start), min(right+future, end)), (left, right))


def tmix_raw(frames, count):
    """Run the actual 16x16 FFmpeg impulse exercise, one gray value per frame."""
    data = b''.join(bytes([v])*256 for v in frames)
    if not data or count < 1:
        raise ValueError('Expected non-empty frames and a positive window size')
    result = subprocess.check_output([
        os.environ.get('FFMPEG_BIN', 'ffmpeg'), '-v','error','-nostdin',
        '-f','rawvideo','-pix_fmt','gray','-video_size','16x16','-framerate','24',
        '-i','pipe:0','-vf',f'tmix=frames={count}','-pix_fmt','gray','-f','rawvideo','pipe:1'
    ],input=data)
    if len(result) % 256:
        raise ValueError('Partial frame')
    return result[::256]


def average(frames, count):
    """Hold the first frame at a cut, with one output frame per input frame."""
    if not frames or count < 1:
        raise ValueError('Expected non-empty frames and a positive window size')
    # 4.4 drops the leading short windows. 9.1 returns padded windows.
    # Supply the history explicitly, then retain only complete windows.
    padded = [frames[0]]*(count-1) + list(frames)
    result = tmix_raw(padded,count)
    if len(result) not in (len(padded),len(frames)):
        raise ValueError('Unexpected temporal filter output size')
    return result[-len(frames):]


if __name__ == '__main__':
    frame = [0] * 120
    frame[60] = 250
    read, replace = revision((0,120), (60,61), history=4)
    s, t = read
    a, b = replace
    print('Native FFmpeg output frames before edge handling:',len(tmix_raw(frame,5)))
    full = average(frame,5)[a:b]
    cold = average(frame[a:b],5)
    warm = average(frame[s:t],5)[a-s:b-s]
    print(f'Read [{s},{t}), replace [{a},{b})')
    print('Full, cold start, with history:', list(full),list(cold),list(warm))
    if full != warm:
        raise RuntimeError('Local edit differs from full filter pass')
