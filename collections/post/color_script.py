"""Plan display-referred film palettes and audit ordered cuts with NumPy.

Triples in a script are sRGB in [0, 1]. Frames can also be uint8 or uint16
code values, including the lossless output of read_png_rgb. Luminance is
linear Rec.709. OKLab distances use the native 0..1 lightness scale.
"""
from dataclasses import asdict, dataclass
from html import escape
import json
import math
from numbers import Real
from pathlib import Path
import struct
import zlib

import numpy as np


_Y = np.array([.2126, .7152, .0722])
# Ottosson's 2021 linear sRGB -> LMS -> OKLab matrices, D65.
_M1 = np.array([
    [.4122214708, .5363325363, .0514459929],
    [.2119034982, .6806995451, .1073969566],
    [.0883024619, .2817188376, .6299787005],
])
_M2 = np.array([
    [.2104542553, .7936177850, -.0040720468],
    [1.9779984951, -2.4285922050, .4505937099],
    [.0259040371, .7827717662, -.8086757660],
])
_M1_INV = np.linalg.inv(_M1)
_M2_INV = np.linalg.inv(_M2)


def _values(value, *, unit=False):
    a = np.asarray(value)
    if a.dtype.kind not in 'iuf' or not a.size or not np.isfinite(a).all():
        raise ValueError("Expected finite real samples")
    if unit and (a.min() < 0 or a.max() > 1):
        raise ValueError("Samples must be in [0, 1]")
    return a.astype(np.float64, copy=False)


def _triples(value):
    a = _values(value)
    if a.shape[-1:] != (3,):
        raise ValueError("Expected a final dimension of three channels")
    return a


def srgb_to_linear(rgb):
    """Decode normalized sRGB samples using IEC 61966-2-1."""
    c = _values(rgb, unit=True)
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def linear_to_srgb(rgb):
    """Encode linear Rec.709 samples, retaining out-of-gamut excursions."""
    c = _values(rgb)
    return np.where(c <= .0031308, 12.92 * c,
                    1.055 * np.maximum(c, 0) ** (1 / 2.4) - .055)


def _transform(samples, matrix):
    # Avoid spurious floating-point exceptions from Accelerate's large Nx3 GEMM.
    return np.einsum('...j,ij->...i', samples, matrix)


def linear_rec709_to_oklab(rgb):
    return _transform(np.cbrt(_transform(_triples(rgb), _M1)), _M2)


def oklab_to_linear_rec709(lab):
    """Invert the published forward matrices without clipping or rounding."""
    return _transform(_transform(_triples(lab), _M2_INV) ** 3, _M1_INV)


def oklab_delta_e(lab1, lab2):
    return np.linalg.norm(_triples(lab1) - _triples(lab2), axis=-1)


def oklch(lab):
    """Return (lightness, chroma, hue in degrees modulo 360)."""
    lightness, a, b = np.moveaxis(_triples(lab), -1, 0)
    return lightness, np.hypot(a, b), np.degrees(np.arctan2(b, a)) % 360


def _temperature(lab):
    _, chroma, hue = oklch(lab)
    # Remove float64 conversion noise only for the boundary comparisons.
    colorful = np.round(chroma, 14) > .03
    hue = np.round(hue, 11)
    warm = colorful & ((hue >= 345) | (hue <= 95))
    cool = colorful & (hue >= 180) & (hue <= 285)
    return chroma, warm, cool


def _normalized(samples):
    samples = np.asarray(samples)
    if samples.dtype.kind == 'u' and samples.dtype.itemsize in (1, 2):
        return samples / np.iinfo(samples.dtype).max
    return samples


def warm_cool_balance(rgb_srgb):
    """Measure both area fractions over all pixels, including neutral pixels."""
    linear = srgb_to_linear(_normalized(rgb_srgb))
    _, warm, cool = _temperature(linear_rec709_to_oklab(linear))
    return dict(warm_fraction=float(warm.mean()), cool_fraction=float(cool.mean()))


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected a nonempty name")


def _number(value):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError("Expected a finite number")
    return float(value)


def _unit_tuple(value, size):
    a = _values(value, unit=True)
    if a.shape != (size,):
        raise ValueError(f"Expected {size} normalized values")
    return tuple(map(float, a))


