"""Cue budgets and cut diagnostics from staged observations."""
from dataclasses import dataclass
from math import atan2, degrees, dist, hypot, isfinite, remainder

from camera import cine


def _pair(xy):
    x, y = xy
    if not all(map(isfinite, (x, y))):
        raise ValueError('Expected finite screen coordinates')
    return x, y


def circle_of_confusion_px(key, point, fstop=2.8):
    """Horizontal thin-lens blur diameter in pixels at cine.Key's axial depth."""
    z = -1000 * cine.camera_space(point, key.world)[2]
    focus, lens = key.focus * 1000, key.optics.lens
    if (not all(map(isfinite, (focus, z, fstop))) or min(z, focus) <= lens or fstop <= 0):
        raise ValueError('Need a positive aperture and real object and focus distances')
    # Sensor mm = aperture diameter times relative image-distance mismatch.
    return key.optics.intrinsics()[0] * (lens / fstop) * abs(z-focus) / (z*(focus-lens))


@dataclass(frozen=True)
class AttentionCue:
    """One subject. All five channels are normalized strengths in [0,1].

    Chroma is contrast with the surround (either warm against cool or vice versa).
    Audio is sampled on the picture clock, including any offscreen lead.
    """
    subject: str
    luminance: float
    chroma: float
    motion: float
    sharpness: float
    audio: float

    @property
    def channels(self):
        return self.luminance, self.chroma, self.motion, self.sharpness, self.audio

    def __post_init__(self):
        if (not isinstance(self.subject, str) or not self.subject.strip()
                or not all(0 <= x <= 1 for x in self.channels)):
            raise ValueError('Expected a named subject and five normalized channels')

    @classmethod
    def from_key(cls, subject, key, point, *, luminance, chroma, speed_px_s, audio,
                 fstop=2.8, half_blur_px=2., full_speed_px_s=None):
        """Half sharpness at half_blur_px. Saturate motion at half a screen width/s."""
        if full_speed_px_s is None:
            full_speed_px_s = key.optics.size[0]/2
        if (not all(map(isfinite, (speed_px_s, full_speed_px_s, half_blur_px)))
                or speed_px_s < 0 or min(full_speed_px_s, half_blur_px) <= 0):
            raise ValueError('Invalid motion or blur calibration')
        blur = circle_of_confusion_px(key, point, fstop)
        return cls(subject, luminance, chroma, min(1., speed_px_s / full_speed_px_s),
                   1 / (1 + (blur / half_blur_px)**2), audio)


def evaluate_attention_frame(cues, *, weights=(.25, .16, .18, .26, .15),
                             high=.55, margin=.12):
    """Report absolute scores and the budget split. Weak ties are inconclusive."""
    weights = tuple(weights)
    if (len(weights) != 5 or not all(isfinite(w) and w >= 0 for w in weights)
            or not 0 < sum(weights) < float('inf') or not 0 < high <= 1 or not 0 < margin <= 1):
        raise ValueError('Invalid cue weights or thresholds')
    scores = {}
    for cue in cues:
        if cue.subject in scores:
            raise ValueError('Duplicate subject')
        scores[cue.subject] = sum(w*v for w, v in zip(weights, cue.channels)) / sum(weights)
    if not scores:
        raise ValueError('Need attention cues')
    order = sorted(scores, key=lambda name: (-scores[name], name))
    first = scores[order[0]]
    second = scores[order[1]] if len(order) > 1 else 0.
    gap = first - second
    total = sum(scores.values())
    return dict(scores=scores, shares={k: v/total if total else 0. for k, v in scores.items()},
                winner=order[0] if first >= high and gap >= margin else None,
                margin=gap, conflict=second >= high and gap < margin)


