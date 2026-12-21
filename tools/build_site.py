#!/usr/bin/env python3
"""Build two self-contained browser experiences from the public collection."""
import argparse
import base64
from html import escape
import json
from pathlib import Path
import shutil
import sys
import zlib

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'tools/site'
LOTUS = ROOT / 'samples/lotus'
sys.path[:0] = [str(ROOT), str(ROOT / 'collections')]
from animation import spacing
from camera import filmfit
from edit import cuts
from lighting import flags, relight
from post import exr_relight_dag as exr
from tools.public_index import build_public_db

GROUPS = ('Dusk', 'Blade', 'Drift', 'Silk', 'Ember', 'Shore')
WIDTH, HEIGHT = 384, 192
EXPOSURE = -.26
# Crop a single still from each contact sheet. The reader shows the whole sheet.
FILMS = [
    ('konbini', 'Last Warm Light', '雨夜便利店', '从雨幕到热咖啡，让门铃先于画面带你进店。', (1280, 12, 259, 307)),
    ('lotus', 'Lotus', '荷灯', '分开调节六组光，压暗水面，留住瓷罩的亮度。', (1280, 72, 0, 1136)),
    ('scale_reveal', 'Scale Reveal', '巨构尺度揭示', '同一座建筑，三条机位路径。提灯人有多小？', (1280, 646, 84, 300)),
    ('firstlight', 'First Light', '启明', '让齿轮先咬合，把天光留到机械声落下之后。', (1280, 27, 90, 293)),
    ('key', 'Key', '钥匙', '隔着一盏台灯，两只手的停顿改变了交接的意味。', (1024, 2, 1, 507)),
    ('tear', 'Clean Tear', '撕不干净', '从纸角到残胶，用一次没撕干净的动作讲故事。', (1280, 20, 457, 607)),
]


def script_json(value):
    # Also protect against HTML comments and mixed-case closing tags.
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).replace('<', r'\u003c')


def studies():
    lens = [[filmfit.project(lens=mm, fit=fit) for fit in ('horizontal', 'vertical')]
            for mm in range(18, 65)]
    lamp, left, right = flags.example()
    shadows = []
    for i in range(-60, 61):
        point = (i / 40, 0, 0)
        rects = [flags.projected(point, lamp, [flag]) for flag in (left, right)]
        shadows.append([flags.visible(point, lamp, [left, right]),
                        *[r[0][:2] if r else (0, 0) for r in rects]])
    curves = [[f / 47 for f in range(48)]]
    curves.extend([spacing.closure(style, f) for f in range(48)] for style in ('stone', 'servo', 'slip'))
    # Uniform monochrome frames make review.qc.scan's return MAE a scalar.
    luma = [255 if f == 17 else 55 + abs(f - 20) for f in range(36)]
    return dict(lens=lens, shadows=shadows, curves=curves, luma=luma, samplesPerFrame=cuts.boundary(1, fps=12))


def area_weights(source, target):
    """Fractional pixel coverage for a separable box filter."""
    edges = np.linspace(0, source, target + 1)[:, None]
    pixels = np.arange(source)
    overlap = np.minimum(edges[1:], pixels + 1) - np.maximum(edges[:-1], pixels)
    return (np.maximum(overlap, 0) * target / source).astype(np.float32)


def pack(array):
    return base64.b64encode(zlib.compress(array.tobytes(), 9)).decode('ascii')


