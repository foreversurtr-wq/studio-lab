"""G06 / G07. Scene-linear RGB, H×W×3. Only NumPy is needed for the optical model.

Positions are pixels from the top left. Supply visibility in 3D, including outside
the gate. Store a separate FlareState for each (shot, camera, source).
"""
from dataclasses import dataclass
from functools import lru_cache
import math
import numpy as np


@dataclass(frozen=True)
class Film:
    # Sigmas in pixels on a reference gate. The blur support scales with width.
    diffusion: float = .135
    sigma: float = 2.
    halation: float = .085
    rgb: tuple = (1., .26, .055)
    tail: tuple = ((5., .50), (14., .34), (34., .16))
    reference_width: float = 1280.

    def __post_init__(self):
        if len(self.rgb) != 3 or not self.tail:
            raise ValueError('Expected three channel weights and at least one tail radius')
        if not all(math.isfinite(x) and x > 0 for x in
                   (self.sigma, self.reference_width, *(r for r, w in self.tail))):
            raise ValueError('The radii and reference width must be positive')
        if not all(math.isfinite(x) and x >= 0 for x in
                   (self.diffusion, self.halation, *self.rgb, *(w for r, w in self.tail))):
            raise ValueError('Invalid scattering weight')
        if sum(w for r, w in self.tail) <= 0 or self.diffusion + self.halation * max(self.rgb) > 1:
            raise ValueError('Invalid energy allocation')


def _rgb(a):
    a = np.asarray(a, dtype=np.float32)
    if a.ndim != 3 or a.shape[-1] != 3 or min(a.shape) == 0 or not np.isfinite(a).all():
        raise ValueError('Expected finite H×W×3 RGB')
    return a


def load_exr(path, *, layer='ViewLayer', group=None, emit=None):
    """Return the beauty and an explicitly selected source. No implicit beauty fallback.

    group='Ember' selects Combined_Ember via relight. Only use this for a group
    known to isolate direct emitters. Prefer the actual Emit pass for a practical
    that also lights walls. For a group workflow one can also pass relight.mix(...)
    and groups['Ember'] directly to film().
    """
    if group is not None:
        if not group:
            raise ValueError('Empty group name')
        import relight
        groups, _, beauty = relight.load_exr(path, layer, with_beauty=True)
        if group not in groups:
            raise KeyError('Missing light group ' + group)
        return beauty, groups[group]
    aliases = ('Emission', 'Emit') if emit is None else (emit,)
    if emit is not None and emit not in ('Emit', 'Emission'):
        raise ValueError('Use Emit/Emission or select an explicit light group')
    import OpenImageIO as oi
    h = oi.ImageInput.open(str(path))
    if not h:
        raise OSError(oi.geterror())
    out = {}
    try:
        i = 0
        while h.seek_subimage(i, 0):
            names = h.spec().channelnames
            for k in ('Combined', *aliases):
                fields = [f'{layer}.{k}.{c}' for c in 'RGB']
                if not all(f in names for f in fields):
                    continue
                if k in out:
                    raise ValueError('Ambiguous EXR part ' + k)
                ix = [names.index(f) for f in fields]
                lo = min(ix)
                pixels = h.read_image(i, 0, lo, max(ix)+1, oi.FLOAT)
                if pixels is None:
                    raise OSError(h.geterror())
                out[k] = np.ascontiguousarray(_rgb(pixels[:, :, [n-lo for n in ix]]))
            i += 1
    finally:
        h.close()
    found = [key for key in aliases if key in out]
    if len(found) != 1:
        raise KeyError('Expected one isolated emission pass, got '+str(found))
    emit = found[0]
    for k in ('Combined', emit):
        if k not in out:
            raise KeyError(f'Missing {layer}.{k}.RGB')
    return out['Combined'], out[emit]


@lru_cache(maxsize=64)
def _kernel(sigma):
    r = max(1, math.ceil(4*sigma))
    x = np.arange(-r, r+1, dtype=np.float64)
    p = np.exp(-.5*(x/sigma)**2)
    return p/p.sum()


