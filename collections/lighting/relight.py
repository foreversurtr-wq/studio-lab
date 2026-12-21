"""Scene-linear Cycles light mixer. Uses the Python shipped with Blender 5.2.

Supports multipart and interleaved RGB OpenEXR channels. The control set is
discovered by name. The opaque raw beauty is kept as an independent reference.
"""
from pathlib import Path
import argparse
import json
import os
import sys

import numpy as np

LUMA = np.array([.2126, .7152, .0722], dtype=np.float32)


def load_exr(path, layer="ViewLayer", *, with_beauty=False, with_guides=False):
    """Optionally append the original vector/color denoising guides to the result."""
    import OpenImageIO as oiio
    handle = oiio.ImageInput.open(str(path))
    if not handle:
        raise OSError(oiio.geterror())
    channels = {}
    size = None
    try:
        part = 0
        while handle.seek_subimage(part, 0):
            spec = handle.spec()
            for i, key in enumerate(spec.channelnames):
                prefix = layer + "."
                if not key.startswith(prefix):
                    continue
                name, _, chan = key[len(prefix):].rpartition(".")
                guide = with_guides and name in ('Denoising Albedo', 'Denoising Normal')
                if chan not in (('X', 'Y', 'Z') if name == 'Denoising Normal' else ('R', 'G', 'B')):
                    continue
                if not (guide or name.startswith("Combined_") or name in ("Combined", "Noisy Image")):
                    continue
                rect = (spec.x, spec.y, spec.width, spec.height)
                if size and rect != size:
                    raise ValueError("Incompatible data windows")
                size = rect
                if chan in channels.setdefault(name, {}):
                    raise ValueError("Duplicate channel " + key)
                channels[name][chan] = (part, i)
            part += 1

        def rgb(name):
            components = "XYZ" if name == "Denoising Normal" else "RGB"
            source = [channels[name][c] for c in components]
            if len(set(p for p, i in source)) != 1:
                raise ValueError("RGB should occupy one EXR part")
            q = source[0][0]
            indices = [i for p, i in source]
            lo, hi = min(indices), max(indices)
            view = handle.read_image(q, 0, lo, hi + 1, oiio.FLOAT)
            if view is None:
                raise OSError(handle.geterror())
            values = np.ascontiguousarray(view[:, :, [i - lo for i in indices]])
            if not np.isfinite(values).all():
                raise ValueError("Non-finite value in pass " + name)
            return values
        groups = {n[9:]: rgb(n) for n in channels if n.startswith("Combined_")}
        if not groups:
            raise ValueError(f"No Combined_* passes in {layer} (verify --layer)")
        ref = rgb("Noisy Image") if "Noisy Image" in channels else None
        result = (groups, ref)
        if with_beauty:
            result += (rgb("Combined") if "Combined" in channels else None,)
        if with_guides:
            guides = {key: rgb(key) for key in ('Denoising Albedo', 'Denoising Normal')
                      if key in channels}
            result += (guides,)
        return result
    finally:
        handle.close()


def _store(path, array, names, fmt=None):
    import OpenImageIO as oiio
    if fmt is None:
        fmt = oiio.FLOAT
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    h, w, c = array.shape
    spec = oiio.ImageSpec(w, h, c, fmt)
    spec.channelnames = names
    if path.suffix.lower() == '.exr':
        spec.attribute("compression", "zip")
        spec.attribute("oiio:ColorSpace", "lin_rec709_scene")
    output = oiio.ImageOutput.create(str(path))
    if not output or not output.open(str(path), spec):
        raise OSError("Cannot create " + str(path))
    try:
        if not output.write_image(np.ascontiguousarray(array)):
            raise OSError(output.geterror())
    finally:
        output.close()


def pack(path, groups, ref, layer="ViewLayer", *, beauty=None, guides=None):
    """Keep raw light passes and optional RGB/XYZ OIDN guides in full precision."""
    labels = [f"Combined_{n}" for n in groups]
    data = list(groups.values())
    if ref is not None:
        labels.append("Noisy Image")
        data.append(ref)
    if beauty is not None:
        labels.append('Combined')
        data.append(beauty)
    names = [f"{layer}.{p}.{c}" for p in labels for c in "RGB"]
    for key, guide in (guides or {}).items():
        components = {'Denoising Albedo': 'RGB', 'Denoising Normal': 'XYZ'}[key]
        names.extend(f"{layer}.{key}.{c}" for c in components)
        data.append(guide)
    _store(path, np.concatenate(data, axis=2), names)


