#!/usr/bin/env python3
"""Fast deterministic sanity check across Studio Lab pillars (no GPU needed).

Checks:
1. Python syntax across every module in `collections/` and `samples/*/source/`.
2. Phase 1 Lighting fast CPU benches, including G05 detail and G14/G16 controls.
3. Phase 2 Wave 1 fast CPU benches (`audio_bench --test`, `camera_motion_bench --test`,
   and existing `duck.py`, `phrase.py`, `cuts.py`, `spacing.py`, `phase.py`).
4. First Light sound revision, Key action orders, Konbini's scene and incremental
   pipeline, and the three Scale Reveal camera rigs.
5. Master assets (`LOTUS.blend`, `荷灯.mp4`) strictly untouched in Git.
6. R08 and P05 regressions, job admission, isolated edit/QC, and candidate hygiene.
7. A02 catalog retrieval through the lab.py CLI.
"""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "collections"))
from runtime import find_blender_python

BPY = find_blender_python()
PY3 = os.getenv("STUDIO_LAB_PYTHON") or sys.executable
NO_SKIPS = False


def _skip(reason: str) -> None:
    if NO_SKIPS:
        raise SystemExit(f"FAILED [--no-skips]: {reason}")
    print(f"Skip {reason}")


def _run(cmd: list[str], label: str, *, summary_line: int | None = -1, env=None) -> None:
    child_env = dict(os.environ if env is None else env)
    child_env.setdefault("PYTHONUTF8", "1")
    r = subprocess.run(cmd, cwd=ROOT, env=child_env, capture_output=True, encoding="utf-8")
    if r.returncode != 0:
        sys.stderr.write(f"FAILED [{label}]:\n{r.stdout}{r.stderr}\n")
        raise SystemExit(r.returncode)
    lines = [ln for ln in r.stdout.strip().splitlines() if ln.strip()]
    # unittest reports results on stderr. Its stdout can include deliberately
    # failing controls or cache-skip counters (e.g. incremental_bench).
    skipped = re.findall(r"\bskipped=\s*(\d+)", r.stderr)
    if skipped:
        for line in r.stderr.splitlines():
            if "... skipped " in line or "skipped=" in line:
                print(f"{label}: {line}")
        if NO_SKIPS and any(int(count) for count in skipped):
            raise SystemExit(f"FAILED [--no-skips]: {label} reported skipped tests")
        return
    if r.stderr.rstrip().endswith("\nOK"):
        ran = next((line for line in r.stderr.splitlines() if line.startswith("Ran ")), "")
        tail = f"PASS {ran[4:].partition(' in ')[0]}".rstrip()
    elif summary_line is None:
        tail = "PASS"
    else:
        tail = lines[summary_line][:140] if lines else "OK"
    print(f"{label}: {tail}")


def check_syntax() -> None:
    files = sorted(
        list((ROOT / "collections").rglob("*.py"))
        + list((ROOT / "samples").glob("*/source/*.py"))
        + list((ROOT / "tools").glob("*.py"))
    )
    for p in files:
        compile(p.read_text(encoding="utf-8"), str(p), "exec")
    print(f"Syntax OK: {len(files)} Python files")


def check_phase1_lighting() -> None:
    _run([PY3, "-B", "collections/lighting/rhythm_portal_bench.py", "--test"],
         "lighting/rhythm_portal_bench", summary_line=0)
    _run([PY3, "-B", "samples/glint/source/render.py", "--test"], "glint/detail")
    _run([PY3, "-B", "samples/shaft/source/measure.py", "--test"], "shaft/outer_ring")
    if not BPY:
        _skip("Blender Python lighting benches (set BLENDER_PYTHON to enable)")
        return
    # Keep all 13 checks, including the EXR and 4:2:0 round trips, off the shared work tree.
    with TemporaryDirectory(prefix="studio-optics-") as tmp:
        _run([str(BPY), "-B", "collections/lighting/optics_bench.py", tmp],
             "lighting/optics_bench", summary_line=-2)
    for args, label in [
        ([str(BPY), "-B", "collections/lighting/rhythm.py"], "lighting/rhythm"),
        ([str(BPY), "-B", "collections/lighting/portals.py"], "lighting/portals"),
        ([str(BPY), "-B", "collections/lighting/caustics_bench.py", "--test"], "lighting/caustics_cpu"),
    ]:
        _run(args, label)


