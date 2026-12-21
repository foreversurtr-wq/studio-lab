"""Frame-exact directing pre-vis. All spans are zero-based and half-open.

At a picture cut F the incoming beat's audio starts at F + audio_lead_frames.
Negative means J (incoming sound early), positive means L (outgoing sound
continues). These editorial splits are independent of cues inside a recipe.
"""
from bisect import bisect_right
from dataclasses import dataclass, replace
from math import acos, degrees, dist, isfinite
from numbers import Real
import re
from typing import NamedTuple

from edit.timeline import Segment, Timeline
from . import techniques, techniques_ext


def _registry(cards):
    by_id = {}
    for card in cards:
        if card.tech_id in by_id:
            raise ValueError(f'Duplicate directing technique: {card.tech_id}')
        by_id[card.tech_id] = card
    return by_id


_BY_ID = _registry(techniques.TECHNIQUES + techniques_ext.EXTENDED_TECHNIQUES)
ALL_TECHNIQUES = tuple(_BY_ID.values())

# Extra vocabulary belongs to search only. Keep the executable cards intact.
_ALIASES = {
    'scale_reveal_architecture': 'building buildings tall height towering skyscraper huge '
                                 '建筑 栋楼 座楼 楼房 楼宇 楼高 楼很高 楼很大 楼有多高 高大 巨大 摩天大楼',
    'foreground_occlusion_reveal': 'obstruction obscured pillar wipes 遮住 前景遮挡 擦镜',
    'sound_before_picture_reveal': 'doorbell rings 声音 先听 后见',
    'attention_rack_shift': 'refocus cold cool warm 移焦 冷色 暖色 冷到暖 焦点',
    'graphic_motif_match_cut': 'shape shapes circle visual 图形 形状匹配 圆形',
    'multi_subject_power_blocking': 'actor actors staging dominance height shift 群像 多人 调度 高低 走位',
    'dolly_zoom_vertigo': 'push pull pushpull 推拉变焦 变焦',
    'orbit_power_reversal': 'circle around actors reverse swap 权力反转 环绕 翻转',
    'threshold_pass_through': 'door gate flythrough 门框 穿过门 穿越门',
    'action_match_continuity': 'movement motion 动作匹配 动作 接动作',
}
_FILLER = re.compile(r'让观众|让观|观众|意识到?|逐渐|表现|镜头|[的了和与或从至让很]')
_COMMON = {'an', 'the', 'in', 'on', 'to', 'of', 'with', 'and', 'before', 'through'}
# These are useful in combinations (e.g. "power shift") but weak in isolation
# within a sentence (e.g. "the weather is cool today").
_WEAK = set('around cold cool warm cut match shift reverse pass window height tall huge '
            'pull push power actors circle lead picture rings'.split())


def _tokens(text):
    text = re.sub(r'\bj[ _-]cut\b', 'jcut', text)
    words, grams = techniques._cjk_tokens(_FILLER.sub(' ', text))
    words = {w for token in words for w in re.split('[-_]', token) if len(w) > 1} - _COMMON
    return words, {g for g in grams if len(g) == 2}


def query_all_techniques(query, category=None):
    """Rank exact names, then bilingual evidence, breaking ties in registry order."""
    q = query.casefold().strip()
    cat = category.casefold().strip() if category is not None else None
    cards = [c for c in ALL_TECHNIQUES if cat is None or c.category == cat]
    if not q:
        return cards
    words, grams = _tokens(q)
    long_query = len(re.findall(r'[\u4e00-\u9fff]', q)) >= 5
    ranked = []
    for card in cards:
        if q in (card.tech_id, card.intent.casefold()):
            return [card]
        terms = (card.keywords + ' ' + _ALIASES[card.tech_id]).casefold()
        text = ' '.join((card.tech_id, card.category, card.intent, terms, *card.variants))
        vocab, pairs = _tokens(text)
        matches = words & vocab
        english, chinese = len(matches), len(grams & pairs)
        # A single accidental pair in a sentence is weak evidence. A complete
        # keyword such as 门铃 or 穿门 is useful even in a long question.
        keyword = any(term in q for term in re.findall(r'[\u4e00-\u9fff]{2,}', terms))
        if len(words) > 1 and english == 1 and matches <= _WEAK:
            english = 0
        if not english and not keyword and chinese < (2 if long_query else 1):
            continue
        score = 4*english + 3*chinese + 5*keyword + 10*(q in text)
        ranked.append((score, card))
    return [c for _, c in sorted(ranked, key=lambda row: -row[0])]