def mix(groups, gains=None):
    """gains are energy multipliers. Black corresponds to a muted group."""
    gains = {} if gains is None else gains
    unknown = set(gains).difference(groups)
    if unknown:
        raise KeyError("Unknown passes " + str(sorted(unknown)))
    result = np.zeros_like(next(iter(groups.values())), dtype=np.float32)
    for key, value in groups.items():
        factor = float(gains.get(key, 1.))
        if factor < 0 or not np.isfinite(factor):
            raise ValueError("Gains must be finite and non-negative")
        result += value * np.float32(factor)
    return result


def error(groups, ref):
    if ref is None:
        return None
    delta = mix(groups).astype('float64') - ref
    return dict(relative_l2=float(np.sqrt(np.sum(delta * delta) / max(1e-32, np.sum(np.square(ref, dtype='float64'))))),
                max_abs=float(abs(delta).max()), mae=float(abs(delta).mean()))


def processor(config=None):
    if not config:
        config = os.environ.get("STUDIO_OCIO")
    if not config:
        base = Path(sys.executable).resolve()
        for folder in base.parents:
            path = folder / "datafiles/colormanagement/config.ocio"
            if path.is_file():
                config = path
                break
    if not config:
        raise FileNotFoundError('Set STUDIO_OCIO to Blender 5.2 config.ocio')
    import PyOpenColorIO as ocio
    cfg = ocio.Config.CreateFromFile(str(config))
    look = ocio.LookTransform(src='Linear Rec.709', dst='Linear Rec.709',
                              looks='AgX - Medium High Contrast')
    display = ocio.DisplayViewTransform(src='Linear Rec.709', display='sRGB', view='AgX')
    return cfg.getProcessor(ocio.GroupTransform(transforms=[look, display])).getDefaultCPUProcessor()


def view(rgb, exposure=0, config=None):
    data = np.ascontiguousarray(rgb * (2.**exposure), dtype=np.float32)
    processor(config).applyRGB(data)
    return data.clip(0, 1)


def meter(groups, box):
    """Normalized (left,top,right,bottom) to a row of mean scene-linear Y."""
    if len(box) != 4 or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1):
        raise ValueError("Expected a nonempty box in the unit square")
    h, w = next(iter(groups.values())).shape[:2]
    x0, y0, x1, y1 = np.rint(np.multiply(box, [w, h, w, h])).astype(int)
    if x0 == x1 or y0 == y1:
        raise ValueError("Empty pixel region")
    return np.array([v[y0:y1, x0:x1].mean((0, 1), dtype='float64') @ LUMA for v in groups.values()])


def fit(groups, settings, locked=None):
    """Fit requested regional changes in linear Y. Tiny systems only.

    Enumerate positive supports for at most eight free lamps. This is exact
    non-negative least squares with a ridge prior around the native gain of 1.
    The diagnostics refer to the optical measurements before regularization.
    """
    free = settings["free"]
    locked = locked or {}
    if not 1 <= len(free) <= 8 or len(set(free)) != len(free):
        raise ValueError("Choose one to eight distinct free lights")
    if set(free) & set(locked) or (set(locked) | set(free)) - set(groups):
        raise ValueError("Check free, locked and available groups")
    idx = [list(groups).index(n) for n in free]
    others = np.array([locked.get(n, 1.) if n not in free else 0. for n in groups])
    stops = settings['regions']
    if not stops:
        raise ValueError("Missing regions")
    mat = np.stack([meter(groups, item['box']) for item in stops])
    base = mat.sum(axis=1)
    if np.any(base <= 1e-7):
        raise ValueError("Dark measurement region")
    b = base * np.exp2([item['delta_ev'] for item in stops])
    weights = np.array([item.get('weight', 1.) for item in stops]) / base
    lam = float(settings.get('prior', .002))
    if lam < 0 or np.any(weights <= 0) or not np.isfinite(b).all():
        raise ValueError("Invalid weights, prior or target")
    A = mat[:, idx] * weights[:, None]
    n = len(free)
    rank = int(np.linalg.matrix_rank(A))
    M = np.vstack((A, np.eye(n) * np.sqrt(lam)))
    goal = np.r_[(b - mat @ others) * weights, np.ones(n) * np.sqrt(lam)]
    best = np.zeros(n)
    err = goal @ goal
    for mask in range(1, 1 << n):
        keep = [j for j in range(n) if mask >> j & 1]
        x = np.zeros(n)
        x[keep] = np.linalg.lstsq(M[:, keep], goal, rcond=None)[0]
        if x.min() < 0:
            continue
        r = M @ x - goal
        if r @ r < err:
            best, err = x, r @ r
    gains = {**locked, **dict(zip(free, map(float, best)))}
    actual = mat @ others + mat[:, idx] @ best
    report = {'rank': rank, 'free_count': n, 'condition': float(np.linalg.cond(A)) if rank == n else None,
              'identifiable': rank == n, 'gains': gains,
              'regions': [{'label': reg.get('label', ''), 'target_ev': reg['delta_ev'],
                           'actual_ev': float(np.log2(max(y, 1e-20) / x))}
                          for reg, x, y in zip(stops, base, actual)]}
    return gains, report


