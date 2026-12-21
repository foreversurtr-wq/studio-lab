"""CPU-only optical, staging, attention and seek regressions for Wave 4-D."""
import argparse
from dataclasses import replace
import json
from math import acos, atan2, degrees, dist, hypot, isclose
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from animation import motion
from camera import moves
from directing import attention, techniques, techniques_ext as ext


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def project(key, point):
    return key.optics.project(point, key.world)


def height(key, marks, name):
    foot = project(key, marks[name + '_foot'])
    head = project(key, marks[name + '_head'])
    return foot[1] - head[1]


def seek_test(shot):
    size = shot.keys[0].optics.size
    last = len(shot.keys)-1

    def snapshot(f):
        k = moves.camera_key(shot.move, f, size)
        return (*k.eye, *k.aim, *k.up, k.optics.lens, k.focus)

    for f, k in enumerate(shot.keys):
        require(k == moves.camera_key(shot.move, f, size), (shot.tech_id, 'key mismatch', f))
    require(snapshot(-1) == snapshot(0) and snapshot(last+1) == snapshot(last), 'Unbounded rail')
    # seek_error records a forward pass then re-evaluates shuffled and reverse.
    drift = motion.seek_error(snapshot, [i/2 for i in range(2*last+1)])
    require(drift == 0., (shot.tech_id, 'seek drift', drift))
    return drift


def vertigo_test(shot):
    keys, marks = shot.keys, shot.staging
    first = keys[0]
    hero = tuple((a+b)/2 for a, b in zip(marks['hero_head'], marks['hero_foot']))
    d0 = dist(first.eye, hero)
    for k in keys:
        d = dist(k.eye, hero)
        require(k.aim == hero and k.eye[0] == hero[0] and k.eye[2] == hero[2]
                and k.eye[1] < hero[1] and isclose(k.focus, d)
                and abs(k.optics.lens - first.optics.lens*d/d0) < 1e-10, ('dolly axis', k.frame))
        w, h = k.optics.size
        for point in marks.values():
            x, y, z = project(k, point)
            require(z > 0 and 0 < x < w and 0 < y < h, ('reference clipped', k.frame))

    def drift(track):
        pixels = [height(k, marks, 'hero') for k in track]
        return max(pixels)-min(pixels)

    error = drift(keys)
    background = [height(k, marks, 'background') for k in keys]
    scale = background[-1]/background[0]
    require(error < 1e-4 and scale >= 1.8 and all(a < b for a, b in
            zip(background, background[1:])), ('vertigo', error, scale))
    # Replay the very same world marks, removing one optical degree of freedom.
    dolly = drift(replace(k, optics=first.optics) for k in keys)
    zoom = drift(replace(first, optics=k.optics) for k in keys)
    require(min(dolly, zoom) > 100, ('control held hero size', dolly, zoom))
    reverse = ext.instantiate_extended(shot.tech_id, start_dist_m=9., end_dist_m=3.,
                                       start_lens_mm=72., frames=73, res=(1280, 720))
    require(reverse.passed and drift(reverse.keys) < 1e-4 and
            height(reverse.keys[0], marks, 'background') >
            1.8*height(reverse.keys[-1], marks, 'background'), 'Compression failed')
    return dict(hero_range_px=error, background_scale=scale,
                fixed_lens_range_px=dolly, fixed_eye_range_px=zoom)