def _scatter(dst, src, origin, sigma, weight):
    """Separable unit-area Gaussian, zero beyond the sensor, no circular wrap."""
    h, w = src.shape[:2]
    kernel = _kernel(sigma)
    rad = len(kernel)//2
    y, x = origin
    y0, x0 = max(0, y-rad), max(0, x-rad)
    y1, x1 = min(len(dst), y+h+rad), min(dst.shape[1], x+w+rad)
    # Linear convolution of the nonzero rectangle. Leave enough zero padding
    # for BOTH wings, so a source on the left cannot wrap onto the right.
    shape = tuple(32*((n+2*rad+31)//32) for n in (h, w))
    transfer = (np.fft.fft(kernel, n=shape[0])[:, None] *
                np.fft.rfft(kernel, n=shape[1])[None, :])
    for c in range(3):
        a = np.fft.rfft2(src[:, :, c].astype(np.float64), s=shape, axes=(0, 1))
        t = np.fft.irfft2(a*transfer, s=shape, axes=(0, 1))
        z = t[y0-y+rad:y1-y+rad, x0-x+rad:x1-x+rad]
        dst[y0:y1, x0:x1, c] += z * weight


@dataclass
class Layers:
    clean: np.ndarray
    diffusion: np.ndarray   # signed energy transfer
    halation: np.ndarray    # signed energy transfer

    def image(self, ghost=None, *, bypass=False):
        if bypass:
            return self.clean.copy()
        out = self.clean + self.diffusion + self.halation
        if ghost is not None:
            ghost = _rgb(ghost)
            if ghost.shape != out.shape:
                raise ValueError('Ghost plate dimensions')
            out += ghost
        return out


def film(beauty, emission, settings=Film()):
    """Redistribute only positive source energy, leave signed plate values alone."""
    clean = _rgb(beauty)
    e = _rgb(emission)
    if clean.shape != e.shape:
        raise ValueError('Emission and plate dimensions differ')
    e = np.maximum(e, 0.)
    near, far = np.zeros_like(e), np.zeros_like(e)
    mask = e.max(2) > 0
    if mask.any():
        iy = np.flatnonzero(mask.any(1))
        ix = np.flatnonzero(mask.any(0))
        crop = e[iy[0]:iy[-1]+1, ix[0]:ix[-1]+1]
        origin = int(iy[0]), int(ix[0])
        k = e.shape[1]/settings.reference_width
        if settings.diffusion:
            _scatter(near, crop, origin, settings.sigma*k, 1.)
            near -= e
            near *= settings.diffusion
        if settings.halation:
            total = sum(w for r, w in settings.tail)
            for radius, wt in settings.tail:
                if wt:
                    _scatter(far, crop, origin, radius*k, wt/total)
            far -= e
            far *= np.asarray(settings.rgb, dtype=np.float32)*settings.halation
    return Layers(clean, near, far)


def disk_visibility(cx, radius, left, right):
    """Analytic clear fraction of a projected disk behind a vertical opaque strip."""
    if not all(math.isfinite(q) for q in (cx, radius, left, right)) or radius <= 0 or right < left:
        raise ValueError('Invalid disk or foreground interval')
    def area(x):
        u = min(1., max(-1., (x-cx)/radius))
        return (math.asin(u) + u*math.sqrt(max(0., 1-u*u)))/math.pi
    return 1. - (area(right)-area(left))


def gate(center, size, reach=.135):
    """Sensor response at a projected source centre, including off-gate rays."""
    x, y = center
    w, h = size
    if not all(math.isfinite(z) for z in (x, y, w, h, reach)) or min(w, h, reach) <= 0:
        raise ValueError('Invalid gate geometry')
    d = math.hypot(max(0., -x, x-w), max(0., -y, y-h))
    t = min(1., d/(reach*w))
    return (1-t)**2*(1+2*t)


@dataclass
class FlareState:
    tau: float = .034
    reach: float = .135
    level: float = 0.

    def step(self, center, size, visibility, dt, *, cut=False):
        """Exact first-order response to a held target. Hard shadow caps the result."""
        if not (0 <= visibility <= 1 and 0 <= self.level <= 1 and math.isfinite(dt)
                and dt >= 0 and math.isfinite(self.tau) and self.tau > 0):
            raise ValueError('Invalid visibility, dt, state or tau')
        target = visibility * gate(center, size, self.reach)
        if cut:
            self.level = 0.
        else:
            self.level += -math.expm1(-dt/self.tau) * (target-self.level)
        # The slow channel cannot shine through a fully opaque post. Offscreen
        # attenuation affects only target, so a receding lamp can leave a tail.
        return min(self.level, visibility)


def ghosts(size, center, radius, radiance, response, *, gain=1.):
    """Stylized lens reflections. Radiance comes from the source even off sensor."""
    w, h = size
    x, y = center
    rgb = np.asarray(radiance, dtype=np.float32)
    if (rgb.shape != (3,) or not np.isfinite(rgb).all() or (rgb < 0).any()
            or not all(math.isfinite(p) for p in (x,y,radius,gain))
            or radius <= 0 or gain < 0 or not 0 <= response <= 1):
        raise ValueError('Invalid projected light')
    out = np.zeros((h,w,3), np.float32)
    if response == 0 or gain == 0:
        return out
    # The lens calibration is relative to a 30 px apparent source at 1280 px.
    strength = gain*response*(radius/(30*w/1280.))**2
    # Axis fraction, radius in gate widths, coating, peak, ring profile.
    surfaces = ((-1., .091, (1., .84, .57), .0050, False),
                (.19, .020, (.46, .78, 1.), .0022, False),
                (.48, .048, (.105, .81, 1.), .0039, True),
                (.76, .029, (1., .52, .33), .00165, True))
    for a, scale, coat, opacity, ring in surfaces:
        u, v = w*.5+a*(w*.5-x), h*.5+a*(h*.5-y)
        r = w*scale
        support = (1.23 if ring else 1.95)*r
        x0, y0 = max(0, int(u-support)), max(0, int(v-support))
        x1, y1 = min(w, math.ceil(u+support)), min(h, math.ceil(v+support))
        if x0 >= x1 or y0 >= y1:
            continue
        X = (np.arange(x0,x1,dtype=np.float32)[None,:]+.5-u)/r
        Y = (np.arange(y0,y1,dtype=np.float32)[:,None]+.5-v)/r
        if ring:
            # Rounded octagonal stop, soft outer rim and a quieter centre.
            d = np.maximum(np.maximum(abs(X),abs(Y)), (abs(X)+abs(Y))*.70710678)
            d = .55*d+.45*np.sqrt(X*X+Y*Y)
            q = np.clip((1.06-d)/.22,0.,1.)
            profile = .34*q*q*(3.-2.*q)+.63*np.exp(-((d-.92)/.071)**2)
        else:
            profile = np.exp(-3.6*(X*X+Y*Y))
        out[y0:y1,x0:x1] += profile[:,:,None]*(rgb*np.asarray(coat,np.float32)
                                                 *np.float32(opacity*strength))
    return out


def build_group(width=1280):
    from optics_nodes import build_group as build
    return build(width)


def install(scene, beauty=None, emission=None, *, width=1280):
    from optics_nodes import install as attach
    return attach(scene, beauty, emission, width=width)
