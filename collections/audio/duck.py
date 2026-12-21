"""R10. Print an isolated ducked mono or stereo bed, keeping a mono sidechain.
The key never reaches the output mix. Supply aligned PCM with identical origins.
"""
from pathlib import Path
import argparse
import os
import subprocess

import numpy as np
import soundfile as sf


def duck(bed, control, rate, threshold=.125, ratio=4, attack=20, release=240):
    bed = np.asarray(bed, dtype='float32')
    key = np.asarray(control, dtype='float32').reshape(-1)
    if bed.ndim == 1:
        bed = bed[:, None]
    if not len(key) or bed.shape not in [(len(key), 1), (len(key), 2)] or rate <= 0:
        raise ValueError('Expected aligned mono/stereo bed and one mono control')
    packed = np.column_stack((bed, key)).astype('<f4')
    if not np.isfinite(packed).all():
        raise ValueError("Nonfinite input")
    channels = bed.shape[1]
    source = 'mono|c0=c0' if channels == 1 else 'stereo|c0=c0|c1=c1'
    graph = (f'[0:a]asplit=2[b][c];[b]pan={source}[bed];[c]pan=mono|c0=c{channels}[key];'
             f'[bed][key]sidechaincompress=threshold={float(threshold)}:ratio={float(ratio)}:'
             f'attack={float(attack)}:release={float(release)}:knee=1:detection=peak[print]')
    cmd = [os.getenv('FFMPEG_BIN', 'ffmpeg'), '-v','error','-nostdin',
           '-f','f32le','-ar',str(rate),'-ac',str(channels+1),'-i','pipe:0',
           '-filter_complex',graph,'-map','[print]','-f','f32le','pipe:1']
    data = subprocess.run(cmd, input=packed.tobytes(), stdout=subprocess.PIPE, check=True).stdout
    result = np.frombuffer(data, '<f4').reshape(-1, channels)
    if result.shape != bed.shape or not np.isfinite(result).all():
        raise ValueError("Unexpected output shape or values")
    return result


def example():
    x = .2*np.sin(2*np.pi*1000*np.arange(96000)/48000)
    key = np.zeros_like(x)
    key[48000:57600] = .5
    a = duck(x, key, 48000)[:, 0]
    b = duck(x, key*0, 48000)[:, 0]
    print('gain dB, last active 10 ms', 20*np.log10(np.linalg.norm(a[57120:57600])/np.linalg.norm(b[57120:57600])))
    print('residual peak, RMS', abs(a-b).max(), np.sqrt(np.mean((a-b)**2)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bed', type=Path)
    parser.add_argument('--key', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--threshold', type=float, default=.125)
    parser.add_argument('--ratio', type=float, default=4)
    parser.add_argument('--attack', type=float, default=20)
    parser.add_argument('--release', type=float, default=240)
    args = parser.parse_args()
    if not (args.bed or args.key or args.out):
        example()
    elif not all([args.bed, args.key, args.out]) or args.out.suffix.lower() != '.wav':
        parser.error("Supply --bed, --key and a new --out file ending in .wav")
    else:
        x, sr = sf.read(args.bed, dtype='float32', always_2d=True)
        y, sy = sf.read(args.key, dtype='float32', always_2d=True)
        if y.shape != (len(x), 1) or sr != sy:
            parser.error('Match lengths and rates; --key must be mono')
        z = duck(x, y, sr, args.threshold, args.ratio, args.attack, args.release)
        with args.out.open('xb') as f:
            sf.write(f, z, sr, format='WAV', subtype='FLOAT')
