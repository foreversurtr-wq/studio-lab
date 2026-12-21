"""P01, P08, R07. Evaluate four timing studies at any frame, including subframes."""
from math import sin, pi
import argparse
import csv
import sys

NAMES = ('stone', 'servo', 'slip', 'pause')


def smooth(t):
    t = min(1., max(0., t))
    return t*t*t*(10 + t*(-15+6*t))


def hermite(f, a, b, x, y, left, right):
    h = b-a
    u = (f-a)/h
    return x + (y-x)*u*u*(3-2*u) + h*u*(1-u)*(left*(1-u)-right*u)


def closure(style, frame, last=47):
    """0 is open, 1 is closed. Input is 0..last inclusive."""
    if last <= 0 or style not in NAMES:
        raise ValueError('Unknown profile or frame span')
    f = 47 * frame / last
    if style == 'stone':
        knots = [(8, 0., 0.), (20, .12, .025), (35, .83, .043), (42, 1., 0.)]
        if f <= 8:
            return 0.
        for (a, x, p), (b, y, q) in zip(knots, knots[1:]):
            if f <= b:
                return hermite(f, a, b, x, y, p, q)
        return 1.
    if style == 'servo':
        z = max(0., min(f-4, 24.))
        if 5 <= z <= 19:
            return (z - 2.5) / 19
        t = min(z, 24-z)
        x = (t-5/pi*sin(pi*t/5))/38
        return 1-x if z > 19 else x
    if style == 'slip':
        if f <= 20:
            return .05*smooth((f-9)/6)
        if f <= 32:
            return .05+.95*((f-20)/12)**2
        for a, b, amp in [(32, 40, .18), (40, 44, .028)]:
            if f <= b:
                t = (f-a)/(b-a)
                return 1-amp*t*(1-t)
        return 1.
    return .08*smooth((f-8)/7) + .92*smooth((f-24)/15)


def loop_cost(signal, i, j, radius=1):
    """Sum squared error in a symmetric window. No wraparound or padding."""
    if radius < 0 or min(i, j) < radius or max(i, j) + radius >= len(signal):
        raise ValueError("Need both handles")
    return sum((signal[i+k]-signal[j+k])**2 for k in range(-radius, radius+1))


def attach(hand, prop, first, end):
    """Translation-only contact in one dimension. End is exclusive."""
    if len(hand) != len(prop) or not 0 <= first < end <= len(prop):
        raise ValueError("Check contact span")
    offset = prop[first]-hand[first]
    return [x+offset if first <= i < end else prop[i] for i, x in enumerate(hand)]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frames', type=int, default=48)
    args = parser.parse_args()
    if args.frames < 2:
        parser.error('Choose at least two frames')
    out = csv.writer(sys.stdout)
    out.writerow(('frame', *NAMES))
    for f in range(args.frames):
        out.writerow((f, *(round(closure(k, f, args.frames-1), 8) for k in NAMES)))