def _format(fps, res):
    if (not isinstance(fps, Real) or isinstance(fps, bool) or not isfinite(fps) or fps <= 0
            or not isinstance(res, (tuple, list)) or len(res) != 2
            or any(type(n) is not int or n <= 0 for n in res)):
        raise ValueError('Expected positive FPS and two positive integer dimensions')
    return tuple(res)


def instantiate_any(tech_id, **params):
    """Build either family of cards with its native defaults and recipe checks."""
    if not isinstance(tech_id, str) or tech_id not in _BY_ID:
        raise ValueError(f'Unknown directing technique: {tech_id}')
    frames = params.pop('frames', 144 if tech_id == 'scale_reveal_architecture' else 96)
    fps = params.pop('fps', 24)
    res = _format(fps, params.pop('res', (1920, 1080)))
    if type(frames) is not int or frames < 4:
        raise ValueError('Each recipe needs at least four integer frames')
    return _BY_ID[tech_id].build(frames, res, fps, **params)


@dataclass(frozen=True)
class ShotBeat:
    shot_id: str
    tech_id: str
    frames: int
    params: dict = None
    intent: str = ''
    audio_lead_frames: int = 0
    transition: str = 'cut'
    note: str = ''


@dataclass(frozen=True)
class Storyboard:
    title: str
    fps: float = 24
    res: tuple = (1280, 720)
    beats: tuple = ()


class CameraKey(NamedTuple):
    eye: tuple
    aim: tuple
    lens: float
    roll: float
    focus_m: float


class FrameSample(NamedTuple):
    shot_id: str
    local_frame: int
    key: CameraKey


@dataclass(frozen=True)
class CompiledShot:
    beat: ShotBeat
    recipe: techniques.Recipe
    start: int
    end: int
    audio_start: int
    audio_end: int
    keys: tuple

    @property
    def shot_id(self):
        return self.beat.shot_id


@dataclass(frozen=True)
class CompiledStoryboard:
    board: Storyboard
    shots: tuple
    cut_frames: tuple
    audio_offsets: tuple

    @property
    def total_frames(self):
        return self.shots[-1].end

    @property
    def duration_seconds(self):
        return self.total_frames / self.board.fps

    @property
    def pacing_report(self):
        return pacing_report(self)

    @property
    def passed(self):
        return self.pacing_report['passed']


def _camera_keys(beat, recipe, board):
    """Snapshot roll from the rail and focus from the baked key (including racks)."""
    if (recipe.tech_id != beat.tech_id or recipe.fps != board.fps
            or len(recipe.keys) != beat.frames):
        raise ValueError(f'{beat.shot_id}: recipe does not match the beat')
    for f, k in enumerate(recipe.keys):
        eye, aim, lens, roll = recipe.move(f)
        if (k.frame != f or k.optics.size != board.res
                or (eye, aim, lens) != (k.eye, k.aim, k.optics.lens)
                or not all(map(isfinite, (*eye, *aim, lens, roll, k.focus)))
                or min(lens, k.focus, dist(eye, aim)) <= 0):
            raise ValueError(f'{beat.shot_id}: invalid camera at local frame {f}')
        yield CameraKey(eye, aim, lens, roll, k.focus)


