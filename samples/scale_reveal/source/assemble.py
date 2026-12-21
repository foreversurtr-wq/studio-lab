#!/usr/bin/env python3
"""Conform three silent camera rolls and a simultaneous, uncropped comparison."""
import argparse
from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

import numpy as np
from PIL import Image, ImageDraw

sys.path[:0] = [str(HERE), str(ROOT / 'collections')]
from runtime import add_flow_options, resolve_flow, find_tool, sheet_font, VALID_CYCLES_DEVICES
from scene import CAMERAS, FPS, FRAMES, RES, SMOKE, WORK
from render import inputs, BUILD, BLEND
from edit import timeline
from post import color_audit
from review import qc, region

SIDECAR = HERE.parent / 'sidecar.json'
for binary in ("ffmpeg", "ffprobe"):
    os.environ.setdefault(binary.upper() + "_BIN", find_tool(binary))

NAMES = {
    'Cam_LowPullback': 'Low pullback + tilt',
    'Cam_PolePass': 'Foreground pole pass',
    'Cam_BayAscend': 'Window bay ascent',
}
INK, TEXT, DIM, AMBER = '#0D151D', '#EFF3F4', '#A2B6C8', '#FFC470'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def save(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n', encoding='utf8')
    return path


def sources(frames):
    """Refuse stale frames or substitutions before starting any encode."""
    build = read(BUILD)
    require(build['inputs'] == inputs() and build['blend_sha256'] == qc.sha256(BLEND),
            'Stale recipe or scene. Reopen and verify the build before assembly.')
    common = dict(blend_sha256=build['blend_sha256'], scene_sha256=build['inputs']['scene'],
                  renderer_sha256=qc.sha256(HERE / 'render.py'), engine='CYCLES', fps=FPS,
                  version=build['blender'], samples=24, resolution=list(RES))
    by_camera = {}
    for camera in CAMERAS:
        plates = {}
        for f in frames:
            png = WORK / 'frames' / camera / f'{f:04d}.png'
            data = read(png.with_suffix('.json'))
            require(data['spec']['device'] in VALID_CYCLES_DEVICES, 'Unknown backend')
            common.setdefault('device', data['spec']['device'])
            expected = dict(common, camera=camera, frame=f)
            require(all(data['spec'][k] == v for k, v in expected.items())
                    and data['sha256'] == qc.sha256(png), f'Stale or mixed render at {png}')
            with Image.open(png) as image:
                require((image.format, image.mode, image.size) == ('PNG', 'RGB', RES),
                        f'Unexpected plate format at {png}')
            plates[f] = png
        by_camera[camera] = plates
    return by_camera, common, build['rigs']


@lru_cache(None)
def font(size, mono=False, bold=False):
    family = 'Menlo' if mono else 'HelveticaNeue'
    return sheet_font(f'/System/Library/Fonts/{family}.ttc', size, index=int(bold))


def board(images, metrics, f, dry):
    """All pixels of each 16:9 frame stay in shot. Graphs use the rig, even on holds."""
    canvas = Image.new('RGB', RES, INK)
    draw = ImageDraw.Draw(canvas)
    draw.text((24, 17), 'Scale Reveal', TEXT, font(42, bold=True))
    draw.text((310, 36), '64 m facade   /   1.75 m figure', DIM, font(21))
    draw.text((1256, 46), ('SMOKE HOLD' if dry else 'CAMERA SYNC') + f'   /   F{f:02d}',
              AMBER, font(20, mono=True, bold=True), anchor='rm')
    draw.line((24, 88, 1256, 88), '#425364')
    for i, (camera, image) in enumerate(images.items()):
        x = 24 + i * 416
        draw.text((x, 126), f'0{i+1}', AMBER, font(22, mono=True), anchor='lm')
        draw.text((x+44, 126), NAMES[camera], TEXT, font(25, bold=True), anchor='lm')
        canvas.paste(image.resize((400, 225), Image.Resampling.LANCZOS), (x, 158))
        angle = metrics[camera]['angular_height_deg'][f]
        fraction = metrics[camera]['baked_vertical_coverage']
        for offset, label, value in ((0, 'Angular height', f'{angle:.1f}°'),
                                     (206, 'Visible coverage', f'{100*fraction[f]:.1f}%')):
            draw.text((x+offset, 405), label, DIM, font(18))
            draw.text((x+offset, 433), value, TEXT, font(34, mono=True))
        # Keep the graph in the same space and time scale for all three cameras.
        points = [(x+6+round(388*j/(FRAMES-1)), 611-round(v*108)) for j, v in enumerate(fraction)]
        for y in (503, 557, 611):
            draw.line((x, y, x+399, y), '#31414F')
        draw.line(points, '#8194A4', 2)
        if f:
            draw.line(points[:f+1], AMBER, 3)
        px, py = points[f]
        draw.ellipse((px-5, py-5, px+5, py+5), AMBER)
        draw.text((x, 636), 'F00', DIM, font(15, mono=True), anchor='lm')
        draw.text((x+200, 636), 'Coverage  0–100%', DIM, font(17), anchor='mm')
        draw.text((x+400, 636), f'F{FRAMES-1}', DIM, font(15, mono=True), anchor='rm')
    draw.line((24, 662, 1256, 662), '#425364')
    draw.text((24, 688), 'Coverage measures the projected facade centreline clipped to frame height.',
              DIM, font(17), anchor='lm')
    draw.text((1256, 688), 'STUDIO LAB   /   24 FPS', DIM, font(16, mono=True), anchor='rm')
    return canvas


def pictures(plates, metrics, dry):
    frames = SMOKE if dry else range(FRAMES)
    for f in frames:
        images = {}
        for camera, files in plates.items():
            with Image.open(files[f]) as image:
                images[camera] = image.copy()
        if len(images) == 3:
            frame = board(images, metrics, f, dry)
        else:
            frame = next(iter(images.values()))
            if dry:
                draw = ImageDraw.Draw(frame)
                draw.rectangle((16, 16, 282, 53), INK)
                draw.text((29, 35), f'SMOKE HOLD   /   F{f:02d}', AMBER,
                          font(20, mono=True, bold=True), anchor='lm')
        # Four equal holds give the final reference as much viewing time as the first.
        yield frame, FRAMES // len(frames)


def encode(movie, sequence):
    # rawvideo has no transfer or primaries tags. Carry the PNG values through
    # the scale filter so FFmpeg writes them to both the bitstream and MP4.
    filters = ('setsar=1,setparams=color_primaries=bt709:color_trc=iec61966-2-1,'
               + timeline.SRGB_TO_BT709)
    cmd = [os.environ['FFMPEG_BIN'], '-nostdin', '-v', 'error', '-xerror', '-f', 'rawvideo',
           '-pixel_format', 'rgb24', '-video_size', f'{RES[0]}x{RES[1]}', '-framerate', str(FPS),
           '-i', '-', '-an', '-vf', filters, *timeline.h264_args(crf=16),
           '-fps_mode', 'passthrough', str(movie)]
    expected = []
    with sp.Popen(cmd, stdin=sp.PIPE) as proc:
        for frame, count in sequence:
            raw = frame.tobytes()
            # Sample every fourth row/column for a bounded-memory comparison at every PTS.
            expected.extend([np.asarray(frame)[::4, ::4].copy()] * count)
            for _ in range(count):
                proc.stdin.write(raw)
        proc.stdin.close()
        require(proc.wait() == 0 and len(expected) == FRAMES, f'Failed encode {movie}')
    return expected


def review(movie, expected, target, dry):
    streams = json.loads(sp.check_output([os.environ['FFPROBE_BIN'], '-v', 'error',
                                         '-show_streams', '-of', 'json', movie]))['streams']
    require(len(streams) == 1 and streams[0]['codec_type'] == 'video', 'Expected picture only')
    tags = {k: streams[0][k] for k in ('codec_name', 'profile', 'level', 'pix_fmt',
                                       'color_primaries', 'color_transfer', 'color_space', 'color_range')}
    require(all(target[k] == v for k, v in tags.items()) and target['crf'] == 16, tags)
    # Check the MP4 nclx record (1-13-1, full_range_flag=0) and independently
    # probe the elementary stream. A decoder can prefer either colour declaration.
    require(b'colrnclx\x00\x01\x00\x0d\x00\x01\x00' in movie.read_bytes(), 'Missing 1-13-1 nclx')
    packet = sp.check_output([os.environ['FFMPEG_BIN'], '-v', 'error', '-i', movie, '-c:v', 'copy',
                              '-frames:v', '1', '-bsf:v', 'h264_mp4toannexb', '-f', 'h264', '-'])
    vui = json.loads(sp.check_output([os.environ['FFPROBE_BIN'], '-v', 'error', '-f', 'h264',
                                      '-show_streams', '-of', 'json', '-'], input=packet))['streams'][0]
    require(all(vui.get(k) == v for k, v in tags.items()), f'H.264 stream mismatch at {movie}')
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
    require(scan['scanned'] == FRAMES, 'Incomplete scan')
    if dry:
        require(set(scan['cuts']) <= changes, scan)
    for event in scan['events']:
        require(dry and (event['kind'] == 'freeze' or
                         (event['kind'] == 'luma_jump' and event['frame'] in changes)), event)
    return dict(placeholder=dry, tags=tags, nclx_and_vui_match=True, scan=scan,
                sampled_rgb_mae=errors, max_mae=max(errors))


def verify(out, name, movie, deps, render, dry, report, flow):
    shot = dict(id='EDIT', check='Compare the human scale, reveal timing and roof clearance.',
                require_evidence=True, **{'in': 0, 'out': FRAMES})
    plan = save(out / (name + '.flow.json'),
                dict(intent='Scale Reveal / ' + name, width=RES[0], height=RES[1], fps=FPS,
                     frames=FRAMES, cfr=True, rotation=0, audio=False, shots=[shot]))
    qc_file = save(out / (name + '.qc.json'), report)
    receipt = out / (name + '.receipt.json')
    metadata = dict(placeholder=dry, render=render, fps=FPS, frames=[0, FRAMES],
                    source_frames=list(SMOKE if dry else range(FRAMES)),
                    hold_frames=FRAMES // len(SMOKE) if dry else 1)
    rec = qc.write_receipt(receipt, movie, [os.path.relpath(p, out) for p in (*deps, qc_file, plan)],
                           tester='Scale Reveal 0.2 / decoded RGB and clock', metadata=metadata)
    digest = qc.sha256(receipt)
    qc.verify_receipt(receipt, movie, receipt_sha256=digest)
    result = dict(frames=FRAMES, verified_files=len(rec['files']), receipt_sha256=digest,
                  candidate_sha256=rec['candidate_sha256'], max_mae=report['max_mae'])
    if flow is None:
        return dict(result, flow="skipped", flow_verification="skipped (no external flow script)")
    sp.run([sys.executable, '-B', flow, plan.name, 'check', 'EDIT', movie.name,
            '--evidence', receipt.name], cwd=out, check=True,
           env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TMPDIR=str(out)))
    event_path = next((out / '.video-studio' / plan.name).glob('event-*.json'))
    event = read(event_path)
    require(event['job'] == 'EDIT' and event['state'] == 'watch'
            and event['proof'][receipt.name] == digest, f'Missing watch proof for {name}')
    return dict(result, flow=event['state'], event=str(event_path.relative_to(out)))


def assemble(out, dry, flow=None):
    sidecar = read(SIDECAR)
    color_audit.validate_shot_sidecar(sidecar)
    require(sidecar['fps'] == FPS and tuple(sidecar['resolution']) == RES
            and sidecar['frame_range'] == [0, FRAMES], 'Sidecar mismatch')
    source, render, metrics = sources(SMOKE if dry else range(FRAMES))
    cuts = {cam[4:]: {cam: source[cam]} for cam in CAMERAS}
    cuts['3Way'] = source
    results = {}
    for key, plates in cuts.items():
        name = 'ScaleReveal_' + key
        movie = out / (name + '.mp4')
        expected = encode(movie, pictures(plates, metrics, dry))
        report = review(movie, expected, sidecar['viewing_target'], dry)
        deps = [SIDECAR, HERE / 'scene.py', HERE / 'render.py', HERE / 'assemble.py', BUILD, BLEND]
        for files in plates.values():
            for png in files.values():
                deps.extend((png, png.with_suffix('.json')))
        results[name] = verify(out, name, movie, deps, render, dry, report, flow)
    for name, result in results.items():
        qc.verify_receipt(out / (name + '.receipt.json'), out / (name + '.mp4'),
                          receipt_sha256=result['receipt_sha256'])
    return save(out / 'verification.json', dict(placeholder=dry, results=results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dry-run', action='store_true', help='Four labelled 18-frame holds')
    parser.add_argument('--out-name', help='Fresh directory name under .work/scale_reveal')
    add_flow_options(parser)
    args = parser.parse_args()
    flow = resolve_flow(args)
    dest = WORK / (args.out_name or ('dry-run' if args.dry_run else 'final'))
    require(dest.parent == WORK and dest.name not in ('.', '..'), 'Use a single directory name')
    require(not dest.exists() and not dest.is_symlink(), f'Preserving {dest}. Choose a fresh --out-name')
    # All receipt paths are relative, so the set can be published in one rename.
    with TemporaryDirectory(dir=WORK) as temp:
        summary = read(assemble(Path(temp), args.dry_run, flow))
        Path(temp).rename(dest)
    print('PASS', dest, json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
