"""Conform the two Pavilion takes and a frame-synchronous comparison."""
import argparse
from fractions import Fraction
from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(HERE))
from scene import FPS, FRAMES, MODES, RES, SMOKE, WORK, check_sidecar, events, require
import render
import sound
from edit import timeline
from post import shot_audit
from runtime import add_flow_options, resolve_flow, VALID_CYCLES_DEVICES, sheet_font
from review import qc, region

SIDECAR = HERE.parent / 'sidecar.json'
MIX = WORK / 'audio' / 'mix.json'
FF = os.environ.setdefault('FFMPEG_BIN', shot_audit.FFMPEG)
PROBE = os.environ.setdefault('FFPROBE_BIN', shot_audit.FFPROBE)
RATE = 48000
SAMPLES = FRAMES * RATE // FPS
INK, TEXT, DIM, RULE = '#10191C', '#F5F1E6', '#ADBFBC', '#3A504F'
JADE, GOLD = '#8DDBCD', '#F7BD72'


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n', encoding='utf8')
    return path


def sources(frames):
    build, mix = render.checked_build(), read(MIX)
    require(mix['inputs'] == sound.inputs(), 'Stale mix. Run sound.py again.')
    spec = render.spec(build)
    plates, masters = {}, {}
    for mode in MODES:
        rig, audio = build['rigs'][mode], mix[mode]
        locks = [e['lock_frame'] for e in events(mode)]
        require(rig['baked_seek_drift'] == 0 and rig['lock_frames'] == audio['lock_frames'] == locks
                and len(rig['mean_open']) == len(rig['camera_z']) == FRAMES, mode + ' cue mismatch')
        wav = MIX.parent / (mode + '.wav')
        require(qc.sha256(wav) == audio['sha256'] and audio['samples'] == SAMPLES
                and audio['rate'] == RATE and not audio['clipped_samples']
                and audio['disk_stem_sum_max_error'] < 5e-7
                and -19.5 <= audio['integrated_lufs'] <= -16.5 and audio['true_peak_dbtp'] <= -2,
                mode + ' master mismatch')
        masters[mode] = wav
        plates[mode] = {}
        for f in frames:
            png = render.plate(mode, f)
            row = read(png.with_suffix('.json'))
            require(row['spec']['device'] in VALID_CYCLES_DEVICES, 'Unknown backend')
            spec.setdefault('device', row['spec']['device'])
            spec.setdefault('hardware', row['spec']['hardware'])
            require(spec['hardware'] and row['seconds'] > 0 and row['spec'] == dict(spec, scene=mode, frame=f)
                    and row['sha256'] == qc.sha256(png), f'Stale or mixed plate at {png}')
            with Image.open(png) as image:
                require((image.format, image.mode, image.size) == ('PNG', 'RGB', RES),
                        f'Unexpected plate format at {png}')
            plates[mode][f] = png
    return plates, masters, build['rigs'], spec


@lru_cache(None)
def font(size, mono=False, bold=False):
    family = 'Menlo' if mono else 'HelveticaNeue'
    return sheet_font(f'/System/Library/Fonts/{family}.ttc', size, index=int(bold))


