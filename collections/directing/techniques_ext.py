"""Four seekable directing studies. Units are metres, millimetres (lens) and frames."""
from dataclasses import dataclass
from math import atan2, cos, degrees, dist, hypot, isfinite, radians, sin

from camera import moves
from . import attention, techniques
from .techniques import _inside, _keys, _nondecreasing, _project, _ramp, _recipe


def _positive(*values):
    if not all(isinstance(x, (float, int)) and not isinstance(x, bool)
               and isfinite(x) and x > 0 for x in values):
        raise ValueError('Expected positive finite dimensions or rates')


def _heights(framing, name):
    return tuple(foot[1] - head[1] for foot, head in
                 zip(framing[name + '_foot'], framing[name + '_head']))


def _in_frame(framing, res):
    return all(_inside(p, res) for track in framing.values() for p in track)


def _vertigo(frames, res, fps, *, start_dist_m=3., end_dist_m=9., start_lens_mm=24.,
             hero_height_m=1.7, background_gap_m=12., background_height_m=2.7):
    """Level optical axis through the hero's midpoint keeps both ends at depth d."""
    _positive(start_dist_m, end_dist_m, start_lens_mm, hero_height_m,
              background_gap_m, background_height_m)
    if start_dist_m == end_dist_m:
        raise ValueError('The dolly must travel')
    aim = (0., 0., hero_height_m/2)
    marks = dict(hero_foot=(0., 0., 0.), hero_head=(0., 0., hero_height_m),
                 background_foot=(2.4, background_gap_m, 0.),
                 background_head=(2.4, background_gap_m, background_height_m))

    def at(f):
        u = _ramp(f, 0, frames-1)
        d = (1-u)*start_dist_m + u*end_dist_m
        return (0., -d, aim[2]), aim, start_lens_mm*d/start_dist_m, 0.

    move = moves.CameraMove(at)
    keys = _keys(move, frames, res)
    framing = _project(keys, marks)
    hero, background = (_heights(framing, name) for name in ('hero', 'background'))
    drift = max(abs(h-hero[0]) for h in hero)
    scale = max(background[0], background[-1]) / min(background[0], background[-1])
    metrics = dict(hero_height_px=hero, background_height_px=background,
                   hero_drift_px=drift, background_scale=scale)
    checks = {'hero changed size': drift < 1e-4,
              'weak background change': scale >= 1.8,
              'cropped reference': _in_frame(framing, res)}
    return _recipe('dolly_zoom_vertigo', fps, move, keys, marks, ((0, frames, 'hero'),),
                   framing, metrics, checks)


@dataclass(frozen=True)
class _Orbit:
    """Circular ground plan with an independently eased boom along the arc."""
    radius: float
    start: float
    sweep: float
    z0: float
    rise: float
    knots = (0., 1.)

    def __call__(self, t):
        a = self.start + t*self.sweep
        return (self.radius*sin(a), -self.radius*cos(a),
                self.z0 + self.rise*moves.ease_in_out(t))

    def derivative(self, t):
        a = self.start + t*self.sweep
        return (self.radius*self.sweep*cos(a), self.radius*self.sweep*sin(a),
                6*self.rise*t*(1-t))