def compose_sequence(scene, source, frames, variants, *, layer='ViewLayer'):
    """Blender only. Feed unmodified multilayer EXRs into a copy of the native mixer.

    variants maps new output directories to linear gains. Keep the original tree,
    precision, exposure, OIDN guides and lens effects. No active Render Layers
    nodes are left during composition. Use in a dedicated background process.
    """
    from contextlib import ExitStack
    from tempfile import TemporaryDirectory
    import bpy
    import OpenImageIO as oiio
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import lightkit
    finally:
        sys.path.pop(0)
    frames = list(frames)
    if not variants or not frames or len(frames) != len(set(frames)):
        raise ValueError('Need unique frame numbers and at least one variant')
    files = {f: Path(source).resolve()/f'{f:04d}.exr' for f in frames}
    if not all(path.is_file() for path in files.values()):
        raise FileNotFoundError("Incomplete EXR sequence")
    targets = {Path(d).resolve(): gains for d, gains in variants.items()}
    if len(targets) != len(variants) or any(d.exists() for d in targets):
        raise FileExistsError("Use a distinct new folder for every variant")
    original = scene.compositing_node_group
    rl = original.nodes.get('01  /  Cycles') if original else None
    if not rl or rl.type != 'R_LAYERS' or sum(n.type == 'R_LAYERS' for n in original.nodes) != 1:
        raise ValueError('Expected exactly one named Cycles Render Layers node')
    expected = {l.from_socket.name for l in original.links if l.from_node == rl and l.from_socket.enabled}
    if not {'Denoising Normal', 'Denoising Albedo'} <= expected:
        raise ValueError('Need a mixer with both guide inputs')
    r = scene.render
    fmt = r.image_settings
    saved_render = {k: getattr(r, k) for k in ('resolution_percentage', 'resolution_x',
                    'resolution_y', 'filepath', 'use_compositing')}
    saved_format = {k: getattr(fmt, k) for k in ('media_type', 'file_format', 'color_mode', 'color_depth')}
    old_frame = scene.frame_current, scene.frame_subframe
    with ExitStack() as cleanup:
        stage = {}
        for d in targets:
            d.parent.mkdir(parents=True, exist_ok=True)
            stage[d] = Path(cleanup.enter_context(TemporaryDirectory(dir=d.parent, prefix='.compose-')))
        tree = original.copy()
        cleanup.callback(bpy.data.node_groups.remove, tree)
        cleanup.callback(scene.frame_set, old_frame[0], subframe=old_frame[1])
        cleanup.callback(setattr, scene, 'compositing_node_group', original)
        for obj, props in ((r, saved_render), (fmt, saved_format)):
            for key, value in reversed(list(props.items())):
                cleanup.callback(setattr, obj, key, value)
        scene.compositing_node_group = tree
        rl = tree.nodes['01  /  Cycles']
        required = [(l.from_socket.name, l.to_socket) for l in tree.links
                    if l.from_node == rl and l.from_socket.enabled]
        tree.nodes.remove(rl)
        node = tree.nodes.new('CompositorNodeImage')
        node.name = '01  /  Cycles'
        fmt.media_type = 'IMAGE'
        r.use_compositing = True
        r.resolution_percentage = 100
        r.image_settings.file_format = 'PNG'
        r.image_settings.color_depth = '16'
        settings = dict(blender=bpy.app.version_string, device=r.compositor_device,
                        precision=r.compositor_precision, view=scene.view_settings.view_transform,
                        look=scene.view_settings.look, exposure=scene.view_settings.exposure,
                        layer=layer, pins=sorted(expected), frames=frames)
        shape = None
        for f, path in files.items():
            scene.frame_set(f)
            info = oiio.ImageInput.open(str(path))
            if not info:
                raise OSError(str(path))
            try:
                spec = info.spec()
                dimensions = (spec.width, spec.height)
                if shape and shape != dimensions:
                    raise ValueError(f"Image size changed at {path}")
                shape = dimensions
            finally:
                info.close()
            r.resolution_x, r.resolution_y = shape
            image = bpy.data.images.load(str(path), check_existing=False)
            try:
                _ = image.size[:]  # Force pass discovery before querying sockets.
                node.image = image
                if image.type != 'MULTILAYER':
                    raise ValueError('Need a multilayer image')
                node.layer = layer
                pins = {s.name for s in node.outputs if s.enabled}
                if not expected <= pins or any(k.startswith('Combined_') for k in pins-expected):
                    raise ValueError(f"Pass set mismatch for {path}: {pins}")
                for key, socket in required:
                    tree.links.new(lightkit.enabled(node.outputs, key), socket)
                for directory, gains in targets.items():
                    lightkit.apply_gains(tree, gains)
                    r.filepath = str(stage[directory]/f'{f:04d}.png')
                    if 'FINISHED' not in bpy.ops.render.render(write_still=True):
                        raise RuntimeError('Compositor failed')
                    if not Path(r.filepath).is_file():
                        raise FileNotFoundError(r.filepath)
            finally:
                node.image = None
                bpy.data.images.remove(image)
        for directory, gains in targets.items():
            (stage[directory]/'composition.json').write_text(json.dumps(dict(settings, size=shape,
                       gains=gains, source=os.path.relpath(source, directory)), indent=2), encoding="utf-8")
        published = []
        try:
            for d, temp in stage.items():
                if d.exists():
                    raise FileExistsError(d)
                temp.rename(d)
                published.append(d)
        except BaseException:
            for d in reversed(published):
                d.rename(stage[d])
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--layer', default='ViewLayer')
    parser.add_argument('--ev', action='append', default=[], help='name=stops')
    parser.add_argument('--off', action='append', default=[], help='group to mute')
    parser.add_argument('--exposure', type=float, help='preview EV, overrides recipe')
    parser.add_argument('--recipe', type=Path, help='absolute light gains from the viewer')
    parser.add_argument('--fit', type=Path, help='regional targets in JSON')
    parser.add_argument('--pack', type=Path, help='compact, named RGB32F channels')
    parser.add_argument('--linear', type=Path, help='write RGB32F .exr')
    parser.add_argument('--preview', type=Path, help='write 16-bit sRGB .png')
    parser.add_argument('--range', type=int, nargs=2, metavar=('START', 'STOP'),
                        help='read numbered EXRs, write output directories, stop exclusive')
    args = parser.parse_args()
    dests = [p.resolve() for p in (args.pack, args.linear, args.preview) if p]
    if len(set(dests)) != len(dests) or args.image.resolve() in dests:
        parser.error('Separate input and output paths required')
    if args.range:
        if not dests or args.fit or not args.image.is_dir() or args.range[0] >= args.range[1]:
            parser.error('Provide an EXR directory, nonempty range and output folders. Fit one shared recipe first.')
        if any(d.exists() for d in dests):
            parser.error('Use fresh sequence directories')
        for f in range(*args.range):
            frame = lambda folder, ext: folder/f'{f:04d}.{ext}' if folder else None
            process(args, frame(args.image, 'exr'), frame(args.pack, 'exr'),
                    frame(args.linear, 'exr'), frame(args.preview, 'png'))
    else:
        process(args, args.image, args.pack, args.linear, args.preview)


def process(args, image, packed, linear, preview):
    groups, ref, beauty, guides = load_exr(image, args.layer, with_beauty=True, with_guides=True)
    recipe = json.loads(args.recipe.read_text(encoding='utf8')) if args.recipe else {}
    gains = recipe['gains'] if args.recipe else {}
    exposure = recipe.get('exposure_ev', 0) if args.exposure is None else args.exposure
    gains.update({k: 2.**float(v) for k, v in (p.split('=', 1) for p in args.ev)})
    gains.update({k: 0. for k in args.off})
    print(json.dumps(dict(image=image.name, guides=list(guides), passes=list(groups), raw_reconstruction=error(groups, ref))))
    if args.fit:
        gains, report = fit(groups, json.loads(args.fit.read_text(encoding='utf8')), gains)
        print(json.dumps(report, ensure_ascii=False, indent=2))
    rgb = mix(groups, gains)
    if packed:
        pack(packed, groups, ref, args.layer, beauty=beauty, guides=guides)
    if linear:
        _store(linear, rgb, ['R', 'G', 'B'])
    if preview:
        import OpenImageIO as oiio
        _store(preview, view(rgb, exposure), ['R', 'G', 'B'], oiio.UINT16)


if __name__ == '__main__':
    main()
