"""A05/A06. Single-stage planetary kinematics, swept contact and two-link IK.
For visual preflight only. No force, load, mesh or manufacturing model.
"""
from math import acos, atan2, cos, hypot, pi, sin, sqrt


def planetary(sun, planet, ring, sun_turns, ring_turns=0.):
    """Simple spur planetary set. All inputs are absolute unwrapped turns."""
    if any(type(n) is not int or n <= 0 for n in (sun, planet, ring)) or ring != sun+2*planet:
        raise ValueError('Check tooth counts and pitch radii')
    carrier = (sun*sun_turns + ring*ring_turns)/(sun+ring)
    local = -(sun_turns - carrier)*sun/planet
    return dict(carrier=carrier, planet_local=local, planet_world=carrier+local)


def arc_gap(arm, radius, obstacle, obstacle_radius, start, stop):
    """Minimum circular tip-to-disk clearance along an unwrapped rotation, radians."""
    if min(arm, radius, obstacle_radius) < 0:
        raise ValueError('Negative radius')
    x, y = obstacle
    closest = atan2(y, x)
    sign = 1 if stop >= start else -1
    delta = (sign*(closest-start)) % (2*pi)
    angles = [start, stop]
    if delta <= abs(stop-start):
        angles.append(start+sign*delta)
    return min((hypot(arm*cos(a)-x, arm*sin(a)-y)-radius-obstacle_radius, a)
               for a in angles)


def elbow(x, y, a, b, branch=1):
    """Analytic planar elbow given wrist, link lengths and one fixed bend side."""
    d = hypot(x, y)
    if (branch not in (-1, 1) or min(a, b) <= 0 or d == 0
            or not abs(a-b) <= d <= a+b):
        raise ValueError('Invalid branch or unreachable/ambiguous wrist')
    along = (d*d + a*a - b*b)/(2*d)
    h = branch*sqrt(max(0., a*a-along*along))
    return (along*x-h*y)/d, (along*y+h*x)/d


if __name__ == '__main__':
    print(planetary(24, 12, 48, 1))
    mid = pi/12
    fixed = (100*cos(mid), 100*sin(mid))
    for stop in (0, 2*mid):
        print('tip gap, angle (mm, rad)', arc_gap(100, 1, fixed, 1, 0, stop))
    print('two solutions (mm)', [elbow(450, 0, 300, 300, side) for side in (-1, 1)])
    angle = acos(450/600)
    print('interpolated reach error (mm)', [600*cos(angle*(1-f/12))-450 for f in range(0, 25, 6)])