def orbit_test(shot):
    keys, marks = shot.keys, shot.staging
    last = len(keys)-1
    a, b = keys[0].eye[:2], keys[-1].eye[:2]
    radius = hypot(*a)
    angle = degrees(acos(sum(x*y for x, y in zip(a, b))/(radius*hypot(*b))))
    require(angle >= 140 and keys[-1].eye[2]-keys[0].eye[2] > .3, 'Short or flat orbit')
    ratios = []
    for k in keys:
        require(abs(hypot(*k.eye[:2])-radius) < 1e-9, ('radius drift', k.frame))
        w, h = k.optics.size
        for name, point in marks.items():
            x, y, depth = project(k, point)
            require(0 < x < w and 0 < y < h and depth > 0, (name, 'clipped', k.frame))
        ratios.append(height(k, marks, 'A')/height(k, marks, 'B'))
    require(ratios[0] > 1.25 and 1/ratios[-1] > 1.25 and
            all(x > y for x, y in zip(ratios, ratios[1:])), 'Power reversal stalled')
    for key, near, far in ((keys[0], 'A', 'B'), (keys[-1], 'B', 'A')):
        p, q = marks[near + '_head'], marks[far + '_head']
        require(dist(key.eye, p) < dist(key.eye, q) and project(key, p)[1] < project(key, q)[1],
                ('near head must be higher', near))

    # Measure travel with a dense 3D polyline, independent of the rail's
    # quadrature and inverse. Easing azimuth alone misses this distance law.
    steps = 16
    xyz = [shot.move(i/steps)[0] for i in range(last*steps+1)]
    arc = [0.]
    for p, q in zip(xyz, xyz[1:]):
        arc.append(arc[-1]+dist(p, q))
    error = max(abs(s-arc[-1]*u*u*(3-2*u))
                for i, s in enumerate(arc) for u in (i/(len(arc)-1),))
    speeds = [dist(k.eye, n.eye)*shot.fps for k, n in zip(keys, keys[1:])]
    require(error < 1e-5 and speeds[last//2] > 10*max(speeds[0], speeds[-1]),
            ('arc timing', error, speeds[0], max(speeds)))
    # Rotate the entire 150-degree arc onto A's side of the bisector.
    bad = ext.instantiate_extended(shot.tech_id, azimuth_offset_deg=-90.)
    require(all(k.eye[0] < 0 for k in bad.keys) and bad.metrics['sweep_deg'] >= 140
            and all(height(k, bad.staging, 'A') > height(k, bad.staging, 'B') for k in bad.keys)
            and 'power did not reverse' in bad.failures, 'Non-crossing arc passed')
    return dict(sweep_deg=angle, early_A_ratio=ratios[0], late_B_ratio=1/ratios[-1],
                polyline_error_m=error, peak_speed_m_s=max(speeds))


def portal_clearance(shot):
    stage = shot.staging
    enter, leave = shot.metrics['crossing_window']
    half = stage['frame_depth_m']/2
    require(0 < enter < leave < len(shot.keys)-1
            and abs(shot.move(enter)[0][1]+half) < 1e-12
            and abs(shot.move(leave)[0][1]-half) < 1e-12, 'Wrong slab faces')
    samples = [k.frame for k in shot.keys if abs(k.eye[1]) <= half]
    samples.extend(enter+(leave-enter)*i/64 for i in range(65))
    margins = []
    for f in samples:
        x, y, z = shot.move(f)[0]
        require(abs(y) <= half+1e-12, ('outside crossing window', f))
        for edge in (stage['width_m']/2+x, stage['width_m']/2-x, z, stage['height_m']-z):
            margins.append(edge-stage['lens_radius_m'])
    require(abs(min(margins)-shot.metrics['clearance_m']) < 1e-12, 'Barrel margin mismatch')
    return min(margins)


def threshold_test(shot):
    def crossing(s, plane, first_inside):
        y = [k.eye[1] for k in s.keys]
        require(all(a < b for a, b in zip(y, y[1:])) and y[first_inside-1] <= 0 < y[first_inside]
                and s.metrics['crossing_frame'] == first_inside and s.metrics['plane_frame'] == plane
                and s.move(plane)[0][1] == 0. and s.move(plane-.01)[0][1] < 0 < s.move(plane+.01)[0][1],
                ('portal crossing', plane, first_inside))
        shift = attention.evaluate_attention_shift(s.staging['cues'], 'cold', 'warm')
        require(shift['passed'] and abs(shift['handoff_frame']-plane) <= 1
                and shift['handoff_frame'] == s.timeline[1][0], 'Cold/warm handoff')
        return shift['handoff_frame']

    handoff = crossing(shot, 47.5, 48)
    margin = portal_clearance(shot)
    require(margin >= .25, margin)
    odd = ext.instantiate_extended(shot.tech_id, frames=97, offset_m=.27, frame_depth_m=.5)
    crossing(odd, 48., 49)
    require(odd.passed and isclose(portal_clearance(odd), .25), 'Exact margin rejected')
    # With the eye inside the opening the barrel can still hit the right jamb.
    bad = ext.instantiate_extended(shot.tech_id, offset_m=.56, frame_depth_m=.01)
    collision = portal_clearance(bad)
    require(all(abs(k.eye[1]) > .005 for k in bad.keys) and collision < 0
            and bad.failures == ('insufficient portal clearance',), 'Inter-frame collision missed')
    return dict(plane_frame=shot.metrics['plane_frame'], first_inside=shot.metrics['crossing_frame'],
                handoff_frame=handoff, clearance_m=margin, collision_m=collision)


def action_test(shot):
    cut = shot.staging['cut_frame']
    hand = shot.staging['hand']
    a, b = shot.keys[cut-1:cut+1]
    require(shot.timeline == ((0, cut, 'A'), (cut, len(hand), 'B'))
            and all(hand[i][0] < hand[i+1][0] for i in range(len(hand)-1))
            and all(p[1:] == hand[0][1:] for p in hand), 'Discontinuous reach')
    require(a.eye[1] < hand[cut][1] and b.eye[1] < hand[cut][1]
            and dist(b.eye, hand[cut]) < dist(a.eye, hand[cut]), 'Wrong camera side or distance')
    p, q = hand[cut-1:cut+1]
    top = (q[0], q[1], q[2]+.1)
    require(dist(project(b, top)[:2], project(b, q)[:2]) >
            dist(project(a, top)[:2], project(a, q)[:2]), 'No tighter framing')

    # Measure the shared frame interval in both views, then compare the
    # actual displayed handles independently of the extrapolated splice.
    def delta(start, end):
        return end[0]-start[0], end[1]-start[1]

    def compare(v, w):
        angle = degrees(atan2(abs(v[0]*w[1]-v[1]*w[0]), v[0]*w[0]+v[1]*w[1]))
        ratio = hypot(*w)/hypot(*v)
        require(angle <= 12 and .65 <= ratio <= 1.55, ('motion mismatch', angle, ratio))
        return angle, ratio

    v, w = (delta(project(k, p), project(k, q)) for k in (a, b))
    angle, ratio = compare(v, w)
    xy = [project(k, point)[:2] for k, point in zip(shot.keys, hand)]
    out, step, inc = (delta(xy[i-1], xy[i]) for i in range(cut-1, cut+2))
    compare(out, inc)
    compare(out, step)
    residual = dist(step, out)
    require(residual < 2 and dist(project(a, q)[:2], project(b, q)[:2]) < 2
            and shot.metrics['passed'] and shot.metrics['same_side']
            and isclose(shot.metrics['speed_ratio'], ratio)
            and isclose(shot.metrics['max_dir_error_deg'], angle), 'Position or velocity mismatch')

    # Mirror the close camera across the real motion line. The splice mark
    # still matches and speed is preserved, but motion now runs backwards.
    flip = ext.instantiate_extended(shot.tech_id, angle_deg=150.)
    cam = flip.keys[cut]
    require(cam.eye[1] > q[1] and project(cam, q)[0] < project(cam, p)[0]
            and flip.metrics['pos_error_px'] < 2 and isclose(flip.metrics['speed_ratio'], ratio)
            and flip.metrics['max_dir_error_deg'] > 179 and not flip.metrics['passed']
            and 'crossed motion axis' in flip.failures, 'Reverse angle passed')
    on_line = ext.instantiate_extended(shot.tech_id, angle_deg=90.)
    require(not on_line.metrics['same_side'], 'Camera on motion axis accepted')
    # Perturb only the incoming aim. Direction and speed alone cannot pass.
    miss = replace(b, aim=(.05, 0., q[2]))
    mismatch = ext.evaluate_action_match(a, miss, hand.__getitem__, cut, shot.fps)
    require(mismatch['same_side'] and mismatch['pos_error_px'] > 2
            and not mismatch['passed'], 'Screen displacement ignored')
    slow = ext.instantiate_extended(shot.tech_id, angle_deg=64.4)
    require(1/1.55 < slow.metrics['speed_ratio'] < .65 and not slow.metrics['passed'],
            'Reciprocal ratio accepted below .65')
    return dict(angle_deg=angle, speed_ratio=ratio, position_error_px=shot.metrics['pos_error_px'],
                screen_step_px=hypot(*step), step_error_px=residual,
                reverse_angle_deg=flip.metrics['max_dir_error_deg'])


def library_test():
    queries = {
        'dolly_zoom_vertigo': ('camera', '推拉变焦', '希区柯克', 'vertigo'),
        'orbit_power_reversal': ('blocking', '环绕翻转', 'orbit'),
        'threshold_pass_through': ('reveal', '穿门', 'threshold'),
        'action_match_continuity': ('continuity', '动作匹配', 'action match'),
    }
    find, build = ext.query_extended, ext.instantiate_extended
    cards = find('')
    require(tuple(cards) == ext.EXTENDED_TECHNIQUES and len(cards) == 4
            and {c.tech_id for c in cards} == set(queries)
            and not find('orbit', 'camera') and not find('unknown-technique')
            and not set(queries).intersection(c.tech_id for c in techniques.TECHNIQUES),
            'Registry or query filter failure')
    drifts, shots = {}, {}
    for card in cards:
        name = card.tech_id
        category, *terms = queries[name]
        require(isinstance(card, techniques.Technique) and find('', category.upper()) == [card],
                ('category', name))
        for q in (name, card.intent, *terms):
            hits = find(' ' + q.upper() + ' ')
            require(hits and hits[0] == card, ('ranking', q, hits))
        shot = build(name)
        require(isinstance(shot, techniques.Recipe) and shot.tech_id == name and shot.passed
                and shot.framing and shot.staging and shot.metrics
                and shot.timeline[-1][1] == len(shot.keys), (name, shot.failures))
        drifts[name] = seek_test(shot)
        shots[name] = shot
    return shots, drifts


def invalid_test():
    bad = {
        'dolly_zoom_vertigo': [dict(frames=3), dict(frames=12.), dict(fps=0.),
                              dict(fps=float('nan')), dict(res=(0, 720)), dict(res=(1920,)),
                              dict(start_dist_m=0), dict(end_dist_m=3.), dict(start_lens_mm=-1),
                              dict(background_gap_m=float('inf'))],
        'orbit_power_reversal': [dict(radius_m=1.), dict(sweep_deg=139), dict(end_z=.32),
                                 dict(azimuth_offset_deg=float('nan')), dict(spacing_m=-1)],
        'threshold_pass_through': [dict(width_m=0.), dict(height_m=-2.), dict(frame_depth_m=0.),
                                   dict(frame_depth_m=6.), dict(lens_radius_m=0.),
                                   dict(offset_m=float('inf'))],
        'action_match_continuity': [dict(cut_frame=1), dict(cut_frame=95), dict(cut_frame=12.5),
                                    dict(reach_m=0.), dict(close_dist_m=4.),
                                    dict(angle_deg=float('nan'))],
    }
    for name, cases in bad.items():
        for kwargs in cases:
            try:
                ext.instantiate_extended(name, **kwargs)
            except ValueError:
                continue
            raise AssertionError(('Accepted invalid input', name, kwargs))
    try:
        ext.instantiate_extended('missing')
    except KeyError:
        return 1 + sum(map(len, bad.values()))
    raise AssertionError('Accepted missing card')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true', required=True, help='run every CPU regression')
    parser.parse_args()
    shots, drifts = library_test()
    results = dict(python=sys.version.split()[0], seek_drift=drifts,
                   vertigo=vertigo_test(shots['dolly_zoom_vertigo']),
                   orbit=orbit_test(shots['orbit_power_reversal']),
                   threshold=threshold_test(shots['threshold_pass_through']),
                   action=action_test(shots['action_match_continuity']),
                   invalid_rejected=invalid_test())
    print('CPU', json.dumps(results, sort_keys=True))


if __name__ == '__main__':
    main()
