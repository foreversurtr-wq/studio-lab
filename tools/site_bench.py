#!/usr/bin/env python3
"""Regenerate the offline site and check its public data and preview math."""
import argparse
import base64
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import unquote
import zlib

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import build_site as site, public_index, release_audit

ASSETS = {'assets/' + name + '.jpg' for name in
          ('konbini', 'lotus_lit', 'scale_reveal', 'firstlight', 'key', 'tear')}


DATA = re.compile(r'<script type="application/json" id="data">(.*?)</script>', re.S)


def read_page(path):
    text = path.read_text(encoding='utf-8')
    assert not re.search(r'@@[a-z]+@@', text)
    decoded = unquote(text)
    for pattern in (release_audit.PERSONAL, *release_audit.extra_denylist(),
                    public_index.PRIVATE, public_index.MASTER, public_index.HANDOFF):
        assert not (pattern.search(text) or pattern.search(decoded)), f'Non-public data in {path.name}'
    assert not re.search(r'(?:href|src)=["\x27](?:https?:|//|\.\./)|@import |\.innerHTML', text, re.I)
    assert len(re.findall(r'</script\s*>', text, re.I)) == 2
    payload, = DATA.findall(text)
    assert '<' not in payload
    return text, json.loads(payload)


def check_published(out):
    # Compare the shipped copy without depending on BLAS or zlib byte parity.
    published = ROOT / 'docs'
    assert (published / '.nojekyll').read_bytes() == b''
    for page in ('index.html', 'relight.html'):
        expected, fresh = read_page(out / page)
        actual, saved = read_page(published / page)
        assert DATA.sub('', actual) == DATA.sub('', expected), f'Rebuild {page} after template changes'
        if page == 'index.html':
            np.testing.assert_allclose(saved['demos'].pop('curves'), fresh['demos'].pop('curves'), atol=1e-10)
            assert saved == fresh, 'Rebuild the public catalog'
        else:
            check_lights(published / page)


def check_index(out):
    text, db = read_page(out / 'index.html')
    assert set(re.findall(r'src="(assets/[^"]+)"', text)) == ASSETS
    for name in ASSETS:
        assert (ROOT / 'docs' / name).read_bytes() == (out / name).read_bytes()
    docs = db['docs']
    keys = {r['id'] for r in docs}
    assert len(keys) == len(docs) == 98
    assert all(f'{prefix}{i:02}' in keys for prefix, n in [('T', 62), ('G', 16)] for i in range(1, n+1))
    assert sum('sidecar' in r for r in docs) == 12
    assert docs == public_index.build_public_db(ROOT)['docs']
    assert set(re.findall(r'data-read="([^"]+)"', text)) <= keys
    demos = db['demos']
    assert len(demos['lens']) == 47 and demos['lens'][18] == [[1440, 300], [1365, 337.5]]
    assert demos['shadows'][60][0] == .25
    assert len(demos['curves']) == 4 and all(len(c) == 48 and c[0] == 0 and c[-1] == 1 for c in demos['curves'])
    assert demos['luma'][17] == 255 and max(demos['luma'][::5]) < 100


def unpack(encoded):
    return np.frombuffer(zlib.decompress(base64.b64decode(encoded, validate=True)), dtype='u1')


def check_lights(path):
    assert path.stat().st_size < 1_800_000
    _, data = read_page(path)
    assert data['names'] == ['Dusk', 'Blade', 'Drift', 'Silk', 'Ember', 'Shore']
    assert (data['width'], data['height'], data['frame']) == (384, 192, 128)
    np.testing.assert_allclose(data['quiet'], [.34622844, 1, 1, 1.05908499, .70562901, .54137872], atol=1e-6)
    lut = unpack(data['lut'])
    assert len(lut) == 65536 and lut[0] == 0 and lut[-1] == 254 and np.all(lut[1:] >= lut[:-1])
    codes = unpack(data['lights']).reshape(6, 192, 384, 3)
    scale, peak = data['scale'], data['peak']
    linear = np.expm1(codes / 255 * np.log1p(scale*peak)) / scale
    assert (linear.max(axis=(1, 2, 3)) > 0).all()
    # Compare the browser's decoded default mix with a direct display transform.
    mixed = linear.sum(axis=0)
    inset = .85*mixed + .15*(mixed @ [.2126, .7152, .0722])[..., None]
    displayed = lut[np.rint(np.sqrt(inset/(peak*8))*65535).astype(int)]
    beauty = site.exr.read_exr_lightgroups(site.LOTUS / 'plates/0128.exr')['Combined']
    h, w, _ = beauty.shape
    reference = (site.area_weights(h, 192) @ beauty.transpose(2, 0, 1) @ site.area_weights(w, 384).T)
    srgb = site.exr.linear_to_display_srgb(reference.transpose(1, 2, 0), exposure_ev=-.26, view='agx_inset')
    error = np.abs(displayed - np.rint(srgb * 255))
    assert error.mean() < .6 and error.max() <= 3, (error.mean(), error.max())
    return error.mean()


def test():
    attack = '</ScRiPt><script>alert(1)</script><!--'
    encoded = site.script_json({'raw': attack})
    assert '<' not in encoded and json.loads(encoded)['raw'] == attack
    with tempfile.TemporaryDirectory(prefix='studio-site-') as tmp:
        out = Path(tmp) / 'site'
        subprocess.run([sys.executable, '-B', ROOT / 'tools/build_site.py', '--out', out], check=True)
        assert (out / '.nojekyll').read_bytes() == b''
        check_index(out)
        error = check_lights(out / 'relight.html')
        check_published(out)
        print(f'PASS site: 98 docs, 12 sidecars, 6 JPEGs, 4 demos, 6 lights, '
              f'mean display error {error:.3f}/255, no private traces or script breakouts')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true', required=True)
    parser.parse_args()
    test()
