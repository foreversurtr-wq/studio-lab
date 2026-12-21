"""荷灯 / original stereo sketch. No external recordings, synthesis or tracking service.

Run with Python 3, NumPy and soundfile. Four coincident dry stems plus an isolated
stereo response. All noises and modes are repeatable for A/B relighting.
"""
import argparse
from pathlib import Path
import math
import numpy as np
import soundfile as sf

RATE = 48000
DURATION = 8
SIZE = RATE * DURATION
TAU = 2 * math.pi
T = np.arange(SIZE) / RATE
rng = np.random.default_rng(27688)


def panstem():
    return np.zeros((SIZE, 2))


def ramp(x):
    x = np.clip(x, 0., 1.)
    return x * x * (3 - 2 * x)


def put(track, when, samples, amp=1., pan=0.):
    """Equal-power placement. pan may vary over the tail of the sound."""
    start = round(when * RATE)
    n = min(len(samples), SIZE - start)
    if n < 1:
        return
    theta = (np.clip(pan, -1., 1.) + 1) * TAU / 8
    w = np.array([np.cos(theta), np.sin(theta)]).T
    if w.ndim > 1:
        w = w[:n]
    track[start:start + n] += amp * samples[:n, None] * w


def wind(n, lo, hi):
    x = np.fft.rfft(rng.normal(size=n))
    f = np.fft.rfftfreq(n, 1 / RATE)
    filt = (1 - np.exp(-(f / lo)**4)) * np.exp(-(f / hi)**3)
    v = np.fft.irfft(x * filt, n)
    return v / max(1e-12, v.std())


def bell(freq, seconds, attack, ring, bright):
    # Unequal, slightly beating pairs. Body modes bloom after the little impact.
    t = np.arange(round(RATE * seconds)) / RATE
    signal = np.zeros_like(t)
    for i, (ratio, weight, decay, spread) in enumerate([
        (1., .83, 1., .81), (2.007, .55, .87, .74), (2.719, .21, .65, 1.4),
        (3.995, .23, .73, 2.1), (5.367, .17, .33, 2.4), (6.013, .109, .53, 2.39),
            (8.79, .072, .23, 4.31), (10.547, .034, .17, 7.81)]):
        if freq * ratio > 15500:
            continue
        phase = rng.uniform(-.15, .15)
        p = TAU * freq * ratio * t + phase + .13 * (1 - np.exp(-18 * t))
        mode = .67 * np.sin(p) + .33 * np.sin(p + TAU * t * spread)
        signal += weight * (bright if i > 1 else 1.) * mode * np.exp(-t / (decay * ring))
    a = ramp(t / attack)
    return (signal * a + .034 * wind(len(t), 1200, 5600) * np.exp(-t / .009) * ramp(t / .0014)) * ramp((seconds - t) / .19)


def lap(track, at, sz, pan, level):
    # A little family of short, rising cavity resonances under one water transient.
    rs = np.arange(round(.185 * RATE)) / RATE
    for j in range(5):
        f = sz * rng.uniform(.84, 1.21) * (1 + j * .39)
        decay = rng.uniform(.011, .038) / (1 + .5 * j)
        osc = np.sin(TAU * f * (rs + 2.57 * rs**2)) * np.exp(-rs / decay)
        splash = wind(len(rs), 1400, 4600) * np.exp(-rs / .015)
        wave = (osc + .115 * splash) * ramp(rs / .0015) * ramp((.185 - rs) / .02)
        put(track, at + rng.exponential(.014), wave, level / (1 + j)**1.42, pan + rng.normal(0, .07))


def pond():
    tr = panstem()
    breeze = wind(SIZE, 95, 552) * (.74 + .19 * np.cos(T * 2.5) + .07 * np.sin(T * 7.5))
    put(tr, 0, breeze, .0064)
    for side in (-1., 1.):
        air = wind(SIZE, 490, 2450)
        shimmer = wind(SIZE, 2400, 7600)
        swell = np.clip(.53 + .19 * np.sin(4 * T + .89 * side) + wind(SIZE, .49, 1.91) * .087, 0, 1)
        put(tr, 0, air * swell + .28 * shimmer * swell**2, .0063, side * .76)
    for j in range(10):
        n = rng.integers(5, 11)
        t0 = rng.uniform(.02, 7.59)
        ps = rng.uniform(-1., 1.)
        pitch = rng.uniform(3920, 5340)
        t = np.arange(round(RATE * .067)) / RATE
        for i in range(n):
            chirp = np.sin(TAU * pitch * (t + .05 * t * t)) * np.sin(np.pi * t / .067)**2
            put(tr, t0 + .073 * i, chirp, .0013 * np.sin(np.pi * i / n), ps)
    # Near-field water, heard on the left first and then more broadly after ignition.
    for centre, size, side, level in [(.29, 548, -.57, .024), (.64, 741, -.4, .013),
                                      (1.709, 1260, .42, .009), (2.76, 642, -.34, .016), (4.396, 495, .24, .031),
                                      (4.64, 877, .51, .016), (5.16, 572, -.46, .016), (6.272, 1078, .2, .01), (7.016, 646, .75, .012)]:
        lap(tr, centre, size, side, level * 1.71)
    for j in range(76):
        u = rng.uniform(0, 7.85)
        lap(tr, u, rng.uniform(810, 2820), rng.uniform(-.94, .94), .0039 *
            (1 + 1.9 * np.exp(-((u - 4.8) / .72)**2)))
    return tr


