"""Konbini • Cycles plates for the approved blend. --smoke or --frames FIRST END [--resume].

Run via Blender -b .work/konbini/Konbini.blend --python-exit-code 1 -P this_file -- ...
or with ordinary Python to launch Blender. --contact only rebuilds the smoke sheet.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

sys.dont_write_bytecode = True
SCRIPT = Path(__file__).resolve()
sys.path[:0] = [str(SCRIPT.parent), str(SCRIPT.parents[3])]
from scene import CAMERAS, SIZE, SMOKE, WORK
from tools.job_guard import job_guard

sys.path.insert(0, str(SCRIPT.parents[3] / "collections"))
from runtime import VALID_CYCLES_DEVICES, cycles_hardware, find_blender, find_python, sheet_font

BLENDER = find_blender() or "blender"
PYTHON = find_python()
TITLES = ("Approach", "Rain Window", "Warm Coffee", "Beacon Pullback")


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def identity(work, samples):
    return dict(blend_sha256=sha(work / "Konbini.blend"), renderer_sha256=sha(SCRIPT),
                resolution=list(SIZE), fps=24, samples=samples)


def prior(image, spec):
    """A missing or torn commit marker never authorizes a skip."""
    try:
        record = json.loads(image.with_suffix(".json").read_bytes())
        if (isinstance(record, dict) and all(record.get(k) == v for k, v in spec.items())
                and record.get("seconds", 0) > 0 and record.get("sha256") == sha(image)):
            return record
    except (OSError, TypeError, ValueError):
        pass
    return None


def contact(work=WORK):
    from PIL import Image, ImageDraw

    spec = identity(work, 24)
    fonts = Path("/System/Library/Fonts/Supplemental")
    kanji = sheet_font(str(fonts / "Arial Unicode.ttf"), 29)
    title = sheet_font(str(fonts / "Georgia Italic.ttf"), 30)
    label = sheet_font(str(fonts / "Arial Bold.ttf"), 19)
    meta = sheet_font(str(fonts / "Arial.ttf"), 17)
    mono = sheet_font("/System/Library/Fonts/Menlo.ttc", 18)
    pad, gap, top, bar = 22, 12, 74, 43
    width, height = 4 * 640 + gap * 3 + pad * 2, top + 2 * (360 + bar) + gap + pad
    sheet = Image.new("RGB", (width, height), "#16181d")
    draw = ImageDraw.Draw(sheet)
    amber, cream, mist = "#ffc17d", "#f8ede1", "#bcbab8"
    draw.ellipse((pad, 26, pad + 20, 46), fill=amber)
    draw.text((pad + 38, 35), "雨夜便利店", font=kanji, fill=cream, anchor="lm")
    draw.text((pad + 210, 36), "Last Warm Light", font=title, fill=amber, anchor="lm")
    draw.text((width - pad, 36), "STUDIO LAB   /   v0.2      •      SMOKE      /      "
              "1280 × 720     24 FPS     24 SPP     CYCLES", font=meta, fill=mist, anchor="rm")
    for i, f in enumerate(SMOKE):
        col, row = divmod(i, 2)
        x, y = pad + col * (640 + gap), top + row * (360 + bar + gap)
        image = work / f"frames/{f:04}.png"
        row = prior(image, dict(spec, frame=f, camera=CAMERAS[col]))
        if not row or row.get("device") not in VALID_CYCLES_DEVICES:
            raise ValueError(f"Missing or stale plate F{f:03}")
        draw.rectangle((x, y, x + 639, y + bar - 1), fill="#302e30")
        draw.text((x + 15, y + 22), f"{col+1:02}", font=mono, fill=amber, anchor="lm")
        draw.text((x + 56, y + 22), TITLES[col], font=label, fill=cream, anchor="lm")
        draw.text((x + 624, y + 22), f"F{f:03}", font=mono, fill=amber, anchor="rm")
        with Image.open(image) as plate:
            if plate.size != SIZE or plate.mode != "RGB":
                raise ValueError(f"Invalid plate {image}")
            sheet.paste(plate.resize((640, 360), Image.Resampling.LANCZOS), (x, y + bar))
    dest = work / "smoke-contact.jpg"
    with TemporaryDirectory(dir=work) as tmp:
        path = Path(tmp) / dest.name
        sheet.save(path, quality=95, subsampling=0)
        with Image.open(path) as decoded:
            decoded.load()
        os.replace(path, dest)
    print("KONBINI CONTACT", dest, sheet.size, flush=True)


def check_png(path):
    import OpenImageIO as oiio
    import numpy as np
    reader = oiio.ImageInput.open(str(path))
    if reader is None:
        raise ValueError(f"Unreadable plate {path}")
    try:
        rgb = reader.read_image(format=oiio.UINT8)
        if rgb is None or reader.geterror() or rgb.shape != (SIZE[1], SIZE[0], 3):
            raise ValueError(f"Invalid HD RGB plate {path}")
    finally:
        reader.close()
    luma = rgb @ np.array([.2126, .7152, .0722], np.float32)
    if float(luma.max() - luma.min()) < 2:
        raise ValueError(f"Blank plate {path}")
    return np.percentile(luma, [5, 50, 95]).tolist()


def render(job, frames, samples, resume, requested):
    import bpy
    if Path(bpy.data.filepath).resolve() != WORK / "Konbini.blend":
        raise ValueError("Open .work/konbini/Konbini.blend first")
    dest = WORK / "frames"
    dest.mkdir(exist_ok=True)
    s = bpy.context.scene
    backend, names = cycles_hardware(bpy.context.preferences.addons["cycles"].preferences, requested)
    s.render.engine = "CYCLES"
    s.cycles.device = "CPU" if backend == "CPU" else "GPU"
    spec = dict(identity(WORK, samples), device=backend, gpus=names, version=bpy.app.version_string)
    print("KONBINI", json.dumps(spec), flush=True)
    s.render.resolution_x, s.render.resolution_y = SIZE
    s.render.resolution_percentage = 100
    s.render.use_border = False
    s.render.use_persistent_data = True
    s.render.image_settings.file_format = "PNG"
    s.render.image_settings.color_mode = "RGB"
    s.render.image_settings.color_depth = "8"
    s.render.image_settings.compression = 20
    s.cycles.samples = samples
    s.cycles.use_adaptive_sampling = False
    elapsed, reused = [], 0
    for f in frames:
        name = CAMERAS[f // 144]
        frame = dict(spec, frame=f, camera=name)
        image = dest / f"{f:04}.png"
        if resume and prior(image, frame):
            reused += 1
            print("KONBINI REUSE", f, name, flush=True)
            continue
        start = perf_counter()
        s.frame_set(f)
        s.camera = s.objects[name]
        meta = image.with_suffix(".json")
        temp, marker = job.temp_path(image), job.temp_path(meta)
        s.render.filepath = str(temp)
        if "FINISHED" not in bpy.ops.render.render(write_still=True):
            raise RuntimeError(f"Render cancelled at F{f:03}")
        frame.update(luma_p05_p50_p95=check_png(temp), sha256=sha(temp), seconds=perf_counter() - start)
        marker.write_text(json.dumps(frame, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(temp, image)
        os.replace(marker, meta)
        elapsed.append(frame["seconds"])
        print(f"KONBINI F{f:03} {name} {elapsed[-1]:.3f}s", flush=True)
    print(f"KONBINI rendered={len(elapsed)} resumed={reused} total={sum(elapsed):.3f}s", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--contact", action="store_true")
    mode.add_argument("--frames", nargs=2, type=int, metavar=("FIRST", "END"))
    parser.add_argument("--device", choices=["AUTO", *sorted(VALID_CYCLES_DEVICES)], default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--samples", type=int, default=24)
    argv = sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else sys.argv[1:]
    args = parser.parse_args(argv)
    if args.frames and not 0 <= args.frames[0] < args.frames[1] <= 576:
        parser.error("Expected 0 <= FIRST < END <= 576")
    if args.samples < 24 or (args.smoke and args.samples != 24):
        parser.error("Smoke needs exactly 24 spp. Full shots require at least 24 spp.")
    if args.contact:
        contact()
    elif "bpy" not in sys.modules and "--" not in sys.argv:
        os.environ.setdefault("STUDIO_LAB_PYTHON", sys.executable)
        subprocess.run([BLENDER, "-b", WORK / "Konbini.blend", "--python-exit-code", "1",
                        "-P", SCRIPT, "--", *argv], check=True)
    else:
        with job_guard(work_dir=WORK) as job:
            render(job, SMOKE if args.smoke else range(*args.frames), args.samples, args.resume, args.device)
            if args.smoke:
                job.run([PYTHON, "-B", SCRIPT, "--contact"])


if __name__ == "__main__":
    main()
