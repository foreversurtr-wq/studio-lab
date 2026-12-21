"""Blender 5.2 entry point. Build only unless --smoke or --render is explicit."""
import argparse
import hashlib
import json
import os
from time import perf_counter
from uuid import uuid4
from math import dist
from pathlib import Path
import sys
sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scene as stage
from scene import CAMERAS, FRAMES, SMOKE, GIVE, TAKE, Action, motion, microsurface

ROOT = HERE.parents[2]
WORK = ROOT / ".work/key"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def device(s, choice):
    import bpy
    if choice != "CPU":
        pref = bpy.context.preferences.addons["cycles"].preferences
        for kind in (["OPTIX", "CUDA", "METAL", "HIP", "ONEAPI"] if choice == "AUTO" else [choice]):
            try:
                pref.compute_device_type = kind
                pref.refresh_devices()
            except (TypeError, ValueError, RuntimeError):
                continue
            gpus = [d for d in pref.devices if d.type == kind]
            if gpus:
                for d in pref.devices:
                    d.use = d.type == kind
                s.cycles.device = "GPU"
                return kind + " / " + ", ".join(d.name for d in gpus)
        if choice != "AUTO":
            raise RuntimeError("No Cycles device available for "+choice)
    s.cycles.device = "CPU"
    return "CPU"


def inspect_rig(s):
    import bpy
    from mathutils import Vector
    a = Action(s["order"])
    stats = a.check()
    objects = bpy.data.objects
    names = ["Key / rigid body", "Visitor / grip", "Keeper / grip", "Offer / grip", "Visitor / lip", "Visitor / gaze",
             "Keeper / gaze", *CAMERAS]
    def state(f):
        s.frame_set(f)
        row = [v for name in names for line in objects[name].matrix_world for v in line]
        row.extend(v for n in ("Silk / visitor","Silk / keeper")
                   for v in objects[n].data.splines[0].points[-1].co)
        return row+[objects[n].data.dof.focus_distance for n in CAMERAS]

    stats["baked_seek"] = motion.seek_error(state, FRAMES)
    errors, joins = [], []
    for f in FRAMES:
        s.frame_set(f)
        for name, (_, upper, lower, _) in stage.ARMS.items():
            arm = objects[name+" / upper"].matrix_world
            fore = objects[name+" / forearm"].matrix_world
            wrist = objects[name+" / grip"].matrix_world @ Vector((-.131,.009,.033))
            joins.extend((dist(arm @ Vector((0,0,upper)),fore.translation),
                          dist(fore @ Vector((0,0,lower)),wrist)))
        k = objects[names[0]].matrix_world
        if f <= a.release or f >= a.pickup:
            grip, socket = (names[1], GIVE) if f <= a.release else (names[2], TAKE)
            hand = objects[grip].matrix_world
            for mark in [(0,0,0), (.077,0,0), (0,.018,0)]:
                errors.append(dist(hand @ Vector(mark), k @ Vector(socket.point(mark))))
        if a.placement <= f <= a.pickup:
            errors.append(dist(k.translation,stage.TABLE.position))
    stats["baked_grip_m"] = max(errors)
    stats["baked_ik_m"] = max(joins)
    def tips(f):
        s.frame_set(f)
        return [objects[n].matrix_world @ Vector(objects[n].data.splines[0].points[-1].co[:3])
                for n in ("Silk / visitor","Silk / keeper")]
    contact = tips(a.thread_cut-1)
    stats["baked_lip_m"] = max(dist(p,objects["Visitor / lip"].matrix_world.translation) for p in contact)
    stats["cut_gap_m"] = dist(*tips(a.thread_cut))
    stats["recoil_gap_m"] = dist(*tips(a.thread_cut+3))
    s.frame_set(a.release+7)
    stats["released_clearance_m"] = objects[names[1]].matrix_world.translation.z - .005
    if (stats["baked_lip_m"] >= 1e-6 or stats["cut_gap_m"] < .004 or
            stats["recoil_gap_m"] < .1 or stats["released_clearance_m"] < .05):
        raise ValueError(stats)
    stats["cameras"] = {}
    for n in CAMERAS:
        cam = objects[n]
        fc = stage.curves(cam.data)
        focus = next(c for c in fc if c.data_path == "dof.focus_distance")
        vals = [focus.evaluate(f) for f in FRAMES]
        stats["cameras"][n] = dict(curves=len(stage.curves(cam))+len(fc), focus_m=[min(vals),max(vals)])
        if len(focus.keyframe_points) < 2 or max(vals)-min(vals) < .001:
            raise ValueError(n+" has no focus rack")
    maps = [im for im in bpy.data.images if im.name.startswith("SL ")]
    if not maps or not all(im.packed_file for im in maps) or bpy.data.libraries:
        raise ValueError("External dependency or unpacked surface maps")
    stats["packed_maps"] = len(maps)
    if max(errors+joins) >= 1e-6 or stats["baked_seek"] != 0:
        raise ValueError(stats)
    return stats


