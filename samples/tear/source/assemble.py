"""Clean Tear • one roll, one temp_sketch master, two exclusive out points."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess as sp
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scene

VENDOR = Path('vendor/studio_lab')
DEFAULT = HERE.parent if (HERE.parent / VENDOR).is_dir() else HERE.parents[2] / '.work/tear'
WIDTH, HEIGHT, FPS, RATE = 1280, 720, 24, 48000
CUTS = {'CutA_LingerBubble': 96, 'CutB_CutFlat': 72}
# Only the dry run has jumps. The short version must end on the press still.
HOLDS = {12: (0, 24), 48: (24, 58), 66: (58, 72), 90: (72, 96)}
for tool in ('ffmpeg', 'ffprobe'):
    os.environ.setdefault(tool.upper() + '_BIN', shutil.which(tool) or tool)
FF = [os.environ['FFMPEG_BIN'], '-nostdin', '-hide_banner', '-v', 'error', '-xerror']


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                    encoding='utf8')
    return path


def source_files(root, qc):
    """Bind a portable snapshot if staged. Reject any disagreement with the runner."""
    source = root / 'source' if (root / 'source').exists() else HERE
    files = [source / name for name in ('scene.py', 'render.py', 'sound.py', 'assemble.py')]
    files.append(source.parent / 'sidecar.json')
    for path in files:
        original = HERE.parent / path.relative_to(source.parent)
        check(qc.sha256(path) == qc.sha256(original), f'Stale project copy: {path}')
    return files


def footage(root, dry, manifest, qc):
    blend = root / 'Tear.blend'
    common = dict(blend=qc.sha256(blend), manifest_sha256=qc.sha256(manifest),
                  scene_sha256=qc.sha256(HERE / 'scene.py'),
                  engine='CYCLES', camera='Cam_Board', smoke=dry, res=[WIDTH, HEIGHT])
    directory = root / ('smoke' if dry else 'frames')
    files, roll = [blend], []
    for frame in HOLDS if dry else range(96):
        png = directory / f'{frame:04d}.png'
        meta = png.with_suffix('.json')
        record = read(meta)
        spec = record['spec']
        for key in ('device', 'hardware', 'spp', 'version'):
            common.setdefault(key, spec[key])
        check(spec['spp'] > 0 and (not dry or spec['spp'] == 24) and spec['frame'] == frame
              and all(spec[k] == v for k, v in common.items())
              and record['sha256'] == qc.sha256(png), f'Stale or mixed render: {png}')
        files.extend((png, meta))
        start, stop = HOLDS[frame] if dry else (frame, frame + 1)
        roll.append((png, stop - start))
    return files, roll, common


def test_badge():
    """Burn TEST into every smoke placeholder without depending on a system font."""
    # Each tuple is a stroke in a 17 x 5 grid.
    strokes = [(0, 0, 3, 1), (1, 0, 1, 5), (4, 0, 1, 5), (4, 0, 3, 1),
               (4, 2, 3, 1), (4, 4, 3, 1), (8, 0, 3, 1), (8, 0, 1, 3),
               (8, 2, 3, 1), (10, 2, 1, 3), (8, 4, 3, 1), (12, 0, 3, 1), (13, 0, 1, 5)]
    filters = ['drawbox=14:14:114:54:black:fill']
    filters.extend(f'drawbox={26+6*x}:{26+6*y}:{6*w}:{6*h}:yellow:fill'
                   for x, y, w, h in strokes)
    return ','.join(filters)


def encode(plates, roll, dry, timeline):
    # No B frames. The first 72 packets decode without looking into the long ending.
    filters = [timeline.SRGB_TO_BT709]
    if dry:
        filters.append(test_badge())
    cmd = FF + ['-f', 'image2pipe', '-framerate', str(FPS), '-c:v', 'png', '-i', 'pipe:0',
                '-an', '-vf', ','.join(filters), *timeline.h264_args(crf=16),
                '-bf', '0', '-g', '72', '-fps_mode', 'passthrough', str(roll)]
    with sp.Popen(cmd, stdin=sp.PIPE) as proc:
        for png, count in plates:
            data = png.read_bytes()
            for _ in range(count):
                proc.stdin.write(data)
        proc.stdin.close()
        check(proc.wait() == 0, 'Roll encode failed')


def pictures(path):
    rows = sp.check_output(FF + ['-i', str(path), '-map', '0:v:0', '-fps_mode', 'passthrough',
                                '-f', 'framehash', '-hash', 'sha256', '-'], text=True)
    return [line.rsplit(',', 1)[-1].strip() for line in rows.splitlines() if not line.startswith('#')]


def pcm(path):
    return sp.check_output(FF + ['-i', str(path), '-map', '0:a:0', '-f', 's24le', '-'])


def conform(tl, dest, timeline):
    """Stream-copy this one-shot Timeline to keep decoded pictures identical."""
    video, audio = tl.video[0], tl.audio[0][0]
    check(len(tl.video) == len(tl.audio) == len(tl.audio[0]) == 1
          and video.start == video.at == audio.start == audio.at == 0
          and video.end == audio.end, 'Expected a shared head and matched outs')
    sp.run(FF + ['-t', str(tl.frames / tl.fps), '-i', video.source, '-i', audio.source,
                 '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy',
                 '-af', f'atrim=end_sample={tl.sample(audio.end)}', '-c:a', 'alac',
                 '-movie_timescale', str(tl.rate), *timeline.BT709_TAGS, str(dest)], check=True)


def review(path, tl, dry, target, reference, master, qc, region):
    n = tl.frames
    stream = json.loads(sp.check_output([os.environ['FFPROBE_BIN'], '-v', 'error', '-select_streams',
                                         'v:0', '-show_streams', '-of', 'json', str(path)]))['streams'][0]
    tags = {k: stream[k] for k in ('codec_name', 'profile', 'level', 'pix_fmt', 'color_primaries',
                                    'color_transfer', 'color_space', 'color_range')}
    check(all(target[k] == v for k, v in tags.items()) and target['crf'] == 16, tags)
    w, h, pts = region.probe(path)
    check((w, h, len(pts)) == (WIDTH, HEIGHT, n) and all(t * FPS == i for i, t in enumerate(pts)),
          f'Incorrect frame clock: {path}')
    check(pictures(path) == reference[:n], f'Decoded picture prefix mismatch: {path}')
    # Two channels, three bytes per signed sample. No resampling, padding or gain.
    check(pcm(path) == master[:tl.sample(n)*6], f'Decoded PCM prefix mismatch: {path}')
    av = qc.av_report(path)
    check(av['sync'] and av['rate'] == RATE and av['samples'] == tl.sample(n)
          and not av['silent'] and not av['clipped_samples'] and -19 <= av['integrated_lufs'] <= -17, av)
    scan = qc.scan(path)
    transitions = [start for start, _ in HOLDS.values() if 0 < start < n] if dry else []
    check(scan['scanned'] == n and set(scan['cuts']) <= set(transitions), scan)
    # Holds and small localized motion can both register as a freeze. Preserve
    # all flags and verify actual frame identity against the common roll above.
    for event in scan['events']:
        check(event['kind'] == 'freeze' or (event['kind'] == 'luma_jump'
              and event['frame'] in transitions), event)
    return dict(placeholder=dry, scan=scan, av=av, tags=tags, decoded_picture_and_pcm_match=True)


def check_vendor_clean(root):
    """Reject any unlisted file under vendor/studio_lab before it joins sys.path."""
    vendor = (root / VENDOR).resolve()
    manifest = vendor / 'BORROW_MANIFEST.json'
    allowed = {'BORROW_MANIFEST.json'} | {
        entry['dest_relpath'] for entry in read(manifest)['files']
    }
    for path in sorted(vendor.rglob('*')):
        if path.is_dir() and not path.is_symlink():
            continue
        rel = path.relative_to(vendor).as_posix()
        check(not path.is_symlink() and rel in allowed, f'Unexpected file in vendor: {rel}')


def assemble(root, dry, pins, flow=None):
    from edit import timeline
    from review import qc, region
    from post import color_audit

    vendor = root / VENDOR
    loaded = {}
    for name, module in list(sys.modules.items()):
        if name.split('.')[0] in ('runtime', 'edit', 'review', 'post') and getattr(module, '__file__', None):
            path = Path(module.__file__).resolve()
            rel = path.relative_to(vendor).as_posix()
            check(pins.get(rel) == qc.sha256(path), f'Unpinned module: {name}')
            loaded[name] = rel
    manifest = vendor / 'BORROW_MANIFEST.json'
    sources = source_files(root, qc)
    sidecar = read(sources[-1])
    color_audit.validate_shot_sidecar(sidecar)
    check(sidecar['fps'] == FPS and sidecar['resolution'] == [WIDTH, HEIGHT], sidecar)
    inputs, plates, spec = footage(root, dry, manifest, qc)
    wav = root / 'sound/Master.wav'
    mix = wav.with_name('mix_manifest.json')
    if not wav.exists() and not mix.exists():
        import sound
        sound.render(wav.parent)
    audio = read(mix)
    check(audio['files'][wav.name] == qc.sha256(wav) and audio['source_kind'] == 'temp_sketch'
          and audio['rate'] == RATE and audio['samples'] == 192000, 'Master/manifest mismatch')
    master = pcm(wav)
    check(len(master) == 192000*6, 'Expected four seconds of stereo PCM')
    roll = Path('TEST-holds.mp4' if dry else 'Board.mp4')
    encode(plates, roll, dry, timeline)
    reference = pictures(roll)
    check(len(reference) == 96, 'Incomplete shared roll')
    deps = [*inputs, *sources, manifest, *(vendor / p for p in pins), wav, mix, roll]
    evidence = {}
    for name, frames in CUTS.items():
        video = timeline.Segment('Board', roll, (0, 96), 0, frames, 0)
        audio = timeline.Segment('Hall', os.path.relpath(wav), (0, 96), 0, frames, 0)
        tl = timeline.Timeline([video], [[audio]], FPS, RATE, width=WIDTH, height=HEIGHT, name=name)
        files = tl.export(Path('timelines') / name)
        check(timeline.Timeline.load(files['json']).project() == tl.project(), 'Timeline round trip')
        dest = Path(name + '.mp4')
        conform(tl, dest, timeline)
        report = review(dest, tl, dry, sidecar['viewing_target'], reference, master, qc, region)
        qc_file = save(Path(name + '.qc.json'), report)
        shot = dict(id='EDIT', check='What remains at the end? Did the bubble return?',
                    require_evidence=True, **{'in': 0, 'out': frames})
        plan = save(Path(name + '.flow.json'),
                    dict(intent=f'Clean Tear / {name}', width=WIDTH, height=HEIGHT,
                         fps=str(FPS), frames=frames, audio=True, cfr=True, rotation=0,
                         shots=[shot]))
        receipt = Path(name + '.receipt.json')
        metadata = dict(placeholder=dry, holds=HOLDS if dry else {}, frames=[0, frames],
                        fps=FPS, rate=RATE, sound='temp_sketch', render=spec,
                        borrowed_sha256=pins, imported=loaded, roll_sha256=qc.sha256(roll))
        qc.write_receipt(receipt, dest, [os.path.relpath(p) for p in (*deps, *files.values(), qc_file, plan)],
                         tester='Clean Tear 1.0 / ' + ('smoke holds' if dry else 'render conform'),
                         metadata=metadata)
        digest = qc.sha256(receipt)
        qc.verify_receipt(receipt, dest, receipt_sha256=digest)
        state = 'skipped'
        if flow:
            sp.run([sys.executable, '-B', str(flow), str(plan), 'check', 'EDIT',
                    str(dest), '--evidence', str(receipt)], check=True)
            event = read(next((Path('.video-studio') / plan.name).glob('event-*.json')))
            check(event['job'] == 'EDIT' and event['state'] == 'watch'
                  and event['proof'][receipt.name] == digest, f'Missing Flow proof: {name}')
            state = event['state']
        evidence[name] = dict(frames=frames, receipt_sha256=digest, candidate_sha256=qc.sha256(dest),
                              samples=report['av']['samples'], integrated_lufs=report['av']['integrated_lufs'],
                              clipped_samples=report['av']['clipped_samples'], flow=state)
    return save(Path('verification.json'), dict(placeholder=dry, results=evidence,
                prefix_frames=72, prefix_pcm_sha256=hashlib.sha256(master[:144000*6]).hexdigest()))


def main():
    # Resolve the project before importing its pinned runtime. Help in a
    # source checkout must also work before the first project is mounted.
    location = argparse.ArgumentParser(add_help=False)
    location.add_argument('--root', type=Path, default=DEFAULT)
    options, rest = location.parse_known_args()
    if any(flag in rest for flag in ('-h', '--help')) and (HERE.parents[2] / 'collections/runtime.py').is_file():
        sys.path.insert(0, str(HERE.parents[2] / 'collections'))
    else:
        root = options.root.resolve(strict=True)
        check_vendor_clean(root)
        pins = scene.mount(root)
    import runtime

    parser = argparse.ArgumentParser(description=__doc__, parents=[location])
    parser.add_argument('--out', type=Path, help='Fresh directory for a new verification run')
    parser.add_argument('--dry-run', action='store_true', help='Four labeled smoke holds only')
    runtime.add_flow_options(parser)
    args = parser.parse_args()
    flow = runtime.resolve_flow(args)
    out = (args.out or root / ('dry-run' if args.dry_run else 'edits')).resolve()
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f'Preserve existing outputs. Choose a fresh --out: {out}')
    out.parent.mkdir(parents=True, exist_ok=True)
    # Stage beside the destination. Relative media and evidence paths survive publication.
    cwd = Path.cwd()
    with TemporaryDirectory(dir=out.parent) as work:
        try:
            os.chdir(work)
            result = read(assemble(root, args.dry_run, pins, flow=flow))
        finally:
            os.chdir(cwd)
        Path(work).rename(out)
    print('PASS', out, json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
