"""Two trims of the same camera rolls and the same untouched linger master."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import shutil

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORK = ROOT / ".work/key"
sys.path[:0] = [str(ROOT), str(ROOT/"collections")]
from runtime import add_flow_options, resolve_flow, find_tool
for binary in ("ffmpeg", "ffprobe"):
    os.environ.setdefault(binary.upper() + "_BIN", find_tool(binary))
FF = os.environ["FFMPEG_BIN"]
os.environ["PATH"] = str(Path(FF).parent)+os.pathsep+os.environ["PATH"]

import numpy as np
from edit.timeline import Timeline, Segment, SRGB_TO_BT709, h264_args
from review import qc, region
from audio.foley_lib import recorded_credit
from samples.key.source.scene import CAMERAS, SMOKE, FRAMES, Action
from tools.borrow import native_sources
from tools.job_guard import job_guard

WIDE, HANDS, LISTENER = CAMERAS
A, B = "CutA_Linger", "CutB_Business"
ACTION = Action("linger")
EARLY, LATE, RETURN = ACTION.release+4, ACTION.thread_cut-4, ACTION.thread_cut+2


def require(test, msg):
    if not test:
        raise ValueError(msg)


def ff(*args):
    return subprocess.check_output([FF, "-loglevel", "error", "-nostdin", "-xerror", "-y", *map(str,args)])


def render_identity(record, row, key, *, version=None, dry=False):
    """Reconcile batch, spec and frame claims before comparing different batches."""
    def setting(name, declared=None):
        values = [source[name] for source in (record, record["spec"], row) if name in source]
        if declared is not None:
            values.append(declared)
        if not values and dry and name == "version":
            return None  # Historical smoke stills did not record the Blender version.
        require(values and all(isinstance(v, str) and v.strip() and v == values[0] for v in values),
                f"Missing or conflicting {name} for {key}")
        return values[0]

    return setting("device"), setting("version", version)


def render_policy(identities, allow_mixed_devices=False):
    devices = sorted({device for device, _ in identities})
    versions = {version for _, version in identities}
    require(len(versions) == 1, "Need one consistent Blender version")
    require(allow_mixed_devices or len(devices) == 1,
            f"Mixed render devices {devices}. Use --allow-mixed-devices for a deliberate mix.")
    return dict(devices=devices, version=versions.pop(), allow_mixed_devices=allow_mixed_devices)


def roll_sources(root, out, dry, allow_mixed_devices=False):
    """Encode each continuous F0-based roll once, independently of either edit."""
    paths, evidence, identities = {}, [], set()
    info = root/"smoke.json"
    if dry:
        stats = json.loads(info.read_text(encoding="utf-8"))
        require(stats["order"] == "linger" and stats["baked_grip_m"] < 1e-6
                and stats["baked_seek"] == 0, "Use verified linger smoke output")
        blend_hash = stats["blend_sha256"]
        evidence.append(info)
        for name in CAMERAS:
            for f in ACTION.smoke_frames(name):
                key = f"{name}/{f:04}.png"
                path = root/"smoke"/key
                identities.add(check_frame(stats,key,qc.sha256(path),"smoke"))
                evidence.append(path)
    else:
        # Accept separate ranges from multiple machines. Never fill a missing frame with a hold.
        coverage = {name:set() for name in CAMERAS}
        signatures = set()
        hashes = {}
        # Older Key jobs recorded device only. Bind independently verified
        # Blender versions to those exact manifests without rewriting them.
        version_file = root/"blender-versions.json"
        versions = {}
        if version_file.is_file():
            versions = json.loads(version_file.read_text(encoding="utf-8"))
            require(isinstance(versions, dict), "Expected manifest SHA-256 to Blender version map")
            evidence.append(version_file)
        for manifest in sorted(root.glob("render-*.json")):
            raw = manifest.read_bytes()
            record = json.loads(raw)
            version = versions.get(hashlib.sha256(raw).hexdigest())
            require(record["order"] == "linger", "Mismatched performance order")
            signatures.add((record["blend_sha256"], tuple(record["resolution"]), record["samples"]))
            for key, digest in record["images"].items():
                require(key not in hashes or hashes[key] == digest, "Conflicting rendered frame "+key)
                identities.add(check_frame(record,key,digest,"render",version=version))
                hashes[key] = digest
            for name in record["rendered_cameras"]:
                coverage[name].update(range(*record["frame_range"]))
            evidence.append(manifest)
        require(len(signatures) == 1, "Need one consistent blend, resolution and sample count")
        blend_hash = next(iter(signatures))[0]
        require(all(c == set(FRAMES) for c in coverage.values()), "Missing full render manifest or range")
    policy = render_policy(identities, allow_mixed_devices)
    blend = root/"Key.blend"
    if blend.exists():
        require(qc.sha256(blend) == blend_hash, "Key.blend has changed since render")
        evidence.append(blend)
    for name in CAMERAS:
        if dry:
            still = root/"smoke"/name/f"{SMOKE[name]:04}.png"
            require(stats["images"][name]["frame"] == SMOKE[name] and
                    qc.sha256(still) == stats["images"][name]["sha256"], f"Stale smoke plate {name}")
            # Diagnostic pan over the source plate. Keep the normal freeze detector enabled.
            pan = "scale=iw+108:ih+60,crop=iw-108:ih-60:x=2*floor(n/4):y=30"
            args = ["-loop",1,"-framerate",24,"-i",still,"-vf",pan+","+SRGB_TO_BT709]
        else:
            folder = root/"frames"/name
            files = [folder/f"{f:04}.png" for f in FRAMES]
            for file in files:
                require(file.is_file() and file.stat().st_size > 0, f"Missing frame {file}")
                require(hashes.get(f"{name}/{file.name}") == qc.sha256(file), f"Wrong frame {file}")
            evidence.extend(files)
            args = ["-framerate",24,"-start_number",0,"-i",folder/"%04d.png","-vf",SRGB_TO_BT709]
        target = out/(name+".mp4")
        ff(*args, "-frames:v",216,"-fps_mode","passthrough",*h264_args(crf=10),"-an",target)
        paths[name] = target
    dims = [region.probe(p) for p in paths.values()]
    require(all(s == dims[0] for s in dims) and len(dims[0][2]) == 216, "Mismatched camera rolls")
    return paths, dims[0][:2], evidence, policy


def edit(paths, wav, size, *, touch_frame=70):
    positions = [0,18,EARLY,RETURN,186,216]
    uses = [("shop",WIDE),("place",HANDS),("reaction",LISTENER),("take",HANDS),("exit",WIDE)]
    v = [Segment(key, paths[name], (0,216), start, end, start)
         for (key,name), start, end in zip(uses, positions, positions[1:])]
    mix = Segment("locked_linger", wav, (0,216), 0,216,0)
    cues = [dict(id=event,frame=f,domain="audio") for event,f in
            [("brass",ACTION.placement),("touch",touch_frame),("bite",ACTION.thread_cut),("pickup",ACTION.pickup)]]
    a = Timeline(v, [(mix,)], fps="24", rate=48000, cues=cues, name="Key",
                 width=size[0],height=size[1])
    b = a.roll_cut("reaction", LATE-EARLY)
    require(a.audio == b.audio and a.cues == b.cues and a.frames == b.frames == 216, "Unlock")
    require(a.cuts == [18,EARLY,RETURN,186] and b.cuts == [18,LATE,RETURN,186], "Unexpected trim")
    for f in FRAMES:
        left, right = (next(s for s in tl.video if s.at <= f < s.stop) for tl in [a,b])
        require((left.source != right.source) == (EARLY <= f < LATE) and
                left.at == left.start and right.at == right.start, f"Source time slipped at F{f}")
    return {A:a, B:b}


def audio(path):
    raw = ff("-i",path,"-map","0:a:0","-f","s32le","-")
    return np.frombuffer(raw,dtype="<i4").reshape(-1,2)


def frames(path):
    raw = ff("-i",path,"-map","0:v:0","-vf","scale=96:54:flags=area,format=rgb24",
             "-fps_mode","passthrough","-f","rawvideo","-")
    return np.frombuffer(raw, np.uint8).reshape((216,54,96,3)).astype(np.int16)


def comparison(out):
    # Columns bracket the changed interval. Top is A, bottom B.
    tile = "select='eq(n,33)+eq(n,115)+eq(n,140)',scale=480:270,tile=3x1:padding=3:color=black"
    jpg = out/"comparison.jpg"
    ff("-i",out/(A+".mp4"),"-i",out/(B+".mp4"),"-filter_complex",
       f"[0:v]{tile}[a];[1:v]{tile}[b];[a][b]vstack=inputs=2[pair]",
       "-map","[pair]","-frames:v",1,"-q:v",2,"-update",1,jpg)
    return jpg


def validate_provenance(info):
    """Check source and event credits, including copies on exported tracks."""
    sources = info["sources"]
    names = {"Room","Guqin","Air"} | {Path(f).stem for f in info["files"]}
    expected = {"key_place", "hand_linger", "key_pickup", "thread_snip"}
    require((names | expected) <= sources.keys() and len(info["events"]) == len(expected),
            "Incomplete audio sources")
    for row in sources.values():
        require(isinstance(row, dict) and row.get("source_kind") in ("recorded", "temp_sketch")
                and isinstance(row.get("provenance"), str) and row["provenance"].strip(),
                "Missing audio provenance")
        if row["source_kind"] == "recorded":
            recorded_credit(row)
    events = {e.get("event_id"): e for e in info["events"] if isinstance(e, dict)}
    require(events.keys() == expected, "Missing or duplicate event credit")
    for copies in (events, info.get("stems", {}), info.get("stem_stats", {})):
        for name, row in copies.items():
            require(name in sources and isinstance(row, dict) and
                    all(row.get(k) == sources[name].get(k)
                        for k in ("source_kind", "provenance", "license_id", "sha256")),
                    f"Conflicting credit for {name}")


def locked_master(root):
    """Freeze one sound.py export across preview and production. Reject stale or partial audio."""
    folder = root/"audio"
    wav = folder/"Key_linger.wav"
    manifest = folder/"mix_manifest.json"
    if not wav.exists() and not manifest.exists():
        from samples.key.source import sound
        sound.render_key_audio(folder, order=ACTION.order)
    info = json.loads(manifest.read_text(encoding="utf-8"))
    spec = info["extra"]
    require((info["rate"], info["samples"], spec["order"], spec["fps"], spec["frames"],
             spec["release_frame"], spec["snip_frame"], spec["pickup_frame"]) ==
            (48000,432000,ACTION.order,"24",216,ACTION.release,ACTION.thread_cut,ACTION.pickup),
            "The locked mix does not belong to this performance")
    require(qc.sha256(wav) == info["files"][wav.name], "Linger master has changed")
    require(info["master_true_peak_dbtp"] <= -3 and
            -19 <= info["ebur128"]["integrated_lufs"] <= -17, "Wrong master level")
    validate_provenance(info)
    return wav, manifest


def check_frame(record, key, digest, mode, *, version=None):
    row = record["checked"][key]
    camera, filename = key.split("/")
    require(row["spec"] == record["spec"] and row["spec"]["mode"] == mode
            and row["spec"]["order"] == record["order"] and row["spec"]["fps"] == 24
            and row["spec"]["blend_sha256"] == record["blend_sha256"]
            and row["spec"]["resolution"] == record["resolution"]
            and row["spec"]["samples"] == record["samples"]
            and row["frame"] == int(filename[:-4]) and row["camera"] == camera
            and row["sha256"] == digest, "Wrong frame identity: "+key)
    lo, mid, hi = row["p05"], row["median"], row["p95"]
    require(0 <= lo <= mid <= hi <= 1 and .025 <= mid <= .93 and hi >= .13
            and hi-lo >= .12 and 0 <= row["black"] <= .15 and 0 <= row["white"] <= .025,
            "Unverified exposure: "+key)
    return render_identity(record, row, key, version=version, dry=mode == "smoke")


def check_events(scan, tl, *, dry=False, hold_unique=False):
    require(scan["comparison"]["ok"] and scan["cuts"] == tl.cuts and
            scan["scanned"] == scan["frames"] == tl.frames, scan["comparison"])
    def allowed(e):
        if e["kind"] == "luma_jump" and e.get("frame") in tl.cuts:
            return True
        # Visitor intentionally pins the key still on the counter during [placement, release).
        # Permit a low-motion freeze flag there only in full render when every PNG SHA is unique.
        if (not dry and hold_unique and e["kind"] == "freeze"
                and ACTION.placement <= e["review"][0] < e["review"][1] <= ACTION.release):
            return True
        return False
    unexpected = [e for e in scan["events"] if not allowed(e)]
    require(not unexpected, f"Unexpected QC events: {unexpected[:5]}")


def flow_plan(out, label, size):
    plan = out/(label+".flow.json")
    plan.write_text(json.dumps(dict(intent="Review the timing of the handoff",
        fps="24", frames=216, audio=True, cfr=True, width=size[0], height=size[1],
        shots=[{"id":label,"in":0,"out":216,"audio":True,"require_evidence":True,
                "check":"Verify the cut, the silk break and the locked sound."}]),indent=2), encoding="utf-8")
    return plan


def flow_check(out, label, plan, receipt, flow):
    # flow.py independently verifies native evidence. Do not auto-accept.
    env = dict(os.environ,PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable,"-B",str(flow),str(plan),"check",label,
                           str(out/(label+".mp4")),"--evidence",str(receipt)],
                          cwd=out,env=env,capture_output=True,text=True)
    require(proc.returncode == 0, f"Video Studio check failed: {proc.stderr} {proc.stdout}")
    events = sorted((out/".video-studio"/plan.name).glob("event-*.json"))
    event = json.loads(events[-1].read_text(encoding="utf-8"))
    sha = qc.sha256(receipt)
    require(event["job"] == label and event["state"] == "watch"
            and event["proof"][receipt.name] == sha, "Missing native evidence")
    return dict(flow=event["state"], receipt_sha256=sha, flow_event=str(events[-1].relative_to(out)))


def run(root, dry, overwrite=False, allow_mixed_devices=False, *, flow=None):
    root = root.resolve()
    out = root/("dry-run" if dry else "final")
    require(not out.is_symlink(), "Refusing linked output directory")
    if out.exists() and not overwrite:
        raise FileExistsError(f"{out} already exists. Pass --overwrite to replace it.")
    backup = out.with_name(out.name+".prev")
    older = out.with_name(out.name+".prev.1")
    expired = out.with_name(out.name+".prev.2")
    pending = out.with_name(out.name+".pending")
    require(not pending.exists() and not pending.is_symlink(), f"Unfinished overwrite at {pending}")
    previous = out.exists()
    if previous:
        require(out.is_dir(), "Output must be a directory")
        for path in (backup, older, expired):
            require(not path.is_symlink() and (not path.exists() or path.is_dir()),
                    f"Unsafe backup directory: {path}")
        if expired.exists():  # Retry interrupted pruning before moving any live output.
            shutil.rmtree(expired)
        had_backup = backup.exists()
    created = False
    try:
        if previous:
            out.rename(pending)
        out.mkdir(parents=True)
        created = True
        assemble(root,out,dry,allow_mixed_devices,flow=flow)
        # Only reversible renames until the verified replacement is committed.
        if previous:
            if had_backup:
                if older.exists():
                    older.rename(expired)
                backup.rename(older)
            pending.rename(backup)
    except BaseException:
        if previous and not pending.exists():
            raise  # Original still in place, or the last rename already succeeded.
        if created and out.is_dir():
            shutil.rmtree(out)
        if previous:
            pending.rename(out)
            if had_backup and not backup.exists():
                older.rename(backup)
            if expired.exists():
                expired.rename(older)
        raise
    if previous:
        if expired.exists():
            shutil.rmtree(expired)
        # Older releases used uuid4().hex for overflow backups.
        for path in root.glob(backup.name+"-*"):
            if (re.fullmatch(r"[0-9a-f]{32}", path.name[len(backup.name)+1:])
                    and not path.is_symlink() and path.is_dir()):
                shutil.rmtree(path)
                print("Pruned legacy backup", path)
        print("Previous candidate preserved at", backup)


def assemble(root, out, dry, allow_mixed_devices=False, *, flow=None):
    stats = dict(mode="smoke plate pan proxies" if dry else "full animation",
                 action=[Action(k).check() for k in ("linger","take_first")],
                 changed=[EARLY,LATE], audio_lead=RETURN-ACTION.thread_cut, cuts={})
    wav, manifest = locked_master(root)
    stats["master_sha256"] = qc.sha256(wav)
    paths, size, evidence, stats["render_inputs"] = roll_sources(root, out, dry, allow_mixed_devices)
    master = audio(wav)
    require(master.shape == (432000,2), "Bad master")
    # Portable timeline exports canonicalize symlinks to shared audio.
    touch_frame = json.loads(manifest.read_text(encoding="utf-8"))["extra"].get("touch_frame", 70)
    plans = edit(paths,wav.resolve(),size,touch_frame=touch_frame)
    sources = {str(p):frames(p) for p in paths.values()}
    mixes, pictures = {}, {}
    deps = [*evidence,*paths.values(),wav,manifest,*native_sources(HERE)]
    for label, tl in plans.items():
        assets = tl.export(out/label)
        require(Timeline.load(assets["json"]) == tl, "Cannot reopen cut")
        deps.extend(assets.values())
        movie = tl.render(out/(label+".mp4"))
        check = qc.av_report(movie)
        # Cam_Hands' fast macro tilt from the bitten thread back to the key peaks at
        # RGB MAE ~33.2 (F139-145), whereas all editorial cuts span 61.8-77.6.
        scan = qc.scan(movie, tl, tolerance=0, cut=42)
        require(check["sync"] and check["samples"] == 432000 and not check["silent"] and
                not check["clipped_samples"] and scan["frames"] == 216, (label,check))
        mixes[label], pictures[label] = audio(movie), frames(movie)
        require(mixes[label].shape == master.shape, "Decoder sample count changed")
        # Source identity is checked for every frame even on a low-contrast cut.
        expected = np.concatenate([sources[s.source][s.start:s.end] for s in tl.video])
        mae = np.abs(pictures[label]-expected).mean(axis=(1,2,3))
        require(mae.max() < 3, f"{label} mismatched camera roll at {mae.argmax()}")
        hold_unique = not dry and len({
            qc.sha256(root/"frames/Cam_Hands"/f"{f:04}.png")
            for f in range(ACTION.placement, ACTION.release)
        }) == (ACTION.release - ACTION.placement)
        check_events(scan, tl, dry=dry, hold_unique=hold_unique)
        require(-19 <= check["integrated_lufs"] <= -17 and check["true_peak_dbfs"] <= -3,
                "Master loudness or peak outside limits")
        qcfile = out/(label+".qc.json")
        qcfile.write_text(json.dumps(scan,indent=2)+"\n", encoding="utf-8")
        deps.append(qcfile)
        stats["cuts"][label] = dict(frames=scan["frames"],planned=tl.cuts,detected=scan["cuts"],
                                  matched=scan["comparison"]["ok"], unexpected_events=0, source_max_mae=float(mae.max()),
                                  listener_frames=tl.video[2].end-tl.video[2].start, **check)
    stats["pcm_max_delta"] = int(np.abs(mixes[A].astype(np.int64)-mixes[B]).max())
    stats["pcm_vs_master"] = int(np.abs(master.astype(np.int64)-mixes[A]).max())
    require(stats["pcm_max_delta"] == stats["pcm_vs_master"] == 0, "Mix differs from locked master")
    d = np.abs(pictures[A]-pictures[B]).mean(axis=(1,2,3))
    stats["outside_mae_max"] = float(np.max(np.r_[d[:EARLY],d[LATE:]]))
    stats["inside_mae_mean"] = float(d[EARLY:LATE].mean())
    require(stats["outside_mae_max"] < 3 and stats["inside_mae_mean"] > 8, "Wrong change interval")
    jpg = comparison(out)
    stats["comparison"] = dict(rows=[A,B],frames=[33,115,140])
    report = out/"measurements.json"
    report.write_text(json.dumps(stats,indent=2)+"\n", encoding="utf-8")
    deps.extend([jpg,report])
    reviews = {}
    for label in plans:
        path = out/(label+".receipt.json")
        candidate = out/(label+".mp4")
        plan = flow_plan(out,label,size)
        rec = qc.write_receipt(path, candidate, [os.path.relpath(p,out) for p in [*deps,plan]],
                               tester="Key edit verification 1", metadata=stats)
        require(qc.verify_receipt(path, candidate) == rec, "Receipt verification")
        reviews[label] = (dict(flow="skipped", receipt_sha256=qc.sha256(path)) if flow is None
                          else flow_check(out,label,plan,path,flow))
        print(label, len(rec["files"]), "verified files", rec["candidate_sha256"])
    for name, review in reviews.items():
        stats["cuts"][name].update(review)
    stats["flow"] = "skipped" if flow is None else "watch"
    (out/"report.json").write_text(json.dumps(stats,indent=2)+"\n", encoding="utf-8")
    print("KEY EDIT PASS", json.dumps(stats,ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run",action="store_true", help="Use verified smoke stills only")
    parser.add_argument("--root",type=Path,default=WORK)
    parser.add_argument("--overwrite",action="store_true", help="Keep the previous candidate in a .prev sibling")
    parser.add_argument("--allow-mixed-devices", action="store_true",
                        help="Allow different render devices with one shared Blender version")
    add_flow_options(parser)
    args = parser.parse_args()
    flow = resolve_flow(args)
    with job_guard(work_dir=args.root):
        run(args.root,args.dry_run,args.overwrite,args.allow_mixed_devices,flow=flow)
