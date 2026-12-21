"""CPU-only Wave 5-B registry, pre-vis and editorial interchange regressions."""
import argparse
from dataclasses import replace
from fractions import Fraction
import json
from math import dist
import os
from pathlib import Path
import random
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from directing import staging, storyboard as sb, techniques, techniques_ext
from directing.storyboard import ShotBeat, Storyboard, compile_storyboard, sample_at_frame
from edit.timeline import Timeline


QUERIES = {
    'scale_reveal_architecture': ('让观众意识到建筑很大', '这栋楼有多高', '表现楼的高大',
                                  '这座楼到底有多高', '楼有多高', '楼很高', 'tall building',
                                  'show the scale of a skyscraper', '让观众感受到 tall building'),
    'foreground_occlusion_reveal': ('用前景遮挡来揭示人物', 'a pillar wipes across the foreground'),
    'sound_before_picture_reveal': ('门铃先响', '先听到门铃再看到来人', 'sound before picture', 'J-cut'),
    'attention_rack_shift': ('从冷色移到暖色', '从冷到暖', 'pull focus from cold to warm'),
    'graphic_motif_match_cut': ('图形匹配', 'match cut between two shapes'),
    'multi_subject_power_blocking': ('用人物站位表现主导权', 'stage the actors to show dominance',
                                     'shift power between two people'),
    'dolly_zoom_vertigo': ('推拉变焦', '希区柯克', 'Hitchcock zoom', '请帮我找一下 dolly zoom'),
    'orbit_power_reversal': ('环绕翻转', 'orbit the actors to reverse power'),
    'threshold_pass_through': ('穿门', '穿过门框进入室内', 'fly through a doorway'),
    'action_match_continuity': ('动作匹配', 'match on action', 'cut on movement'),
}
NOISE = ('的', '了', '让观', '观众', '我很高兴', '今天天气很好', '让观众看看今天天气很好',
         '观众意识到今天天气很好', '随便写点无关的话', '!!!', 'the', 'unrelated weather forecast',
         'j', 'j!', 'the weather is cool today', 'I am walking around today')


class LibraryTests(unittest.TestCase):
    def test_registration_and_builds(self):
        self.assertEqual(len(sb.ALL_TECHNIQUES), 10)
        self.assertEqual({c.tech_id for c in sb.ALL_TECHNIQUES}, set(QUERIES))
        self.assertEqual(sb.ALL_TECHNIQUES, techniques.TECHNIQUES + techniques_ext.EXTENDED_TECHNIQUES)
        with self.assertRaises(ValueError):
            sb._registry(sb.ALL_TECHNIQUES + (replace(sb.ALL_TECHNIQUES[0], intent='duplicate'),))
        for card in sb.ALL_TECHNIQUES:
            with self.subTest(card=card.tech_id):
                recipe = sb.instantiate_any(card.tech_id)
                self.assertIsInstance(recipe, techniques.Recipe)
                self.assertEqual(recipe.tech_id, card.tech_id)
                self.assertTrue(recipe.passed, recipe.failures)
                self.assertEqual(len(recipe.keys), 144 if card.tech_id == 'scale_reveal_architecture' else 96)
                custom = sb.instantiate_any(card.tech_id, frames=101, res=[1280, 720], fps=30)
                self.assertTrue(custom.passed, custom.failures)
                self.assertEqual((len(custom.keys), custom.fps, custom.keys[0].optics.size),
                                 (101, 30, (1280, 720)))

    def test_search(self):
        find = sb.query_all_techniques
        for card in sb.ALL_TECHNIQUES:
            for term in (card.tech_id, card.intent, *QUERIES[card.tech_id]):
                with self.subTest(q=term):
                    hits = find(' ' + term.upper() + ' ')
                    self.assertTrue(hits)
                    self.assertEqual(hits[0], card)
        for q in NOISE:
            with self.subTest(q=q):
                self.assertEqual(find(q), [])
        self.assertEqual(find(''), list(sb.ALL_TECHNIQUES))
        self.assertEqual([c.tech_id for c in find('', 'ReVeAl')],
                         ['scale_reveal_architecture', 'foreground_occlusion_reveal',
                          'sound_before_picture_reveal', 'threshold_pass_through'])
        self.assertEqual(find('动作匹配', 'reveal'), [])
        self.assertEqual(find('高楼', 'attention'), [])