def evaluate_attention_shift(cue_frames, source, destination, *, early=None, late=None, **options):
    """Check a single handoff in a sequence of cue lists. Windows are half-open.

    Require both holds, no high-salience collision, no third-party takeover
    and no switch back. A low-salience crossing in the middle is allowed.
    """
    rows = tuple(evaluate_attention_frame(cues, **options) for cues in cue_frames)
    n = len(rows)
    hold = max(1, n//4)
    a, b = (0, hold) if early is None else early
    c, d = (n-hold, n) if late is None else late
    if source == destination or not 0 <= a < b <= c < d <= n:
        raise ValueError('Expected distinct subjects and disjoint ordered windows')
    winners = tuple(row['winner'] for row in rows)
    conflicts = tuple(i for i, row in enumerate(rows) if row['conflict'])
    early_ok = all(w == source for w in winners[a:b])
    late_ok = all(w == destination for w in winners[c:d])
    sequence = []
    for winner in winners[a:d]:
        if winner is not None and (not sequence or sequence[-1] != winner):
            sequence.append(winner)
    clean = early_ok and late_ok and not conflicts and sequence == [source, destination]
    return dict(passed=clean, early_ok=early_ok, late_ok=late_ok, conflict=bool(conflicts),
                conflict_frames=conflicts, handoff_frame=winners.index(destination, a) if clean else None,
                winners=winners, frames=rows)


def _angle(a, b):
    ax, ay = a
    bx, by = b
    return degrees(atan2(abs(ax*by - ay*bx), ax*bx + ay*by))


def cross_cut_motion_continuity(out_cam_vel_2d, in_cam_vel_2d, *, intentional_reverse=False,
                                tolerance_deg=20.):
    """Classify camera travel. Direction is undefined at a stop."""
    a, b = _pair(out_cam_vel_2d), _pair(in_cam_vel_2d)
    if not 0 <= tolerance_deg < 90:
        raise ValueError('Ambiguous direction tolerance')
    moving = min(hypot(*a), hypot(*b)) > 0
    angle = _angle(a, b) if moving else None
    coherent = moving and angle <= tolerance_deg
    reverse = moving and angle >= 180 - tolerance_deg
    return dict(passed=reverse if intentional_reverse else coherent, coherent=coherent,
                reversed=reverse, dir_error_deg=angle)


def match_on_action(outgoing_pos_vel, incoming_pos_vel, cut_frame, fps=24, *,
                    tolerance_px=2., tolerance_deg=12., max_speed_ratio=1.2):
    """Compare ((x,y) px, (vx,vy) px/s) pairs at the same splice instant.

    Either side may be a function of frame, evaluated at cut_frame using its
    own shot handles. The ratio is incoming/outgoing. A stop cannot match action.
    """
    if (not all(map(isfinite, (cut_frame, fps, tolerance_px, max_speed_ratio)))
            or min(fps, tolerance_px) <= 0 or max_speed_ratio < 1):
        raise ValueError('Invalid cut settings')

    def sample(track):
        p, v = track(cut_frame) if callable(track) else track
        return _pair(p), _pair(v)

    p, v = sample(outgoing_pos_vel)
    q, w = sample(incoming_pos_vel)
    direction = cross_cut_motion_continuity(v, w, tolerance_deg=tolerance_deg)
    a, b = hypot(*v), hypot(*w)
    ratio = b/a if a else None
    error = dist(p, q)
    ok = (direction['coherent'] and error < tolerance_px
          and 1/max_speed_ratio <= ratio <= max_speed_ratio)
    return dict(passed=ok, pos_error_px=error, max_dir_error_deg=direction['dir_error_deg'],
                speed_ratio=ratio, speed_delta_px_frame=(b-a)/fps)


def graphic_match_cut(out_shape, in_shape, res, *, tolerance_px=2.,
                      max_radius_ratio=1.08, hue_tolerance_deg=15.):
    """Screen motifs with centroid (px), radius (px), hue_deg and optional kind."""
    w, h = _pair(res)
    if (min(w, h) <= 0 or not 0 < tolerance_px < float('inf')
            or not 1 <= max_radius_ratio < float('inf') or not 0 <= hue_tolerance_deg <= 180):
        raise ValueError('Invalid gate or match tolerances')

    def measure(shape):
        x, y = _pair(shape['centroid'])
        r, hue = shape['radius'], shape['hue_deg']
        if not 0 < r < float('inf') or not isfinite(hue):
            raise ValueError('Invalid radius or hue')
        return (x, y), r/min(w, h), hue, 0 <= x < w and 0 <= y < h

    p, a, u, visible_a = measure(out_shape)
    q, b, v, visible_b = measure(in_shape)
    error, ratio, delta = dist(p, q), b/a, abs(remainder(v-u, 360))
    same = out_shape.get('kind', 'circle') == in_shape.get('kind', 'circle')
    ok = (same and visible_a and visible_b and error < tolerance_px
          and 1/max_radius_ratio <= ratio <= max_radius_ratio and delta <= hue_tolerance_deg)
    return dict(passed=ok, centroid_error_px=error, radius_ratio=ratio, hue_error_deg=delta,
                normalized_radii=(a, b), same_kind=same)
