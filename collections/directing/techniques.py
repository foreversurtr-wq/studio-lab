"""Executable directing studies. All picture spans are zero-based, half-open."""
from dataclasses import dataclass
from math import atan2, degrees, dist, hypot, isfinite, tan
import re

from camera import cine, moves
from . import attention, staging


@dataclass(frozen=True)
class Recipe:
    tech_id: str
    fps: float
    move: object                 # callable in continuous frames
    keys: tuple                  # cine.camera ready, including focus
    staging: dict                # world-space marks, dimensions and cue tracks
    timeline: tuple              # (start, end, subject)
    framing: dict                # name -> [(x_px, y_px, axial_depth_m), ...]
    metrics: dict
    failures: tuple

    @property
    def passed(self):
        return not self.failures


def _keys(move, frames, res):
    return tuple(moves.camera_key(move, f, res) for f in range(frames))


def _project(keys, marks):
    projections = {name: [] for name in marks}
    for k in keys:
        world = k.world
        for name, point in marks.items():
            p = point(k.frame) if callable(point) else point
            projections[name].append(k.optics.project(p, world))
    return {k: tuple(v) for k, v in projections.items()}


def _inside(projection, size):
    x, y, z = projection
    return z > 0 and 0 <= x <= size[0] and 0 <= y <= size[1]


def _recipe(name, fps, move, keys, stage, timeline, framing, metrics, checks):
    # Run the same picture tiling checks as the dialogue diagnostics.
    staging.listener_hold_metrics(timeline, (), len(keys))
    return Recipe(name, fps, move, keys, stage, timeline, framing, metrics,
                  tuple(reason for reason, ok in checks.items() if not ok))


def _ramp(f, start, end):
    return moves.ease_in_out((f - start) / (end - start))


def _mix(a, b, u):
    return tuple(x + (y-x)*u for x, y in zip(a, b))


def _nondecreasing(values):
    return all(b >= a - 1e-10 for a, b in zip(values, values[1:]))


def measure_facade(keys, base, height_m, width_m):
    """Measure a vertical facade in the XZ plane. Assume level roll, aim on axis.

    Use signed ray angles before clipping, including when the roof starts
    behind the lens. Coverage is the visible centreline / frame height.
    """
    x, y, z = base
    corners = tuple((x + dx, y, z + dz) for dx in (-width_m/2, width_m/2)
                    for dz in (0., height_m))
    angle, visible, coverage, complete = [], [], [], []
    for key in keys:
        world, p = key.world, key.optics
        rays = []
        for h in (z, z + height_m):
            _, vertical, back = cine.camera_space((x, y, h), world)
            rays.append(atan2(vertical, -back))
        low, high = rays
        _, fy, _, cy = p.intrinsics()
        bottom = max(low, atan2(cy - p.size[1], fy))
        top = min(high, atan2(cy, fy))
        angle.append(degrees(high - low))
        visible.append(degrees(max(0., top - bottom)))
        coverage.append(fy * (tan(top) - tan(bottom)) / p.size[1] if top > bottom else 0.)
        complete.append(all(_inside(p.project(c, world), p.size) for c in corners))
    checks = {
        'no sustained angular growth': _nondecreasing(angle) and angle[-1] - angle[0] >= 15,
        'visible span regresses': _nondecreasing(visible),
        'flat or shrinking screen coverage': (_nondecreasing(coverage)
                                             and coverage[-1] - coverage[0] >= .6),
        'facade clipped at finish': complete[-1],
        'missing pullback': dist(keys[-1].eye, base) > dist(keys[0].eye, base) + 1,
    }
    return dict(angular_height_deg=tuple(angle), visible_angle_deg=tuple(visible),
                vertical_coverage=tuple(coverage), full_facade=tuple(complete),
                corners=corners, checks=checks, passed=all(checks.values()))


# End elevation and lateral excursion in start radii.
_SCALE = {'low_pullback_tilt': (1.35, .43),
          'foreground_pole_pass': (2.75, -.96),
          'window_bay_ascend': (6.35, .67)}