def _orbit(frames, res, fps, *, radius_m=5., sweep_deg=150., azimuth_offset_deg=0.,
           start_z=.32, end_z=.8, spacing_m=2.5, height_m=1.8, focal_mm=28.):
    _positive(radius_m, start_z, end_z, spacing_m, height_m, focal_mm)
    if (not 140 <= sweep_deg < 180 or not isfinite(azimuth_offset_deg)
            or radius_m <= spacing_m/2 or start_z == end_z):
        raise ValueError('Need a rising or falling 140–180 degree orbit outside both marks')
    aim = (0., 0., height_m/2)
    curve = _Orbit(radius_m, radians(azimuth_offset_deg-sweep_deg/2),
                   radians(sweep_deg), start_z, end_z-start_z)
    # Integrate the full 3D speed. Equal azimuth steps would travel farther mid-boom.
    rail = moves.ArcLengthPath(curve, moves.ease_in_out)
    move = moves.CameraMove(lambda f: (rail(f/(frames-1)), aim, focal_mm, 0.))
    keys = _keys(move, frames, res)
    marks = {}
    for name, x in (('A', -spacing_m/2), ('B', spacing_m/2)):
        marks[name + '_foot'] = (x, 0., 0.)
        marks[name + '_head'] = (x, 0., height_m)
        # The two actors face one another across X. Check the inside shoulders too.
        marks[name + '_left'] = (x, -.23, .8*height_m)
        marks[name + '_right'] = (x, .23, .8*height_m)
    framing = _project(keys, marks)
    a, b = (_heights(framing, n) for n in ('A', 'B'))
    ratios = tuple(y/x for x, y in zip(a, b))
    switch = next((f for f, ratio in enumerate(ratios) if ratio > 1), frames)
    timeline = tuple(span for span in ((0, switch, 'A'), (switch, frames, 'B'))
                     if span[0] < span[1])
    eyes = [k.eye for k in keys]
    sweep = degrees(sum(atan2(x*v-y*u, x*u+y*v)
                        for (x, y, _), (u, v, _) in zip(eyes, eyes[1:])))

    def higher_and_nearer(f, near, far):
        p, q = framing[near + '_head'][f], framing[far + '_head'][f]
        return p[1] < q[1] and p[2] < q[2]

    def shoulders(f, name):
        return sorted(framing[name + side][f][0] for side in ('_left', '_right'))

    checks = {'short orbit': sweep >= 140-1e-9,
              'actor clipped or behind camera': _in_frame(framing, res),
              'overlapping shoulders': all(shoulders(f, 'A')[1] < shoulders(f, 'B')[0]
                                           for f in range(frames)),
              'power did not reverse': (a[0] > 1.25*b[0] and b[-1] > 1.25*a[-1]
                                        and higher_and_nearer(0, 'A', 'B')
                                        and higher_and_nearer(-1, 'B', 'A')
                                        and _nondecreasing(ratios))}
    metrics = dict(sweep_deg=sweep, arc_length_m=rail.length, switch_frame=switch,
                   pixel_heights={'A': a, 'B': b})
    return _recipe('orbit_power_reversal', fps, move, keys, marks, timeline, framing,
                   metrics, checks)


def _portal_cues(keys, marks, framing, fps, travel_m):
    """The cool jamb leaves the gate as the warm interior takes over."""
    rows = []
    for f, key in enumerate(keys):
        phase = key.eye[1] / (travel_m/2)
        row = []
        for name, gain in (('cold', 1-_ramp(phase, -.6, 0.)),
                           ('warm', _ramp(phase, -.25, .25))):
            track = framing[name]
            if not _inside(track[f], key.optics.size) or track[f][2]*1000 <= key.optics.lens:
                row.append(attention.AttentionCue(name, 0., 0., 0., 0., 0.))
                continue
            speed = fps*dist(track[f][:2], track[f-1 if f else 1][:2])
            row.append(attention.AttentionCue.from_key(
                name, key, marks[name], fstop=8., speed_px_s=speed,
                luminance=.05+.95*gain, chroma=.1+.9*gain, audio=gain))
        rows.append(tuple(row))
    return tuple(rows)


