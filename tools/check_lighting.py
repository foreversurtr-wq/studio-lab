#!/usr/bin/env python3
"""Fast deterministic sanity check for Studio Lab lighting modules (<2s, no Metal needed)."""
import subprocess, sys
from tempfile import TemporaryDirectory
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collections"))
from runtime import find_blender_python

BPY = find_blender_python()

def check_syntax():
    files = sorted(
        list((ROOT / 'collections/lighting').glob('*.py'))
        + list((ROOT / 'samples').glob('*/source/*.py'))
    )
    for p in files:
        compile(p.read_text(encoding='utf-8'), str(p), 'exec')
    print(f'Syntax OK: {len(files)} Python files')

def check_fast_cpu_benches():
    if not BPY:
        print('Skip Blender Python benches (set BLENDER_PYTHON to enable)')
        return
    for script, label in [
        (ROOT / 'collections/lighting/optics_bench.py', 'optics_bench'),
        (ROOT / 'collections/lighting/rhythm.py', 'rhythm'),
        (ROOT / 'collections/lighting/portals.py', 'portals'),
    ]:
        if script.exists():
            with TemporaryDirectory() as tmp:
                args = [tmp] if label == "optics_bench" else []
                r = subprocess.run([BPY, "-B", str(script), *args], cwd=ROOT, capture_output=True, text=True)
            if r.returncode != 0:
                sys.stderr.write(r.stdout + r.stderr)
                raise SystemExit(r.returncode)
            first = (r.stdout.strip().splitlines() or ['OK'])[0]
            print(f'{label}: {first}')

def check_masters_untouched():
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
        ['git', 'status', '--porcelain', '--', *masters],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    if r.stdout.strip():
        raise SystemExit(f'Master asset modified:\n{r.stdout}')
    print('Master assets untouched OK')

if __name__ == '__main__':
    check_syntax()
    check_fast_cpu_benches()
    check_masters_untouched()