def board(images, rigs, f, dry):
    """Use the same plot scale and uncropped 608×342 images on both sides."""
    canvas = Image.new('RGB', RES, INK)
    draw = ImageDraw.Draw(canvas)

    def label(x, y, text, size, color=TEXT, *, right=False, mono=False, bold=False):
        draw.text((x, y), text, color, font(size, mono, bold), anchor='rm' if right else 'lm')

    label(24, 38, 'Pavilion Unfold', 39, bold=True)
    label(332, 44, '12 petals   /   24 fps', 20, DIM)
    status = 'SMOKE HOLD' if dry else 'FRAME'
    label(1256, 40, f'{status}   F{f:03d} / {FRAMES-1}', 22, right=True, mono=True)
    draw.line((24, 76, 1256, 76), RULE)
    for i, mode in enumerate(MODES):
        x = 24 + i * 624
        color = (JADE, GOLD)[i]
        rig = rigs[mode]
        title = ('A    CAD   /   Uniform', 'B    Cinema   /   Weighted')[i]
        label(x, 105, title, 24, color, bold=True)
        label(x+608, 105, f"Onset CV  {rig['onset_cv']:.2f}", 18, DIM, right=True, mono=True)
        canvas.paste(images[mode].resize((608, 342), Image.Resampling.LANCZOS), (x, 132))
        opening, locks = rig['mean_open'], rig['lock_frames']
        count = sum(t <= f for t in locks)
        label(x, 505, f'Open {opening[f]:5.1%}', 21, mono=True)
        label(x+210, 505, f'Locks {count:02d}/12', 21, mono=True)
        label(x+608, 505, f"Cam {rig['camera_z'][f]:.1f} m", 21, right=True, mono=True)
        points = [(x+5+round(598*j/(FRAMES-1)), 632-round(v*84)) for j, v in enumerate(opening)]
        for y in (548, 590, 632):
            draw.line((x, y, x+607, y), RULE)
        for t in locks:
            px = points[t][0]
            draw.line((px, 640, px, 653), color if t <= f else DIM, 3)
        draw.line(points, '#758E8C', 2)
        if f:
            draw.line(points[:f+1], color, 3)
        px, py = points[f]
        draw.line((px, 538, px, 656), color, 2)
        draw.ellipse((px-5, py-5, px+5, py+5), color)
    label(24, 690, 'Curves show mean opening. Ticks mark brass locks.', 18, DIM)
    note = 'Audio plays through the holds' if dry else 'Switch audio tracks to hear either take'
    label(1256, 690, note, 18, DIM, right=True)
    return canvas


def pictures(plates, rigs, dry):
    frames = SMOKE if dry else range(FRAMES)
    for f in frames:
        images = {}
        for mode, files in plates.items():
            with Image.open(files[f]) as image:
                images[mode] = image.copy()
        if len(images) == 2:
            frame = board(images, rigs, f, dry)
        else:
            frame = next(iter(images.values()))
            if dry:
                draw = ImageDraw.Draw(frame)
                draw.rectangle((16, 16, 288, 54), INK)
                draw.text((29, 35), f'SMOKE HOLD   /   F{f:03d}', GOLD, font(20, True, True), anchor='lm')
        yield frame, FRAMES // len(frames)


def encode(movie, sequence, tracks, opening):
    # Preserve the display-referred sRGB code values. Only change matrix, range and sampling.
    filters = ('setsar=1,setparams=color_primaries=bt709:color_trc=iec61966-2-1,'
               + timeline.SRGB_TO_BT709)
    cmd = [FF, '-nostdin', '-v', 'error', '-xerror', '-f', 'rawvideo', '-pixel_format', 'rgb24',
           '-video_size', f'{RES[0]}x{RES[1]}', '-framerate', str(FPS), '-i', '-']
    for wav in tracks.values():
        cmd.extend(['-i', wav])
    cmd.extend(['-map', '0:v:0', '-vf', filters, *timeline.h264_args(crf=16),
                '-fps_mode', 'passthrough', '-c:a', 'alac', '-movie_timescale', str(RATE)])
    for i, mode in enumerate(tracks):
        cmd.extend(['-map', f'{i+1}:a:0', f'-metadata:s:a:{i}', f'handler_name={mode}',
                    f'-disposition:a:{i}', 'default' if i == 0 else '0'])
    expected = []
    with sp.Popen([*cmd, movie], stdin=sp.PIPE) as proc:
        for frame, count in sequence:
            if not expected:
                frame.save(opening)
            raw = frame.tobytes()
            expected.extend([np.asarray(frame)[::4, ::4].copy()] * count)
            for _ in range(count):
                proc.stdin.write(raw)
        proc.stdin.close()
        require(proc.wait() == 0 and len(expected) == FRAMES, f'Failed encode {movie}')
    return expected