def media_python() -> str:
    try:
        probe = subprocess.run([PY3, "-B", "-c", "import numpy, soundfile, PIL"], capture_output=True)
    except OSError as exc:
        raise SystemExit("Check STUDIO_LAB_PYTHON and run pip install -r requirements.txt") from exc
    if probe.returncode:
        raise SystemExit("Missing media dependencies. Run pip install -r requirements.txt "
                         "or set STUDIO_LAB_PYTHON to the prepared interpreter.")
    return PY3


def check_phase2_pillars(python: str) -> None:
    for args, label in [
        ([python, "-B", "collections/audio/audio_bench.py", "--test"], "audio/audio_bench"),
        ([python, "-B", "collections/audio/v02_sound_bench.py", "--test"], "audio/v02_sound_bench"),
        ([python, "-B", "collections/audio/spatial_ir_bench.py", "--test"], "audio/spatial_ir_bench"),
        ([python, "-B", "collections/audio/scene_mix_bench.py", "--test"], "audio/scene_mix_bench"),
        ([PY3, "-B", "collections/camera/camera_motion_bench.py", "--test"], "camera/motion_bench_cpu"),
        ([PY3, "-B", "collections/directing/v02_directing_bench.py", "--test"], "directing/v02_directing_bench"),
        ([PY3, "-B", "collections/directing/techniques_ext_bench.py", "--test"], "directing/techniques_ext_bench"),
        ([PY3, "-B", "collections/directing/storyboard_bench.py", "--test"], "directing/storyboard_bench"),
        ([PY3, "-B", "collections/art/v02_art_anim_bench.py", "--test"], "art/v02_art_anim_bench"),
        ([PY3, "-B", "collections/art/nature_bench.py", "--test"], "art/nature_bench"),
        ([PY3, "-B", "collections/art/lod_bench.py", "--test"], "art/lod_bench"),
        ([PY3, "-B", "collections/art/industrial_pbr_bench.py", "--test"], "art/industrial_pbr_bench"),
        ([PY3, "-B", "collections/directing/product_film_bench.py", "--test"], "directing/product_film_bench"),
        ([PY3, "-B", "collections/animation/choreography_bench.py", "--test"], "animation/choreography_bench"),
        ([PY3, "-B", "collections/post/color_script_bench.py", "--test"], "post/color_script_bench"),
        ([PY3, "-B", "collections/post/exr_relight_dag_bench.py", "--test"], "post/exr_relight_dag_bench"),
        ([python, "-B", "collections/music/adaptive_score_bench.py", "--test"], "music/adaptive_score_bench"),
        ([PY3, "-B", "collections/edit/cuts.py"], "edit/cuts_legacy"),
        ([PY3, "-B", "collections/animation/spacing.py", "--frames", "48"], "animation/spacing_legacy"),
        ([PY3, "-B", "collections/mechanics/phase.py"], "mechanics/phase_legacy"),
        ([PY3, "-B", "collections/music/phrase.py"], "music/phrase_legacy"),
    ]:
        _run(args, label)


def check_firstlight() -> None:
    # Run sound.py through the assembly path, including sidechain and WAV readback.
    from samples.firstlight.source.assemble import sound_check

    with TemporaryDirectory(prefix="studio-sound-") as folder:
        original = Path.cwd()
        try:
            os.chdir(folder)
            result = sound_check(46)
        finally:
            os.chdir(original)
    fixed = {"Wood", "Shutter", "Room", "Music_Chime", "Music_Drone_unkeyed_neutral",
             "Music_NoMelody", "Music_Space"}
    if result["sample_delay"] != 14000 or not fixed.issubset(result["unchanged"]):
        raise ValueError(result)
    print(f'F46 -> F53, +{result["sample_delay"]} samples, {len(fixed)} bit-exact stems')