def firefly():
    tr = panstem()
    envelope = ramp((T - .17) / .99) * ramp((3.69 - T) / .58)
    x = np.interp(T * 24, [0, 16, 37, 49, 61, 71, 81, 88], [.94, .69, .38, .04, -.44, -.37, -.052, 0])
    airy = wind(SIZE, 2040, 7360) * .002 + wind(SIZE, 372, 1360) * .005
    put(tr, 0, airy * envelope, .75, x)
    # Reflections on the three nearest inlays are short upper partials of the bowl.
    for f, hz, level, pan in [(22, 1174.66, .031, .64), (46, 880, .035, .23), (54, 659.25, .029, -.1),
                              (72, 1318.51, .023, -.42)]:
        put(tr, f / 24, bell(hz, 1.98, .013, .422, .49), level, pan)
    return tr


def bronze(frame):
    out = panstem()
    hit = frame / 24
    put(out, hit, bell(293.6648, 4.6, .0084, 1.25, .98), .101, 0.)
    put(out, hit + .026, bell(146.8324, 4.6, .032, 1.51, .58), .054, -.035)
    put(out, hit + .082, bell(440.07, 4.28, .081, 1.39, .32), .042, .16)
    t = np.arange(round(.96 * RATE)) / RATE
    body = (np.sin(TAU * (74 * t + .94 * (1 - np.exp(-24 * t)))) + .24 * np.sin(142 * TAU * t))
    put(out, hit + .036, body * np.exp(-6 * t) * ramp(t / .026) * ramp((.96 - t) / .12), .071)
    # Sympathetic crystalline modes unfold above the receding main resonance.
    put(out, hit + .57, bell(880.12, 3.4, .082, .98, .21), .028, .23)
    put(out, hit + 1.36, bell(1174.58, 2.94, .076, 1.12, .22), .015, -.28)
    put(out, hit + 2.43, bell(659.24, 2.5, .053, .91, .23), .017, -.07)
    return out


def air():
    tr = panstem()
    for k, (hz, entrance, level, side) in enumerate([
        (146.83, .07, .016, -.35), (220, .22, .013, .31), (439.9, .44, .004, .32),
        (110, 3.51, .02, .25), (146.832, 3.814, .02, -.2), (220.03, 4.172, .015, .28),
            (329.622, 4.76, .015, -.37), (587.336, 5.03, .014, .43)]):
        t = T - entrance
        v = TAU * hz * t + .193 * np.sin(t * TAU * .97 + k)
        env = ramp(t / .91) * np.exp(-np.maximum(t, 0) / 2.89)
        grain = .008 * wind(SIZE, hz * 3, hz * 6)
        tone = (np.sin(v) + .34 * np.sin(v * 1.0021) + .23 *
                np.sin(v * 2.001) + .082 * np.sin(v * 3.004) + grain)
        put(tr, 0, env * tone * level, 1., side)
    return tr


def returns(feed):
    # Direct component deliberately absent, including in the diffuse tail.
    ret = panstem()
    dry = feed.mean(1)
    for i in range(2):
        t = np.arange(int(RATE * 2.5)) / RATE
        impulse = wind(len(t), 250, 4100) * ramp((t - .048) / .092) * np.exp(-t / .412)
        impulse += wind(len(t), 140, 1250) * ramp((t - .071) / .145) * np.exp(-t / .71)
        impulse *= .61 / np.linalg.norm(impulse)
        for dt, q in [(.031, .17), (.062, -.12), (.097, .13), (.115, .11), (.167, -.079)]:
            impulse[round(RATE * (dt + rng.uniform(-.007, .007)))] += q
        n = 1 << (SIZE + len(t) - 2).bit_length()
        ret[:, i] = np.fft.irfft(np.fft.rfft(dry * .69 + feed[:, i] * .31, n)
                                 * np.fft.rfft(impulse, n), n)[:SIZE]
    return ret


def make(dest, frame=88):
    dest.mkdir(parents=True, exist_ok=True)
    parts = {'Pond': pond(), 'Drift': firefly(), 'Bell': bronze(frame), 'Air': air()}
    parts['Space'] = returns(parts['Drift'] * .89 + parts['Bell'] * .81 +
                             parts['Air'] * .58 + parts['Pond'] * .24)
    fade = (ramp(T / .165) * ramp((DURATION - T) / .954))[:, None]
    for name, stereo in parts.items():
        stereo *= fade * 2.89
        sf.write(dest / (name + '.wav'), stereo, RATE, subtype='FLOAT')
    combo = sum(parts.values())
    peak = abs(combo).max()
    print('stereo frames', len(combo), 'peak', 20 * np.log10(peak), 'dBFS')
    if peak >= 1:
        raise ValueError('Lower mix before printing')
    sf.write(dest / 'Lotus.wav', combo, RATE, subtype='PCM_24')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('output', type=Path)
    p.add_argument('--bell-frame', type=int, default=88)
    args = p.parse_args()
    make(args.output, args.bell_frame)
