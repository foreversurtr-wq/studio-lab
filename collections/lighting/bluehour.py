"""Read the five historical, separate Cycles files without running old scripts.

Convert them to the same named, unclipped working channels that relight.py
uses for Lotus. No synthetic reference pass is substituted for a missing one.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import OpenImageIO as oiio
import relight

ARCHIVE = Path(__file__).resolve().parents[2] / 'studies/private/Light-Lab/rig'


def read_groups(folder, names, frame=1):
    if not names or len(names) != len(set(names)):
        raise ValueError("Expected unique pass names")
    groups = {}
    shape = None
    for name in names:
        if not name.isidentifier():
            raise ValueError("Use simple pass names")
        path = folder / f'Combined_{name}{frame:04d}.exr'
        inp = oiio.ImageInput.open(str(path))
        if not inp:
            raise OSError(str(path) + ': ' + oiio.geterror())
        try:
            s = inp.spec()
            if (s.deep or (s.x, s.y, s.full_x, s.full_y) != (0, 0, 0, 0)
                    or (s.width, s.height) != (s.full_width, s.full_height)):
                raise ValueError(f'{path}: expected flat full frame from origin')
            channels = [s.channelnames.index(c) for c in 'RGB']
            pixels = inp.read_image(oiio.FLOAT)
            if pixels is None or not np.isfinite(pixels).all():
                raise ValueError(f'{path}: unreadable or non-finite samples')
            if inp.seek_subimage(1, 0):
                raise ValueError(f'{path}: expected one part per file')
            img = np.ascontiguousarray(pixels[..., channels])
            if shape is not None and img.shape != shape:
                raise ValueError(f'Inconsistent image sizes at {path}')
            shape = img.shape
            groups[name] = img
        finally:
            inp.close()
    return groups


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--rig', type=Path, default=ARCHIVE)
    ap.add_argument('--out', type=Path, help='New folder for layers.exr and comparison stills')
    args = ap.parse_args()
    proof = json.loads((args.rig / 'proof.json').read_text(encoding="utf-8"))
    groups = read_groups(args.rig / 'linear', proof['groups'])
    h, w = groups['Sky'].shape[:2]
    if [w, h] != proof['size']:
        raise ValueError('Wrong frame size')
    for k, roi in proof['roi'].items():
        values = relight.meter(groups, roi)
        reference = np.array(proof['means'][k])
        off = float(values @ np.array([name in ('Sky', 'Key', 'Practical') for name in groups]))
        print(k, 'Inner off/on without Strip', round(off, 7),
              round(off + values[list(groups).index('Inner')], 7),
              'max deviation from historical channel means', float(abs(values-reference).max()))
        if not np.allclose(values, reference, atol=1e-7, rtol=1e-6):
            raise ValueError(f'Unexpected measurements for {k}')
    if args.out:
        args.out.mkdir(exist_ok=False, parents=True)
        path = args.out / 'layers.exr'
        relight.pack(path, groups, ref=None)
        check, ref = relight.load_exr(path)
        if ref is not None or not all(np.array_equal(check[k], v) for k, v in groups.items()):
            raise ValueError('Pass round trip failed')
        for label, mute in [('base', ()), ('paper', ('Inner', 'Strip')), ('lit', ('Strip',))]:
            rgb = relight.mix(groups, {n: 0.0 for n in mute})
            relight._store(args.out / (label + '.png'), relight.view(rgb), list('RGB'), oiio.UINT16)
        print(path, '5/5 exact pass round trips. No independent raw Combined supplied.')


if __name__ == '__main__':
    main()