def _architecture(frames, res, fps, *, variant='low_pullback_tilt', hero_height_m=64.,
                  hero_width_m=32., start_focus_point=(0., 0., .95), start_dist_m=3.,
                  end_dist_m=28., start_lens_mm=55., end_lens_mm=None, tilt_up_end_z=None,
                  base_z=15., human_height_m=1.7, eye_end_z=None, lateral_m=None):
    if variant not in _SCALE or not 0 < human_height_m < float('inf'):
        raise ValueError('Invalid scale variant or reference height')
    height, side = _SCALE[variant]
    move = moves.scale_reveal_move(
        hero_height_m, hero_width_m, start_focus_point, start_dist_m, end_dist_m,
        start_lens_mm, end_lens_mm, tilt_up_end_z, frames, base_z=base_z, size=res,
        eye_end_z=height if eye_end_z is None else eye_end_z,
        lateral_m=side*start_dist_m if lateral_m is None else lateral_m)
    x, y, _ = start_focus_point
    base = (x, y, base_z)
    # The tall volume sits on a podium. From below it, a retreat increases
    # subtense while d² < (base-eye_z)*(roof-eye_z) at fixed elevation.
    human = (x+.9, y-.6, 0.)
    balcony = (x-hero_width_m*.10, y, base_z)
    pole = (x-.5, y-.8*start_dist_m, 0.)
    marks = dict(detail=start_focus_point, base=base, roof=(x, y, base_z+hero_height_m),
                 feet=human, reference=(human[0], human[1], human_height_m), balcony=balcony,
                 balcony_head=(balcony[0], y, base_z+human_height_m))
    stage = dict(variant=variant, facade_base=base, width_m=hero_width_m, height_m=hero_height_m,
                 human_feet=human, balcony_feet=balcony, human_height_m=human_height_m)
    if variant == 'foreground_pole_pass':
        stage['pole'] = dict(foot=pole, height_m=3.5, radius_m=.07)
        marks['pole'] = (pole[0], pole[1], 1.6)
    if variant == 'window_bay_ascend':
        stage['bay'] = dict(sill=(x, y-.7*start_dist_m, .6), width_m=2.4, height_m=4.)
        marks['mullion'] = (x+1.2, y-.7*start_dist_m, 2.)
    keys = _keys(move, frames, res)
    framing = _project(keys, marks)
    metrics = measure_facade(keys, base, hero_height_m, hero_width_m)
    checks = dict(metrics['checks'])
    metrics['reference_frames'] = tuple(
        f for f in range(frames)
        if all(_inside(framing[m][f], res) for m in ('feet', 'reference')))
    checks['lost courtyard reference'] = len(metrics['reference_frames']) >= max(1, frames//10)
    checks['lost balcony figure'] = all(_inside(framing[m][-1], res)
                                        for m in ('balcony', 'balcony_head'))
    if 'pole' in marks:
        xs = [p[0] for p in framing['pole'] if _inside(p, res)]
        checks['pole missed centre'] = bool(xs) and min(xs) < res[0]/2 < max(xs)
    if 'mullion' in marks:
        checks['bay outside frame'] = any(_inside(p, res) for p in framing['mullion'])
    enter = next((i for i, v in enumerate(metrics['vertical_coverage']) if v > 0), frames)
    full = next((i for i, v in enumerate(metrics['full_facade']) if v), frames)
    beats = ((0, enter, 'courtyard'), (enter, full, 'podium'), (full, frames, 'facade'))
    return _recipe('scale_reveal_architecture', fps, move, keys, stage,
                   tuple(row for row in beats if row[0] < row[1]), framing, metrics, checks)


def _reveal(frames, res, fps, start, lead, *, end=(4., -8., 1.5),
            occluder_pos=(0., -4., 1.5), occluder_radius=.9, target=(0., 0., 1.5),
            focal_mm=40., speed_fn=moves.ease_in_out):
    move = moves.pass_through_reveal(start, end, occluder_pos, occluder_radius, target,
                                     focal_mm, frames=frames, speed_fn=speed_fn)
    keys = _keys(move, frames, res)
    stage = dict(target=target, sphere=dict(type='sphere', center=occluder_pos,
                                           radius=occluder_radius))
    framing = _project(keys, dict(target=target, foreground=occluder_pos))
    metrics = dict(intervals=move.intervals, contacts=move.contacts,
                   entry_frame=move.entry_frame, exit_frame=move.exit_frame)
    checks = {'no distinct exit': len(move.intervals) == 1 and move.exit_frame is not None}
    edges = sorted({0, frames, *(f for span in move.intervals for f in span)})
    timeline = tuple((a, b, 'foreground' if (a, b) in move.intervals else 'source')
                     for a, b in zip(edges, edges[1:]))
    name = 'foreground_occlusion_reveal'
    if lead is not None:
        name = 'sound_before_picture_reveal'
        cut = move.exit_frame
        onset = None if cut is None else cut + lead
        audio = () if onset is None or onset < 0 else ((onset, frames, 'source'),)
        stage['audio'] = audio
        split = staging.listener_hold_metrics(timeline, audio, frames)['audio_offsets']
        metrics.update(audio_offsets=split, onset=onset)
        checks['source visible before sound or lead clipped'] = (
            move.entry_frame == 0 and bool(audio) and len(split) == 1
            and split[0]['kind'] == 'J' and split[0]['offset_frames'] == lead)
    return _recipe(name, fps, move, keys, stage, timeline, framing, metrics, checks)


def _wipe(frames, res, fps, *, start=(-4., -8., 1.5), **params):
    return _reveal(frames, res, fps, start, None, **params)


def _sound(frames, res, fps, *, lead_frames=-30, start=(0., -8., 1.5), **params):
    if type(lead_frames) is not int or not -36 <= lead_frames <= -24:
        raise ValueError('J-cut lead must be -36 through -24 frames')
    return _reveal(frames, res, fps, start, lead_frames, **params)


def _rack(frames, res, fps, *, cold=(-1., 8., 1.55), warm=(.45, 2.6, 1.45),
          focal_mm=55., fstop=2., slide_m=.18, rack=None, audio_lead=5):
    a, b = (frames//3, 2*frames//3) if rack is None else rack
    if not 0 < a < b < frames or not 0 <= audio_lead <= a:
        raise ValueError('Invalid rack timing')

    def at(f):
        u = _ramp(f, 0, frames-1)
        return ((u-.5)*slide_m, 0., 1.5), (0., 5., 1.5), focal_mm, 0.

    move = moves.CameraMove(at)
    keys = []
    for f in range(frames):
        world = cine.look_at(*move(f)[:2])
        focus = cine.pull_focus(f, a, b, world, cold, warm)
        keys.append(moves.camera_key(move, f, res, focus=focus))
    keys = tuple(keys)
    marks = dict(cold=cold, warm=warm)
    framing = _project(keys, marks)
    cues = []
    for f, k in enumerate(keys):
        light = _ramp(f, a, b)
        sound = _ramp(f, a-audio_lead, b-audio_lead)
        row = []
        for name, point in marks.items():
            xy = framing[name]
            i = f-1 if f else 1
            speed = fps * dist(xy[f][:2], xy[i][:2])
            gain, audio = (light, sound) if name == 'warm' else (1-light, 1-sound)
            row.append(attention.AttentionCue.from_key(
                name, k, point, fstop=fstop, speed_px_s=speed, luminance=.1+.9*gain,
                chroma=.15+.8*gain, audio=audio))
        cues.append(tuple(row))
    metrics = attention.evaluate_attention_shift(cues, 'cold', 'warm')
    stage = dict(marks, fstop=fstop, cues=tuple(cues), rack=(a, b), audio_lead=audio_lead,
                 hue_deg={'cold': 210., 'warm': 32.})
    checks = {'competing or missing holds': metrics['passed'],
              'offscreen subject': all(_inside(p, res) for row in framing.values() for p in row),
              'insufficient defocus': max(cues[0][1].sharpness, cues[-1][0].sharpness) < .25}
    return _recipe('attention_rack_shift', fps, move, keys, stage,
                   ((0, a, 'cold'), (a, b, 'rack'), (b, frames, 'warm')), framing, metrics, checks)


def _motif(frames, res, fps, *, cut_frame=None, out_radius=.045, in_radius=1.1,
           out_lens=50., in_lens=30., out_hue=35., in_hue=38.,
           offset_m=0., pullback_m=12., scale=1.):
    cut = frames//3 if cut_frame is None else cut_frame
    if type(cut) is not int or not 2 <= cut < frames-1:
        raise ValueError('Leave handles on both shots')
    if not all(isfinite(x) and x > 0 for x in (out_radius, in_radius, out_lens, in_lens, scale, pullback_m)):
        raise ValueError('Expected positive dimensions')
    can, window = (0., 0., 1.), (8., 4., 3.6)
    near = .45
    # Match image radii fx*r/depth, independent of world size or lens.
    far = near * in_lens * in_radius / (out_lens * out_radius * scale)

    def at(f):
        if f < cut:
            return (0., -near-.14*(1-_ramp(f, 0, cut-1)), 1.), can, out_lens, 0.
        d = far + pullback_m*_ramp(f, cut, frames-1)
        aim = (window[0] + offset_m, window[1], window[2])
        return (aim[0], aim[1]-d, aim[2]), aim, in_lens, 0.

    move = moves.CameraMove(at)
    keys = _keys(move, frames, res)
    framing = _project(keys, {'motif': lambda f: can if f < cut else window})

    def shape(f, centre, radius, hue):
        k = keys[f]
        edge = k.optics.project((centre[0]+radius, *centre[1:]), k.world)
        xy = framing['motif'][f][:2]
        return dict(centroid=xy, radius=dist(xy, edge[:2]), hue_deg=hue)

    before, after = shape(cut-1, can, out_radius, out_hue), shape(cut, window, in_radius, in_hue)
    metrics = attention.graphic_match_cut(before, after, res)
    stage = dict(can=can, window=window, radii_m=(out_radius, in_radius), splice=(before, after))
    checks = {'broken graphic match': metrics['passed'],
              'motif cropped': all(s['radius'] <= min(x, res[0]-x, y, res[1]-y)
                                    for s in (before, after) for x, y in (s['centroid'],))}
    return _recipe('graphic_motif_match_cut', fps, move, keys, stage,
                   ((0, cut, 'can'), (cut, frames, 'window')), framing, metrics, checks)


def _power(frames, res, fps, *, subjects=3, riser_m=.55, shoulder_m=.46,
           focal_mm=32., truck_m=2.8):
    """A listener clears the speaker's silhouette, steps forward and onto a riser."""
    if subjects not in (2, 3) or not 0 < shoulder_m < float('inf'):
        raise ValueError('Use two or three actors with a positive shoulder width')

    def progress(f):
        return _ramp(f, 0, frames-1)

    def at(f):
        return ((progress(f)-.5)*truck_m, -6., 1.35), (0., 0., 1.45), focal_mm, 0.

    def actor(name, f):
        u = progress(f)
        if name == 'speaker':
            return _mix((-.85, -1.4, 0.), (-1.2, .8, 0.), u)
        if name == 'listener':
            x, y = _mix((-.49, 1.6), (.68, -1.3), u)
            return x, y, riser_m*_ramp(u, .48, .82)
        return (1.6, 1.8, 0.)

    heights = dict(speaker=1.8, listener=1.65)
    if subjects == 3:
        heights['witness'] = 1.6
    move = moves.CameraMove(at)
    keys = _keys(move, frames, res)
    feet = {n: tuple(actor(n, f) for f in range(frames)) for n in heights}
    heads = {n: tuple((x, y, z+h) for x, y, z in feet[n]) for n, h in heights.items()}
    framing = _project(keys, {n: row.__getitem__ for n, row in heads.items()})
    visibility, sizes, dominance = [], [], []
    for f, k in enumerate(keys):
        boxes = {}
        for n in heights:
            x, y, z = feet[n][f]
            boxes[n] = dict(type='aabb', id=n, min=(x-shoulder_m/2, y-.16, z),
                            max=(x+shoulder_m/2, y+.16, z+heights[n]))
        visible, pixels = {}, {}
        for n in heights:
            blockers = [box for other, box in boxes.items() if other != n]
            clear = staging.sightline_visibility(k.eye, heads[n][f], blockers)['visible']
            head = framing[n][f]
            foot = k.optics.project(feet[n][f], k.world)
            visible[n] = clear and _inside(head, res)
            pixels[n] = min(res[1], foot[1]) - head[1] if visible[n] else 0.
        visibility.append(visible)
        sizes.append(pixels)
        dominance.append(max(pixels, key=pixels.get) if max(pixels.values()) > 0 else None)
    switch = dominance.index('listener') if 'listener' in dominance else frames
    timeline = tuple(row for row in ((0, switch, 'speaker'), (switch, frames, 'listener'))
                     if row[0] < row[1])
    checks = {'listener never emerged': not visibility[0]['listener'] and visibility[-1]['listener'],
              'power did not transfer': (0 < switch < frames and all(
                  n == ('speaker' if f < switch else 'listener') for f, n in enumerate(dominance))),
              'listener never gained height': heads['listener'][-1][2] > heads['speaker'][-1][2]}
    metrics = dict(visible=tuple(visibility), pixel_heights=tuple(sizes), dominance=tuple(dominance))
    return _recipe('multi_subject_power_blocking', fps, move, keys,
                   dict(feet=feet, heads=heads, shoulder_m=shoulder_m), timeline, framing, metrics, checks)


@dataclass(frozen=True)
class Technique:
    tech_id: str
    category: str
    intent: str
    keywords: str
    build: object
    variants: tuple = ()


TECHNIQUES = (
    Technique('scale_reveal_architecture', 'reveal', '让观众逐渐意识到建筑的巨大',
              'architecture scale pullback tilt courtyard 尺度 仰拍 高楼 大楼 巨构 宏伟 压迫感 建筑很大 巨大感 拉远', _architecture, tuple(_SCALE)),
    Technique('foreground_occlusion_reveal', 'reveal', '借前景遮挡揭示主体',
              'foreground occlusion wipe 遮挡 转场 前景 柱子 掠过', _wipe),
    Technique('sound_before_picture_reveal', 'reveal', '先闻其声后见其人',
              'sound before picture J-cut audio lead 声音先行 声先入画 门铃 画外声', _sound),
    Technique('attention_rack_shift', 'attention', '从冷背景移焦至暖色细节',
              'attention rack focus handoff chroma 焦点转移 拉焦 注意力 冷暖', _rack),
    Technique('graphic_motif_match_cut', 'continuity', '用圆形暖光连接室内与室外',
              'graphic motif match cut 图形匹配 构图匹配 剪辑 视觉母题', _motif),
    Technique('multi_subject_power_blocking', 'blocking', '借前后景和高度转移人物主导权',
              'multi subject power blocking sightline 人物调度 站位 主导权 压迫', _power),
)


def _cjk_tokens(text):
    """Extract ASCII words plus CJK bigrams/terms for tolerant Chinese intent queries."""
    ascii_words = re.findall(r'[a-z0-9_-]+', text)
    cjk_runs = re.findall(r'[\u4e00-\u9fff]+', text)
    grams = []
    for run in cjk_runs:
        if len(run) <= 2:
            grams.append(run)
        else:
            grams.extend(run[i:i + 2] for i in range(len(run) - 1))
    return ascii_words, list(dict.fromkeys(grams))


def query_techniques(query, category=None):
    """Rank exact intent/ID first, then token and CJK bigram overlap in registry order."""
    q = query.casefold().strip()
    cat = category.casefold() if category is not None else None
    if not q:
        return [item for item in TECHNIQUES if cat is None or item.category == cat]
    ascii_words, cjk_grams = _cjk_tokens(q)
    scored = []
    for idx, item in enumerate(TECHNIQUES):
        if cat is not None and item.category != cat:
            continue
        haystack = ' '.join((item.tech_id, item.category, item.intent, item.keywords, *item.variants)).casefold()
        if q in (item.intent.casefold(), item.tech_id):
            scored.append((1000, -idx, item))
            continue
        if ascii_words and not all(w in haystack for w in ascii_words):
            continue
        cjk_hits = sum(1 for g in cjk_grams if g in haystack)
        if cjk_grams and cjk_hits == 0:
            continue
        score = len(ascii_words) * 4 + cjk_hits * 3 + (10 if q in haystack else 0)
        if score > 0:
            scored.append((score, -idx, item))
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [item for _, _, item in scored]


def instantiate_technique(tech_id, **params):
    """Common overrides: frames, fps, res. See each card's build signature for marks."""
    frames = params.pop('frames', 144 if tech_id == 'scale_reveal_architecture' else 96)
    fps = params.pop('fps', 24)
    res = tuple(params.pop('res', (1920, 1080)))
    if type(frames) is not int or frames < 4 or not 0 < fps < float('inf'):
        raise ValueError('Need at least four frames and positive FPS')
    for card in TECHNIQUES:
        if card.tech_id == tech_id:
            return card.build(frames, res, fps, **params)
    raise KeyError(tech_id)
