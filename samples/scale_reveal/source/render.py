"""Build, reopen and verify the native rigs. Render only the requested span on Cycles."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scene
from scene import CAMERAS, FPS, FRAMES, RES, SMOKE, WORK, require

sys.path.insert(0, str(scene.ROOT))
from tools.job_guard import job_guard

BLEND = WORK / 'ScaleReveal.blend'
BUILD = WORK / 'build.json'
from runtime import VALID_CYCLES_DEVICES, cycles_hardware, find_blender, find_python, sheet_font

BLENDER = find_blender() or "blender"
PYTHON = find_python()
SHEET = WORK / 'comparison_3variants.jpg'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inputs():
    modules = ['directing/techniques', 'camera/moves', 'camera/cine', 'art/architecture',
               'art/dressing', 'lighting/microsurface']
    return {'scene': digest(HERE/'scene.py'),
            **{m: digest(scene.ROOT/'collections'/(m+'.py')) for m in modules}}


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def publish(job, path, data):
    tmp = job.temp_path(path)
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False)+'\n', encoding='utf8')
    os.replace(tmp, path)


def prepare(job, rigs, rebuild):
    import bpy
    pins = inputs()
    new = rebuild or not (BLEND.exists() or BUILD.exists())
    if new:
        scene.build(rigs)
        path = job.temp_path(BLEND)
        result = bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True, copy=True)
        require('FINISHED' in result, result)
    else:
        path = BLEND
        saved = read(BUILD)
        require(saved['inputs'] == pins and saved['blend_sha256'] == digest(path),
                'The rig or its sources changed. Inspect before using --rebuild.')
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    metrics = scene.verify_blender(rigs)
    require(not bpy.data.libraries and not any(i.source == 'FILE' for i in bpy.data.images),
            'Unexpected file dependency')
    if new:
        require(pins == inputs(), 'Source changed during build')
        os.replace(path, BLEND)
        publish(job, BUILD, dict(blend_sha256=digest(BLEND), inputs=pins, rigs=metrics,
                                 blender=bpy.app.version_string))
    for name, m in metrics.items():
        print('BAKED', name, 'seek', m['baked_seek_drift'], 'points', m['projections'],
              'max px', m['max_error_px'], 'crop px', m['max_coverage_error_px'], flush=True)
    return dict(blend_sha256=digest(BLEND), scene_sha256=pins['scene'],
                renderer_sha256=digest(Path(__file__)), version=bpy.app.version_string,
                resolution=list(RES), fps=FPS, samples=24, engine='CYCLES')


def inspect(path):
    import OpenImageIO as oi
    import numpy as np
    buf = oi.ImageBuf(str(path))
    rgb = buf.get_pixels(oi.FLOAT)
    require(not buf.has_error and rgb.shape == (RES[1], RES[0], 3) and np.isfinite(rgb).all(),
            f'Incomplete plate {path}')
    y = rgb @ np.array([.2126, .7152, .0722], np.float32)
    p05, p50, p95 = map(float, np.percentile(y, (5, 50, 95)))
    black, white = float((y < .005).mean()), float((y > .99).mean())
    require(p95-p05 > .13 and .025 < p50 < .88 and black < .18 and white < .04,
            (path, p05, p50, p95, black, white))
    return dict(p05=p05, median=p50, p95=p95, black=black, white=white)


def plate(name, f):
    return WORK/'frames'/name/f'{f:04d}.png'


def cached(png, spec):
    try:
        data = read(png.with_suffix('.json'))
        if data['spec'] == spec and data['sha256'] == digest(png) and data['seconds'] > 0:
            inspect(png)
            return data
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        pass
    return None


def render_one(job, s, png, spec, resume):
    import bpy
    if resume:
        prior = cached(png, spec)
        if prior:
            return prior, True
    png.parent.mkdir(parents=True, exist_ok=True)
    tmp = job.temp_path(png)
    t = perf_counter()
    s.frame_set(spec['frame'])
    s.render.filepath = str(tmp)
    status = bpy.ops.render.render(write_still=True)
    require('FINISHED' in status, (png, status))
    row = dict(spec=spec, seconds=round(perf_counter()-t, 4), sha256=digest(tmp), **inspect(tmp))
    # The digest-bearing JSON is the commit point. Interruption between renames
    # leaves a missing or mismatched record that can never authorize a skip.
    os.replace(tmp, png)
    publish(job, png.with_suffix('.json'), row)
    return row, False


def contact():
    """Run in system Python. Work in the display PNG values without a second view transform."""
    from PIL import Image, ImageDraw
    from uuid import uuid4

    data = read(BUILD)
    require(data['inputs'] == inputs() and data['blend_sha256'] == digest(BLEND), 'Stale build')
    w, h, gap, margin = 960, 540, 20, 66
    width, top, stride = 4*w+3*gap+2*margin, 162, 703
    sheet = Image.new('RGB', (width, top+3*stride+26), '#0d161f')
    draw = ImageDraw.Draw(sheet)
    ice, fog, gold = '#eef4f5', '#a2bccd', '#ffc070'
    fonts = Path('/System/Library/Fonts')

    def label(x, y, value, size, color=ice, kind='text', align='lm'):
        file = {'text': 'HelveticaNeue.ttc', 'bold': 'Supplemental/Arial Bold.ttf',
                'mono': 'Menlo.ttc', 'han': 'Hiragino Sans GB.ttc'}[kind]
        font = sheet_font(str(fonts/file), size)
        draw.text((x, y), value, color, font, anchor=align)

    right = width-margin
    label(margin, 87, '巨构尺度揭示', 72, ice, 'han')
    label(margin+487, 88, 'SCALE REVEAL', 63, ice, 'bold')
    label(right, 87, '64 m FACADE    /    1.75 m FIGURE    /    24 FPS    /    CYCLES    /    24 SPP',
          36, fog, 'mono', 'rm')
    names = ['Low pullback + tilt', 'Foreground pole pass', 'Window bay ascent']
    for j, (name, variant) in enumerate(CAMERAS.items()):
        y = top+j*stride
        draw.line((margin, y, right, y), '#3c525f', width=2)
        label(margin, y+49, '0'+str(j+1), 40, gold, 'mono')
        label(margin+100, y+47, names[j], 47, ice, 'bold')
        label(right, y+47, f'{name}    /    {variant}', 35, fog, 'mono', 'rm')
        for i, f in enumerate(SMOKE):
            x = margin+i*(w+gap)
            path = plate(name, f)
            row = read(path.with_suffix('.json'))
            spec = row['spec']
            require(spec['blend_sha256'] == data['blend_sha256'] and
                    (spec['camera'], spec['frame']) == (name, f) and row['sha256'] == digest(path),
                    f'Stale panel {name} F{f}')
            with Image.open(path) as img:
                sheet.paste(img.resize((w, h), Image.Resampling.LANCZOS), (x, y+94))
            rig = data['rigs'][name]
            angle = rig['angular_height_deg'][f]
            visible = rig['baked_vertical_coverage'][f]*100
            label(x, y+667, f'F{f:02d}', 36, gold, 'mono')
            label(x+171, y+667, f'{angle:.2f} deg', 35, ice, 'mono')
            label(x+w, y+667, f'{visible:.2f}% visible', 35, fog, 'mono', 'rm')
    tmp = SHEET.with_suffix('.'+uuid4().hex+'.jpg')
    try:
        sheet.save(tmp, quality=96, subsampling=0)
        os.replace(tmp, SHEET)
    finally:
        tmp.unlink(missing_ok=True)
    print('SHEET', SHEET, sheet.size, flush=True)


def run(args):
    import bpy
    WORK.mkdir(parents=True, exist_ok=True)
    frames = list(range(*args.frames)) if args.frames else list(SMOKE)
    start = perf_counter()
    with job_guard(work_dir=WORK, install_sigint=False) as job:
        spec = prepare(job, scene.recipes(), args.rebuild)
        if args.build_only:
            return
        backend, hardware = cycles_hardware(bpy.context.preferences.addons['cycles'].preferences, args.device)
        spec.update(device=backend, hardware=hardware)
        rows, skipped = [], 0
        for name, variant in CAMERAS.items():
            s = bpy.data.scenes[variant]
            bpy.context.window.scene = s
            s.cycles.device = 'CPU' if backend == 'CPU' else 'GPU'
            s.render.use_persistent_data = True
            for f in frames:
                row, reuse = render_one(job, s, plate(name, f),
                                        dict(spec, camera=name, frame=f), args.resume)
                skipped += int(reuse)
                rows.append(row)
                print('REUSE' if reuse else 'FRAME', name, f, row['seconds'], flush=True)
            s.render.use_persistent_data = False
        if set(SMOKE).issubset(frames):
            subprocess.run([PYTHON, '-B', str(Path(__file__).resolve()), '--sheet'],
                           check=True)
        result = dict(spec=spec, frames=frames, checked=len(rows), reused=skipped,
                      run_seconds=round(perf_counter()-start, 3),
                      plate_seconds=sum(r['seconds'] for r in rows))
        tag = f'frames_{frames[0]}_{frames[-1]+1}' if args.frames else 'smoke'
        if skipped:
            tag += '_resume'
        publish(job, WORK/(tag+'.json'), result)
        print('PASS', json.dumps(result), flush=True)


def main():
    in_blender = 'bpy' in sys.modules
    argv = sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else ([] if in_blender else sys.argv[1:])
    p = argparse.ArgumentParser(description=__doc__)
    task = p.add_mutually_exclusive_group()
    task.add_argument('--build-only', action='store_true')
    task.add_argument('--smoke', action='store_true', help='F0, F24, F48, F71 per camera (default)')
    task.add_argument('--frames', nargs=2, type=int, metavar=('FIRST', 'END'))
    task.add_argument('--sheet', action='store_true', help='Recompose from existing smoke frames')
    p.add_argument("--device", choices=["AUTO", *sorted(VALID_CYCLES_DEVICES)], default=None)
    p.add_argument("--resume", action='store_true')
    p.add_argument('--rebuild', action='store_true', help='Replace derived blend and invalidate old frames')
    args = p.parse_args(argv)
    if args.frames and not 0 <= args.frames[0] < args.frames[1] <= FRAMES:
        p.error('Expected a nonempty half-open interval in [0, 72)')
    if args.sheet:
        if in_blender:
            subprocess.run([PYTHON, '-B', str(Path(__file__).resolve()), '--sheet'], check=True)
        else:
            contact()
    elif in_blender:
        run(args)
    else:
        os.environ.setdefault("STUDIO_LAB_PYTHON", sys.executable)
        command = [BLENDER, '-b', '--factory-startup', '--python-exit-code', '1',
                   '-P', str(Path(__file__).resolve()), '--', *argv]
        raise SystemExit(subprocess.run(command).returncode)


if __name__ == '__main__':
    main()
