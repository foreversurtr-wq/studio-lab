"""A03/A04. Thin lens projection and rail timing, in consistent world units."""
from math import isfinite
import argparse


def ease(u):
    t = min(1.0, max(0.0, u))
    return t**3 * (10 + t * (-15 + 6*t))


def framing(depth, lens, new_depth, offset=3):
    """Focal lengths in mm. Distances measured on the optical axis, not the ray."""
    if (not all(map(isfinite, (depth, lens, new_depth, offset)))
            or min(depth, lens, new_depth, depth+offset, new_depth+offset) <= 0):
        raise ValueError("Lens, subject and comparison depths must be positive")
    return (lens * new_depth / depth, depth / (depth+offset), new_depth / (new_depth+offset))


def reveal(start=.2, duration=1.5, travel=2.5, depth=10, pillar_z=4,
           half_width=.5, target_x=0., pillar_x=0., camera_x=0.):
    """Dolly to camera right. Return the first crossing of the pillar's right edge.

    All positions are world coordinates in a horizontal section. For objects with
    width evaluate each edge separately. A clear ray says nothing about focus.
    """
    if not (duration > 0 and travel > 0 and 0 < pillar_z < depth and half_width >= 0):
        raise ValueError('Check rightward travel, duration and depths')
    w = pillar_z/depth
    u = ((pillar_x + half_width - w*target_x)/(1-w)-camera_x)/travel
    if u < 0:
        return start
    if u >= 1:
        return None
    lo, hi = 0., 1.
    for _ in range(55):
        mid = (lo+hi)*.5
        if ease(mid) < u:
            lo = mid
        else:
            hi = mid
    return start + duration * hi


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--depth', type=float, nargs=2, default=[2, 6])
    parser.add_argument('--lens', type=float, default=24)
    parser.add_argument('--offset', type=float, default=3)
    parser.add_argument('--start', type=float, nargs='+', default=[.2, 1.55])
    parser.add_argument('--radius', type=float, default=.25, help='target half width')
    args = parser.parse_args()
    lens, a, b = framing(args.depth[0], args.lens, args.depth[1], args.offset)
    print(f'Zoom to {lens:.4f} mm. Relative height at offset: {a:.2%} -> {b:.2%}')
    for start in args.start:
        print(f'Start {start:g}s. First edge, center, last edge (s):',
              [reveal(start, target_x=x) for x in (args.radius, 0., -args.radius)])
