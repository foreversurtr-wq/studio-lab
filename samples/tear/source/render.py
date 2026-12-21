"""Clean Tear. Blender background build, automatic device selection, smoke and resume."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bpy
import numpy as np
import OpenImageIO as oi
import scene


def check_vendor_clean(root):
    """Reject links and unlisted files before scene.mount adds the vendor to sys.path."""
    manifest = root / scene.MANIFEST
    vendor = manifest.parent
    for path in (vendor.parent, vendor, manifest):
        if path.is_symlink():
            raise ValueError(f'Unexpected vendor symlink: {path.relative_to(root)}')
    allowed = {manifest.name} | {
        entry['dest_relpath'] for entry in json.loads(manifest.read_text(encoding='utf8'))['files']
    }
    pending = [vendor]
    while pending:
        for path in pending.pop().iterdir():
            rel = path.relative_to(vendor).as_posix()
            if path.is_symlink():
                raise ValueError(f'Unexpected vendor symlink: {rel}')
            if path.is_dir():
                pending.append(path)
            elif rel not in allowed or not path.is_file():
                raise ValueError(f'Unexpected file in vendor: {rel}')


def build(path, pins):
    if path.exists():
        raise FileExistsError(f'Preserve the original. Use --blend to render {path}')
    s = scene.build(path.parent)
    result = scene.preflight(s, path.parent, pins)
    s['preflight'] = json.dumps(result, allow_nan=False)
    print('PREFLIGHT', s['preflight'], flush=True)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                area.spaces.active.region_3d.view_perspective = 'CAMERA'
    if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True, copy=True):
        raise RuntimeError('Save failed')


def inspect(path):
    rgb = oi.ImageBuf(str(path)).get_pixels(oi.FLOAT)
    if rgb.shape != (720,1280,3) or not np.isfinite(rgb).all():
        raise ValueError(f'Bad RGB plate: {path}')
    y = rgb @ np.array([.2126,.7152,.0722], np.float32)
    mean, std, black, white = map(float, (y.mean(), y.std(), (y<.005).mean(), (y>.99).mean()))
    if not .06 < mean < .91 or std < .04 or black > .15 or white > .05:
        raise ValueError(f'Check exposure: {mean, std, black, white}')
    return dict(mean_Y=mean, std_Y=std, black=black, white=white)


def render(s, folder, frames, spec, resume):
    folder.mkdir(parents=True, exist_ok=True)
    for frame in frames:
        dst = folder / f'{frame:04d}.png'
        meta = dst.with_suffix('.json')
        settings = dict(spec, frame=frame)
        if dst.exists() or meta.exists():
            if resume and dst.is_file() and meta.is_file():
                saved = json.loads(meta.read_text(encoding="utf-8"))
                if saved['spec'] == settings and scene.sha(dst) == saved['sha256']:
                    continue
            raise FileExistsError(f'Existing or stale frame: {dst}')
        with TemporaryDirectory(dir=folder) as work:
            tmp = Path(work) / dst.name
            s.frame_set(frame)
            s.render.filepath = str(tmp)
            start = time.monotonic()
            if 'FINISHED' not in bpy.ops.render.render(write_still=True):
                raise RuntimeError(f'Render failed at F{frame}')
            entry = dict(spec=settings, seconds=round(time.monotonic()-start,3),
                         sha256=scene.sha(tmp), **inspect(tmp))
            side = Path(work) / meta.name
            side.write_text(json.dumps(entry, indent=2, allow_nan=False)+'\n', encoding="utf-8")
            os.link(tmp, dst)
            try:
                os.link(side, meta)
            except BaseException:
                dst.unlink()
                raise
            print('FRAME', json.dumps(entry), flush=True)


# Pillow lives outside Blender. Read the actual display PNGs without another view transform.
CONTACT = """
from pathlib import Path
import sys
from PIL import Image, ImageDraw, ImageFont
base = Path(sys.argv[1])
sheet = Image.new('RGB', (1656, 1056), '#142222')
draw = ImageDraw.Draw(sheet)
def label(pos, text, color, size=19):
    for face in ('/System/Library/Fonts/Supplemental/Arial Bold.ttf', 'DejaVuSans.ttf', 'arial.ttf'):
        try:
            font = ImageFont.truetype(face, size)
            break
        except OSError:
            continue
    else:
        font = ImageFont.load_default()
    draw.text(pos,text,color,font)