def check_audio(movie, streams, tracks):
    def pcm(path, index=0):
        return sp.check_output([FF, '-v', 'error', '-xerror', '-i', path, '-map', f'0:a:{index}',
                                '-f', 's24le', '-'])

    require(len(streams) == len(tracks), 'Unexpected audio track count')
    for i, (mode, master) in enumerate(tracks.items()):
        s = streams[i]
        require(s['codec_name'] == 'alac' and s['bits_per_raw_sample'] == '24'
                and s['channels'] == 2 and int(s['sample_rate']) == RATE and s['start_pts'] == 0
                and Fraction(s['time_base']) * s['duration_ts'] * RATE == SAMPLES
                and s['tags']['handler_name'] == mode and s['disposition']['default'] == int(i == 0),
                f'Wrong audio format or clock for {mode}')
        data = pcm(movie, i)
        require(len(data) == SAMPLES * 6 and data == pcm(master), mode + ' PCM diverged')
    av = qc.av_report(movie)
    require(av['sync'] and av['samples'] == SAMPLES and not av['clipped_samples']
            and -19.5 <= av['integrated_lufs'] <= -16.5 and av['true_peak_dbfs'] <= -2, av)
    return dict(default_track=av, pcm_identical_to_masters=list(tracks))


def review(movie, expected, target, dry, tracks, opening):
    streams = json.loads(sp.check_output([PROBE, '-v', 'error', '-show_streams', '-of', 'json', movie]))['streams']
    audio = check_audio(movie, streams[1:], tracks)
    tags = {k: streams[0][k] for k in ('codec_name', 'profile', 'level', 'pix_fmt', *shot_audit.DISPLAY_TAGS)}
    require(all(target[k] == v for k, v in tags.items()) and target['crf'] == 16, tags)
    # Check the MP4 nclx record as well as the elementary H.264 stream's VUI.
    require(b'colrnclx\x00\x01\x00\x0d\x00\x01\x00' in movie.read_bytes(), 'Missing 1-13-1 nclx')
    packet = sp.check_output([FF, '-v', 'error', '-i', movie, '-map', '0:v:0', '-c:v', 'copy',
                              '-frames:v', '1', '-bsf:v', 'h264_mp4toannexb', '-f', 'h264', '-'])
    vui = json.loads(sp.check_output([PROBE, '-v', 'error', '-f', 'h264', '-show_streams',
                                      '-of', 'json', '-'], input=packet))['streams'][0]
    require(all(vui.get(k) == v for k, v in tags.items()), f'H.264 stream mismatch at {movie}')
    stats = shot_audit.signalstats(movie, FRAMES)
    tone = shot_audit.opening_luma(movie, opening.name, opening.parent)
    issues = shot_audit.delivery_issues(tags, stats, tags['codec_name'], tags['profile'], tags['level'],
                                        tone, high_41=True)
    require(not issues, issues)
    w, h, pts = region.probe(movie)
    require((w, h) == RES and len(pts) == FRAMES and all(t*FPS == i for i, t in enumerate(pts)),
            f'Unexpected picture size or clock at {movie}')
    errors = []
    with region.decoded(movie, (0, 0, w, h)) as reader:
        for ref in expected:
            pixels = np.frombuffer(reader.read(w*h*3), np.uint8).reshape(h, w, 3)
            errors.append(float(np.abs(pixels[::4, ::4].astype(np.int16)-ref).mean()))
        require(not reader.read(1) and max(errors) < 5, f'Decoded frame diverged at F{np.argmax(errors)}')
    scan = qc.scan(movie)
    changes = set(range(FRAMES // len(SMOKE), FRAMES, FRAMES // len(SMOKE))) if dry else set()
    require(scan['scanned'] == FRAMES and set(scan['cuts']) <= changes, scan)
    for event in scan['events']:
        require(dry and (event['kind'] == 'freeze' or
                         (event['kind'] == 'luma_jump' and event['frame'] in changes)), event)
    return dict(placeholder=dry, tags=tags, nclx_and_vui_match=True, scan=scan, audio=audio,
                signalstats=stats, opening_tone=tone, sampled_rgb_mae=errors, max_mae=max(errors))


def verify(movie, deps, spec, dry, report, flow):
    name, out = movie.stem, movie.parent
    shot = dict(id='EDIT', check='Inspect the petal timing, pin contacts and orbit.',
                require_evidence=True, **{'in': 0, 'out': FRAMES})
    plan = save(movie.with_suffix('.flow.json'),
                dict(intent='Pavilion Unfold / ' + name, width=RES[0], height=RES[1], fps=FPS,
                     frames=FRAMES, cfr=True, rotation=0, audio=True, shots=[shot]))
    qc_file = save(movie.with_suffix('.qc.json'), report)
    receipt = movie.with_suffix('.receipt.json')
    metadata = dict(placeholder=dry, render=spec, fps=FPS, frames=[0, FRAMES],
                    source_frames=list(SMOKE if dry else range(FRAMES)),
                    hold_frames=FRAMES // len(SMOKE) if dry else 1,
                    audio_tracks=report['audio']['pcm_identical_to_masters'])
    rec = qc.write_receipt(receipt, movie, [os.path.relpath(p, out) for p in (*deps, qc_file, plan)],
                           tester='Pavilion 0.2 / decoded RGB, clock and lossless audio', metadata=metadata)
    digest = qc.sha256(receipt)
    qc.verify_receipt(receipt, movie, receipt_sha256=digest)
    result = dict(frames=FRAMES, verified_files=len(rec['files']), receipt_sha256=digest,
                  candidate_sha256=rec['candidate_sha256'], max_mae=report['max_mae'])
    if flow is None:
        return dict(result, flow="skipped", flow_verification="skipped (no external flow script)")
    sp.run([sys.executable, '-B', flow, plan.name, 'check', 'EDIT', movie.name,
            '--evidence', receipt.name], cwd=out, check=True,
           env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TMPDIR=str(out)))
    event_path, = (out / '.video-studio' / plan.name).glob('event-*.json')
    event = read(event_path)
    require(event['job'] == 'EDIT' and event['state'] == 'watch' and event['proof'][receipt.name] == digest
            and event['proof'][movie.name] == rec['candidate_sha256'], f'Missing watch proof for {name}')
    return dict(result, flow=event['state'], event=str(event_path.relative_to(out)))


def assemble(out, dry, flow=None):
    sidecar = check_sidecar()
    source, masters, rigs, spec = sources(SMOKE if dry else range(FRAMES))
    results = {}
    for suffix, modes in [('CAD', MODES[:1]), ('Cinema', MODES[1:]), ('AB', MODES)]:
        plates = {mode: source[mode] for mode in modes}
        # Keep both independent takes selectable on AB, with Cinema first.
        tracks = {mode: masters[mode] for mode in reversed(modes)}
        movie = out / f'Pavilion_{suffix}.mp4'
        opening = movie.with_suffix('.F000.png')
        expected = encode(movie, pictures(plates, rigs, dry), tracks, opening)
        report = review(movie, expected, sidecar['viewing_target'], dry, tracks, opening)
        deps = [SIDECAR, HERE / 'scene.py', HERE / 'render.py', HERE / 'sound.py', HERE / 'assemble.py',
                render.BUILD, render.BLEND, MIX, *tracks.values(), opening]
        for files in plates.values():
            for png in files.values():
                deps.extend((png, png.with_suffix('.json')))
        results[movie.stem] = verify(movie, deps, spec, dry, report, flow)
    for name, result in results.items():
        qc.verify_receipt(out / (name + '.receipt.json'), out / (name + '.mp4'),
                          receipt_sha256=result['receipt_sha256'])
    return save(out / 'verification.json', dict(placeholder=dry, results=results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', help='Four labelled 36-frame holds with continuous audio')
    parser.add_argument('--out-name', help='Fresh directory name under the pavilion work directory')
    add_flow_options(parser)
    args = parser.parse_args()
    flow = resolve_flow(args)
    dest = WORK / (args.out_name or ('dry-run' if args.dry_run else 'final'))
    require(dest.parent == WORK and dest.name not in ('.', '..'), 'Use a single directory name')
    require(not dest.exists() and not dest.is_symlink(), f'Preserving {dest}. Choose a fresh --out-name')
    # Keep receipt paths valid when publishing the verified set in one rename.
    with TemporaryDirectory(dir=WORK) as temp:
        summary = read(assemble(Path(temp), args.dry_run, flow))
        Path(temp).rename(dest)
    print('PASS', dest, json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