def _threshold(frames, res, fps, *, width_m=1.2, height_m=2.3, frame_depth_m=.36,
               lens_radius_m=.08, offset_m=0., travel_m=6., focal_mm=28.):
    """Cross the rectangular opening along +Y. The portal midplane is Y=0."""
    _positive(width_m, height_m, frame_depth_m, lens_radius_m, travel_m, focal_mm)
    if frame_depth_m >= travel_m or not isfinite(offset_m):
        raise ValueError('Rail must extend beyond both faces of the portal')
    last = frames-1
    z = height_m/2
    marks = dict(cold=(width_m/2, -frame_depth_m/2, z),
                 warm=(0., travel_m/2+3., z))

    def at(f):
        s = travel_m*(moves._clamp(f/last)-.5)
        return (offset_m, s, z), (offset_m, marks['warm'][1], z), focal_mm, 0.

    move = moves.CameraMove(at)
    keys = _keys(move, frames, res)
    framing = _project(keys, marks)
    signed = tuple(k.eye[1] for k in keys)
    crossing = next(f for f, s in enumerate(signed) if s > 0)
    plane = last/2
    half_window = plane*frame_depth_m/travel_m
    window = (plane-half_window, plane+half_window)
    # Parallel, level rail: X and Z are constant throughout the closed slab,
    # even when both faces fall between consecutive picture samples.
    x, _, h = move(plane)[0]
    # Suppress subtraction noise at exactly 25 cm (e.g. .60 - .27 - .08).
    clearance = round(min(width_m/2-abs(x), h, height_m-h) - lens_radius_m, 12)
    cues = _portal_cues(keys, marks, framing, fps, travel_m)
    shift = attention.evaluate_attention_shift(cues, 'cold', 'warm')
    stage = dict(marks, width_m=width_m, height_m=height_m, frame_depth_m=frame_depth_m,
                 lens_radius_m=lens_radius_m, cues=cues, hue_deg={'cold': 210., 'warm': 32.})
    metrics = dict(signed_m=signed, plane_frame=plane, crossing_frame=crossing,
                   crossing_window=window, clearance_m=clearance, attention=shift)
    checks = {'missed portal plane': (signed[0] < 0 < signed[-1] and move(plane)[0][1] == 0
                                      and all(a < b for a, b in zip(signed, signed[1:]))),
              'insufficient portal clearance': clearance >= .25,
              'cold to warm handoff failed': shift['passed']}
    handoff = shift['handoff_frame'] if shift['passed'] else crossing
    return _recipe('threshold_pass_through', fps, move, keys, stage,
                   ((0, handoff, 'cold'), (handoff, frames, 'warm')), framing, metrics, checks)


def evaluate_action_match(outgoing, incoming, target, cut_frame, fps):
    """Compare two locked-off views over the same [cut-1, cut] exposure interval.

    attention.match_on_action expects both positions at the splice instant.
    Extend A by one frame and B back one frame to avoid counting the cut itself
    as a velocity. The signed cross products use the physical motion line in XY.
    """
    p, q = target(cut_frame-1), target(cut_frame)
    dx, dy = q[0]-p[0], q[1]-p[1]

    def sample(k):
        prev, now = (k.optics.project(point, k.world) for point in (p, q))
        velocity = tuple((now[i]-prev[i])*fps for i in (0, 1))
        return now[:2], velocity

    # The shared evaluator's speed limits are reciprocal. Also enforce the
    # slightly tighter lower bound .65 (1/1.55 is only .645...).
    result = attention.match_on_action(sample(outgoing), sample(incoming), cut_frame, fps,
                                       tolerance_px=2., tolerance_deg=12., max_speed_ratio=1.55)
    sides = tuple(dx*(k.eye[1]-p[1]) - dy*(k.eye[0]-p[0]) for k in (outgoing, incoming))
    # Treat cameras within a nanometre of the axis as on the line (cos(pi/2) != 0).
    off_axis = min(map(abs, sides)) > 1e-9*hypot(dx, dy)
    result.update(same_side=off_axis and sides[0]*sides[1] > 0, axis_cross_products=sides)
    result['passed'] = result['passed'] and result['speed_ratio'] >= .65 and result['same_side']
    return result