def image_stats(path, resolution=None):
    import OpenImageIO as oiio
    import numpy as np
    im = oiio.ImageInput.open(str(path))
    if im is None:
        raise ValueError(f"Unreadable image {path}")
    try:
        pixels = im.read_image(format=oiio.FLOAT)
        if pixels is None or im.geterror() or pixels.ndim != 3 or pixels.shape[2] < 3:
            raise ValueError(f"Short or invalid image {path}")
        if resolution and tuple(resolution) != pixels.shape[1::-1]:
            raise ValueError(f"Wrong resolution {path}")
    finally:
        im.close()
    if not np.isfinite(pixels).all():
        raise ValueError(f"Non-finite image {path}")
    luma = pixels[:,:,:3] @ np.array([.2126,.7152,.0722])
    lo, mid, hi = np.percentile(luma, (5,50,95))
    black, white = float((luma <= .001).mean()), float((luma >= .999).mean())
    if hi < .13 or hi-lo < .12 or mid < .025 or mid > .93 or black > .15 or white > .025:
        raise ValueError(f"Review exposure on {path}: {lo}, {mid}, {hi}, {black}, {white}")
    return dict(p05=float(lo), median=float(mid), p95=float(hi), black=black, white=white)


def prior_records(path, name, spec):
    rows = {}
    if not path.exists():
        return rows
    with path.open("rb") as ledger:
        for line in ledger:
            try:
                row = json.loads(line)
            except (ValueError, UnicodeError):
                continue  # torn write, never authorizes a skip
            if (isinstance(row,dict) and type(row.get("frame")) is int
                    and row.get("camera") == name and row.get("spec") == spec
                    and all(spec.get(k) and row.get(k) == spec[k] for k in ("device", "version"))):
                rows[row["frame"]] = row
    return rows


def store_row(path, row):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("ab+") as log:
        if log.tell():
            log.seek(-1,2)
            if log.read(1) != b"\n":
                log.write(b"\n")
        log.write((json.dumps(row,allow_nan=False)+"\n").encode())
        log.flush()
        os.fsync(log.fileno())


def render_one(s, name, f, path, spec, ledger, prior):
    import bpy
    if prior and path.is_file() and digest(path) == prior.get("sha256"):
        try:
            measured = image_stats(path, spec["resolution"])
        except (ValueError, RuntimeError, OSError):
            pass
        else:
            return dict(prior, **measured), True
    start = perf_counter()
    s.frame_set(f)
    microsurface.calibrate(bpy.data.materials["Key / burnished brass"],s)
    temp = path.with_name(f"{path.stem}.tmp.{uuid4().hex}.png")
    try:
        s.render.filepath = str(temp)
        status = bpy.ops.render.render(write_still=True)
        if "FINISHED" not in status:
            raise RuntimeError(f"Cancelled render {name} F{f}: {status}")
        metrics = image_stats(temp,spec["resolution"])
        row = dict(frame=f,camera=name,sha256=digest(temp),seconds=perf_counter()-start,
                   device=spec["device"],version=spec["version"],spec=spec,**metrics)
        os.replace(temp,path)
        store_row(ledger,row)
        return row, False
    finally:
        temp.unlink(missing_ok=True)