label((22,16), 'CLEAN TEAR     /     SCHOOL NOTICEBOARD', '#efe6d1', 26)
label((1260,21), '24 FPS     /     FOUR STILL FRAMES', '#c3b593')
for i, frame in enumerate((12,48,66,90)):
    x, y = 20+(i%2)*816, 61+(i//2)*498
    label((x,y), 'F%02d      %s' % (frame, ('PEEL','FIRST LIFT','CONTACT','RETURN')[i]), '#ed9768')
    with Image.open(base/'smoke'/('%04d.png' % frame)) as p:
        sheet.paste(p.convert('RGB').resize((800,450),Image.Resampling.LANCZOS),(x,y+30))
sheet.save(base/'smoke-contact.jpg',quality=95,subsampling=0)
"""


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--build-blend', type=Path)
    mode.add_argument('--blend', type=Path)
    todo = parser.add_mutually_exclusive_group()
    todo.add_argument('--smoke', action='store_true')
    todo.add_argument('--frames', nargs=2, type=int, metavar=('IN','OUT'))
    parser.add_argument('--samples', type=int, default=24)
    parser.add_argument('--device', choices=('AUTO','METAL','CPU','CUDA','OPTIX','HIP','ONEAPI'), default=None)
    parser.add_argument('--resume', action='store_true')
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    path = (args.blend or args.build_blend).resolve()
    root = path.parent
    if path.suffix != '.blend' or args.samples < 1 or (args.smoke and args.samples != 24):
        parser.error('Expected .blend path, positive samples and 24 spp for smoke.')
    if args.frames and not 0 <= args.frames[0] < args.frames[1] <= 96:
        parser.error('Frame range must lie in [0,96).')
    check_vendor_clean(root)
    pins = scene.mount(root)
    if args.build_blend:
        build(path, pins)
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    s = bpy.context.scene
    if (s.name != 'Clean Tear' or s.camera.name != 'Cam_Board'
            or s['manifest_sha256'] != scene.sha(root / scene.MANIFEST)
            or s['scene_sha256'] != scene.sha(HERE / 'scene.py')
            or json.loads(s['preflight'])['seek_drift'] != 0
            or any(not bpy.data.images[n].packed_file for n in ('Silver print','Concert inks'))):
        raise ValueError('Invalid or stale packed shot')
    print('REOPENED', path, scene.sha(path), s['preflight'], flush=True)
    if not args.smoke and not args.frames:
        return
    from runtime import cycles_hardware, find_python
    backend, cards = cycles_hardware(bpy.context.preferences.addons['cycles'].preferences, args.device)
    s.cycles.device = 'CPU' if backend == 'CPU' else 'GPU'
    s.render.use_persistent_data = True
    s.cycles.samples = args.samples
    spec = dict(blend=scene.sha(path), engine=s.render.engine, camera=s.camera.name,
                manifest_sha256=s['manifest_sha256'], scene_sha256=s['scene_sha256'],
                version=bpy.app.version_string, hardware=cards, device=backend,
                res=[s.render.resolution_x, s.render.resolution_y], spp=args.samples, smoke=args.smoke)
    frames = scene.SMOKE if args.smoke else range(*args.frames)
    render(s, root / ('smoke' if args.smoke else 'frames'), frames, spec, args.resume)
    if args.smoke:
        subprocess.run([os.getenv('TEAR_PYTHON') or find_python(), '-B','-c',CONTACT,str(root)],
                       check=True)
    print('PASS', len(frames), 'frames', json.dumps(spec), flush=True)


if __name__ == '__main__':
    run()
