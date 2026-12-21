"""G02. Project parallel rectangular flags onto an area emitter, count overlap once.

Coordinates (x, y, z) are in an emitter-aligned frame. All rectangles are
parallel to XY. Visibility is the *unweighted area fraction*, not irradiance.
"""


def projected(point, lamp, flags):
    """Lamp and each flag: (plane_z, left, bottom, right, top)."""
    px, py, pz = point
    z, xmin, ymin, xmax, ymax = lamp
    if z <= pz or xmax <= xmin or ymax <= ymin:
        raise ValueError('Place a non-empty lamp above the receiver')
    bounds = []
    for h, l, b, r, t in flags:
        if r <= l or t <= b:
            raise ValueError('Degenerate blocker')
        if not pz < h < z:
            continue
        s = (z-pz)/(h-pz)
        x0, x1 = max(xmin, px+(l-px)*s), min(xmax, px+(r-px)*s)
        y0, y1 = max(ymin, py+(b-py)*s), min(ymax, py+(t-py)*s)
        if x0 < x1 and y0 < y1:
            bounds.append((x0,x1,y0,y1))
    return bounds


def visible(point, lamp, flags):
    """Fraction of a rectangle still visible after subtracting overlapping flags."""
    bounds = projected(point, lamp, flags)
    _, xmin, ymin, xmax, ymax = lamp
    cuts = sorted({x for x0,x1,_,_ in bounds for x in (x0,x1)})
    area = 0.
    for a,b in zip(cuts, cuts[1:]):
        end = ymin
        for lo, hi in sorted((y0,y1) for x0,x1,y0,y1 in bounds if x0 <= a and b <= x1):
            area += (b-a)*max(0.,hi-max(lo, end))
            end = max(end,hi)
    return max(0., 1.-area/((xmax-xmin)*(ymax-ymin)))


def example():
    lamp = (2., -1., -.5, 1., .5)
    left = (1., -.5, -.25, 0., .25)
    right = (1., -.25, -.25, .25, .25)
    return lamp, left, right


if __name__ == '__main__':
    lamp, left, right = example()
    print('Left, right, combined', [visible((0,0,0), lamp, fs)
                                   for fs in [[left],[right],[left,right]]])
    print('X, visible')
    for i in range(-10,11):
        print(i/5, visible((i/5,0,0), lamp, [left,right]))