def check_key() -> None:
    try:
        from samples.key.source.scene import Action
    except ImportError as exc:
        raise SystemExit(f"Could not load the CPU Key action model: {exc}") from exc
    for order in ("linger", "take_first"):
        # Action.check raises on drift. Do not depend on its report's field names.
        if Action(order).check() is False:
            raise ValueError(f"Action check failed: {order}")
    print("linger and take_first passed")


def check_samples(python: str) -> None:
    # Each sample has its own scene/sound modules and edits sys.path during import.
    for fn, label in [(check_firstlight, "firstlight/sound"), (check_key, "key/action")]:
        cmd = f"from tools.check_studio import {fn.__name__} as check; check()"
        _run([python, "-B", "-c", cmd], label)
    for sample in ("konbini", "scale_reveal", "pavilion"):
        _run([python, "-B", f"samples/{sample}/source/scene.py", "--test"],
             f"{sample}/scene", summary_line=None)
    _run([python, "-B", "samples/pavilion/source/sound.py", "--test"],
         "pavilion/sound", summary_line=None)
    # pipeline.py --test publishes dag/test.json under WORK. Keep it off the live DAG.
    with TemporaryDirectory(prefix="studio-konbini-") as tmp:
        cmd = ("import sys; from pathlib import Path; from samples.konbini.source import pipeline; "
               "pipeline.WORK = Path(sys.argv.pop(1)); pipeline.main()")
        _run([python, "-B", "-c", cmd, tmp, "--test"], "konbini/incremental_pipeline",
             summary_line=None)


def check_retrieval() -> None:
    # Exercise the real CLI sorting and tie-breaks against the embedded catalog.
    queries = {
        "门快合上错牙": "T34", "焦散": "T26", "金属细纹": "T25", "声音 锁扣": "T29",
        "摄影 焦距": "T32", "滚切 剪辑": "T35", "启明": "T37", "钥匙": "T38",
        "撕不干净": "T43",
    }
    for query, expected in queries.items():
        hits = json.loads(subprocess.check_output(
            [PY3, "-B", "lab.py", "--json", "--limit", "1", *query.split()], cwd=ROOT))
        actual = hits[0]["id"] if hits else None
        if actual != expected:
            raise SystemExit(f"FAILED [A02] {query!r}: expected {expected} first, got {actual}")
    print(f"lab.py/A02: PASS {len(queries)} top-ranked results")