def compile_storyboard(board):
    """Validate both clocks before building. Keep creative failures for review."""
    board = replace(board, beats=tuple(board.beats or ()), res=_format(board.fps, board.res))
    if not board.beats:
        raise ValueError('A storyboard needs at least one beat')
    seen = set()
    picture, audio, offsets = [0], [], []
    for i, beat in enumerate(board.beats):
        name = beat.shot_id
        if not isinstance(name, str) or not name.strip() or name == '@final' or name in seen:
            raise ValueError(f'Invalid or duplicate shot ID: {name}')
        seen.add(name)
        if not isinstance(beat.tech_id, str) or beat.tech_id not in _BY_ID:
            raise ValueError(f'{name}: unknown technique {beat.tech_id}')
        if type(beat.frames) is not int or beat.frames < 4:
            raise ValueError(f'{name}: expected at least four integer frames')
        if beat.transition != 'cut':
            raise ValueError(f'{name}: the timeline supports straight picture cuts only')
        if beat.params is not None and (not isinstance(beat.params, dict)
                                        or {'tech_id', 'frames', 'fps', 'res'} & beat.params.keys()):
            raise ValueError(f'{name}: params must contain only recipe-specific overrides')
        delta = beat.audio_lead_frames
        limit = board.beats[i-1].frames if i else 0
        if type(delta) is not int or abs(delta) > limit or delta >= beat.frames:
            raise ValueError(f'{name}: split must stay within the adjacent shots')
        start = picture[-1]
        # Even if the previous beat also starts early, some of its sound
        # must survive into its own picture for the split to be audible.
        if audio and start + delta <= max(audio[-1], picture[-2]):
            raise ValueError(f'{name}: audio cuts cross or displace all sound from the previous shot')
        if delta:
            offsets.append(dict(cut=start, kind='J' if delta < 0 else 'L',
                                speaker=name if delta < 0 else board.beats[i-1].shot_id,
                                offset_frames=delta))
        audio.append(start + delta)
        picture.append(start + beat.frames)
    audio.append(picture[-1])

    shots = []
    for i, beat in enumerate(board.beats):
        recipe = instantiate_any(beat.tech_id, frames=beat.frames, fps=board.fps, res=board.res,
                                 **(beat.params or {}))
        keys = tuple(_camera_keys(beat, recipe, board))
        shots.append(CompiledShot(beat, recipe, picture[i], picture[i+1], audio[i], audio[i+1], keys))
    return CompiledStoryboard(board, tuple(shots), tuple(picture[1:-1]), tuple(offsets))


def sample_at_frame(compiled, frame):
    """Direct lookup, including at a cut. Never integrate or re-evaluate a move."""
    if type(frame) is not int or not 0 <= frame < compiled.total_frames:
        raise ValueError('Frame outside the storyboard')
    shot = compiled.shots[bisect_right(compiled.cut_frames, frame)]
    local = frame - shot.start
    return FrameSample(shot.shot_id, local, shot.keys[local])


def _boundary(left, right):
    a, b = left.keys[-1], right.keys[0]
    da, db = dist(a.eye, a.aim), dist(b.eye, b.aim)
    dot = sum((x-y)*(u-v) for x, y, u, v in zip(a.aim, a.eye, b.aim, b.eye))
    angle = degrees(acos(max(-1., min(1., dot/(da*db)))))
    # Heuristic only: local sets need not share a world origin. Flag a small
    # angle change with a similar field of view or scale at the aim point.
    lens_ratio = b.lens/a.lens
    scale_ratio = lens_ratio*da/db
    jump = angle < 30 - 1e-9 and any(1/1.1 <= r <= 1.1 for r in (lens_ratio, scale_ratio))
    failed = tuple(s.shot_id for s in (left, right) if not s.recipe.passed)
    return dict(frame=right.start, outgoing=left.shot_id, incoming=right.shot_id,
                angle_deg=angle, lens_ratio=lens_ratio, scale_ratio=scale_ratio,
                jump_cut=jump, failed_shots=failed, passed=not jump and not failed)


