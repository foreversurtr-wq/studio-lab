"""P02/R04. Independent editorial calculations for synchronized, equal-rate video.
All intervals are zero-based [first, end). No audio or host timeline is changed.
"""
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import product
import argparse


@dataclass(frozen=True)
class Clip:
    use_id: str
    source: str
    available: tuple
    start: int
    end: int

    def __post_init__(self):
        a, b = self.available
        if not self.use_id or not self.source or any(type(x) is not int for x in (a,b,self.start,self.end)):
            raise ValueError('Named source/use and integer boundaries required')
        if not a <= self.start < self.end <= b:
            raise ValueError(f'{self.use_id}: missing source handles or empty clip')


def roll(a, b, delta, before=0, after=0):
    """Move the cut, retain the outer edges, optionally require transition handles."""
    if a.use_id == b.use_id or not all(type(x) is int for x in (delta, before, after)) or min(before,after)<0:
        raise ValueError("Check instance IDs and frame counts")
    left = replace(a, end=a.end+delta)
    right = replace(b, start=b.start+delta)
    if left.end+after > a.available[1] or right.start-before < b.available[0]:
        raise ValueError('Not enough source frames for the transition')
    if before > left.end-left.start or after > right.end-right.start:
        raise ValueError('Transition extends beyond this pair')
    return left, right


def boundary(frame, fps='24', rate=48000):
    """Quantize the absolute boundary only once; ties go to even."""
    if Fraction(fps) <= 0 or rate <= 0:
        raise ValueError("Check rate")
    return round(Fraction(str(frame))*rate/Fraction(fps))


def choose(windows, allowed, cost=3):
    """First-order DP. Return tied optimum count and one path; reject illegal shots."""
    if not windows or len(allowed) != len(windows):
        raise ValueError('Expected an allowed set per window')
    active = {None: (0, 1, ())}
    for t, row in enumerate(windows):
        current = {}
        for angle in sorted(allowed[t]):
            if not angle or row.get(angle) is None:
                continue
            scores = [(s+row[angle]-(cost if prev and prev != angle else 0), n, path+(angle,))
                      for prev, (s,n,path) in active.items()]
            best = max(s[0] for s in scores)
            ties = [(n,path) for s,n,path in scores if s == best]
            current[angle] = best, sum(n for n,path in ties), min(path for n,path in ties)
        if not current:
            raise ValueError(f'No allowed camera in window {t}')
        active = current
    peak = max(s for s,n,path in active.values())
    ties = [(n,path) for s,n,path in active.values() if s == peak]
    return peak, sum(n for n,path in ties), min(path for n,path in ties)


def corridor():
    """Return every tied optimum for each of the three six-window choices in R04."""
    rows = [dict(zip('WHR', vals)) for vals in
            [(6,1,0), (3,6,1), (2,5,7), (1,6,9), (4,3,6), (7,2,1)]]
    options = [('W','WHR','WHR','WHR','WHR','W'), ('W','WH','WH','WH','R','W'),
                  ('W','WH','W','WH','R','W')]
    versions = []
    for rules in options:
        score, count, sequence = choose(rows, rules)
        winners = []
        for p in product(*rules):
            value = sum(row[shot] for row,shot in zip(rows,p))-3*sum(x != y for x,y in zip(p,p[1:]))
            if value == score:
                winners.append(''.join(p))
            if value > score:
                raise ValueError('Search missed a better sequence')
        if len(winners) != count or ''.join(sequence) not in winners:
            raise ValueError('Enumeration and dynamic programming disagree')
        versions.append({'score':score, 'paths':winners})
    return versions


def example_roll(delta):
    a = Clip('A01', 'Take1/W', (0,84), 8,68)
    b = Clip('B01', 'Take1/R', (0,84), 12,72)
    left, right = roll(a,b,delta)
    return dict(cut=left.end-left.start, left=(left.start,left.end), right=(right.start,right.end))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--roll', type=int, default=-4)
    args = parser.parse_args()
    print('new cut', example_roll(args.roll))
    print('locked audio', [boundary(x) for x in ('54.5',60,'66.5')])
    for v in corridor():
        print(v['score'], len(v['paths']), 'optimal', ' / '.join(v['paths']))
