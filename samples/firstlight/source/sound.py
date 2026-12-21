"""《启明》First Light — editable 5 s / 24 fps / 48 kHz / 96 BPM stereo stem & score builder.

Events (default):
- F06..F44: timber beam takes mechanical load (`Wood`)
- F46 (editable `--latch-frame`, e.g. F53 = +7 frames / +14,000 samples): bronze latch locks & rings (`Latch`)
- F54..F86: multi-blade shutter slides open, letting morning light sweep the sun dial (`Shutter`)
- Beat 3.5..8.0 (96 BPM): bronze D4 overtone blooms into a resolving (or open) musical cadence (`Music`)
- Shared room impulse response (`Space`) recalculated from dry sends so shifting `--latch-frame`
  leaves untouched dry stems bit-for-bit identical while Space & optional sidechain automatically follow.
"""
from __future__ import annotations

from pathlib import Path
import argparse
import json
import sys

ROOT = Path(__file__).resolve().parents[3]
for sub in ("collections/audio", "collections/music"):
    p = str(ROOT / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import audio_bench  # noqa: E402
import mixer  # noqa: E402


def render_firstlight_audio(
    out_dir: Path,
    latch_frame: int = 46,
    cadence: str = "resolve",
    use_sidechain: bool = True,
) -> dict:
    built = audio_bench.build_firstlight_audio(
        latch_frame=latch_frame,
        cadence=cadence,
        duration_s=5.0,
        rate=48000,
        fps="24",
        use_sidechain=use_sidechain,
    )
    out_dir = Path(out_dir)
    manifest = mixer.export_session(
        out_dir,
        built["mix"],
        master_name="FirstLight.wav",
        measure_ebur128=True,
        extra={
            "project": "First Light (启明)",
            "fps": "24",
            "frames": 120,
            "bpm": 96,
            "latch_frame": latch_frame,
            "latch_sample": built["latch_sample"],
            "cadence": cadence,
            "sidechain": use_sidechain,
        },
    )
    built["motif"].export_score(out_dir / "score", built["tempo_map"], name=f"FirstLight_{cadence}", fps="24", rate=48000)
    return manifest


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path, help="Target directory for stems, master WAV, MIDI & manifest")
    p.add_argument("--latch-frame", type=int, default=46)
    p.add_argument("--cadence", choices=("resolve", "open"), default="resolve")
    p.add_argument("--no-sidechain", action="store_true")
    args = p.parse_args()
    m = render_firstlight_audio(
        args.output,
        latch_frame=args.latch_frame,
        cadence=args.cadence,
        use_sidechain=not args.no_sidechain,
    )
    print(json.dumps({"latch_frame": args.latch_frame, "ebur128": m["ebur128"], "true_peak_dbtp": m["master_true_peak_dbtp"]}, ensure_ascii=False))
