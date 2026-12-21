"""《撕不干净》 • Original temp_sketch. One PCM master, two sample-exact outs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

import numpy as np
import soundfile as sf

RATE, FPS, FRAMES = 48000, 24, 96
SPF = RATE // FPS
SEED = 230610
HERE = Path(__file__).resolve().parent
DEFAULT = (HERE.parent if (HERE.parent / "vendor/studio_lab").is_dir()
           else HERE.parents[2] / ".work/tear") / "sound"
SKETCH = "temp_sketch"


def sketch():
    rng = np.random.default_rng(SEED)
    size = FRAMES * SPF
    t = np.arange(size) / RATE
    events = []

    def noise(n, low, high):
        # Soft band edges keep the short fibre cracks free of filter ringing.
        f = np.fft.rfftfreq(n, 1 / RATE)
        shape = (1 - np.exp(-(f / low)**2)) * np.exp(-(f / high)**2)
        x = np.fft.irfft(np.fft.rfft(rng.normal(size=n)) * shape, n=n)
        return x / np.std(x)

    # Distant air handling, shared low end with diffuse stereo air above it.
    hall = .011 * noise(size, 85, 350) + .004 * np.sin(2 * np.pi * 100 * t)
    room = np.column_stack([hall + .005 * noise(size, 225, 1650) for _ in range(2)])
    prop = np.zeros(size)

    def friction(name, start, end, body, grain, count, band):
        a, b = start * SPF, end * SPF
        n = b - a
        env = np.sin(np.linspace(0, np.pi, n))**2
        # The broad sheet flexes continuously. Individual fibres let go in bursts.
        flutter = np.interp(np.arange(n), np.linspace(0, n, 19), rng.uniform(.25, 1, 19))
        wave = body * flutter * noise(n, 230, band)
        for _ in range(count):
            length = int(rng.uniform(.008, .044) * RATE)
            i = rng.integers(n - length)
            u = np.linspace(0, 1, length)
            crack = (1 - np.exp(-120*u)) * np.exp(-5*u) * noise(length, 970, 6600)
            wave[i:i+length] += grain * rng.uniform(.2, 1) * crack
        prop[a:b] += env * wave
        events.append(dict(id=name, frames=[start, end], source_kind=SKETCH,
                           provenance="Filtered noise, irregular granular releases"))

    friction("peel", 2, 23, .084, .159, 154, 1850)
    friction("sheet", 24, 47, .150, .048, 51, 1600)
    friction("adhere", 37, 52, .087, .072, 84, 2440)
    friction("ridge", 46, 58, .026, .041, 29, 1270)
    friction("rub", 60, 68, .104, .054, 35, 1800)
    friction("return", 78, 95, .019, .054, 28, 1490)

    # The dull contact sits on F66. Let it die before the short edit's out.
    at = 66 * SPF
    u = t[:4*SPF]
    modes = sum(g * np.sin(2*np.pi*f*u) * np.exp(-u/d)
                for f, g, d in [(169, .23, .028), (377, .11, .017), (935, .04, .009)])
    prop[at:at+len(u)] += modes + .085 * noise(len(u), 480, 2600) * np.exp(-u/.009)
    events.append(dict(id="press", frames=[66, 70], sample=at, source_kind=SKETCH,
                       provenance="Damped wooden modes and a paper transient"))

    mix = room + prop[:, None]
    # Early returns from the opposite hallway walls.
    for channel, taps in enumerate(((13, 31, 53, 78), (17, 29, 46, 71))):
        for ms, gain in zip(taps, (.24, -.14, .091, .071)):
            delay = round(ms * RATE / 1000)
            mix[delay:, channel] += gain * prop[:-delay]
    mix = .71 * np.tanh(mix * 2.0)
    # Both cuts use the same samples. De-click either side of the F72 boundary.
    for point, length in ((0, 550), (72 * SPF, 96), (size, 1100)):
        ramp = np.sin(np.linspace(0, np.pi / 2, length))[:, None]**2
        if point:
            mix[point-length:point] *= ramp[::-1]
        if point < size:
            mix[point:point+length] *= ramp
    return mix, sorted(events, key=lambda event: event["frames"][0])


def measure(x):
    cmd = [os.environ.get("FFMPEG_BIN", "ffmpeg"),
           "-hide_banner", "-nostats", "-nostdin", "-f", "f32le", "-ar", str(RATE),
           "-ac", "2", "-i", "pipe:0", "-af", "ebur128=peak=true:framelog=verbose",
           "-f", "null", "-"]
    log = subprocess.run(cmd, input=x.astype("<f4").tobytes(), check=True,
                         stderr=subprocess.PIPE).stderr.decode().rsplit("Summary:", 1)[-1]
    return dict(samples=len(x), clipped_samples=int(np.sum(np.abs(x).max(axis=1) >= .999)),
                integrated_lufs=float(re.search(r"\bI:\s+([-\d.]+) LUFS", log)[1]),
                true_peak_dbtp=float(re.search(r"Peak:\s+([-\d.]+) dBFS", log)[1]))


def render(out: Path) -> dict:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    master = out / "Master.wav"
    mix, events = sketch()
    sf.write(master, mix, RATE, subtype="PCM_24")
    pcm, rate = sf.read(master, dtype="float32", always_2d=True)
    if (rate != RATE or pcm.shape != (FRAMES * SPF, 2) or not np.isfinite(pcm).all()
            or np.any(pcm[[0, 72*SPF-1, 72*SPF, -1]])):
        raise ValueError("Invalid PCM or nonzero boundary")
    cuts = {str(n): measure(pcm[:n * SPF]) for n in (96, 72)}
    for m in cuts.values():
        if not -19 <= m["integrated_lufs"] <= -17 or m["true_peak_dbtp"] > -3 or m["clipped_samples"]:
            raise ValueError(cuts)
    sources = dict(Room="Filtered stereo air, shared low rumble and hum",
                   Space="Four early reflections per channel",
                   Master="Synthetic room, material events and reflections, soft saturation")
    manifest = dict(rate=rate, fps=FPS, frames=FRAMES, samples=len(pcm), seed=SEED,
                    source_kind=SKETCH, events=events, cuts=cuts,
                    sources={k: dict(source_kind=SKETCH, provenance=v) for k, v in sources.items()},
                    files={master.name: hashlib.sha256(master.read_bytes()).hexdigest()})
    (out / "mix_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, default=DEFAULT)
    args = parser.parse_args()
    print(SKETCH, args.output, render(args.output)["cuts"])
