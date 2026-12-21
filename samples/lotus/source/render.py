"""Headless build and render. Frames use the movie's 0-based numbering."""
from pathlib import Path
import sys, argparse, time, json
import hashlib, os
from tempfile import TemporaryDirectory
import bpy
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lotus, lightkit

p = argparse.ArgumentParser()
p.add_argument('--frames', type=int, nargs='+')
p.add_argument('--range', type=int, nargs=2, default=(0, lotus.NFRAMES))
p.add_argument('--width', type=int, default=1920)
p.add_argument('--spp', type=int, default=16)
p.add_argument('--output', type=Path, required=True)
p.add_argument('--save', type=Path, help='write a separate native rig, including a recipe if supplied')
p.add_argument('--grade', action='store_true')
p.add_argument('--resume', action='store_true', help='reuse matching verified frames only')
p.add_argument('--exr', action='store_true')
p.add_argument('--eight', action='store_true')
p.add_argument('--recipe', type=Path, help='local JSON gains for --grade')
args = p.parse_args(sys.argv[sys.argv.index('--') + 1:])
if args.recipe and (args.exr or not args.grade):
    p.error("Use --recipe with --grade on a display render, not raw layers.")
if args.save and (args.save.exists() or args.save.suffix.lower() != '.blend'):
    p.error("--save needs a new .blend path")
if args.exr and args.grade:
    p.error("--exr exports raw named light passes. Use --grade separately.")
if args.width <= 0 or args.width % 2 or args.spp < 1:
    p.error("Choose an even positive width and at least one sample")
out = args.output.resolve()
out.mkdir(exist_ok=True, parents=True)


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


frames = list(args.frames or range(*args.range))
if len(set(frames)) != len(frames) or any(f < 0 or f >= lotus.NFRAMES for f in frames):
    p.error("Expected unique Lotus frame numbers 0–191")
if bpy.data.filepath:
    s = bpy.context.scene
    device = lightkit.device(s)
    print("Reopened", s.name, device, flush=True)
else:
    s = lotus.build()
    device = lightkit.device(s)
s.cycles.denoising_use_gpu = (s.cycles.device == 'GPU')
v = s.view_layers[0]
if (args.grade or args.save) and not bpy.data.filepath:
    lightkit.mixer(s, v, lotus.NAMES, glow=.62)
if args.recipe:
    recipe = json.loads(args.recipe.read_text(encoding="utf8"))
    lightkit.apply_gains(s.compositing_node_group, recipe['gains'])
    if 'exposure_ev' in recipe:
        s.view_settings.exposure = recipe['exposure_ev']
if args.save:
    args.save.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(args.save.resolve()), compress=True, copy=True)
if not args.grade:
    s.render.use_compositing = False
else:
    s.cycles.use_denoising = False   # Single OIDN stage inside the compositor
s.render.resolution_x = args.width
s.render.resolution_y = args.width // 2
s.cycles.samples = args.spp
if args.exr:
    s.render.image_settings.media_type = 'MULTI_LAYER_IMAGE'
    s.render.image_settings.file_format = 'OPEN_EXR_MULTILAYER'
    s.render.image_settings.color_depth = '32'
    s.render.image_settings.exr_codec = 'ZIP'
elif args.eight:
    s.render.image_settings.color_depth = '8'
# Keep raw light layers and the exact same guide passes used by --grade.
# (The render denoiser must not precede the compositor denoiser.)
if args.exr:
    v.cycles.denoising_store_passes = True
    s.cycles.use_denoising = False
inputs = {'render.py': digest(__file__), 'lotus.py': digest(lotus.__file__),
          'lightkit.py': digest(lightkit.__file__)}
if bpy.data.filepath:
    inputs['rig'] = digest(bpy.data.filepath)
if args.recipe:
    inputs['recipe'] = digest(args.recipe)
config = dict(inputs=inputs, engine=s.render.engine, blender=bpy.app.version_string,
              build=bpy.app.build_hash.decode(), device=device, backend=lightkit.device_backend(s),
              width=args.width, height=args.width // 2, spp=s.cycles.samples,
              adaptive=s.cycles.use_adaptive_sampling, threshold=s.cycles.adaptive_threshold,
              seed=s.cycles.seed, animated_seed=s.cycles.use_animated_seed,
              shutter=s.render.motion_blur_shutter, grade=args.grade, exr=args.exr,
              depth=s.render.image_settings.color_depth, exposure=s.view_settings.exposure,
              view=s.view_settings.view_transform, look=s.view_settings.look,
              fps=s.render.fps / s.render.fps_base, camera=s.camera.name)
extension = 'exr' if args.exr else 'png'
todo = []
for f in frames:
    path = out / f'{f:04d}.{extension}'
    meta = out / (path.name + '.json')
    if path.exists() or meta.exists():
        if not args.resume or not (path.is_file() and meta.is_file()):
            p.error(f"Existing or incomplete candidate {path}. Choose a fresh directory or --resume a verified pair.")
        try:
            previous = json.loads(meta.read_text(encoding='utf8'))
            if not isinstance(previous, dict) or not {'config', 'frame', 'sha256'} <= previous.keys():
                raise ValueError('Missing frame metadata')
        except (ValueError, OSError) as exc:
            p.error(f"Unreadable or incomplete frame metadata {meta}: {exc}. Use a new candidate directory.")
        if previous['config'] != config or previous['frame'] != f or previous['sha256'] != digest(path):
            p.error(f"Input, settings or content mismatch for {path}. Choose a fresh directory.")
        print("Verified", path)
    else:
        todo.append((f, path, meta))
for f, path, meta in todo:
    start = time.perf_counter()
    s.frame_set(f)
    # Both links publish complete files without replacing another worker's result.
    # A hard kill between links can leave a lone frame, never a valid resume pair.
    with TemporaryDirectory(dir=out, prefix='partial-') as staging:
        tmp = Path(staging) / path.name
        aux = Path(staging) / meta.name
        s.render.filepath = str(tmp)
        done = bpy.ops.render.render(write_still=True)
        if 'FINISHED' not in done or not tmp.is_file() or not tmp.stat().st_size:
            raise RuntimeError("Unfinished render " + str(f))
        record = dict(config=config, frame=s.frame_current, sha256=digest(tmp),
                      seconds=round(time.perf_counter() - start, 3))
        aux.write_text(json.dumps(record, indent=2, allow_nan=False), encoding='utf8')
        os.link(tmp, path)
        try:
            os.link(aux, meta)
        except BaseException:
            if path.exists() and tmp.samefile(path):
                path.unlink()
            raise
    print(f"Frame {f:04d}, {record['seconds']:.2f}s", flush=True)