def main(args):
    import bpy
    dest = args.output.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    if args.build_blend:
        s = stage.build(args.order, args.res)
        s.cycles.samples = args.samples
        blend = args.build_blend.resolve()
        blend.parent.mkdir(parents=True,exist_ok=True)
        bpy.context.preferences.filepaths.save_version = 0
        bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
        bpy.ops.wm.open_mainfile(filepath=str(blend))
    elif not bpy.data.filepath:
        raise ValueError("Supply --build-blend PATH or open Key.blend with Blender -b")
    s = bpy.context.scene
    if s.get("order") != args.order:
        raise ValueError("Wrong order for this blend")
    s.render.resolution_x, s.render.resolution_y = args.res
    s.cycles.samples = args.samples
    result = inspect_rig(s)
    result.update(resolution=args.res, samples=args.samples, blend_sha256=digest(Path(bpy.data.filepath)))
    print("KEY RIG", json.dumps(result), flush=True)
    if args.smoke or args.render:
        result["device"] = device(s, args.device)
        result["version"] = bpy.app.version_string
        print("KEY DEVICE", result["device"], flush=True)
        result["images"] = {}
        result["rendered_cameras"] = args.cameras
        result["frame_range"] = args.frames if args.render else None
        spec = dict(blend_sha256=result["blend_sha256"], order=args.order,
                    device=result["device"], version=result["version"],
                    resolution=list(args.res), samples=args.samples, fps=24,
                    mode="smoke" if args.smoke else "render", renderer_sha256=digest(Path(__file__)))
        result.update(spec=spec, checked={}, resumed=0)
        for name in args.cameras:
            s.camera = bpy.data.objects[name]
            out = dest/("smoke" if args.smoke else "frames")/name
            out.mkdir(parents=True, exist_ok=True)
            ledger = dest/"frames"/name/"frames.jsonl"
            previous = prior_records(ledger,name,spec) if args.resume else {}
            frames = Action(args.order).smoke_frames(name) if args.smoke else range(*args.frames)
            for f in frames:
                path = out/f"{f:04}.png"
                row, skipped = render_one(s,name,f,path,spec,ledger,previous.get(f))
                key = f"{name}/{path.name}"
                result["checked"][key] = row
                result["resumed"] += int(skipped)
                if args.smoke:
                    if f == SMOKE[name]:
                        result["images"][name] = row
                else:
                    result["images"][key] = row["sha256"]
                print("REUSED" if skipped else "CHECKED", key, flush=True)
    tag = "smoke" if args.smoke else "render" if args.render else "rig"
    if args.render:
        tag += "-"+"-".join(args.cameras)+f"-{args.frames[0]}-{args.frames[1]}"
    tmp = dest/(tag+".tmp."+uuid4().hex+".json")
    try:
        tmp.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n", encoding="utf-8")
        os.replace(tmp,dest/(tag+".json"))
    finally:
        tmp.unlink(missing_ok=True)
    print("KEY PASS", json.dumps({k:v for k,v in result.items() if k not in ("images","checked")}),flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--device", choices=["AUTO","METAL","CUDA","OPTIX","HIP","ONEAPI","CPU"], default="AUTO")
    p.add_argument("--order", choices=["linger","take_first"], default="linger")
    p.add_argument("--build-blend", type=Path)
    p.add_argument("--output",type=Path, default=WORK)
    p.add_argument("--cameras", nargs="+", choices=CAMERAS,default=CAMERAS)
    p.add_argument("--res", nargs=2,type=int,default=[1280,720])
    p.add_argument("--samples",type=int,default=24)
    p.add_argument("--frames", nargs=2,type=int,default=(0,216), metavar=("FIRST","END"))
    p.add_argument("--resume", action="store_true")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--smoke",action="store_true")
    mode.add_argument("--render",action="store_true")
    args = p.parse_args(sys.argv[sys.argv.index("--")+1:])
    if args.samples < 1 or min(args.res) < 1 or not 0 <= args.frames[0] < args.frames[1] <= 216:
        p.error("Check samples, resolution and half-open frame range")
    if args.render or args.smoke:
        sys.path.insert(0, str(ROOT))
        from tools.job_guard import job_guard
        with job_guard(work_dir=args.output, install_sigint=False):
            main(args)
    else:
        main(args)