@dataclass(frozen=True)
class ColorBeat:
    """A shot target. warm_ratio_range is an absolute fraction of frame area."""
    shot_id: str
    label: str
    target_luma_median: float
    target_contrast_ratio: float
    dominant_srgb: tuple
    accent_srgb: tuple
    warm_ratio_range: tuple
    max_chroma_p95: float = .22
    intended_shift_from_prev: bool = False

    def __post_init__(self):
        _text(self.shot_id)
        _text(self.label)
        for key in ('target_luma_median', 'target_contrast_ratio', 'max_chroma_p95'):
            object.__setattr__(self, key, _number(getattr(self, key)))
        if not 0 < self.target_luma_median < 1 or self.target_contrast_ratio < 1:
            raise ValueError("Expected 0 < median < 1 and contrast >= 1")
        if not 0 <= self.max_chroma_p95 <= 1:
            raise ValueError("Invalid chroma ceiling")
        if type(self.intended_shift_from_prev) is not bool:
            raise ValueError("Expected a boolean cut intent")
        for key in ('dominant_srgb', 'accent_srgb'):
            object.__setattr__(self, key, _unit_tuple(getattr(self, key), 3))
        bounds = _unit_tuple(self.warm_ratio_range, 2)
        if bounds[0] > bounds[1]:
            raise ValueError("Reversed warm bounds")
        object.__setattr__(self, 'warm_ratio_range', bounds)


@dataclass(frozen=True)
class ColorScript:
    title: str
    beats: tuple

    def __post_init__(self):
        _text(self.title)
        beats = tuple(self.beats)
        if not beats or not all(isinstance(b, ColorBeat) for b in beats):
            raise ValueError("A color script needs one or more ColorBeats")
        if len({b.shot_id for b in beats}) != len(beats):
            raise ValueError("Duplicate shot ID")
        object.__setattr__(self, 'beats', beats)


# The window pair comes from art/dressing.py's linear Rain / 24h palette.
# Ratios use a rain shadow at Y=.023 and a warmer interior toe at Y=.064.
_WINDOW = linear_to_srgb((.055, .16, .24))
_AMBER = linear_to_srgb((1., .46, .12))
_GOLD = linear_to_srgb((.74, .32, .083))
KONBINI_COLOR_SCRIPT = ColorScript("Konbini · Rain / 24h", (
    ColorBeat("alley", "Cold Rain Alley", .068, 17., linear_to_srgb((.022, .075, .138)),
              _GOLD, (.02, .12)),
    ColorBeat("window", "Rain Window Warm/Cool Split", .143, 24., _WINDOW, _AMBER,
              (.26, .46)),
    ColorBeat("interior", "Warm Amber Interior", .392, 10., _GOLD, _WINDOW,
              (.72, .95), intended_shift_from_prev=True),
    ColorBeat("beacon", "Lone Beacon Resolve", .079, 24., linear_to_srgb((.033, .085, .15)),
              _AMBER, (.05, .18), intended_shift_from_prev=True),
))


_PNG = b'\x89PNG\r\n\x1a\n'


def _chunk(kind, data):
    payload = kind + data
    return struct.pack('>I', len(data)) + payload + struct.pack('>I', zlib.crc32(payload))


def write_png_rgb(path, rgb_u8):
    """Write an unfiltered 8-bit truecolor PNG, tagged sRGB."""
    rgb = np.asarray(rgb_u8)
    if rgb.dtype != np.uint8 or rgb.ndim != 3 or rgb.shape[2] != 3 or not rgb.size:
        raise ValueError("Expected nonempty HxWx3 uint8 RGB")
    h, w, _ = rgb.shape
    rows = np.zeros((h, 1 + w * 3), dtype=np.uint8)
    rows[:, 1:] = rgb.reshape(h, -1)
    header = struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)
    Path(path).write_bytes(_PNG + _chunk(b'IHDR', header) + _chunk(b'sRGB', b'\0')
                           + _chunk(b'IDAT', zlib.compress(rows.tobytes())) + _chunk(b'IEND', b''))