FILM = Storyboard('The last door / 最后一扇门', beats=(
    ShotBeat('A', 'scale_reveal_architecture', 144, intent='Establish the tower'),
    ShotBeat('B', 'threshold_pass_through', 72, audio_lead_frames=8),
    ShotBeat('C', 'sound_before_picture_reveal', 96, {'lead_frames': -24},
             audio_lead_frames=-12, note='Bell | hold\nthen reveal'),
    ShotBeat('D', 'dolly_zoom_vertigo', 48),
))

# Independent edit decision lists, each row (source in, source out, record in,
# record out). C has 12 frames of pre-roll. A needs 8 frames of sound tail.
VIDEO = [(0, 144, 0, 144), (0, 72, 144, 216), (12, 108, 216, 312), (0, 48, 312, 360)]
AUDIO = [(0, 152, 0, 152), (8, 60, 152, 204), (0, 108, 204, 312), (0, 48, 312, 360)]


def _edl_rows(path):
    def frames(tc):
        h, m, s, f = map(int, tc.split(':'))
        return ((60*h + m)*60 + s)*24 + f

    return [tuple(map(frames, line.split()[-4:])) for line in path.read_text(encoding="utf-8").splitlines()
            if line[:3].isdigit()]


def _otio_rows(track):
    cursor, rows = 0, []
    for item in track['children']:
        span = item['source_range']
        first = span['start_time']['value']
        length = span['duration']['value']
        if span['duration']['rate'] != 24 or span['start_time']['rate'] != 24:
            raise AssertionError('Wrong OTIO clock')
        if item['OTIO_SCHEMA'] == 'Clip.1':
            rows.append((first, first+length, cursor, cursor+length))
        cursor += length
    return rows


def _fcpxml_rows(path):
    def frames(node, key):
        return Fraction(node.get(key)[:-1])*24

    def row(clip, origin):
        first, length = frames(clip, 'start'), frames(clip, 'duration')
        at = origin + frames(clip, 'offset')
        return first, first+length, at, at+length

    video, audio = [], []
    for parent in ET.parse(path).findall('.//spine/asset-clip'):
        first, _, at, _ = row(parent, 0)
        video.append(row(parent, 0))
        # Connected audio is anchored to the parent picture's source clock.
        audio.extend(row(child, at-first) for child in parent.findall('asset-clip'))
    return video, audio


class StoryboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.film = compile_storyboard(FILM)

    def test_global_spans_and_split_offsets(self):
        film = self.film
        self.assertEqual((film.total_frames, film.duration_seconds), (360, 15))
        self.assertEqual(film.cut_frames, (144, 216, 312))
        picture = [(s.start, s.end, s.shot_id) for s in film.shots]
        sound = [(s.audio_start, s.audio_end, s.shot_id) for s in film.shots]
        self.assertEqual(picture, [(a, b, i) for (_, _, a, b), i in zip(VIDEO, 'ABCD')])
        self.assertEqual(sound, [(a, b, i) for (_, _, a, b), i in zip(AUDIO, 'ABCD')])
        self.assertEqual([f for a, b, _ in picture for f in range(a, b)], list(range(360)))
        splits = staging.listener_hold_metrics(picture, sound, 360)['audio_offsets']
        self.assertEqual(list(film.audio_offsets), splits)
        self.assertEqual([(s['kind'], s['offset_frames']) for s in splits], [('L', 8), ('J', -12)])
        # The internal reveal must still use its own cue, not the storyboard split.
        metrics = film.shots[2].recipe.metrics
        self.assertEqual(metrics['onset'] - metrics['exit_frame'], -24)

    def test_absolute_seeks(self):
        # Build an independent reference directly through the two original APIs.
        expected = []
        for beat, build in zip(FILM.beats, (techniques.instantiate_technique,
                                             techniques_ext.instantiate_extended)*2):
            recipe = build(beat.tech_id, frames=beat.frames, res=FILM.res, **(beat.params or {}))
            for f, k in enumerate(recipe.keys):
                expected.append((beat.shot_id, f, (*k.eye, *k.aim, k.optics.lens, recipe.move(f)[3], k.focus)))
        shuffled = list(range(360))
        random.Random(502).shuffle(shuffled)
        drift = 0.
        for order in (range(360), reversed(range(360)), shuffled):
            for frame in order:
                name, local, key = sample_at_frame(self.film, frame)
                ref_name, ref_local, ref_key = expected[frame]
                self.assertEqual((name, local), (ref_name, ref_local))
                actual = (*key.eye, *key.aim, key.lens, key.roll, key.focus_m)
                drift = max(drift, dist(actual, ref_key))
                self.assertEqual(actual, ref_key)
        self.assertEqual(drift, 0.)
        type(self).seek_drift = drift
        for f in (-1, 360, 1.5, True):
            with self.assertRaises(ValueError):
                sample_at_frame(self.film, f)

    def test_pacing_and_sheet(self):
        report = self.film.pacing_report
        self.assertTrue(self.film.passed, report)
        self.assertEqual(report['durations_frames'], (144, 72, 96, 48))
        self.assertAlmostEqual(report['rhythm_contrast'], 48/90)
        self.assertEqual(report['focal_lengths_mm'][1:], ((28, 28), (40, 40), (24, 72)))
        self.assertEqual([b['seconds'] for b in report['beats'] if b['passed']], [6, 3, 4, 2])
        self.assertEqual([c['frame'] for c in report['cuts'] if c['passed']], [144, 216, 312])
        self.assertAlmostEqual(report['cuts'][1]['angle_deg'], 0.)
        sheet = sb.export_shot_sheet_md(self.film)
        self.assertEqual(len(sheet.splitlines()), 10)
        for text in ('Establish the tower', '穿越门框', '[216, 312)', 'L +8f', 'J -12f',
                     r'Bell \| hold then reveal', '24.0 → 72.0'):
            self.assertIn(text, sheet)

    def test_duplicate_angle_failed_recipe_and_rack(self):
        rack = ShotBeat('r1', 'attention_rack_shift', 96)
        film = compile_storyboard(Storyboard('Repeat', beats=(rack, replace(rack, shot_id='r2'))))
        report = film.pacing_report
        self.assertTrue(all(r['passed'] for r in report['beats']))
        self.assertTrue(report['cuts'][0]['jump_cut'])
        self.assertFalse(film.passed)
        self.assertEqual(report['rhythm_contrast'], 0.)
        for f in (0, 48, 95):
            key = sample_at_frame(film, f).key
            self.assertEqual(key.focus_m, film.shots[0].recipe.keys[f].focus)
            self.assertNotAlmostEqual(key.focus_m, dist(key.eye, key.aim))
        bad = replace(rack, params={'fstop': 128})
        failed = compile_storyboard(Storyboard('Failed', beats=(FILM.beats[0], bad, FILM.beats[3])))
        self.assertFalse(failed.passed)
        self.assertEqual([c['failed_shots'] for c in failed.pacing_report['cuts']], [('r1',), ('r1',)])
        self.assertIn('insufficient defocus', sb.export_shot_sheet_md(failed))

    def test_timeline_and_exports(self):
        timeline = sb.to_timeline(self.film, {'C': Path('rushes/门铃 take 2.mov')})
        self.assertIsInstance(timeline, Timeline)
        self.assertEqual((timeline.frames, timeline.cuts), (360, [144, 216, 312]))
        self.assertEqual((timeline.name, timeline.fps, timeline.width, timeline.height),
                         (FILM.title, 24, 1280, 720))
        self.assertEqual(timeline.video[2].source, os.fspath(Path('rushes/门铃 take 2.mov')))
        for video, audio in zip(timeline.video, timeline.audio[0]):
            self.assertEqual(video.source, audio.source)
            self.assertEqual(video.at-video.start, audio.at-audio.start)
        self.assertEqual(timeline.audio_anchors()['C:audio']['sample'], 408000)
        with TemporaryDirectory(prefix='storyboard-') as directory:
            work = Path(directory).resolve()
            previous = Path.cwd()
            os.chdir(work)
            try:
                paths = timeline.export(work / 'edit')
                loaded = Timeline.load(paths['json'])
            finally:
                os.chdir(previous)
            self.assertEqual(loaded, timeline)
            otio = json.loads(paths['otio'].read_text(encoding="utf-8"))
            tracks = {t['name']: t for t in otio['tracks']['children']}
            for lane, rows, edl in (('V1', VIDEO, 'edl'), ('A1', AUDIO, 'A1.edl')):
                segments = loaded.tracks[lane]
                self.assertEqual([(s.start, s.end, s.at, s.stop) for s in segments], rows)
                self.assertEqual(_otio_rows(tracks[lane]), rows)
                self.assertEqual(_edl_rows(paths[edl]), rows)
            self.assertEqual(_fcpxml_rows(paths['fcpxml']), (VIDEO, AUDIO))

    def test_fractional_rate_and_single_beat(self):
        board = Storyboard('Solo', Fraction(24000, 1001), (960, 540), [FILM.beats[-1]])
        film = compile_storyboard(board)
        self.assertEqual(film.pacing_report['cuts'], ())
        self.assertEqual(film.duration_seconds, Fraction(1001, 500))
        tl = sb.to_timeline(film)
        self.assertEqual((tl.fps, tl.cuts, tl.frames), (board.fps, [], 48))
        self.assertEqual(tl.video[0].source, 'D.mov')

    def test_consecutive_j_cuts(self):
        a, b, c, _ = FILM.beats
        b = replace(b, audio_lead_frames=-8)
        # The sound of B must survive its own picture cut, even by one frame.
        with self.assertRaises(ValueError):
            compile_storyboard(replace(FILM, beats=(a, b, replace(c, audio_lead_frames=-72))))
        film = compile_storyboard(replace(FILM, beats=(a, b, replace(c, audio_lead_frames=-71))))
        self.assertEqual([(s.at, s.stop) for s in sb.to_timeline(film).audio[0]],
                         [(0, 136), (136, 145), (145, 312)])

    def test_invalid_inputs(self):
        a, b, c, _ = FILM.beats
        with self.assertRaises(ValueError):
            sb.instantiate_any('unknown')
        for fps in (0, -24, float('nan'), float('inf'), True):
            with self.subTest(fps=fps), self.assertRaises(ValueError):
                compile_storyboard(replace(FILM, fps=fps))
        for beats in ((), iter(()), (replace(a, tech_id='unknown'),), (a, a),
                      (replace(a, shot_id=''),), (replace(a, shot_id='@final'),),
                      (replace(a, frames=0),), (replace(a, frames=-1),),
                      (replace(a, frames=12.5),), (replace(a, params={'fps': 25}),),
                      (replace(a, transition='dissolve'),), (replace(a, audio_lead_frames=-1),),
                      (a, replace(b, audio_lead_frames=-145)),
                      (a, replace(b, audio_lead_frames=72)),
                      (a, replace(b, audio_lead_frames=1.5)),
                      (a, b, replace(c, audio_lead_frames=73)),
                      (a, b, replace(c, audio_lead_frames=-65)),  # crosses B's delayed sound
                      (a, b, replace(c, audio_lead_frames=-64))):
            with self.subTest(beats=beats), self.assertRaises(ValueError):
                compile_storyboard(replace(FILM, beats=beats))
        with self.assertRaises(ValueError):
            compile_storyboard(replace(FILM, res=(1280, 0)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true', required=True, help='run every CPU regression')
    parser.parse_args()
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped:
        raise SystemExit(1)
    print('CPU', json.dumps(dict(python=sys.version.split()[0], tests=result.testsRun,
                                 skipped=len(result.skipped), cards=len(sb.ALL_TECHNIQUES),
                                 paraphrases=sum(map(len, QUERIES.values())), noise=len(NOISE),
                                 frames=StoryboardTests.film.total_frames, seek_drift=StoryboardTests.seek_drift,
                                 cuts=StoryboardTests.film.cut_frames,
                                 splits=StoryboardTests.film.audio_offsets), ensure_ascii=False))


if __name__ == '__main__':
    main()
