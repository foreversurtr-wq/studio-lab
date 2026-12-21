#!/bin/bash
# Usage: bash export.sh FRAMES_DIRECTORY NEW_FILE.mp4 [MIX.wav]
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
if [ "$#" -lt 2 ]; then
  echo "Usage: bash export.sh FRAMES_DIRECTORY NEW_FILE.mp4 [MIX.wav]" >&2
  exit 2
fi
frames="$1"
dest="$2"
mix="${3:-$here/../audio/Lotus.wav}"
ffmpeg_bin="${FFMPEG_BIN:-/opt/homebrew/bin/ffmpeg}"
if [ ! -x "$ffmpeg_bin" ]; then ffmpeg_bin=ffmpeg; fi
for ((i=0; i<192; i++)); do
  name="$(printf '%04d.png' "$i")"
  if [ ! -s "$frames/$name" ]; then echo "Missing $name" >&2; exit 1; fi
done
mkdir -p "$(dirname "$dest")"
# Keep the AgX sRGB transfer from the PNGs. Convert only the range and matrix.
"$ffmpeg_bin" -hide_banner -loglevel warning -xerror -nostdin -n \
  -framerate 24 -start_number 0 -i "$frames/%04d.png" -i "$mix" -map 0:v:0 -map 1:a:0 \
  -vf 'scale=in_range=full:out_range=tv:out_color_matrix=bt709:flags=lanczos+accurate_rnd+full_chroma_int,format=yuv420p,setsar=1' \
  -c:v libx264 -preset slow -crf 14 -g 48 -profile:v high -threads 5 \
  -color_primaries bt709 -color_trc iec61966-2-1 -colorspace bt709 -color_range tv \
  -c:a aac -b:a 256k -ar 48000 -ac 2 -t 8 -video_track_timescale 24000 \
  -metadata 'title=荷灯 • Lotus' -metadata 'album=Studio Lab | 光影 01' \
  -movflags +faststart+write_colr "$dest"