def _png_chunks(data):
    if not data.startswith(_PNG):
        raise ValueError("Invalid PNG signature")
    pos = len(_PNG)
    while pos + 12 <= len(data):
        size, kind = struct.unpack_from('>I4s', data, pos)
        end = pos + 8 + size
        if end + 4 > len(data):
            raise ValueError("Truncated PNG chunk")
        if zlib.crc32(data[pos+4:end]) != struct.unpack_from('>I', data, end)[0]:
            raise ValueError("Invalid PNG checksum")
        if kind == b'IEND':
            if size or end + 4 != len(data):
                raise ValueError("Invalid PNG end")
            return
        yield kind, data[pos+8:end]
        pos = end + 4
    raise ValueError("Missing PNG end")


def _unfilter(raw, h, w, stride):
    # PNG predictors are byte-based, even for 16-bit samples.
    rows = np.frombuffer(bytearray(raw), np.uint8).reshape(h, 1 + w * stride)
    above = memoryview(bytes(w * stride))
    for row in rows:
        method, pixels = int(row[0]), row[1:]
        current = memoryview(pixels)
        if method == 1:
            sub = pixels.reshape(w, stride)
            np.add.accumulate(sub, axis=0, dtype=np.uint8, out=sub)
        elif method == 2:
            pixels += np.frombuffer(above, np.uint8)
        elif method in (3, 4):
            for i, value in enumerate(current):
                left = current[i-stride] if i >= stride else 0
                up = above[i]
                if method == 3:
                    prediction = (left + up) // 2
                else:
                    corner = above[i-stride] if i >= stride else 0
                    p = left + up - corner
                    dl, du, dc = abs(p-left), abs(p-up), abs(p-corner)
                    prediction = left if dl <= du and dl <= dc else up if du <= dc else corner
                current[i] = (value + prediction) & 255
        elif method != 0:
            raise ValueError("Invalid PNG filter")
        above = current
    return rows[:, 1:]


