"""Use the native Lotus composite tree on raw passes with no scene re-render."""
from pathlib import Path
import argparse
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'collections/lighting'))
import lightkit
import relight

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('folder', type=Path)
p.add_argument('--range', type=int, nargs=2, default=(40, 72))
p.add_argument('--take', choices=['AB', 'C', 'all'], default='all')
args = p.parse_args(sys.argv[sys.argv.index('--')+1:])
s = bpy.context.scene
print("Cycles device", lightkit.device(s), "Compositor", s.render.compositor_device, flush=True)
w = args.folder
frames = range(*args.range)
if args.take in ('AB','all'):
    relight.compose_sequence(s, w/'rawA', frames, {w/'A': {}, w/'B': {'Blade': 2.}})
if args.take in ('C','all'):
    relight.compose_sequence(s, w/'rawC', frames, {w/'C': {}})
