"""Last Warm Light • incremental production from the approved Konbini.blend.

The default is a read-only plan. --build can start a full 576-frame render.
Repeat any --shot-samples 3=48 and --recorded-dir DIR on subsequent revisions.
--test exercises this graph with tiny, isolated CPU fixtures.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORK = ROOT / ".work/konbini"
LIB = ROOT / "collections"
sys.path.insert(0, str(LIB))
from runtime import VALID_CYCLES_DEVICES, add_flow_options, find_blender, requested_device, resolve_flow

BLENDER = find_blender() or "blender"
sys.path.insert(0, str(ROOT))
from tools.incremental import ProductionGraph, Stage, plan_revision, execute_plan
from tools.job_guard import job_guard

SHOTS = ("shot01", "shot02", "shot03", "shot04")
SOUND = ("mix_manifest.json", "master.wav", "Ambience.wav", "Chime.wav", "Foley.wav",
         "Music.wav", "Space.wav", "score/automation.json", "score/Arc.mid", "score/Arc_cues.csv",
         "score/Bass_Pad.wav", "score/Motif.wav", "score/Texture.wav", "score/Space.wav")
FINAL = ("Konbini.mp4", "Konbini.receipt.json", "Konbini.qc.json", "verification.json",
         "timeline.json", "timeline.edl", "timeline.A1.edl", "timeline.fcpxml", "timeline.otio",
         "plan.json", "rolls/01.mp4", "rolls/02.mp4", "rolls/03.mp4", "rolls/04.mp4")


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def media(name):
    if name == "audio":
        return ["sound/" + file for file in SOUND]
    if name == "conform":
        return ["final/" + file for file in FINAL]
    start = SHOTS.index(name) * 144
    return [f"frames/{f:04}.{ext}" for f in range(start, start + 144) for ext in ("png", "json")]


def manifest(work, name, verify_flow=False):
    files = media(name)
    if name == "conform" and verify_flow:
        event, = (work / "final/.video-studio/plan.json").glob("event-*.json")
        files.append(event.relative_to(work).as_posix())
    return {file: sha(work / file) for file in files}


class FilmGraph(ProductionGraph):
    """One graph per revision. Each stage publishes one SHA-256 manifest.

    Keep large, resumable media in their native locations. A lost or damaged
    member invalidates the entire stage at preflight. Freeze that decision for
    this transaction so repairing the member does not invalidate its own plan.
    """
    def __init__(self, work, stages, verify_flow):
        super().__init__(work / "dag", stages)
        self.damaged = []
        for name, stage in self.stages.items():
            path = self.root / stage.output
            if path.is_file():
                try:
                    if json.loads(path.read_bytes()) == manifest(work, name, verify_flow):
                        continue
                except (FileNotFoundError, ValueError):
                    pass
                self.damaged.append(name)

    def snapshot(self):
        rows = super().snapshot()
        for name in self.damaged:
            rows[name]["disk_sha256"] = None
        return rows


def production(work, run, samples, recorded=None, source=HERE, flow=None, device="AUTO"):
    """Shared changes require a rebuilt .blend. An spp override affects only its shot."""
    stages = []
    blend = work / "Konbini.blend"
    renderer = source / "render.py"

    def add(name, command, files, params, deps=()):
        def produce(inputs, output):
            for upstream, index in inputs.upstream.items():
                if json.loads(index.read_bytes()) != manifest(work, upstream, bool(flow)):
                    raise ValueError(f"{upstream} changed before conform")
            run(command)
            hashes = manifest(work, name, bool(flow))
            if name in SHOTS:
                p = inputs.params
                expected = dict(samples=p["samples"], blend_sha256=sha(blend),
                                renderer_sha256=sha(renderer))
                backend = None
                for f in range(p["start"], p["end"]):
                    frame = f"frames/{f:04}"
                    row = json.loads((work / (frame + ".json")).read_bytes())
                    backend = backend or row.get("device")
                    if (backend not in VALID_CYCLES_DEVICES or
                            p["device"] not in ("AUTO", backend)):
                        raise ValueError(f"Wrong backend for {frame}")
                    fields = dict(expected, device=backend, frame=f, sha256=hashes[frame + ".png"])
                    if any(row.get(k) != v for k, v in fields.items()):
                        raise ValueError(f"Wrong render identity for {frame}")
            output.write_text(json.dumps(hashes, sort_keys=True) + "\n", encoding="utf-8")

        stages.append(Stage(name, name + ".json", produce, deps, tuple(map(str, files)), params))

    for i, name in enumerate(SHOTS):
        start, end = 144 * i, 144 * (i + 1)
        spp = samples.get(i + 1, 24)
        add(name, [BLENDER, "-b", str(blend), "--python-exit-code", "1", "-P", str(renderer),
                   "--", "--frames", str(start), str(end), "--samples", str(spp), "--device", device, "--resume"],
            (blend, renderer, source / "scene.py", LIB / "runtime.py"), dict(start=start, end=end, samples=spp,
                                                        blender=BLENDER, device=device))

    audio = [source / "sound.py", *(LIB / f"{m}.py" for m in (
        "audio/foley", "audio/foley_lib", "audio/mixer", "music/arc", "music/phrase",
        "music/motif", "assets/rights", "edit/cuts"))]
    args = [sys.executable, "-B", str(audio[0])]
    if recorded is not None:
        directory = recorded.resolve()
        args.extend(["--recorded-dir", str(directory)])
        audio.append(directory / "recorded_manifest.json")
        for row in json.loads(audio[-1].read_bytes()).values():
            take = (directory / row.get("file", row.get("path", "")).strip()).resolve()
            if directory not in take.parents or take.suffix.lower() != ".wav":
                raise ValueError("Expected a catalog-local WAV")
            audio.append(take)
    add("audio", args, audio, dict(rate=48000, samples=1152000, python=sys.version))
    add("conform", [sys.executable, "-B", str(source / "assemble.py"),
                    *(["--flow", str(flow)] if flow else ["--skip-flow"])],
        # Receipt hashes include the sources even when the revised stage produces identical media.
        (source / "assemble.py", source / "scene.py", source / "sound.py", blend, renderer,
         source.parent / "sidecar.json", *((flow.resolve(),) if flow else ()),
         LIB / "runtime.py", LIB / "post/color_audit.py",
         LIB / "edit/timeline.py", LIB / "edit/cuts.py", LIB / "review/qc.py",
         LIB / "review/region.py", LIB / "review/windows.py"),
        dict(frames=576, fps=24, ffmpeg="9.1"), SHOTS + ("audio",))
    return FilmGraph(work, stages, bool(flow))


def test(work):
    """Substitute only process execution. Use the real shot ranges, graph and cache checks."""
    source = work / "source"
    source.mkdir()
    for name in ("render", "sound", "scene", "assemble", "flow"):
        (source / (name + ".py")).write_text(name, encoding="utf-8")
    (work / "sidecar.json").write_text("{}", encoding="utf-8")
    blend = work / "Konbini.blend"
    blend.write_bytes(b"test scene")
    calls, samples, results = [], {}, []
    recorded = None

    def fixture(argv):
        if argv[0] == BLENDER:
            i = argv.index("--frames")
            start, end = map(int, argv[i+1:i+3])
            spp = int(argv[argv.index("--samples") + 1])
            calls.append(SHOTS[start // 144])
            (work / "frames").mkdir(exist_ok=True)
            for f in range(start, end):
                png = work / f"frames/{f:04}.png"
                png.write_bytes(f"{f} {spp}".encode())
                row = dict(frame=f, samples=spp, device="CPU", sha256=sha(png), blend_sha256=sha(blend),
                           renderer_sha256=sha(source / "render.py"))
                png.with_suffix(".json").write_text(json.dumps(row), encoding="utf-8")
            return
        name = {"sound": "audio", "assemble": "conform"}[Path(argv[2]).stem]
        calls.append(name)
        if name == "audio":
            payload = (source / "sound.py").read_bytes().split(b"#")[0]
            if "--recorded-dir" in argv:
                payload += (Path(argv[argv.index("--recorded-dir") + 1]) / "chime.wav").read_bytes()
        else:
            payload = b"".join((work / f"frames/{f:04}.png").read_bytes() for f in range(576))
            payload += (work / "sound/master.wav").read_bytes()
            event = work / "final/.video-studio/plan.json/event-1.json"
            if "--flow" in argv:
                event.parent.mkdir(parents=True, exist_ok=True)
                event.write_text('{"state":"watch"}', encoding="utf-8")
            else:
                assert "--skip-flow" in argv
                event.unlink(missing_ok=True)
        for file in media(name):
            (work / file).parent.mkdir(exist_ok=True, parents=True)
            (work / file).write_bytes(payload)

    def revision(label, expected, flow=None):
        calls.clear()
        graph = production(work, fixture, samples, recorded, source, flow)
        plan = plan_revision(graph)
        before = {p: (p.stat().st_ino, p.stat().st_mtime_ns, sha(p))
                  for name in plan["skipped"] for p in (work / f for f in media(name))}
        report = execute_plan(graph, plan)
        assert calls == report["recomputed"] == expected, (label, calls)
        for path, stamp in before.items():
            assert (path.stat().st_ino, path.stat().st_mtime_ns, sha(path)) == stamp
        results.append(dict(revision=label, recomputed=report["recomputed"], skipped=report["skipped"],
                            pruned=report["pruned"], unchanged_files=len(before),
                            conform_sha256=report["stages"]["conform"]["output_sha256"]))
        print(label, "ran", calls, "skipped", report["skipped"])

    revision("cold", [*SHOTS, "audio", "conform"])
    revision("warm", [])
    (source / "sound.py").write_text("revised chime", encoding="utf-8")
    revision("audio only", ["audio", "conform"])
    (source / "sound.py").write_text("revised chime#comment", encoding="utf-8")
    revision("same master, new receipt source", ["audio", "conform"])
    recorded = work / "takes"
    recorded.mkdir()
    (recorded / "chime.wav").write_bytes(b"take one")
    (recorded / "recorded_manifest.json").write_text('{"door_chime":{"file":"chime.wav"}}', encoding="utf-8")
    revision("recorded input dependency", ["audio", "conform"])
    samples[3] = 48
    revision("shot 03 at 48 spp", ["shot03", "conform"])
    (work / "frames/0312.png").write_bytes(b"damaged")
    revision("repair and prune identical downstream", ["shot03"])
    revision("warm after repair", [])
    assert results[-1]["conform_sha256"] == results[-3]["conform_sha256"]
    revision("enable external verification", ["conform"], source / "flow.py")
    revision("disable external verification", ["conform"])
    return dict(mode="CPU process fixtures", revisions=results)


def shot_samples(value):
    try:
        shot, spp = map(int, value.split("="))
        if 1 <= shot <= 4 and spp >= 24:
            return shot, spp
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Expected SHOT=SPP, shot 1..4, at least 24 spp")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    for name in ("test", "plan", "build"):
        mode.add_argument("--" + name, action="store_true")
    parser.add_argument("--shot-samples", action="append", type=shot_samples, default=[])
    parser.add_argument("--recorded-dir", type=Path)
    parser.add_argument("--device", default=None, choices=["AUTO", *sorted(VALID_CYCLES_DEVICES)])
    add_flow_options(parser)
    args = parser.parse_args()
    flow = resolve_flow(args)
    dag = WORK / "dag"
    if args.test:
        dag.mkdir(exist_ok=True, parents=True)
        with TemporaryDirectory(dir=dag) as folder:
            report = Path(folder) / "test.json"
            report.write_text(json.dumps(test(Path(folder)), indent=2) + "\n", encoding="utf-8")
            report.replace(dag / report.name)
        return
    samples = dict(args.shot_samples)
    if args.build:
        # This lock protects the cache. Blender and conform take the shared heavy-job lock.
        with job_guard(dag / "graph.lock", work_dir=WORK) as job:
            graph = production(WORK, job.run, samples, args.recorded_dir, flow=flow, device=requested_device(args.device))
            report = execute_plan(graph, plan_revision(graph))
    else:
        graph = production(WORK, None, samples, args.recorded_dir, flow=flow, device=requested_device(args.device))
        report = plan_revision(graph)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
