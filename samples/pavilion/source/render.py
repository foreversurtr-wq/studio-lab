"""Build and verify Pavilion, render half-open Cycles spans, or compare eight smoke plates."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve()
HERE = SCRIPT.parent
sys.path.insert(0, str(HERE))
import scene
from scene import FPS, FRAMES, MODES, RES, ROOT, SMOKE, WORK, require

sys.path.insert(0, str(ROOT))
from tools.job_guard import job_guard

from runtime import VALID_CYCLES_DEVICES, cycles_hardware, find_blender, find_python, sheet_font

BLENDER = find_blender() or "blender"
PYTHON = find_python()
BLEND = WORK / 'Pavilion.blend'
BUILD = WORK / 'build.json'
SHEET = WORK / 'comparison_2x4.jpg'
SHEET_CMD = [PYTHON, '-B', str(SCRIPT), '--sheet']


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inputs():
    modules = ('animation/choreography', 'animation/expressive', 'animation/motion',
               'art/nature', 'camera/moves', 'camera/cine', 'directing/staging')
    return {'scene': digest(HERE / 'scene.py'),
            **{m: digest(ROOT / 'collections' / (m + '.py')) for m in modules}}


def spec(build):
    """Common plate identity. The assembler checks the same fields before encoding."""
    return dict(blend_sha256=build['blend_sha256'], scene_sha256=build['inputs']['scene'],
                renderer_sha256=digest(SCRIPT), version=build['blender'], resolution=list(RES),
                fps=FPS, samples=24, engine='CYCLES')


def plate(mode, f):
    return WORK / 'frames' / mode / f'{f:04d}.png'


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def publish(job, path, data):
    tmp = job.temp_path(path)
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n', encoding='utf8')
    os.replace(tmp, path)


def checked_build():
    import numpy as np
    require(BLEND.is_file() and BUILD.is_file(), 'Missing build pair. Use --build-only --rebuild.')
    build = read(BUILD)
    require(build['inputs'] == inputs() and build['blend_sha256'] == digest(BLEND),
            'Stale scene. Inspect sources and use --rebuild.')
    # The graphs and lock counters are part of the comparison, too.
    for mode in MODES:
        saved = build['rigs'][mode]
        expected = scene.test_mode(mode)
        require(saved['baked_seek_drift'] == saved['baked_lock_penetration'] == 0.
                and saved['lock_frames'] == expected['lock_frames']
                and abs(saved['onset_cv']-expected['onset_cv']) < 1e-9, mode + ' build metrics')
        for key, series in scene.rig(mode).items():
            require(np.shape(saved[key]) == (FRAMES,)
                    and np.allclose(series, saved[key], rtol=0., atol=1e-9), mode + ' ' + key)
    return build


def prepare(job, rebuild):
    import bpy
    fresh = rebuild or not (BLEND.exists() or BUILD.exists())
    if fresh:
        pins = inputs()
        scene.build()
        for s in bpy.data.scenes:
            s.cycles.device = 'CPU'
        path = job.temp_path(BLEND)
        result = bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True, copy=True)
        require('FINISHED' in result, result)
    else:
        path, build = BLEND, checked_build()
        require(build['blender'] == bpy.app.version_string, 'Blender version changed. Use --rebuild.')
    status = bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    require('FINISHED' in status and not bpy.data.libraries
            and not any(i.source == 'FILE' for i in bpy.data.images), 'Invalid or linked scene')
    rigs = scene.verify_blender()
    for mode in MODES:
        s = bpy.data.scenes[mode]
        require(s.cycles.samples == 24 and not s.cycles.use_adaptive_sampling
                and s.view_settings.view_transform == 'AgX'
                and s.view_settings.look == 'AgX - Medium High Contrast', mode + ' render settings')
    if fresh:
        require(pins == inputs(), 'Inputs changed during build')
        build = dict(blend_sha256=digest(path), inputs=pins, rigs=rigs, blender=bpy.app.version_string)
        os.replace(path, BLEND)
        publish(job, BUILD, build)
    for mode in MODES:
        print('BAKED', mode, 'seek', rigs[mode]['baked_seek_drift'], flush=True)
    return build


def inspect(path):
    import numpy as np
    import OpenImageIO as oi
    buf = oi.ImageBuf(str(path))
    rgb = buf.get_pixels(oi.FLOAT)
    require(not buf.has_error and rgb.shape == (RES[1], RES[0], 3) and np.isfinite(rgb).all(),
            f'Incomplete RGB plate {path}')
    y = rgb @ np.array([.2126, .7152, .0722], np.float32)
    p05, p50, p95 = map(float, np.percentile(y, (5, 50, 95)))
    black, white = float((y < .005).mean()), float((y > .99).mean())
    require(p95-p05 > .13 and .025 < p50 < .88 and black < .18 and white < .04,
            (path, p05, p50, p95, black, white))
    return dict(p05=p05, median=p50, p95=p95, black=black, white=white)


def cached(png, expected):
    try:
        row = read(png.with_suffix('.json'))
        if row['spec'] == expected and row['seconds'] > 0 and row['sha256'] == digest(png):
            inspect(png)
            return row
    except (OSError, TypeError, KeyError, ValueError, RuntimeError):
        pass
    return None


def render_one(job, s, expected, resume):
    import bpy
    png = plate(s.name, expected['frame'])
    if resume:
        prior = cached(png, expected)
        if prior:
            return prior, True
    png.parent.mkdir(parents=True, exist_ok=True)
    tmp = job.temp_path(png)
    start = perf_counter()
    s.frame_set(expected['frame'])
    s.render.filepath = str(tmp)
    result = bpy.ops.render.render(write_still=True, scene=s.name)
    require('FINISHED' in result, (png, result))
    row = dict(spec=expected, seconds=round(perf_counter()-start, 4), sha256=digest(tmp),
               **inspect(tmp))
    # Publish the hash-bearing receipt last. A torn pair cannot authorize a resume.
    os.replace(tmp, png)
    publish(job, png.with_suffix('.json'), row)
    return row, False


def contact():
    """Pair like frames across columns, preserving the full display-referred image."""
    from PIL import Image, ImageDraw
    build = checked_build()
    common = spec(build)
    w, h, pad, gap, top, stride = 800, 450, 44, 44, 197, 530
    width = 2 * (w + pad) + gap
    sheet = Image.new('RGB', (width, top + len(SMOKE)*stride), '#0c191b')
    draw = ImageDraw.Draw(sheet)
    ivory, mist = '#f6f1df', '#aec2bf'

    def label(x, y, text, size, color=ivory, family='Menlo', anchor='lm'):
        font = sheet_font('/System/Library/Fonts/' + family + '.ttc', size)
        draw.text((x, y), text, color, font, anchor=anchor)

    label(pad, 60, '万象神宫', 52, family='Hiragino Sans GB')
    label(pad+244, 60, 'Pavilion Unfold', 48, family='HelveticaNeue')
    label(width-pad, 62, '1280 × 720   /   24 FPS   /   CYCLES   /   24 SPP',
          25, mist, anchor='rm')
    draw.line((pad, 111, width-pad, 111), '#3b5553', width=2)
    hardware = None
    for i, mode in enumerate(MODES):
        x = pad + i * (w + gap)
        rig = build['rigs'][mode]
        accent = ('#82d1ca', '#ffc46a')[i]
        label(x, 155, ('A   CAD   /   Uniform', 'B   Cinema   /   Golden')[i], 30, accent)
        label(x+w, 155, f"Onset CV  {rig['onset_cv']:.3f}", 24, mist, anchor='rm')
        for j, f in enumerate(SMOKE):
            y = top + j*stride
            path = plate(mode, f)
            row = read(path.with_suffix('.json'))
            if hardware is None:
                hardware = row['spec']['hardware']
                common['device'] = row['spec']['device']
                require(common['device'] in VALID_CYCLES_DEVICES, 'Unknown backend')
            require(hardware and row['spec'] == dict(common, scene=mode, frame=f, hardware=hardware)
                    and row['sha256'] == digest(path) and row['seconds'] > 0, f'Stale panel {path}')
            with Image.open(path) as image:
                require((image.format, image.mode, image.size) == ('PNG', 'RGB', RES), path)
                sheet.paste(image.resize((w, h), Image.Resampling.LANCZOS), (x, y))
            locks = sum(frame <= f for frame in rig['lock_frames'])
            label(x, y+h+33, f'F{f:03d}', 26, accent)
            label(x+118, y+h+33, f"Open {100*rig['mean_open'][f]:5.1f}%    Locks {locks:2d}/12", 24)
            label(x+w, y+h+33, f"Z {rig['camera_z'][f]:5.2f} m", 24, mist, anchor='rm')
    with TemporaryDirectory(dir=WORK) as temp:
        path = Path(temp) / SHEET.name
        sheet.save(path, quality=96, subsampling=0)
        os.replace(path, SHEET)
    print('SHEET', SHEET, sheet.size, flush=True)


def run(args):
    import bpy
    WORK.mkdir(parents=True, exist_ok=True)
    start = perf_counter()
    with job_guard(work_dir=WORK, install_sigint=False) as job:
        build = prepare(job, args.rebuild)
        if args.build_only:
            print('PASS', BLEND, build['blend_sha256'], flush=True)
            return
        frames = list(range(*args.frames)) if args.frames else list(SMOKE)
        backend, hardware = cycles_hardware(bpy.context.preferences.addons['cycles'].preferences, args.device)
        common = dict(spec(build), device=backend, hardware=hardware)
        rows, skipped = [], 0
        for mode in MODES:
            s = bpy.data.scenes[mode]
            bpy.context.window.scene = s
            s.cycles.device = 'CPU' if backend == 'CPU' else 'GPU'
            s.render.use_persistent_data = True
            for f in frames:
                row, reuse = render_one(job, s, dict(common, scene=mode, frame=f), args.resume)
                skipped += int(reuse)
                rows.append(row)
                print('REUSE' if reuse else 'FRAME', mode, f, row['seconds'], flush=True)
            s.render.use_persistent_data = False
        if set(SMOKE).issubset(frames):
            job.run(SHEET_CMD)
        result = dict(spec=common, frames=frames, checked=len(rows), reused=skipped,
                      run_seconds=round(perf_counter()-start, 3),
                      plate_seconds=sum(r['seconds'] for r in rows))
        tag = f'frames_{frames[0]}_{frames[-1]+1}' if args.frames else 'smoke'
        publish(job, WORK / (tag + ('_resume' if skipped else '') + '.json'), result)
        print('PASS', json.dumps(result), flush=True)


def main():
    in_blender = 'bpy' in sys.modules
    argv = sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else ([] if in_blender else sys.argv[1:])
    p = argparse.ArgumentParser(description=__doc__)
    task = p.add_mutually_exclusive_group(required=True)
    task.add_argument('--build-only', action='store_true', help='Build and seek both scenes on CPU')
    task.add_argument('--smoke', action='store_true', help='F0, F48, F96, F143 per scene')
    task.add_argument('--frames', nargs=2, type=int, metavar=('FIRST', 'END'))
    task.add_argument('--sheet', action='store_true', help='Recompose from existing smoke frames')
    p.add_argument("--device", choices=["AUTO", *sorted(VALID_CYCLES_DEVICES)], default=None)
    p.add_argument("--resume", action='store_true', help='Skip verified plates only')
    p.add_argument('--rebuild', action='store_true', help='Replace the derived blend')
    args = p.parse_args(argv)
    if args.frames and not 0 <= args.frames[0] < args.frames[1] <= FRAMES:
        p.error(f'Expected a nonempty half-open interval in [0, {FRAMES})')
    if args.sheet:
        if in_blender:
            subprocess.run(SHEET_CMD, check=True)
        else:
            contact()
    elif in_blender:
        run(args)
    else:
        os.environ.setdefault("STUDIO_LAB_PYTHON", sys.executable)
        command = [BLENDER, '-b', '--factory-startup', '--python-exit-code', '1',
                   '-P', str(SCRIPT), '--', *argv]
        raise SystemExit(subprocess.run(command).returncode)


if __name__ == '__main__':
    main()
