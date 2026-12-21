#!/usr/bin/env python3
"""Four-shot CPU miniature, including linear light groups and lossless AVI/PCM.

No Blender, codecs or project assets required. The tiny procedural views stand
in for expensive Cycles renders. These tests measure reuse and media integrity,
not render quality, indirect illumination or GPU render times.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
from struct import pack, unpack_from, iter_unpack
import sys
from tempfile import TemporaryDirectory
import unittest

sys.dont_write_bytecode = True
if __package__:
    from .incremental import Stage, ProductionGraph, plan_revision, execute_plan
else:
    from incremental import Stage, ProductionGraph, plan_revision, execute_plan

W, H, FPS, RATE = 16, 8, 24, 48000
PIXELS = W * H
SAMPLES = RATE // FPS
FRAMES = 96
SHOTS = tuple(f'render_shot_{i:02}' for i in range(1, 5))
MATERIALS = {'glass': 'glass.shader', 'asphalt': 'asphalt.shader'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def render(inputs, out):
    """Project a moving camera past near posts onto a lit back wall."""
    p = inputs.params
    tone = sum(int(file.read_text(encoding="utf-8")) for file in inputs.materials.values())
    frames = bytearray()
    for f in range(p['frames']):
        eye = (f * p['speed'] + 7 * p['shot']) / 16
        for y in range(H):
            for x in range(W):
                ray = (x - W / 2) / 12
                near, far = eye + 2 * ray, eye + 9 * ray
                bright = tone if near % 3 < .5 else tone // 4 + int(far % 4) * 12
                frames.append(bright + y)
    out.write_bytes(frames)


def comp(inputs, out):
    plate, = inputs.upstream.values()
    out.write_bytes(bytes(v + 9 for v in plate.read_bytes()))


# Tiny two-layer OpenEXR fixture, FLOAT scanlines with no compression. The
# locked water plate for the fourth shot has an independent foreground render.
def render_exr(inputs, out):
    def attr(name, kind, value):
        return name + b'\0' + kind + b'\0' + pack('<I', len(value)) + value

    channels = b''.join(k + b'\0' + pack('<i4xii', 2, 1, 1) for k in (b'Base.Y', b'Water.Y'))
    box = pack('<4i', 0, 0, W - 1, H - 1)
    header = (pack('<II', 20000630, 2) + attr(b'channels', b'chlist', channels + b'\0')
              + attr(b'compression', b'compression', b'\0') + attr(b'dataWindow', b'box2i', box)
              + attr(b'displayWindow', b'box2i', box) + attr(b'lineOrder', b'lineOrder', b'\0')
              + attr(b'pixelAspectRatio', b'float', pack('<f', 1))
              + attr(b'screenWindowCenter', b'v2f', bytes(8))
              + attr(b'screenWindowWidth', b'float', pack('<f', 1)) + b'\0')
    offsets, rows = bytearray(), bytearray()
    for y in range(H):
        offsets.extend(pack('<Q', len(header) + H * 8 + len(rows)))
        water = [0 if y < H // 2 else (x + y + 4) / 128 for x in range(W)]
        rows.extend(pack(f'<ii{2 * W}f', y, W * 8, *([1 / 32] * W), *water))
    out.write_bytes(header + offsets + rows)


def relight(inputs, out):
    exr = inputs.upstream['render_exr'].read_bytes()
    gain = 2 ** inputs.params['water_ev']
    # Fixed uncompressed fixture layout, two contiguous planes per row.
    light = []
    for y in range(H):
        offset = len(exr) - (H - y) * (8 + 8 * W)
        line, size, *v = unpack_from(f'<ii{2 * W}f', exr, offset)
        if (line, size) != (y, W * 8):
            raise ValueError('Invalid fixture scanline')
        light.extend(round(256 * (a + gain * b)) for a, b in zip(v[:W], v[W:]))
    plate = inputs.upstream[SHOTS[3]].read_bytes()
    out.write_bytes(bytes(v + light[i % PIXELS] for i, v in enumerate(plate)))


def conform(inputs, out):
    # Roll the 02/03 cut, borrowing the extra reaction from a real 12-frame handle.
    hold = inputs.params['extra_frames']
    if not 0 <= hold <= 12:
        raise ValueError('Insufficient handles')
    clips = inputs.upstream
    out.write_bytes(clips['comp_shot_01'].read_bytes()
                    + clips[SHOTS[1]].read_bytes()[:(24 - hold) * PIXELS]
                    + clips['comp_shot_03'].read_bytes()[(12 - hold) * PIXELS:])


def audio(inputs, out):
    level = int(inputs.files['latch.txt'].read_text(encoding="utf-8"))
    out.write_bytes(b''.join(pack('<h', level // i) for i in range(1, 241)))


def stems(inputs, out):
    track = bytearray(FRAMES * SAMPLES * 2)
    start = (42 + inputs.params['shift_frames']) * SAMPLES * 2
    take = inputs.upstream['audio'].read_bytes()
    track[start:start + len(take)] = take
    out.write_bytes(track)


def mix(inputs, out):
    samples = iter_unpack('<h', inputs.upstream['audio_stems'].read_bytes())
    out.write_bytes(b''.join(pack('<h', value + i % 17 - 8) for i, (value,) in enumerate(samples)))


def chunk(tag, data):
    return tag + pack('<I', len(data)) + data


def mux(inputs, out):
    """Interleave uncompressed BGR24 frames and signed PCM16 in a RIFF AVI."""
    src = inputs.upstream
    video = src['timeline_conform'].read_bytes() + src['relight_comp'].read_bytes()
    pcm = src['mix'].read_bytes()
    if len(video) != FRAMES * PIXELS or len(pcm) != FRAMES * SAMPLES * 2:
        raise ValueError('AV duration mismatch')

    def stream(kind, handler, scale, rate, length, size, fmt):
        rect = (W, H) if kind == b'vids' else (0, 0)
        header = pack('<4s4sIHH8I4h', kind, handler, 0, 0, 0, 0, scale, rate, 0,
                      length, 0, 0xffffffff, size, 0, 0, *rect)
        return chunk(b'LIST', b'strl' + chunk(b'strh', header) + chunk(b'strf', fmt))

    head = pack('<14I', round(1e6 / FPS), 0, 0, 0, FRAMES, 0, 2, 0, W, H, 0, 0, 0, 0)
    rgb = pack('<IiiHH6I', 40, W, -H, 1, 24, 0, PIXELS * 3, 0, 0, 0, 0)
    wave = pack('<HHIIHH', 1, 1, RATE, 2 * RATE, 2, 16)
    header = (chunk(b'avih', head) + stream(b'vids', b'DIB ', 1, FPS, FRAMES, 0, rgb)
              + stream(b'auds', bytes(4), 2, RATE * 2, FRAMES * SAMPLES, 2, wave))
    media = bytearray()
    for f in range(FRAMES):
        frame = video[f * PIXELS:(f + 1) * PIXELS]
        media.extend(chunk(b'00db', b''.join(bytes([v]) * 3 for v in frame)))
        media.extend(chunk(b'01wb', pcm[f * SAMPLES * 2:(f + 1) * SAMPLES * 2]))
    out.write_bytes(chunk(b'RIFF', b'AVI ' + chunk(b'LIST', b'hdrl' + header) + chunk(b'LIST', b'movi' + media)))


def streams(movie):
    data = movie.read_bytes()
    cursor = data.index(b'movi') + 4
    tracks = {b'00db': bytearray(), b'01wb': bytearray()}
    while cursor < len(data):
        tag, size = unpack_from('<4sI', data, cursor)
        cursor += 8
        tracks[tag].extend(data[cursor:cursor + size])
        cursor += size
    return tuple(bytes(v) for v in tracks.values())


def production(root, calls, *, shift=0, ev=0, hold=0, speed=1):
    stages = []

    def add(name, runner, deps=(), ext='raw', **kwargs):
        def measured(inputs, out):
            calls.append(name)
            runner(inputs, out)
        stages.append(Stage(name, f'media/{name}.{ext}', measured, deps, **kwargs))

    for i, name in enumerate(SHOTS, 1):
        add(name, render, material_deps=('glass',) if i in (1, 3) else ('asphalt',),
            params=dict(shot=i, speed=speed if i == 2 else 1, frames=36 if i == 3 else 24))
    # Shots 01 and 03 have a grade, 02 goes straight to the cut, and the
    # locked 04 is appended at mux. Thus an EV change needn't reconform 01–03.
    add('comp_shot_01', comp, (SHOTS[0],))
    add('comp_shot_03', comp, (SHOTS[2],))
    add('render_exr', render_exr, ext='exr')
    add('relight_comp', relight, ('render_exr', SHOTS[3]), params={'water_ev': ev})
    add('timeline_conform', conform, ('comp_shot_01', SHOTS[1], 'comp_shot_03'),
        params={'extra_frames': hold})
    add('audio', audio, input_files=('latch.txt',))
    add('audio_stems', stems, ('audio',), params={'shift_frames': shift})
    add('mix', mix, ('audio_stems',))
    add('mux', mux, ('timeline_conform', 'relight_comp', 'mix'), ext='avi')
    return ProductionGraph(root, stages, materials=MATERIALS)


def seed(root):
    root.mkdir(exist_ok=True)
    for name, value in [('glass.shader', '80'), ('asphalt.shader', '64'), ('latch.txt', '12000')]:
        (root / name).write_text(value, encoding="utf-8")


def build(graph):
    return execute_plan(graph, plan_revision(graph))


def snapshot(graph):
    result = {}
    for name, stage in graph.stages.items():
        path = graph.root / stage.output
        if path.is_file():
            stat = path.stat()
            result[name] = (sha(path.read_bytes()), stat.st_ino, stat.st_mtime_ns)
    return result


class Revisions(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix='studio-revision-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        seed(self.root)
        self.calls = []
        self.graph = production(self.root, self.calls)

    def revision(self, graph, expected):
        """Count calls independently and check both reports against the actual files."""
        self.calls.clear()
        before = snapshot(graph)
        plan = plan_revision(graph)
        self.assertEqual(self.calls, [])
        self.assertEqual(plan['recomputed'], expected)
        untouched = [k for k in graph.order if k not in expected]
        self.assertEqual(plan['skipped'], untouched)
        result = execute_plan(graph, plan)
        self.assertEqual(result['recomputed'], expected)
        self.assertEqual(result['skipped'], untouched)
        self.assertEqual(self.calls, expected)
        after = snapshot(graph)
        state = json.loads((self.root / 'cache_state.json').read_bytes())['stages']
        self.assertEqual(json.loads((self.root / 'build_plan.json').read_bytes()), result)
        for name in graph.order:
            entry = state[name]
            self.assertEqual(entry['output_sha256'], after[name][0])
            self.assertEqual(entry['upstream'], {k: after[k][0] for k in graph.stages[name].deps})
            self.assertEqual(len(entry['cache_key']), 64)
            if name in untouched:
                self.assertEqual(before[name], after[name], name)
            elif name in before:
                self.assertNotEqual(before[name][0], after[name][0], name)
            self.assertEqual(result['stages'][name]['reasons'], plan['stages'][name]['reasons'])
        return result

    def test_director_revisions(self):
        self.revision(self.graph, list(self.graph.order))
        cold = len(self.calls)
        self.revision(self.graph, [])
        movie = self.root / 'media/mux.avi'
        video, sound = streams(movie)
        self.assertEqual((len(video), len(sound)), (FRAMES * PIXELS * 3, FRAMES * SAMPLES * 2))
        print(f'cold={cold} no_op={len(self.calls)} '
              f'frames={FRAMES} samples={len(sound) // 2} video_sha256={sha(video)}')
        cases = [
            ('sound', {'shift': -3}, ['audio_stems', 'mix', 'mux'], 'shift_frames'),
            ('water', {'ev': -1}, ['relight_comp', 'mux'], 'water_ev'),
            ('hold', {'hold': 12}, ['timeline_conform', 'mux'], 'extra_frames'),
            ('camera', {'speed': 2}, [SHOTS[1], 'timeline_conform', 'mux'], 'speed'),
            ('glass', {}, [SHOTS[0], SHOTS[2], 'comp_shot_01', 'comp_shot_03',
                           'timeline_conform', 'mux'], None),
        ]
        params = {}
        total, renders, skipped = 0, 0, 0
        for label, change, expected, field in cases:
            params.update(change)
            if label == 'glass':
                (self.root / MATERIALS['glass']).write_text('54', encoding="utf-8")
            graph = production(self.root, self.calls, **params)
            result = self.revision(graph, expected)
            rows = result['stages']
            if field:
                self.assertEqual(rows[expected[0]]['reasons'], {'changed_params': [field]})
            else:
                self.assertEqual(result['indirect_lighting_scope'], 'shot_full_rerender')
                for k in expected[:2]:
                    self.assertEqual(rows[k]['reasons']['changed_files'], ['glass.shader'])
                    self.assertEqual(rows[k]['reasons']['changed_materials'], ['glass'])
                    self.assertEqual(rows[k]['indirect_lighting_scope'], 'shot_full_rerender')
            for k in expected:
                changed = sorted(set(graph.stages[k].deps) & set(expected))
                if changed:
                    self.assertEqual(rows[k]['reasons'], {'upstream_changed': changed})
            current, pcm = streams(movie)
            if label == 'sound':
                self.assertEqual(sha(video), sha(current))
                def peak(track):
                    return max(range(len(track) // 2), key=lambda i: unpack_from('<h', track, 2 * i)[0])
                self.assertEqual(peak(pcm) - peak(sound), -6000)
            else:
                self.assertEqual(sound, pcm)
                self.assertNotEqual(video, current)
            stride = PIXELS * 3
            if label == 'water':
                self.assertEqual(video[:72 * stride], current[:72 * stride])
                for i, (a, b) in enumerate(zip(video[72 * stride:], current[72 * stride:])):
                    y, x = divmod((i // 3) % PIXELS, W)
                    self.assertEqual(a - b, 0 if y < H // 2 else x + y + 4)
            if label == 'hold':
                self.assertEqual(video[:36 * stride], current[:36 * stride])
                self.assertEqual(video[48 * stride:], current[48 * stride:])
                self.assertNotEqual(video[36 * stride:48 * stride], current[36 * stride:48 * stride])
            if label == 'camera':
                self.assertEqual(video[:24 * stride], current[:24 * stride])
                self.assertEqual(video[36 * stride:], current[36 * stride:])
            # Independent cold rebuild, never counted as an incremental call.
            with TemporaryDirectory() as directory:
                clean = Path(directory)
                for name in [*MATERIALS.values(), 'latch.txt']:
                    shutil.copyfile(self.root / name, clean / name)
                reference = production(clean, [], **params)
                build(reference)
                self.assertEqual(movie.read_bytes(), (clean / 'media/mux.avi').read_bytes())
            video, sound = current, pcm
            count = sum(k.startswith('render_') for k in self.calls)
            total += len(self.calls)
            renders += count
            skipped += len(result['skipped'])
            print(f'{label}: recomputed={len(self.calls)} skipped={len(result["skipped"])} '
                  f'renders={count} {", ".join(self.calls)}')
        self.assertEqual(renders, 3)
        print(f'PASS revisions=5/5 executed={total} skipped={skipped} renders={renders} '
              f'wasted_renders={renders - 3} cold_matches=5/5')

    def test_damage_and_identical_upstream(self):
        self.revision(self.graph, list(self.graph.order))
        before = snapshot(self.graph)
        for name, reason in [(SHOTS[0], 'output_modified'), ('audio_stems', 'output_missing')]:
            self.calls.clear()
            file = self.root / self.graph.stages[name].output
            if reason == 'output_missing':
                file.unlink()
            else:
                file.write_bytes(bytes(file.stat().st_size))
            plan = plan_revision(self.graph)
            self.assertTrue(plan['stages'][name]['reasons'][reason])
            result = execute_plan(self.graph, plan)
            self.assertEqual(self.calls, [name])
            self.assertEqual(result['recomputed'], [name])
            self.assertIn('mux', result['pruned'])
            after = snapshot(self.graph)
            self.assertEqual(before[name][0], after[name][0])
            for k in result['skipped']:
                self.assertEqual(before[k], after[k])
            before = after
        print('PASS modified/deleted=2/2 downstream_calls=0')

    def test_content_keys(self):
        """Ignore timestamps and dict order, catch same-size changes with restored times."""
        build(self.graph)
        shader = self.root / 'glass.shader'
        shader.touch()
        params = self.graph.stages[SHOTS[0]].params
        params['shot'] = params.pop('shot')
        self.revision(self.graph, [])
        stat = shader.stat()
        shader.write_text('81', encoding="utf-8")
        os.utime(shader, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertEqual(plan_revision(self.graph)['recomputed'], [
            SHOTS[0], SHOTS[2], 'comp_shot_01', 'comp_shot_03', 'timeline_conform', 'mux'])

    def test_file_stale_plan_and_failure(self):
        build(self.graph)
        self.calls.clear()
        plan = plan_revision(self.graph)
        (self.root / 'latch.txt').write_text('11000', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, 'Stale'):
            execute_plan(self.graph, plan)
        self.assertEqual(self.calls, [])
        result = self.revision(self.graph, ['audio', 'audio_stems', 'mix', 'mux'])
        self.assertEqual(result['stages']['audio']['reasons'], {'changed_files': ['latch.txt']})
        prior = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

        def fail(inputs, out):
            out.write_bytes(b'partial')
            raise RuntimeError('cancelled')

        graph = ProductionGraph(self.root, [Stage('mux', 'media/mux.avi', fail)])
        with self.assertRaisesRegex(RuntimeError, 'cancelled'):
            build(graph)
        self.assertEqual(prior, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_invalid_graph(self):
        def never(inputs, out):
            self.fail('runner called during preflight')

        a = Stage('a', 'a.raw', never, ('b',))
        b = Stage('b', 'b.raw', never, ('a',))
        with self.assertRaisesRegex(ValueError, 'cycle'):
            ProductionGraph(self.root, [a, b])
        with self.assertRaisesRegex(ValueError, 'unknown dependencies'):
            ProductionGraph(self.root, [a])
        with self.assertRaisesRegex(ValueError, 'unknown materials'):
            ProductionGraph(self.root, [Stage('x', 'x', never, material_deps=('fog',))])
        with self.assertRaises(FileNotFoundError):
            build(ProductionGraph(self.root, [Stage('x', 'x', never, input_files=('lost',))]))
        for bad in ('../outside', 'cache_state.json', 'build_plan.json', 'a.raw'):
            with self.assertRaises(ValueError):
                build(ProductionGraph(self.root, [a, Stage('b', bad, never)]))
        (self.root / 'valid').write_bytes(b'previous')
        blocked = [Stage('first', 'valid', never), Stage('second', 'latch.txt/child', never)]
        with self.assertRaisesRegex(ValueError, 'output directory'):
            build(ProductionGraph(self.root, blocked))
        self.assertEqual((self.root / 'valid').read_bytes(), b'previous')
        self.assertFalse((self.root / 'cache_state.json').exists())
        print('PASS cycle/missing_input/missing_stage/missing_material/restricted_outputs')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true', required=True)
    parser.parse_args()
    unittest.main(argv=[sys.argv[0]])
