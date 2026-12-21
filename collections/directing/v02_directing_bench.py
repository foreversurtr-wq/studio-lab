"""V1 CPU regressions and an optional temporary native Blender round trip."""
import argparse
import json
from math import acos, asin, atan, cos, degrees, dist, hypot, isclose, pi, sin, sqrt, tan
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime import find_blender
from animation import motion
from camera import cine, moves
from directing import attention, techniques


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def reject(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError('Invalid input accepted by ' + fn.__name__)


def flatten(move, f):
    eye, aim, lens, roll = move(f)
    return (*eye, *aim, lens, roll)


def rail_test():
    pts = ((0, 0, 0), (.01, .25, .1), (5, -2, 4), (5.1, -1.8, 3.95),
           (-2, 3, 6), (7, 2, -3), (8, -1, -2))
    curve = moves.CatmullRom3D(pts)
    path = moves.ArcLengthPath(curve)
    # Independent dense polyline. Insert the actual inverse parameters as
    # vertices. Neither derivatives nor the production quadrature are used.
    def reference(n):
        previous = curve(0)
        arc, peak, j = 0., 0., 1
        for i in range(1, 65):
            u = path.parameter(i/64)
            while j/n < u:
                point = curve(j/n)
                arc += dist(previous, point)
                previous = point
                j += 1
            point = curve(u)
            arc += dist(previous, point)
            previous = point
            peak = max(peak, abs(arc - i/64*path.length))
            require(dist(point, path(i/64)) < 1e-12, 'Inverse moved off spline')
        return arc, peak

    coarse, _ = reference(16384)
    fine, error = reference(65536)
    require(abs(fine-coarse) < 1e-5 and error < 1e-4, (coarse, fine, error))
    # A table of chord lengths with linear time interpolation fails this straight rail.
    straight = moves.ArcLengthPath(((0, 0, 0), (1, 0, 0), (4, 0, 0), (5, 0, 0)))
    profiles = (moves.weighted_push, moves.ease_in_out, moves.slow_out_revelation, lambda u: u**2)
    mid = [straight(.5, fn)[0]/5 for fn in profiles]
    for fn in profiles:
        for i in range(41):
            require(abs(straight(i/40, fn)[0] - 5*fn(i/40)) < 1e-7, 'Uneven straight span')
    require(mid[0] < mid[1] < mid[2] and abs(mid[3]-.25) < 1e-8, mid)
    cusp = moves.ArcLengthPath(((0, 0, 0), (1, 0, 0), (0, 0, 0)))
    require(dist(cusp(.75), (.5, 0, 0)) < 1e-8, 'Zero tangent')
    # The second span briefly backs up before the first Gauss node.
    turn = moves.ArcLengthPath([(x, 0, 0) for x in (11, 0, 10, 20)])
    t = (42 - sqrt(42**2 - 63))/63
    minimum = -.5*t + 21*t**2 - 10.5*t**3
    turn_error = abs(turn.length - (31 - 2*minimum))
    require(turn_error < 1e-9 and abs(turn((11-minimum)/turn.length)[0] - minimum) < 1e-9,
            ('Short reversal missed', turn.length, minimum))
    reject(moves.ArcLengthPath, ((0, 0, 0), (0, 0, 0)))
    return dict(length_m=path.length, max_arc_error_m=error, reference_delta_m=fine-coarse,
                mid_distances=mid, turnaround_error_m=turn_error)


def move_test():
    def subject(f):
        return motion.Pose((.2*f, sin(f/7), 1.+.3*cos(f/4)))

    follow = moves.follow_track(subject, (-1, -3, .7), 1.25, 3.2, window=16)
    compound = moves.compound_move(follow, lambda f: .02*f,
                                   lambda f: (.1*sin(f/3), 0, .5), lambda f: 30+f/3)
    frames = tuple(i/2 for i in range(193))
    errors = [motion.seek_error(lambda f: flatten(m, f), frames) for m in (follow, compound)]
    require(errors == [0., 0.], errors)
    f = 35.5
    eye, aim, _, _ = follow(f)
    require(aim == subject(f).position and subject(f-16).position[0] < eye[0]+1
            < subject(f-1.25).position[0], 'Noncausal follow or lag ignored')
    def guarded(t):
        require(f-16 <= t <= f, ('Filter outside window', t))
        return subject(t)

    require(moves.follow_track(guarded, (-1, -3, .7), 1.25, 3.2, window=16)(f) == follow(f),
            'Changed boundary sample')
    p, q, lens, _ = compound(f)
    require(p[2] == eye[2]+.02*f and q[0] == aim[0]+.1*sin(f/3) and lens == 30+f/3,
            'Missing compound offset')
    orbit = moves.orbit_arc((2, 3, 1), 4, 0, pi, 0, pi/4, frames=49,
                            focal_mm=24., end_lens_mm=48., roll_rad=.3)
    require(max(abs(dist(*orbit(f)[:2])-4) for f in range(49)) < 1e-12
            and orbit(48)[2] == 48 and orbit(48)[0][2] > 3.8, 'Orbit ramp')
    k = moves.camera_key(orbit, 18)
    require(abs(dist(k.world[2][:2], cine.look_at(k.eye, k.aim)[2][:2])) > .1, 'Roll lost')
    reject(moves.follow_track, subject, (0, 0, 0), -1.)
    return dict(follow_drift=errors[0], compound_drift=errors[1], samples=len(frames))


def reveal_test():
    sphere, radius = (0., -4., 1.5), .95
    reveal = moves.pass_through_reveal((-4, -8, 1.5), (4, -8, 1.5), sphere, radius,
                                       lambda f: (0, 0, 1.5), 40., frames=121, speed_fn=lambda u: u)
    # 4|x|/sqrt(x²+64) = radius for the two tangent sightlines.
    dx = 8*radius/sqrt(16-radius**2)
    expected = (60-15*dx, 60+15*dx)
    error = max(abs(a-b) for a, b in zip(expected, reveal.contacts[0]))
    require(error < 1e-10, (expected, reveal.contacts))
    hits = []
    for f in range(121):
        key = moves.camera_key(reveal, f)
        o, target = key.eye, key.aim
        ray = tuple((b-a)/dist(o, target) for a, b in zip(o, target))
        t = sum((c-a)*v for c, a, v in zip(sphere, o, ray))
        disc = radius**2 - (dist(sphere, o)**2 - t*t)
        hit = disc >= 0 and 0 <= t-sqrt(disc) <= dist(o, target)
        x, y, depth = key.optics.project(sphere, key.world)
        fx, fy, cx, cy = key.optics.intrinsics()
        half_angle = asin(radius / dist(o, sphere))
        screen_hit = depth > 0 and hypot((x-cx)/fx, (y-cy)/fy) <= tan(half_angle)
        require(hit == screen_hit == (reveal.entry_frame <= f < reveal.exit_frame), f)
        if hit:
            hits.append(f)
    require(reveal.intervals == ((min(hits), max(hits)+1),), reveal.intervals)
    behind = moves.pass_through_reveal((-1, 0, 0), (1, 0, 0), (0, 8, 0), 1, (0, 4, 0), 50.)
    require(not behind.intervals and behind.exit_frame is None, 'Beyond target')
    repeat = moves.pass_through_reveal((0, 0, 0), (0, 0, 0), (0, 3, 0), .2,
                                       lambda f: (2*sin(f*pi/10), 6, 0), 35., frames=31)
    require(repeat.intervals == ((0, 1), (10, 11), (20, 21), (30, 31)), repeat.intervals)
    return dict(blocked=reveal.intervals, contacts=reveal.contacts, contact_error_frames=error)


def scale_test():
    name = 'scale_reveal_architecture'
    result = {}
    for variant in ('low_pullback_tilt', 'foreground_pole_pass', 'window_bay_ascend'):
        shot = techniques.instantiate_technique(name, variant=variant)
        require(shot.passed, (variant, shot.failures))
        base = shot.staging['facade_base']
        roof = (*base[:2], base[2] + shot.staging['height_m'])
        angles, heights, visible = [], [], []
        for key in shot.keys:
            # Independent cosine law and top-left screen-space clipping.
            a, b, h = dist(key.eye, base), dist(key.eye, roof), dist(base, roof)
            angles.append(degrees(acos((a*a + b*b - h*h)/(2*a*b))))
            p, world = key.optics, key.world
            y0, y1 = (p.project(pt, world) for pt in (base, roof))
            height = p.size[1]
            require(y0[2] > 0, 'Base behind lens')
            bottom = min(height, max(0., y0[1]))
            top = 0. if y1[2] <= 0 else min(height, max(0., y1[1]))
            heights.append((bottom-top)/height)
            _, fy, _, cy = p.intrinsics()
            visible.append(degrees(atan((cy-top)/fy)-atan((cy-bottom)/fy)))
        for label, curve in (('angular_height_deg', angles), ('vertical_coverage', heights),
                             ('visible_angle_deg', visible)):
            require(max(abs(a-b) for a, b in zip(curve, shot.metrics[label])) < 1e-9, label)
            require(all(b >= a for a, b in zip(curve, curve[1:])), (variant, label))
        require(angles[-1] > 4*angles[0] and heights[0] == 0 and .85 < heights[-1] < .95
                and abs(angles[-1]-visible[-1]) < 1e-9, 'Scale or crop')
        first = next(i for i, v in enumerate(heights) if v > 0)
        reference = shot.metrics['reference_frames']
        require(len(reference) >= 24 and reference[0] < first, 'No full human reference')
        require(all(b > a for a, b in zip(heights[first:], heights[first+1:])), 'Stalled tilt')
        require(shot.timeline[0][1] == first and shot.timeline[-1][2] == 'facade', shot.timeline)
        require(motion.seek_error(lambda f: flatten(shot.move, f), range(len(angles))) == 0.,
                'Architecture seek')
        # Give the control the SAME final frame and growing screen coverage by
        # zooming in from an ultrawide lens. Only real parallax can pass.
        eye, aim, lens, roll = shot.move(len(angles)-1)

        def zoom(f):
            return eye, aim, lens*(.2+.8*f/(len(angles)-1)), roll

        keys = [moves.camera_key(zoom, k.frame) for k in shot.keys]
        control = techniques.measure_facade(keys, base, shot.staging['height_m'], shot.staging['width_m'])
        require(not control['passed'] and control['checks']['flat or shrinking screen coverage']
                and not control['checks']['no sustained angular growth']
                and not control['checks']['missing pullback'], control['checks'])
        for height_m in (48., 80.):
            adjusted = techniques.instantiate_technique(name, variant=variant, frames=96,
                                                        hero_height_m=height_m, res=(1280, 720))
            require(adjusted.passed and isclose(adjusted.metrics['vertical_coverage'][-1], .885),
                    ('Automatic lens fit', variant, height_m, adjusted.failures))
        result[variant] = dict(angle_deg=(angles[0], angles[-1]),
                               min_step_deg=min(b-a for a, b in zip(angles, angles[1:])),
                               enters=first, full=shot.timeline[-1][0], coverage=heights[-1],
                               reference_frames=len(reference), zoom_rejected=not control['passed'])
    return result


def attention_test():
    shot = techniques.instantiate_technique('attention_rack_shift')
    require(shot.passed, shot.failures)
    shift = shot.metrics
    require(shift['early_ok'] and shift['late_ok'] and not shift['conflict']
            and 32 <= shift['handoff_frame'] < 64, 'Unmotivated handoff')
    cues = shot.staging['cues']
    require(cues[0][0].sharpness == cues[-1][1].sharpness == 1
            and cues[48][1].audio > .5 and cues[48][1].motion > 0, 'Missing rack cues')
    # 50 mm f/2 focused at 5 m, object at 10 m. Independent thin-lens image planes.
    k = cine.Key(0, (0, 0, 0), (0, 1, 0), cine.Pinhole(lens=50), 5)
    sensor, image = 1/(1/50-1/5000), 1/(1/50-1/10000)
    blur = attention.circle_of_confusion_px(k, (1, 10, 0), 2)
    require(isclose(blur, 25*(sensor/image-1)*1920/36, abs_tol=1e-10), blur)
    bright = tuple(attention.AttentionCue(n, .95, .8, .7, 1., .9) for n in ('cold', 'warm'))
    noise = attention.evaluate_attention_shift([bright]*96, 'cold', 'warm')
    require(not noise['passed'] and len(noise['conflict_frames']) == 96, 'Clutter passed')
    overlap = attention.evaluate_attention_shift(cues[:47]+(bright,)+cues[48:], 'cold', 'warm')
    require(overlap['early_ok'] and overlap['late_ok'] and not overlap['passed']
            and overlap['conflict_frames'] == (47,), 'Mid-shot collision missed')
    weak = attention.evaluate_attention_frame([attention.AttentionCue(n, 0, 0, 0, 0, 0)
                                                for n in ('cold', 'warm')])
    require(not weak['conflict'] and weak['winner'] is None, 'Weak tie misread')
    for i in range(5):
        isolated = attention.evaluate_attention_frame(bright, weights=[int(i == j) for j in range(5)])
        require(isolated['scores']['warm'] == bright[1].channels[i], 'Ignored channel')
    reject(attention.evaluate_attention_frame, [bright[0], bright[0]])
    return dict(handoff=shift['handoff_frame'], clutter_frames=len(noise['conflict_frames']),
                blur_px=blur, first=shift['frames'][0]['scores'], last=shift['frames'][-1]['scores'])


def cut_test():
    def out(f):
        return (300+5*f, 400), (120, 0)

    def match(x=541., v=(121., 1.)):
        return attention.match_on_action(out, ((x, 400.5), v), 48)

    good = match()
    require(good['passed'] and good['pos_error_px'] < 2. and good['max_dir_error_deg'] < .5
            and 1 < good['speed_ratio'] < 1.01, good)
    for bad in (match(542.), match(v=(-120., 0)), match(v=(200., 0)), match(v=(0., 0))):
        require(not bad['passed'], bad)
    reverse = attention.cross_cut_motion_continuity((1, 0), (-1, 0), intentional_reverse=True)
    require(reverse['passed'] and reverse['reversed'] and not reverse['coherent'], reverse)
    a = dict(centroid=(512, 370), radius=80., hue_deg=358.)
    b = dict(centroid=(513, 371), radius=82., hue_deg=3.)
    graphic = attention.graphic_match_cut(a, b, (1920, 1080))
    require(graphic['passed'] and graphic['centroid_error_px'] < 2.
            and graphic['hue_error_deg'] == 5., graphic)
    for change in (dict(centroid=(516, 370)), dict(radius=89.), dict(hue_deg=180.), dict(kind='bar')):
        bad = attention.graphic_match_cut(a, dict(b, **change), (1920, 1080))
        require(not bad['passed'], bad)
    return dict(action=good, graphic=graphic)


def library_test():
    find, build = techniques.query_techniques, techniques.instantiate_technique
    first = find('让观众逐渐意识到建筑的巨大')[0].tech_id
    for paraphrase in ('让观众逐渐意识到建筑的巨大', '让观众意识到建筑很大', '建筑的巨大感', '高楼', 'scale'):
        hits = find(paraphrase)
        require(hits and hits[0].tech_id == 'scale_reveal_architecture', (paraphrase, [t.tech_id for t in hits]))
    require(first == 'scale_reveal_architecture' and not find('建筑', 'attention')
            and len(find('', 'Reveal')) == 3 and not find('no-such-intent'), 'Ranking')
    require(len({t.tech_id for t in find('')}) >= 6, 'Registry incomplete')
    for t in find(''):
        shot = build(t.tech_id)
        require(shot.passed and shot.tech_id == t.tech_id and shot.framing and shot.metrics
                and shot.staging and len(shot.keys) == shot.timeline[-1][1], t.tech_id)
        for k in shot.keys:
            require(shot.move(k.frame)[:3] == (k.eye, k.aim, k.optics.lens), 'Key mismatch')
    for lead in (-36, -30, -24):
        j = build('sound_before_picture_reveal', lead_frames=lead)
        require(j.passed and j.metrics['exit_frame']-j.metrics['onset'] == -lead, j.failures)
    require(build('multi_subject_power_blocking', subjects=2).passed, 'Two-person blocking')
    bad = (build(first, hero_width_m=100), build('foreground_occlusion_reveal', occluder_radius=.001,
                                                 occluder_pos=(0, -4, 4)),
           build('sound_before_picture_reveal', frames=40),
           build('attention_rack_shift', fstop=128), build('graphic_motif_match_cut', offset_m=.05),
           build('multi_subject_power_blocking', riser_m=0))
    require(all(s.failures for s in bad), [s.tech_id for s in bad if s.passed])
    reject(build, 'sound_before_picture_reveal', lead_frames=-23)
    reject(build, 'sound_before_picture_reveal', lead_frames=None)
    return dict(rank1=first, techniques=len(find('')), negative_recipes=len(bad), j_cut=j.metrics['exit_frame'])


def cpu():
    result = dict(python=sys.version.split()[0])
    for test in (rail_test, move_test, reveal_test, scale_test, attention_test, cut_test, library_test):
        result[test.__name__] = test()
    print('CPU', json.dumps(result, sort_keys=True), flush=True)


def blender():
    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    require(bpy.app.background and not bpy.data.filepath, 'Use a fresh background process')
    shot = techniques.instantiate_technique('scale_reveal_architecture', variant='foreground_pole_pass')
    name = 'V1 podium'
    scene = bpy.context.scene
    r = scene.render
    w, h = shot.keys[0].optics.size
    r.resolution_x, r.resolution_y, r.resolution_percentage = w, h, 100
    r.pixel_aspect_x = r.pixel_aspect_y = 1.
    r.fps = shot.fps
    scene.frame_start, scene.frame_end = 0, len(shot.keys)-1
    cam = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    scene.collection.objects.link(cam)
    scene.camera = cam
    moves.bake_camera_move(cam, shot.move, 0, scene.frame_end, fps=r.fps)
    with TemporaryDirectory(prefix='studio-v1-') as tmp:
        path = str(Path(tmp) / 'podium.blend')
        bpy.ops.wm.save_as_mainfile(filepath=path, check_existing=False)
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False)
        scene = bpy.context.scene
        cam = scene.camera
        require(cam.name == name and scene.frame_end == len(shot.keys)-1, 'Reload failed')
        for owner in (cam, cam.data):
            ad = owner.animation_data
            bag = ad.action.layers[0].strips[0].channelbag(ad.action_slot)
            for fc in bag.fcurves:
                require(len(fc.keyframe_points) == len(shot.keys)
                        and all(pt.interpolation == 'LINEAR' for pt in fc.keyframe_points),
                        fc.data_path)

        def snapshot(frame):
            scene.frame_set(int(frame), subframe=frame-int(frame))
            return (*(v for row in cam.matrix_world for v in row), cam.data.lens,
                    cam.data.dof.focus_distance)

        samples = tuple(i/2 for i in range(2*len(shot.keys)-1))
        drift = motion.seek_error(snapshot, samples)
        require(drift == 0., drift)
        checked, peak, native_peak = 0, 0., 0.
        fixed = (*shot.metrics['corners'], shot.staging['balcony_feet'], shot.staging['human_feet'],
                 shot.staging['pole']['foot'], shot.staging['facade_base'])
        for key in shot.keys:
            snapshot(key.frame)
            p = cine.Pinhole.from_blender(scene, cam)
            require(dist(cam.location, key.eye) < 3e-6 and abs(p.lens-key.optics.lens) < 3e-6
                    and abs(cam.data.dof.focus_distance-key.focus) < 5e-6, 'Key precision')
            for point in (key.aim, *fixed):
                x, y, depth = key.optics.project(point, key.world)
                if depth <= 0 or not (0 <= x <= w and 0 <= y <= h):
                    continue
                view = world_to_camera_view(scene, cam, Vector(point))
                pixel = (w*view.x, h*(1-view.y))
                native = p.project(point, cam.matrix_world)
                native_peak = max(native_peak, dist(native[:2], pixel))
                peak = max(peak, dist((x, y), pixel))
                checked += 1
        require(checked > 2*len(shot.keys) and max(peak, native_peak) < 1e-3,
                ('Projection px', checked, peak, native_peak))
        print('BLENDER', json.dumps(dict(version=bpy.app.version_string, frames=len(shot.keys),
              samples=len(samples), drift=drift, points=checked, analytic_px=peak,
              reloaded_px=native_peak)), flush=True)


def main():
    args = sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true')
    parser.add_argument('--blender', action='store_true')
    options = parser.parse_args(args)
    if not (options.test or options.blender):
        parser.error('Use --test or --blender')
    if options.test:
        cpu()
    if options.blender:
        if 'bpy' in sys.modules:
            blender()
        else:
            subprocess.run([find_blender() or 'blender',
                            '-b', '--factory-startup', '--disable-autoexec', '-noaudio',
                            '--python-exit-code', '1', '-P', str(Path(__file__).resolve()),
                            '--', '--blender'], check=True)


if __name__ == '__main__':
    main()