def _png_passes(w, h, stride, interlace):
    # Adam7 stores seven separately filtered subimages. Empty passes have
    # no filter byte, which matters for images smaller than eight pixels.
    adam7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
             (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
    layout = adam7 if interlace else ((0, 0, 1, 1),)
    for x, y, dx, dy in layout:
        cols, rows = len(range(x, w, dx)), len(range(y, h, dy))
        if cols and rows:
            region = slice(y, None, dy), slice(x, None, dx)
            yield region, rows, cols, rows * (1 + cols * stride)


def read_png_rgb(path):
    """Read RGB/RGBA PNG as native uint8 or uint16 RGB, including Adam7.

    Retain straight RGB, discarding alpha. Inputs are assumed sRGB, with no
    profile conversion, resampling, compositing or reduction to 8 bits.
    """
    chunks = _png_chunks(Path(path).read_bytes())
    kind, header = next(chunks, (None, b''))
    if kind != b'IHDR' or len(header) != 13:
        raise ValueError("Invalid PNG header")
    w, h, depth, mode, compression, filtering, interlace = struct.unpack('>IIBBBBB', header)
    if (not w or not h or depth not in (8, 16) or mode not in (2, 6)
            or compression or filtering or interlace not in (0, 1)):
        raise ValueError("Expected 8/16-bit RGB or RGBA PNG")
    channels = 3 if mode == 2 else 4
    stride = channels * (depth // 8)
    packed = bytearray()
    for kind, payload in chunks:
        if kind == b'IDAT':
            packed.extend(payload)
        elif kind != b'PLTE' and not (kind[0] & 32):
            raise ValueError("Unexpected critical PNG chunk")
    passes = list(_png_passes(w, h, stride, interlace))
    size = sum(item[3] for item in passes)
    decoder = zlib.decompressobj()
    try:
        raw = decoder.decompress(packed, size + 1)
    except (zlib.error, OverflowError) as exc:
        raise ValueError("Invalid PNG compressed data") from exc
    if len(raw) != size or not decoder.eof or decoder.unused_data:
        raise ValueError("Invalid PNG payload length")
    result = np.empty((h, w, 3), dtype=np.uint8 if depth == 8 else np.uint16)
    offset = 0
    for region, rows, cols, length in passes:
        values = _unfilter(memoryview(raw)[offset:offset+length], rows, cols, stride)
        if depth == 16:
            values = values.view('>u2')
        result[region] = values.reshape(rows, cols, channels)[:, :, :3]
        offset += length
    return result


def _hex(rgb):
    return '#%02X%02X%02X' % tuple(np.rint(np.clip(rgb, 0, 1) * 255).astype(np.uint8))


def _bin_colors(histogram, lab):
    # L in [0,1], a and b within [-.5,.5]. Preserve each cell's exact
    # population and first moments for weighted clustering.
    indices = np.rint(lab * 32).astype(np.intp)
    indices[:, 1:] += 16
    keys = np.ravel_multi_index(indices.T, (33, 33, 33))
    for dest, weights in zip(histogram, (None, *lab.T)):
        dest += np.bincount(keys, weights=weights, minlength=dest.size)


def _swatches(histogram):
    counts, *moments = histogram[:, histogram[0] > 0]
    points = np.array(moments).T / counts[:, None]
    # Seed with the largest cell, then split the largest weighted residual.
    # Cell order settles ties. No random state or subsampling is involved.
    seeds = [points[counts.argmax()]]
    residual = np.full(counts.size, np.inf)
    while len(seeds) < min(5, counts.size):
        residual = np.minimum(residual, np.sum((points - seeds[-1]) ** 2, axis=1))
        seeds.append(points[(counts * residual).argmax()])
    centers = np.array(seeds)
    for _ in range(24):
        distance = np.sum((points[:, None] - centers) ** 2, axis=2)
        groups = distance.argmin(axis=1)
        mass = np.bincount(groups, weights=counts, minlength=len(centers))
        sums = np.stack([np.bincount(groups, weights=m, minlength=len(centers))
                         for m in moments], axis=1)
        updated = sums[mass > 0] / mass[mass > 0, None]
        if len(updated) == len(centers) and np.max(np.abs(centers - updated)) < 1e-10:
            break
        centers = updated
    colors = []
    for lab, weight in zip(updated, mass[mass > 0] / counts.sum()):
        rgb = np.clip(linear_to_srgb(oklab_to_linear_rec709(lab)), 0, 1)
        colors.append(dict(hex=_hex(rgb), weight=float(weight), oklab=lab.tolist()))
    return sorted(colors, key=lambda swatch: (-swatch['weight'], swatch['hex']))


def _measure(rgb_srgb, accent=None):
    if isinstance(rgb_srgb, (str, Path)):
        rgb_srgb = read_png_rgb(rgb_srgb)
    image = np.asarray(rgb_srgb)
    if image.ndim != 3 or image.shape[-1] != 3 or not image.size:
        raise ValueError("Expected a nonempty HxWx3 frame")
    pixels = image.reshape(-1, 3)
    total = len(pixels)
    y, chroma = np.empty(total), np.empty(total)
    histogram = np.zeros((4, 33 ** 3))
    warm_count = cool_count = accent_count = 0
    # Only luminance and chroma percentiles need full-frame sample buffers.
    block = 131072
    for start in range(0, total, block):
        part = slice(start, start + block)
        linear = srgb_to_linear(_normalized(pixels[part]))
        y[part] = np.einsum('ij,j->i', linear, _Y)
        lab = linear_rec709_to_oklab(linear)
        chroma[part], warm, cool = _temperature(lab)
        warm_count += np.count_nonzero(warm)
        cool_count += np.count_nonzero(cool)
        if accent is not None:
            accent_count += np.count_nonzero(oklab_delta_e(lab, accent) <= .06)
        _bin_colors(histogram, lab)
    p05, median, p95 = map(float, np.percentile(y, [5, 50, 95], overwrite_input=True))
    metrics = dict(luma_p05=p05, luma_median=median, luma_p95=p95,
                   contrast_ratio=p95 / max(p05, .001),
                   mean_oklab=(histogram[1:].sum(axis=1) / total).tolist(),
                   chroma_p95=float(np.percentile(chroma, 95, overwrite_input=True)),
                   warm_fraction=warm_count / total, cool_fraction=cool_count / total,
                   dominant_swatches=_swatches(histogram))
    if accent is not None:
        metrics['accent_fraction'] = accent_count / total
    return metrics


def analyze_frame(rgb_srgb):
    """Measure every pixel of a frame or PNG path. Swatches sum to unit area."""
    return _measure(rgb_srgb)


def _audit_beat(beat, frame, luma_tol):
    dominant, accent = linear_rec709_to_oklab(srgb_to_linear(
        [beat.dominant_srgb, beat.accent_srgb]))
    metrics = _measure(frame, accent)
    top = metrics['dominant_swatches'][0]['oklab']
    metrics['dominant_delta_e'] = float(oklab_delta_e(top, dominant))
    lo, hi = beat.warm_ratio_range
    _, _, cool_targets = _temperature(np.array([dominant, accent]))
    checks = dict(
        luma_median=abs(metrics['luma_median'] - beat.target_luma_median)
                    <= luma_tol * beat.target_luma_median,
        contrast_ratio=.5 <= metrics['contrast_ratio'] / beat.target_contrast_ratio <= 2,
        warm_fraction=lo <= metrics['warm_fraction'] <= hi,
        cool_fraction=not cool_targets.any() or metrics['cool_fraction'] >= .01,
        dominant_delta_e=metrics['dominant_delta_e'] <= .10,
        accent_fraction=metrics['accent_fraction'] >= .01,
        chroma_p95=metrics['chroma_p95'] <= beat.max_chroma_p95,
    )
    issues = [key for key, ok in checks.items() if not ok]
    return dict(shot_id=beat.shot_id, label=beat.label, targets=asdict(beat),
                metrics=metrics, issues=issues, passed=not issues)


def audit_color_script(script, frames_by_shot, *, luma_tol=.18, continuity_warn_de=.18):
    """Compare frames in beat order, using relative median tolerance and ±1
    stop of contrast. The leading swatch must be within .10 OKLab of the
    dominant. At least 1% of pixels must match the accent within .06. A cool
    target also requires 1% cool area. Neutrals count toward neither hue.

    Cuts compare mean OKLab vectors and report signed median Y change (new
    minus old). A warning fails the sequence independently of beat grades.
    """
    luma_tol, continuity_warn_de = _number(luma_tol), _number(continuity_warn_de)
    if min(luma_tol, continuity_warn_de) < 0:
        raise ValueError("Tolerances must be nonnegative")
    missing = [b.shot_id for b in script.beats if b.shot_id not in frames_by_shot]
    if missing:
        raise ValueError("Missing frame for " + ', '.join(missing))
    beats, cuts = [], []
    for beat in script.beats:
        result = _audit_beat(beat, frames_by_shot[beat.shot_id], luma_tol)
        if beats:
            previous = beats[-1]
            before, after = previous['metrics'], result['metrics']
            de = float(oklab_delta_e(before['mean_oklab'], after['mean_oklab']))
            intended = beat.intended_shift_from_prev
            cuts.append(dict(from_shot=previous['shot_id'], to_shot=beat.shot_id,
                             delta_e_ok=de, delta_luma=after['luma_median'] - before['luma_median'],
                             intended_shift_from_prev=intended,
                             warning=de > continuity_warn_de and not intended))
        beats.append(result)
    jumps = sum(cut['warning'] for cut in cuts)
    return dict(title=script.title, beats=beats, cuts=cuts, unexpected_jumps=jumps,
                luma_tol=luma_tol, continuity_warn_de=continuity_warn_de,
                passed=all(b['passed'] for b in beats) and jumps == 0)


def _color_code(color):
    if isinstance(color, str):
        if len(color) == 7 and color[0] == '#' and all(c in '0123456789abcdefABCDEF'
                                                      for c in color[1:]):
            return color.upper()
        raise ValueError("Expected #RRGGBB")
    return _hex(_unit_tuple(_normalized(color), 3))


def _palette(item):
    if isinstance(item, dict):
        item = item['dominant_swatches'] if 'dominant_swatches' in item else [item]
    if isinstance(item, (list, tuple)) and item and isinstance(item[0], dict):
        colors = [(_color_code(s['hex']), _number(s['weight'])) for s in item]
        if any(weight <= 0 for _, weight in colors):
            raise ValueError("Expected positive swatch weights")
        return colors
    if isinstance(item, str) and item.startswith('#'):
        return [(_color_code(item), 1.)]
    if not isinstance(item, (str, Path)) and np.shape(item) == (3,):
        return [(_color_code(item), 1.)]
    return _palette(analyze_frame(item))


def render_barcode_png(frames_or_swatches, out_path, *, width=960, height=160):
    """Write and return an RGB8 strip. Each entry is one equal-width shot.

    Supply frames, paths, per-shot dominant_swatches lists, #RRGGBB strings
    or RGB triples (normalized or uint8/uint16 arrays). Band height represents area.
    A single flat list of weighted swatch dicts describes one shot.
    """
    items = frames_or_swatches
    if isinstance(items, np.ndarray) and items.ndim == 3:
        items = [items]
    items = list(items)
    if items and isinstance(items[0], dict) and 'weight' in items[0]:
        items = [items]
    n = len(items)
    if type(width) is not int or type(height) is not int or not 0 < n <= width or height < 1:
        raise ValueError("Expected positive dimensions and at least one column per shot")
    strip = np.empty((height, width, 3), np.uint8)
    centers = (np.arange(height) + .5) / height
    for i, item in enumerate(items):
        colors, weights = zip(*_palette(item))
        palette = np.array([list(bytes.fromhex(code[1:])) for code in colors], np.uint8)
        edges = np.cumsum(weights)
        rows = np.searchsorted(edges / edges[-1], centers, side='right')
        strip[:, i*width//n:(i+1)*width//n] = palette[rows, None]
    write_png_rgb(out_path, strip)
    return strip


_STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#faf8f2;color:#312f2b;font:15px/1.45 system-ui,sans-serif}
main{max-width:1440px;margin:auto;padding:clamp(20px,4vw,64px)}
header,footer,.row,.kicker{display:flex;align-items:center;justify-content:space-between;gap:10px}
header,footer{flex-wrap:wrap}
.kicker,small,footer{font:600 11px/1.5 ui-monospace,monospace;letter-spacing:.09em;text-transform:uppercase}
.kicker{color:#a04429;border-top:2px solid;padding-top:12px}
h1,h2{font-family:Georgia,serif;font-weight:400;letter-spacing:-.035em;line-height:1.05;
      margin:.35em 0;overflow-wrap:anywhere}
h1{font-size:clamp(36px,5vw,72px);flex:1}
h2{font-size:25px}
p{margin:0;color:#716b62}
.ok{color:#32644e}.bad{color:#aa3725}
strong{padding:6px 14px;border:1px solid;border-radius:30px;white-space:nowrap}
.reel{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(240px,1fr);
      grid-template-rows:auto 180px auto auto;
      overflow-x:auto;margin:34px 0 20px;border-block:1px solid #cec7ba}
article{min-width:0;display:grid;grid-row:span 4;grid-template-rows:subgrid}
article+article{border-left:1px solid #faf8f2}
section{padding:16px 14px}
.name{overflow-wrap:anywhere}
.bars{display:flex;height:180px;flex-direction:column}
.bars i{display:block}
.ink{display:inline-block;width:14px;height:14px;vertical-align:-2px;margin-right:5px;
     border-radius:3px;box-shadow:inset 0 0 0 1px #0001}
.data,.colors{font:13px/1.6 ui-monospace,monospace;font-variant-numeric:tabular-nums}
.data{background:#f2eee5}
.row{padding:3px 0}
.line{border-top:1px solid #d9d2c5;margin-top:10px;padding-top:10px}
.mix{display:flex;height:6px;background:#ded7ca;margin:6px 0 10px}
.colors{color:#655f57}
.cut{font-size:13px;color:#716b62;min-height:85px}
footer{color:#716b62;letter-spacing:.02em}
@media print{main{padding:0}.reel{grid-auto-flow:row;grid-template-columns:repeat(3,1fr)}
article{break-inside:avoid}
*{print-color-adjust:exact}}
"""


def _beat_html(index, beat, cut):
    m, target = beat['metrics'], beat['targets']
    issues = beat['issues']
    bars, colors = [], []
    for swatch in m['dominant_swatches']:
        code, weight = _color_code(swatch['hex']), _number(swatch['weight'])
        bars.append(f'<i style="background:{code};flex:{weight}" title="{code} · {weight:.1%}"></i>')
        colors.append(f'<div class="row"><span><i class="ink" style="background:{code}"></i>'
                      f'{code}</span><span>{weight:.1%}</span></div>')
    planned = ''.join(f'<span><i class="ink" style="background:{_color_code(target[key])}"></i>'
                      f'{name}</span>' for key, name in (('dominant_srgb', 'Field'),
                                                       ('accent_srgb', 'Accent')))
    lo, hi = target['warm_ratio_range']
    rows = [
        ('luma_median', 'Median Y', f"{m['luma_median']:.3f} / {target['target_luma_median']:.3f}"),
        ('contrast_ratio', 'Contrast', f"{m['contrast_ratio']:.1f} / {target['target_contrast_ratio']:.1f}"),
        ('chroma_p95', 'C95', f"{m['chroma_p95']:.3f} / ≤{target['max_chroma_p95']:.3f}"),
        ('dominant_delta_e', 'Field ΔE', f"{m['dominant_delta_e']:.3f} / ≤0.10"),
        ('accent_fraction', 'Accent', f"{m['accent_fraction']:.1%} / ≥1%"),
        ('warm_fraction', 'Warm', f"{m['warm_fraction']:.0%} / {lo:.0%}–{hi:.0%}"),
        ('cool_fraction', 'Cool', f"{m['cool_fraction']:.0%}"),
    ]
    stats = ''.join(f'<div class="row {"bad" if key in issues else ""}">{name}'
                    f'<span>{value}</span></div>' for key, name, value in rows)
    transition = '<small>Opening frame</small>'
    if cut:
        status = 'Unexpected jump' if cut['warning'] else (
            'Planned shift' if cut['intended_shift_from_prev'] else 'Continuous')
        transition = (f'<small class="{"bad" if cut["warning"] else ""}">{status}</small>'
                      f'<div>ΔE<sub>OK</sub> {cut["delta_e_ok"]:.3f} · ΔY {cut["delta_luma"]:+.3f}</div>')
    grade = '<b class="bad">Review</b>' if issues else '<b class="ok">Pass</b>'
    return f"""
    <article>
      <section class="name"><small class="row">{index:02d} · {escape(beat['shot_id'])} {grade}</small>
        <h2>{escape(beat['label'])}</h2></section>
      <div class="bars">{''.join(bars)}</div>
      <section class="data"><div class="row">{planned}</div>
        <small class="line row">Measured / target</small>{stats}
        <div class="mix"><i style="background:#c96b47;width:{m['warm_fraction']:.4%}"></i>
          <i style="background:#46718a;width:{m['cool_fraction']:.4%}"></i></div>
        <div class="colors line">{''.join(colors)}</div></section>
      <section class="cut">{transition}</section>
    </article>"""


def render_barcode_html(audit_result, out_path):
    """Export a self-contained editorial strip with the audit as inert JSON."""
    beats, cuts = audit_result['beats'], audit_result['cuts']
    title = escape(audit_result['title'])
    columns = ''.join(_beat_html(i, beat, cuts[i-2] if i > 1 else None)
                      for i, beat in enumerate(beats, 1))
    grade = '<strong class="ok">Passed</strong>' if audit_result['passed'] else (
        '<strong class="bad">Review required</strong>')
    payload = json.dumps(audit_result, ensure_ascii=True, allow_nan=False)
    payload = payload.replace('&', r'\u0026').replace('<', r'\u003c').replace('>', r'\u003e')
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Color script</title><style>{_STYLE}</style></head>
<body><main>
<div class="kicker">Studio Lab <span>Color script &nbsp; / &nbsp; Rec.709 · OKLab</span></div>
<header><h1>{title}</h1>{grade}</header>
<p>{len(beats)} shots &nbsp; · &nbsp; {len(cuts)} cuts &nbsp; · &nbsp;
{int(audit_result['unexpected_jumps'])} unexpected jumps</p>
<div class="reel">{columns}</div>
<footer><span>Band height = frame area &nbsp; / &nbsp; Warm · Cool · Other</span>
<span>Median ±{audit_result['luma_tol']:.0%} · Contrast ±1 stop · Cut ΔE &gt; {audit_result['continuity_warn_de']:.3f}</span></footer>
</main><script type="application/json" id="audit">{payload}</script></body></html>"""
    Path(out_path).write_text(document, encoding='utf-8')