def pacing_report(compiled):
    """Rhythm contrast is the mean absolute duration step divided by mean duration."""
    shots = compiled.shots
    lengths = tuple(s.end - s.start for s in shots)
    steps = [abs(b-a) for a, b in zip(lengths, lengths[1:])]
    contrast = sum(steps) / max(1, len(steps)) / (compiled.total_frames / len(shots))
    beats = tuple(dict(shot_id=s.shot_id, frames=s.beat.frames,
                       seconds=s.beat.frames/compiled.board.fps, passed=s.recipe.passed,
                       failures=s.recipe.failures) for s in shots)
    cuts = tuple(_boundary(a, b) for a, b in zip(shots, shots[1:]))
    return dict(durations_frames=lengths, rhythm_contrast=contrast,
                focal_lengths_mm=tuple((s.keys[0].lens, s.keys[-1].lens) for s in shots),
                beats=beats, cuts=cuts, passed=all(row['passed'] for row in beats + cuts))


def to_timeline(compiled, media_map=None):
    """Return V1 and a continuous A1 from shot_id -> AV source (default <id>.mov).

    Each source includes the required J pre-roll and L tail. Trimming the two
    tracks from a common origin preserves lip sync inside their overlap.
    """
    media = {} if media_map is None else media_map
    video, audio, cues = [], [], []
    ids = {s.shot_id for s in compiled.shots}
    for s in compiled.shots:
        source = media.get(s.shot_id, s.shot_id + '.mov')
        origin = min(s.start, s.audio_start)
        available = (0, max(s.end, s.audio_end) - origin)
        aid = s.shot_id + ':audio'
        while aid in ids:
            aid += ':audio'
        ids.add(aid)
        video.append(Segment(s.shot_id, source, available, s.start-origin, s.end-origin, s.start))
        audio.append(Segment(aid, source, available, s.audio_start-origin,
                             s.audio_end-origin, s.audio_start))
        cues.append(dict(id=aid, frame=s.audio_start, domain='audio', drives=[s.shot_id]))
    board = compiled.board
    return Timeline(video, (audio,), fps=board.fps, width=board.res[0], height=board.res[1],
                    name=board.title, cues=cues)


def export_shot_sheet_md(compiled):
    """Director's shot list. Picture and sound ranges use exclusive out frames."""
    def cell(text):
        return ' '.join(text.splitlines()).replace('\\', '\\\\').replace('|', '\\|')

    board = compiled.board
    report = compiled.pacing_report
    lines = [f'# {cell(board.title)}', '',
             f'{board.res[0]} × {board.res[1]} · {board.fps} fps · '
             f'{compiled.total_frames} frames · {float(compiled.duration_seconds):.2f} s', '',
             '| Shot | Picture [in, out) | Duration | Technique | Intent | Lens (mm) | '
             'Sound [in, out) | Edit | Review | Note |',
             '|---|---|---:|---|---|---:|---|---|---|---|']
    for i, s in enumerate(compiled.shots):
        beat = s.beat
        intent = beat.intent or _BY_ID[beat.tech_id].intent
        first, last = report['focal_lengths_mm'][i]
        lens = f'{first:g}' if first == last else f'{first:.1f} → {last:.1f}'
        offset = beat.audio_lead_frames
        edit = ('J' if offset < 0 else 'L') + f' {offset:+d}f' if offset else beat.transition
        review = list(s.recipe.failures)
        if i and report['cuts'][i-1]['jump_cut']:
            review.append('possible jump cut')
        row = (s.shot_id, f'[{s.start}, {s.end})', f'{beat.frames}f', beat.tech_id,
               intent, lens, f'[{s.audio_start}, {s.audio_end})', edit,
               ', '.join(review) or 'OK', beat.note)
        lines.append('| ' + ' | '.join(map(cell, row)) + ' |')
    return '\n'.join(lines) + '\n'
