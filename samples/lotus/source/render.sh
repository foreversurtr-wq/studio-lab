#!/bin/bash
# Render the editable rig in fresh processes. Pass --resume only for matching, verified frames.
set -eu
if [ "$#" -lt 1 ]; then
  echo "Usage: bash render.sh FRAMES_DIRECTORY [--recipe PATH] [--spp N] [--width N]" >&2
  exit 2
fi
here="$(cd "$(dirname "$0")" && pwd)"
blender_bin="${BLENDER_BIN:-/Applications/Blender.app/Contents/MacOS/Blender}"
if [ ! -x "$blender_bin" ]; then blender_bin=blender; fi
rig="${LOTUS_RIG:-$here/../rig/LOTUS.blend}"
frames="$1"
shift
mkdir -p "$frames"
for ((start=0; start<192; start+=16)); do
  "$blender_bin" -b --factory-startup --disable-autoexec -noaudio "$rig" \
    --python-exit-code 1 -P "$here/render.py" -- --grade --width 1600 --spp 18 \
    --range "$start" "$((start+16))" --output "$frames" "$@"
done
