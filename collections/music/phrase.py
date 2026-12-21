"""R02, R05. A two-phrase tempo map and editable original study, no instrument bank.
Write a standard type-1 MIDI with conductor, motif and response plus cue CSV.
"""
from fractions import Fraction
from pathlib import Path
import argparse
import csv
import struct

PPQ = 480
# Integer tick, microseconds per quarter. Step changes apply at the given tick.
TEMPO = [(0, 625000), (8*PPQ, 500000)]
# quarter-note onset, duration, MIDI note, velocity
VOICES = {
    'Question': [(0, .5, 62, 75), (.5, .5, 64, 58), (4, 1, 62, 67), (5, 1, 64, 46)],
    'Answer': [(8, .5, 62, 76), (8.5, .5, 64, 60), (9, 2, 69, 70),
               (12, .5, 62, 55), (12.5, .5, 64, 45), (13, 3, 69, 40)]
}


def seconds(tick, tempo=TEMPO):
    if not tempo or tempo[0][0] != 0 or tick < 0:
        raise ValueError("Need a tempo at 0 and a nonnegative tick")
    total = 0
    for i, (t, us) in enumerate(tempo):
        if us < 1 or (i and t <= tempo[i-1][0]):
            raise ValueError("Tempos must be positive and ordered")
        if tick <= t:
            break
        stop = min(tick, tempo[i+1][0]) if i+1 < len(tempo) else tick
        total += (stop-t)*us
    return Fraction(total, PPQ*1000000)


def variable(n):
    if not 0 <= n < (1 << 28):
        raise ValueError("MIDI delta time out of range")
    data = [n & 127]
    n >>= 7
    while n:
        data.append((n & 127) | 128)
        n >>= 7
    return bytes(reversed(data))


def track(name, events, end):
    label = name.encode('ascii')
    data = b'\0\xff\x03'+variable(len(label))+label
    tick = 0
    for t, event in sorted(events):
        data += variable(t-tick)+event
        tick = t
    data += variable(end-tick)+b'\xff\x2f\0'
    return b'MTrk'+struct.pack('>I',len(data))+data


def midi(tempo, voices, end):
    clocks = [(t, b'\xff\x51\x03' + us.to_bytes(3,'big')) for t,us in tempo]
    clocks.append((0,b'\xff\x58\x04\x04\x02\x18\x08'))
    tracks = [track('Conductor', clocks, end)]
    for ch, (label, notes) in enumerate(voices.items()):
        if ch >= 16:
            raise ValueError("Too many channels")
        events = []
        for start, length, pitch, velocity in notes:
            t = round(start*PPQ)
            duration = round(length*PPQ)
            if duration <= 0 or not 0 <= pitch <= 127 or not 1 <= velocity <= 127:
                raise ValueError("Check note")
            events.extend([(t, bytes([0x90+ch, pitch, velocity])),
                           (t+duration, bytes([0x80+ch, pitch, 0]))])
        tracks.append(track(label, events, end))
    return b'MThd'+struct.pack('>IHHH',6,1,len(tracks),PPQ)+b''.join(tracks)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path)
    p.add_argument('--fps', default='24')
    p.add_argument('--rate', type=int, default=48000)
    args = p.parse_args()
    fps = Fraction(args.fps)
    if fps <= 0 or args.rate <= 0:
        p.error('Check fps and sample rate')
    cues = [('quarter_from_zero','tick','seconds','sample','nearest_frame','frame_minus_audio_samples')]
    for i in range(17):
        t = seconds(i*PPQ)
        f = round(t*fps)
        s = round(t*args.rate)
        cues.append((i, i*PPQ, float(t), s, f, round(f*args.rate/fps)-s))
    print('First, tempo change, exclusive end', cues[1], cues[9], cues[17])
    print('Mean-tempo error at quarter 8 (ms)', float((seconds(16*PPQ)/2-seconds(8*PPQ))*1000))
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / 'Phrase.mid').write_bytes(midi(TEMPO, VOICES, PPQ*16))
        with (args.out / 'positions.csv').open('x', encoding='utf-8', newline='') as f:
            csv.writer(f, lineterminator='\n').writerows(cues)
