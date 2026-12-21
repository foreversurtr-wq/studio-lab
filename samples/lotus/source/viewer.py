"""Package two RGB32F light stacks as a local, no-network comparison instrument."""
from pathlib import Path
import base64, json, sys, zlib

import numpy as np

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[2]
sys.path.insert(0, str(LAB / 'collections/lighting'))
import relight as rel

ORDER = ['Dusk', 'Blade', 'Drift', 'Silk', 'Ember', 'Shore']
N = 65


def embed(a):
    return base64.b64encode(zlib.compress(a.tobytes(), 6)).decode('ascii')


def display_lut():
    axis = np.expm1(np.linspace(0, np.log1p(1024 * 256), N, dtype=np.float32)) / 1024
    b, g, r = np.meshgrid(axis, axis, axis, indexing='ij')
    data = np.stack((r, g, b), -1).reshape(N * N, N, 3)
    return embed(np.rint(255 * rel.view(data)).astype('uint8'))


def preview_basis(groups, beauty):
    """For preview only. Repartition the OIDN beauty by local RGB contribution.

    Redistribute a small neighbourhood's energy wherever the raw ray estimator is
    sparse. No source files are changed. Exact mixing stays in relight.mix.
    """
    def near(rgb):
        pad = np.pad(rgb, ((1, 1), (1, 1), (0, 0)), 'edge')
        return sum(pad[j:j + rgb.shape[0], i:i + rgb.shape[1]] for i in range(3) for j in range(3))
    raw = np.maximum(rel.mix(groups), 0.)
    total = raw + .135 * near(raw)
    scale = np.maximum(beauty, 0) / np.maximum(total, 1e-10)
    basis = []
    for k in ORDER:
        a = np.maximum(groups[k], 0)
        basis.append(np.ascontiguousarray((a + .135 * near(a)) * scale, dtype='<f2'))
    return np.stack(basis)


def build():
    data = {'order': ORDER, 'lut': display_lut(), 'length': N, 'planes': {}}
    for f in [128, 51]:
        layers, ref, beauty = rel.load_exr(HERE.parent / 'plates' / f'{f:04}.exr', with_beauty=True)
        if set(layers) != set(ORDER) or beauty is None:
            raise ValueError("The lotus plates require all six lights and the denoised beauty")
        data['width'] = beauty.shape[1]
        data['height'] = beauty.shape[0]
        if f == 128:
            settings = json.loads((HERE / 'quiet.json').read_text(encoding='utf8'))
            gains, info = rel.fit(layers, settings)
            data['quiet'] = [float(np.log2(gains.get(k, 1.))) for k in ORDER]
        basis = preview_basis(layers, beauty)
        print("frame", f, "half-float preview, linear RGB MAE at zero",
              np.mean(abs(beauty - basis.sum(0, dtype='float32'))))
        data['planes'][str(f)] = embed(basis)
    page = (HERE / 'panel.html.in').read_text(encoding='utf8')
    dest = HERE.parent / '荷灯调光台.html'
    dest.write_text(page.replace('/*PAYLOAD*/', json.dumps(data, separators=(',', ':'))), encoding='utf8')
    print(dest.name, round(dest.stat().st_size / 1024**2, 2), 'MiB')


if __name__ == '__main__':
    build()