def light_data():
    planes = exr.read_exr_lightgroups(LOTUS / 'plates/0128.exr')
    passes = {k: v for k, v in planes.items() if k.startswith('Combined_')}
    if set(passes) != {'Combined_' + name for name in GROUPS}:
        raise ValueError(f'Unexpected light groups: {list(passes)}')
    error = exr.verify_lightgroup_additivity(planes['Noisy Image'], passes)
    if not error['relative_l2'] < 1e-5:
        raise ValueError(f'Light sum disagrees with raw image: {error}')
    groups = {name: passes['Combined_' + name] for name in GROUPS}
    settings = json.loads((LOTUS / 'source/quiet.json').read_text(encoding='utf-8'))
    quiet, _ = relight.fit(groups, settings)

    h, w, _ = planes['Combined'].shape
    y, x = area_weights(h, HEIGHT), area_weights(w, WIDTH)

    def resize(rgb):
        return (y @ rgb.transpose(2, 0, 1) @ x.T).transpose(1, 2, 0)

    # Attribute the denoised beauty to the raw groups by their linear RGB shares.
    beauty = resize(planes['Combined'])
    basis = np.stack([resize(rgb) for rgb in groups.values()])
    total = basis.sum(axis=0)
    basis *= beauty / np.maximum(total, 1e-12)
    basis[0] += np.where(total == 0, beauty, 0)
    # Log codes preserve faint water reflections. Decode before applying gains.
    scale, peak = 2048, 16
    if not (0 <= basis.min() and basis.max() <= peak):
        raise ValueError('Light data outside preview encoding range')
    codes = np.rint(255 * np.log1p(scale * basis) / np.log1p(scale * peak)).astype('u1')
    # The RGB inset is applied in the browser. A neutral ramp isolates the
    # shoulder, exposure and sRGB transfer on a shadow-dense grid.
    ramp = np.linspace(0, 1, 65536) ** 2 * peak * 8
    lut = exr.linear_to_display_srgb(np.repeat(ramp[None, :, None], 3, axis=2),
                                     exposure_ev=EXPOSURE, view='agx_inset')
    return dict(width=WIDTH, height=HEIGHT, frame=128, exposure=EXPOSURE, names=GROUPS,
                quiet=[round(quiet.get(n, 1), 9) for n in GROUPS], scale=scale, peak=peak,
                lights=pack(codes), lut=pack(np.rint(lut[0, :, 0] * 255).astype('u1')))


def gallery(samples, out):
    cards = []
    for i, (name, title, cn, hook, crop) in enumerate(FILMS, 1):
        row = samples[name]
        meta = row['sidecar']
        w, h = meta['resolution']
        asset = 'assets/' + ('lotus_lit' if name == 'lotus' else name) + '.jpg'
        source = ROOT / 'docs' / asset
        if source.resolve() != (out / asset).resolve():
            shutil.copyfile(source, out / asset)
        width, x, y, span = crop
        style = f'width:{width/span:.3%};left:{-x/span:.3%};top:{-y/span*16/9:.3%}'
        cards.append(f"""<button class="film" data-read="{escape(row['id'])}">
  <span class="still"><img src="{escape(asset)}" style="{style}" alt="{escape(cn)}"><small>0{i}</small></span>
  <span class="film-title">{escape(title)} <span lang="zh">{escape(cn)}</span></span>
  <span class="hook">{escape(hook)}</span>
  <span class="spec"><span>{int(w)} × {int(h)}</span><span>{float(meta['fps']):g} FPS</span></span>
</button>""")
    return '\n'.join(cards)


def build(out):
    (out / 'assets').mkdir(parents=True, exist_ok=True)
    db = build_public_db(ROOT)
    docs = db['docs']
    samples = {r['name']: r for r in docs if 'sidecar' in r}
    css = (TEMPLATES / 'shared.css').read_text(encoding='utf-8')

    def page(name, data, **fields):
        text = (TEMPLATES / name).read_text(encoding='utf-8')
        for key, value in dict(css=css, **fields).items():
            text = text.replace('@@' + key + '@@', str(value))
        path = out / name
        path.write_text(text.replace('@@data@@', script_json(data)), encoding='utf-8', newline='\n')
        print(f'{path}  {path.stat().st_size:,} bytes')

    page('index.html', dict(docs=docs, topics=db['topics'], demos=studies()),
         gallery=gallery(samples, out), records=len(docs), samples=len(samples),
         techniques=sum(r['id'].startswith('T') for r in docs),
         modules=sum(p.is_dir() and not p.name.startswith(('.', '_')) for p in (ROOT / 'collections').iterdir()))
    page('relight.html', light_data())
    (out / '.nojekyll').write_bytes(b'')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT / 'docs')
    build(parser.parse_args().out)