def check_masters_untouched() -> None:
    masters = ("samples/lotus/rig/LOTUS.blend", "samples/lotus/preview/荷灯.mp4")
    if not (ROOT / ".git").exists():
        return
    head = subprocess.run(["git", "ls-tree", "--name-only", "HEAD", "--", *masters],
                          cwd=ROOT, capture_output=True, text=True)
    index = subprocess.run(["git", "ls-files", "--", *masters],
                           cwd=ROOT, capture_output=True, text=True, check=True)
    if not head.stdout.strip() and not index.stdout.strip():
        return
    r = subprocess.run(
        ["git", "status", "--porcelain", "--", *masters],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    if r.stdout.strip():
        raise SystemExit(f"Master asset modified:\n{r.stdout}")
    print("Master assets untouched OK")


def check_qc() -> None:
    """A one-frame patch and a shifted impulse with identical stream boundaries."""
    import numpy as np

    sys.path.insert(0, str(ROOT / "collections"))
    try:
        from review import qc
    finally:
        sys.path.pop(0)

    # Move a low-contrast pattern under two off-grid patches.
    n, y, x = np.ogrid[:24, :64, :96]
    pixels = (124 + (x + y + 3*n) % 9).astype(np.uint8)
    pixels[7, 13:29, 23:39] = 255
    pixels[17, 39:55, 57:73] = 0
    with TemporaryDirectory(prefix="studio-qc-") as tmp:
        movie = Path(tmp) / "shift.mp4"
        subprocess.run([qc._binary("ffmpeg"), "-v", "error", "-f", "rawvideo",
                        "-pix_fmt", "gray", "-video_size", "96x64", "-framerate", "24", "-i", "-",
                        "-f", "lavfi", "-i", "aevalsrc='0.5*eq(n,28800)':s=48000:d=1",
                        "-c:v", "libx264", "-crf", "0", "-c:a", "alac", "-movie_timescale", "48000",
                        movie], input=pixels.tobytes(), check=True)
        events = qc.scan(movie, local_block=16, local_jump=120)["events"]
        hits = [(e["frame"], e["box"]) for e in events if e["kind"] == "local_glitch"]
        if qc.scan(movie)["events"] or hits != [(7, [23, 13, 16, 16]), (17, [57, 39, 16, 16])]:
            raise ValueError(events)
        shifted = qc.av_event_sync_check(movie, [9600])
        if (not qc.av_report(movie)["sync"] or not qc.av_event_sync_check(movie, [28800])["sync"]
                or shifted["sync"] or shifted["actual_samples"] != [28800]):
            raise ValueError(shifted)
    print("review/qc: PASS local F7/F17 and internal +19200 samples")


def check_production() -> None:
    _run([PY3, "-B", "tools/runtime_bench.py"], "tools/runtime_bench")
    _run([PY3, "-B", "tools/job_guard_bench.py", "--test"], "tools/job_guard_bench")
    _run([PY3, "-B", "-c", "from tools.check_studio import check_qc; check_qc()"], "QC")
    with TemporaryDirectory(prefix="studio-edit-review-") as tmp:
        _run([PY3, "-B", "collections/edit/edit_review_bench.py", "--test"],
             "edit/edit_review_bench", env=dict(os.environ, EDIT_REVIEW_WORK=tmp))
        if not (Path(tmp) / "report.json").is_file():
            raise RuntimeError("Edit review did not write its isolated report")


def check_release() -> None:
    for label in ("assets/assets_bench", "post/post_bench", "post/materials_bench"):
        _run([PY3, "-B", f"collections/{label}.py", "--test"], label)
    if (ROOT / "collections/assets/foley_pack_bench.py").is_file():
        _run([media_python(), "-B", "collections/assets/foley_pack_bench.py", "--test"],
             "assets/foley_pack_bench")
    else:
        _skip("assets/foley_pack_bench (not present)")
    for label in ("directing/directing_bench", "edit/roundtrip_bench",
                  "review/temporal_bench", "post/shot_audit"):
        script = f"collections/{label}.py"
        if (ROOT / script).is_file():
            if label == "post/shot_audit":
                has_edits = (ROOT / ".work/firstlight/edits").is_dir()
                flags = ["--test", "--strict"] if has_edits else ["--test"]
            else:
                flags = ["--test"]
            _run([PY3, "-B", script, *flags], label)
        else:
            _skip(f"{label} (not present)")
    if (ROOT / ".git").exists():
        _run([PY3, "-B", "tools/borrow_bench.py", "--test"], "tools/borrow_bench")
    else:
        _skip("tools/borrow_bench (requires Git history)")
    if (ROOT / "tools/review_deck_bench.py").is_file():
        _run([PY3, "-B", "tools/review_deck_bench.py", "--test"], "tools/review_deck_bench")
    else:
        _skip("tools/review_deck_bench (not present)")
    if (ROOT / "tools/incremental_bench.py").is_file():
        _run([PY3, "-B", "tools/incremental_bench.py", "--test"], "tools/incremental_bench")
    else:
        _skip("tools/incremental_bench (not present)")
    if (ROOT / "tools/public_index_bench.py").is_file():
        _run([PY3, "-B", "tools/public_index_bench.py", "--test"], "tools/public_index_bench")
    else:
        _skip("tools/public_index_bench (not present)")
    _run([PY3, "-B", "tools/site_bench.py", "--test"], "tools/site_bench")
    _run([PY3, "-B", "tools/release_audit.py"], "tools/release_audit")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-skips", action="store_true", help="Fail if any check or test is skipped")
    NO_SKIPS = parser.parse_args().no_skips
    python = media_python()
    check_syntax()
    check_retrieval()
    check_phase1_lighting()
    check_phase2_pillars(python)
    check_samples(python)
    check_masters_untouched()
    check_production()
    check_release()