def _action(frames, res, fps, *, cut_frame=None, reach_m=.4, wide_dist_m=4.,
            close_dist_m=3., wide_lens_mm=32., close_lens_mm=36., angle_deg=30.):
    """A hand reaches along +X. Both cameras converge on the same splice mark."""
    cut = frames//2 if cut_frame is None else cut_frame
    if type(cut) is not int or not 2 <= cut < frames-1:
        raise ValueError('Leave handles on both shots')
    _positive(reach_m, wide_dist_m, close_dist_m, wide_lens_mm, close_lens_mm)
    if not isfinite(angle_deg) or close_dist_m >= wide_dist_m:
        raise ValueError('Expected a finite angle and a closer second camera')
    aim = (0., 0., 1.2)
    angle = radians(angle_deg)
    wide = (0., -wide_dist_m, aim[2])
    close = (close_dist_m*sin(angle), -close_dist_m*cos(angle), aim[2])

    def target(f):
        return (reach_m*(f-cut)/(frames-1), 0., aim[2])

    def at(f):
        if f < cut:
            return wide, aim, wide_lens_mm, 0.
        return close, aim, close_lens_mm, 0.

    move = moves.CameraMove(at)
    keys = _keys(move, frames, res)
    framing = _project(keys, {'hand': target})
    metrics = evaluate_action_match(keys[cut-1], keys[cut], target, cut, fps)
    stage = dict(cut_frame=cut, hand=tuple(target(f) for f in range(frames)))
    checks = {'action mismatch': metrics['passed'],
              'crossed motion axis': metrics['same_side'],
              'hand clipped': _in_frame(framing, res),
              'no increase in image scale': close_lens_mm/close_dist_m > wide_lens_mm/wide_dist_m}
    return _recipe('action_match_continuity', fps, move, keys, stage,
                   ((0, cut, 'A'), (cut, frames, 'B')), framing, metrics, checks)


EXTENDED_TECHNIQUES = (
    techniques.Technique('dolly_zoom_vertigo', 'camera', '推拉变焦制造空间窒息或心理失重',
                         'Hitchcock dolly zoom vertigo 希区柯克 眩晕 滑动变焦', _vertigo),
    techniques.Technique('orbit_power_reversal', 'blocking', '环绕运镜翻转双人权力或情绪主导地位',
                         'orbit arc power reversal 环绕翻转 弧线 主导权 反转', _orbit),
    techniques.Technique('threshold_pass_through', 'reveal', '穿越门框或窗格完成内外空间与情绪切换',
                         'threshold pass through doorway window portal 穿门 穿窗 冷暖', _threshold),
    techniques.Technique('action_match_continuity', 'continuity', '跨镜头动作匹配保持运动方向与节奏连续',
                         'action match on cut continuity 动接动 连续剪辑 动作衔接', _action),
)


def query_extended(query, category=None):
    """Use the base library's word/bigram ranking and stable registry tie order."""
    q = query.casefold().strip()
    cat = category.casefold() if category is not None else None
    cards = [c for c in EXTENDED_TECHNIQUES if cat is None or c.category == cat]
    if not q:
        return cards
    words, grams = techniques._cjk_tokens(q)

    def score(card):
        if q in (card.tech_id, card.intent.casefold()):
            return 1000
        text = ' '.join((card.tech_id, card.category, card.intent, card.keywords,
                         *card.variants)).casefold()
        hits = sum(g in text for g in grams)
        if (grams and not hits) or not all(w in text for w in words):
            return 0
        return 4*len(words) + 3*hits + 10*(q in text)

    ranked = sorted(((score(c), c) for c in cards), key=lambda row: -row[0])
    return [c for points, c in ranked if points]


def instantiate_extended(tech_id, **params):
    """Common overrides: frames, fps, res. Card-specific marks are in build signatures."""
    frames = params.pop('frames', 96)
    fps = params.pop('fps', 24)
    res = params.pop('res', (1920, 1080))
    _positive(fps)
    if (type(frames) is not int or frames < 4 or not isinstance(res, (tuple, list))
            or len(res) != 2 or any(type(x) is not int or x <= 0 for x in res)):
        raise ValueError('Need at least four frames and a positive integer film gate')
    for card in EXTENDED_TECHNIQUES:
        if card.tech_id == tech_id:
            return card.build(frames, tuple(res), fps, **params)
    raise KeyError(tech_id)
