"""Track 2B. CPU checks or a clean, unsaved Blender 5.2 background scene."""

import argparse
import json
from itertools import combinations
from math import acos, atan2, cos, dist, floor, hypot, pi, remainder, sin, sqrt, tau
from pathlib import Path
from random import Random
import sys
from time import perf_counter

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ('camera', 'animation', 'mechanics')]
import cine
import filmfit
import framing
import kinematics as mech
import motion
import phase
import spacing

RECT = (0.38, 0.20, 0.62, 0.80)
NEAR, FAR = 0.25, 10.0
ANCHORS = ((0, 0, 0), (0.12, 0.02, -0.05), (-0.06, 0.1, 0.08))
FRAMES = range(49)
DRIVE = mech.Drive()


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def rejects(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError(f'{fn.__name__} accepted an invalid input')


def zenith_test():
    def dot(a, b):
        return sum(x * y for x, y in zip(a, b))

    origin = (0, 0, 0)
    det_error = orthogonal_error = aim_error = 0.0
    min_dot = 1.0
    for sign in (-1, 1):
        # Both poles, with horizontal noise that would select opposite right axes.
        for dx in (-1e-6, -1e-14, 0, 1e-14, 1e-6):
            world = cine.look_at((dx, -dx, sign), origin)
            require(world[0][0] > 1 - 1e-11, 'Unstable vertical right')
            require(
                dist(cine.camera_space(origin, world), (0, 0, -hypot(dx, dx, 1))) < 1e-12,
                'Perturbed vertical aim',
            )
        # With this approach direction the stateless fallback would reverse right.
        edge = [(0, y, sign) for y in (1.01e-4, 0.99e-4, 0, -0.99e-4, -1.01e-4)]
        across = cine.transport_frame_sequence(edge, [origin] * len(edge))
        require(all(frame[0][0] < -0.999999 for frame in across), 'Pole boundary flip')
        # A moving target and 181 sight lines from 45 through 90 to 135 degrees.
        targets = [(j / 100, 0.3, 1.0) for j in range(181)]
        eyes = []
        for j, (x, y, z) in enumerate(targets):
            a = pi / 4 + j * pi / 360
            eyes.append((x + cos(a), y, z + sign * sin(a)))
        frames = cine.transport_frame_sequence(eyes, targets)
        require(len(frames) == len(eyes), 'Missing camera poses')
        previous = (0, 1, 0)
        for j, (world, eye, aim) in enumerate(zip(frames, eyes, targets)):
            right, up, back, location = zip(*world[:3])
            require(location == eye, 'Moved camera')
            axes = (right, up, back)
            for i, u in enumerate(axes):
                for k, v in enumerate(axes):
                    orthogonal_error = max(orthogonal_error, abs(dot(u, v) - (i == k)))
            determinant = sum(
                right[i] * (up[j] * back[k] - up[k] * back[j])
                for i, j, k in ((0, 1, 2), (1, 2, 0), (2, 0, 1))
            )
            det_error = max(det_error, abs(determinant - 1))
            min_dot = min(min_dot, dot(previous, right))
            previous = right
            aim_error = max(aim_error, dist(cine.camera_space(aim, world), (0, 0, -1)))
            key = cine.Key(j, eye, aim, cine.Pinhole(), 1, up)
            require(max(map(dist, key.world, world)) < 1e-12, 'Key lost transported roll')
    require(
        max(det_error, orthogonal_error, aim_error) < 1e-12 and min_dot > 1 - 1e-12,
        (det_error, orthogonal_error, aim_error, min_dot),
    )
    # Parallel transport around a spherical right triangle accumulates 90° of roll.
    x, y, z = (1, 0, 0), (0, 1, 0), (0, 0, 1)
    loop = cine.transport_frame_sequence([z, x, y, z], [origin] * 4, initial_up=y)
    require(dist(tuple(row[0] for row in loop[-1][:3]), y) < 1e-12, 'Lost geometric roll')
    rejects(cine.transport_frame_sequence, [x], [])
    rejects(cine.look_at, origin, origin)
    return dict(
        A04_zenith_poses=2 * len(frames),
        A04_min_right_dot=min_dot,
        A04_det_error=det_error,
        A04_orthogonality=orthogonal_error,
        A04_aim_m=aim_error,
    )


def rail(reverse=False):
    # A moving close mark (pin) and a distant disc. In reverse mode transfer
    # attention from the disc back to the foreground listener.
    keys = []
    for f in range(0, 49, 2):
        t = f / 48
        x = (2 * t - 1) * (-1.2 if reverse else 1.2)
        eye = (x, -0.5 + 0.45 * t, 1.4 + 0.22 * t)
        aim = (0.2, 6.0, 1.15)
        optics = cine.Pinhole(
            lens=35 + 17 * t,
            fit='HORIZONTAL' if reverse else 'AUTO',
            shift=(0.02 - 0.05 * t, -0.03 + 0.01 * t),
        )
        near = (0.1 * t, 1.6, 1.5)
        far = (0.3, 7.0, 1.1)
        marks = (far, near) if reverse else (near, far)
        focus = cine.pull_focus(f, 10, 36, cine.look_at(eye, aim), *marks)
        keys.append(cine.Key(f, eye, aim, optics, focus))
    return keys


def scatter():
    rng = Random(703)
    return [
        (
            i,
            (rng.uniform(-5, 5), rng.uniform(0.3, 9), rng.uniform(0.1, 2.7)),
            rng.uniform(0.03, 0.37),
        )
        for i in range(160)
    ]


def intrusions(world, p, instances, kept):
    """Independent six-plane test for each bounding sphere at this instant."""
    fx, fy, cx, cy = p.intrinsics()
    w, h = p.size
    left, right_edge = [(u * w - cx) / fx for u in RECT[::2]]
    top, bottom = [(cy - v * h) / fy for v in RECT[1::2]]
    a, b, c, d = [hypot(1, x) for x in (left, right_edge, top, bottom)]
    # Rigid camera. Columns are right, up, back and origin.
    right, up, back, eye = zip(*world[:3])
    before = after = 0
    for name, (x, y, z), radius in instances:
        x, y, z = x - eye[0], y - eye[1], z - eye[2]
        u = x * right[0] + y * right[1] + z * right[2]
        v = x * up[0] + y * up[1] + z * up[2]
        depth = -(x * back[0] + y * back[1] + z * back[2])
        if (
            NEAR - radius <= depth <= FAR + radius
            and left * depth - radius * a <= u <= right_edge * depth + radius * b
            and bottom * depth - radius * d <= v <= top * depth + radius * c
        ):
            before += 1
            after += int(name in kept)
    return before, after


def camera_test():
    xy = []
    for fit in ('horizontal', 'vertical'):
        p = cine.Pinhole(fit=fit)
        landmark = p.project((0.5, 0.25, -2))[:2]
        require(landmark == filmfit.project(fit=fit), landmark)
        xy.append(landmark)
    require(xy == [(1440.0, 300.0), (1365.0, 337.5)], xy)
    scaled = [cine.Pinhole(lens=12 * d).project((0.5, 0, -d))[0] for d in (2, 3, 6)]
    require(max(scaled) == min(scaled), scaled)
    q = motion.axis_angle((1, 2, -0.5), 0.76)
    rigid = motion.Pose((0.7, -2.0, 0.35), q)
    edge = cine.Edge(
        rigid.point((0.5, 4, -2)),
        rigid.point((0.5, 4, 2)),
        motion.Pose(rotation=q).point((1, 0, 0)),
        1.0,
    )
    target = [rigid.point((x, 10, 0)) for x in (-0.25, 0.25)]
    timings = []
    for start in (0.2, 1.55):

        def eye(t):
            return rigid.point((2.5 * framing.ease((t - start) / 1.5), 0, 0))

        ret = cine.reveal(eye, edge, target, 0.0, 3.25)
        times = [ret[k] for k in ('first', 'center', 'full')]
        truth = [framing.reveal(start=start, target_x=x) for x in (0.25, 0.0, -0.25)]
        require(
            dist(times, truth) < 1.0e-9
            and abs(edge.visible(eye(times[1]), target)[0] - 0.5) < 1.0e-10,
            times,
        )
        require(
            all(a[1] <= b[1] + 1.0e-12 for a, b in zip(ret['curve'], ret['curve'][1:])),
            'Reveal reversed',
        )
        timings.append([round(t, 7) for t in times])
    # Actual depth ordering, finite edge, and a slanted target with asymmetric depths.
    block = cine.Edge((0, 2, -1), (0, 2, 1), (1, 0, 0), 1.0)
    require(
        block.visible((0, 0, 0), ((-0.2, 1, 0), (-0.2, 1.9, 0))) == (1.0, True), 'Front occlusion'
    )
    require(block.visible((0, 0, 0), ((-0.2, 3, 2), (-0.5, 4, 3))) == (1.0, True), 'Above edge')
    require(
        abs(block.visible((0, 0, 0), ((-0.5, 3, 0), (1.0, 5, 0)))[0] - 2 / 3) < 1.0e-12,
        '3D segment',
    )
    rack = cine.pull_focus(12, 0, 24, cine.look_at((0, 0, 0), (0, 1, 0)), (1, 2, 1), (-1, 6, 0))
    require(abs(rack - 3) < 1.0e-12, 'Diopter midpoint')
    # A centre-only test misses the fat sphere. Endpoint tests miss the centre crossing.
    pair = [
        cine.Key(i, (x, 0, 0), (x, 5, 0), cine.Pinhole(), 5.0) for i, x in enumerate((-2.0, 2.0))
    ]
    traps = [('cross', (0, 4, 0), 0.02), ('fat', (2.6, 4, 0), 0.15), ('safe', (4, 4, 0), 0.1)]
    require(cine.corridor(pair, traps) == ['safe'], 'Between-key or radius miss')
    require(all('cross' in cine.corridor([key], traps) for key in pair), 'Crossing control')
    keys = rail()
    clouds = scatter()
    kept = set(cine.corridor(keys, clouds, near=NEAR, far=FAR, rect=RECT))
    counts = [intrusions(k.world, k.optics, clouds, kept) for k in keys]
    before, after = map(sum, zip(*counts))
    require(0 < len(kept) < len(clouds) and before > 0 and after == 0, counts)
    return dict(
        M07_xy_px=xy,
        A04_seconds=timings,
        D04_mid_m=rack,
        P03_kept=len(kept),
        P03_hits=[before, after],
    )


def grip():
    def hand(f):
        return motion.Pose(
            (0.08 * sin(0.3 * f), 0.012 * f, 0.2 + 0.04 * cos(0.17 * f)),
            motion.axis_angle((1.0, 0.5 + sin(0.16 * f), 0.6), 0.19 * f),
        )

    def prop(f):
        return motion.Pose(
            (0.014 * f, 0.15, 0.17 + 0.001 * f), motion.axis_angle((2, 1, 0), 0.04 * f)
        )

    return motion.attach(hand, prop, 8, 32, fade_in=5, fade_out=4)


def motion_test():
    g = grip()
    drift = 0.0
    for i in range(193):
        f = 8 + i / 8
        pose = g.hand(f).inverse() @ g(f)
        drift = max(drift, *(dist(pose.point(p), g.local.point(p)) for p in ANCHORS))
    require(drift < 1.0e-6, drift)
    require(
        g(1) == g.free(1) and dist(g(44).position, (g.hand(44) @ g.local).position) > 0.02,
        'Release',
    )
    for f in (8, 32, 36):
        require(
            dist(g(f - 1.0e-6).point(ANCHORS[1]), g(f + 1.0e-6).point(ANCHORS[1])) < 1.0e-6, 'Jump'
        )
    errors = []
    for style in spacing.NAMES:

        def state(f):
            return motion.weight(style, f, travel=0.31, rebound=0.14, cycles=2.3)

        for i in range(47 * 16 + 1):
            f = i / 16
            v = state(f)
            require(0 <= v.value <= 0.31, (style, f, v))
            # Default weight(style, f) must match P01 spacing.closure across the ENTIRE [0, 47] span.
            require(
                abs(motion.weight(style, f).value - spacing.closure(style, f)) < 1.0e-10, (style, f)
            )
        h = 1.0e-5
        for i in range(47):
            f = i + 0.37
            for fn in (state, lambda u, s=style: motion.weight(s, u)):
                left, mid, right = fn(f - h), fn(f), fn(f + h)
                errors.extend(
                    (
                        abs((right.value - left.value) / (2 * h) - mid.velocity),
                        abs((right.velocity - left.velocity) / (2 * h) - mid.acceleration),
                    )
                )
    require(max(errors) < 1.0e-8, max(errors))
    # Explicit P01 L15 slip rebound benchmarks: F36=95.5%, F40=100%, F42=99.3%, F44..47=100%.
    require(abs(motion.weight('slip', 36).value - 0.955) < 1.0e-12, motion.weight('slip', 36))
    require(abs(motion.weight('slip', 40).value - 1.0) < 1.0e-12, motion.weight('slip', 40))
    require(abs(motion.weight('slip', 42).value - 0.993) < 1.0e-12, motion.weight('slip', 42))
    require(all(abs(motion.weight('slip', f).value - 1.0) < 1.0e-12 for f in (44, 45, 46, 47)), 'Slip settle')
    k = motion.best_loop([sin(i * tau / 24) for i in range(53)], (12,), (24, 36), radius=0)
    require(k[:2] == (12, 36), k)
    wave = [(cos(i * tau / 48) + i * 0.001, sin(i * tau / 48) * (0.8 + i * 0.003)) for i in FRAMES]
    loop = motion.close_loop(wave)
    delta = dist(
        [a - b for a, b in zip(loop[1], loop[0])], [a - b for a, b in zip(loop[-1], loop[-2])]
    )
    require(
        loop[0] == loop[-1]
        and delta < 1.0e-12
        and loop[5:-5] == wave[5:-5]
        and dist(loop[1], loop[0]) > 0.05,
        'Bad seam',
    )

    def snapshot(f):
        pose = g(f)
        d = DRIVE.solve(f * tau / 12)
        return (
            *pose.position,
            *pose.rotation,
            *(motion.weight(s, f).value for s in spacing.NAMES),
            *(v for j in d.values() for v in (*j.xy, j.angle)),
        )

    seek = motion.seek_error(snapshot, FRAMES)
    bad = iter(range(100))
    require(seek == 0.0 and motion.seek_error(lambda f: next(bad), range(9)) > 0, 'Seek')
    return dict(P08_max_m=drift, P01_max_derivative_error=max(errors), loop_dv=delta, M03_max=seek)


def fourbar_test():
    # Independent reference via the cosine rule, with dimensions in metres.
    calibration = ((0, 0), (0.08, 0), 0.02, 0.07, 0.05)
    axis = (cos(0.4), sin(0.4))
    base = (-0.017, 0.012)
    deployment = (base, tuple(x + 0.09 * u for x, u in zip(base, axis)), 0.024, 0.08, 0.059)

    def reference(geometry, angle, branch):
        (ax, ay), (dx, dy), crank, coupler, rocker = geometry
        b = ax + crank * cos(angle), ay + crank * sin(angle)
        r = dist(b, (dx, dy))
        offset = acos((r**2 + coupler**2 - rocker**2) / (2 * r * coupler))
        phi = atan2(dy - b[1], dx - b[0]) + branch * offset
        return b, (b[0] + coupler * cos(phi), b[1] + coupler * sin(phi))

    def recover(geometry, schedule, fit, branch):
        poses = [reference(geometry, a, branch) for t, a in schedule]
        bar = mech.solve_fourbar_rocker(
            [schedule[i] for i in fit], [poses[i] for i in fit], branch=branch
        )
        geometry_error = max(
            dist(bar.a, geometry[0]),
            dist(bar.d, geometry[1]),
            dist((bar.crank, bar.coupler, bar.rocker), geometry[2:]),
        )
        unseen = [i for i in range(len(schedule)) if i not in fit]
        error = mech.verify_fourbar_trajectory(
            bar, [schedule[i] for i in unseen], [poses[i] for i in unseen]
        )
        require(max(error, geometry_error) < 1e-12, (geometry_error, error))
        return bar, poses, error, geometry_error

    commands = [(j, tau * j / 720) for j in range(721)]
    bar, poses, error, geometry_error = recover(calibration, commands, (0, 180, 420), 1)
    other = mech.FourBar(*calibration, branch=-1)
    split = dist(bar.pose(pi / 2)[1], other.pose(pi / 2)[1])
    require(abs(split - 0.08457506237935) < 1e-12, split)
    # The same point set in the wrong order, and a legitimate but wrong branch.
    rejects(mech.verify_fourbar_trajectory, bar, commands, poses[::-1])
    rejects(mech.solve_fourbar_rocker, commands, poses[::-1])
    rejects(mech.verify_fourbar_trajectory, bar, commands[::-1], poses[::-1])
    rejects(mech.verify_fourbar_trajectory, other, commands, poses)
    rejects(mech.solve_fourbar_rocker, commands, poses, branch=-1)
    flipped = poses.copy()
    flipped[180] = other.pose(pi / 2)
    rejects(mech.verify_fourbar_trajectory, bar, commands, flipped, tolerance=1.0)
    rejects(mech.solve_fourbar_rocker, commands[:3], [poses[0]] * 3)
    # Impossible outer reach, exact outer tangency, exact inner tangency.
    for ground in (0.101, 0.1, 0.04):
        rejects(mech.FourBar, (0, 0), (ground, 0), *calibration[2:])
    # None of these three fit poses actually samples the change point at pi.
    sparse = [commands[i] for i in (0, 180, 540)]
    for ground in (0.1, 0.101):
        invalid = ((0, 0), (ground, 0), *calibration[2:])
        rejects(mech.solve_fourbar_rocker, sparse, [reference(invalid, a, 1) for t, a in sparse])

    # Unseen tilted mount, opposite branch and asymmetric timed deployment.
    # The crank pin's projection on the base advances 48 mm between the dwells.
    def deploy(f):
        rise = min(1, max(0, (f - 12) / 48))
        reset = min(1, max(0, (f - 80) / 36))
        return 0.4 + pi * (1 + rise + reset)

    times = [(f, deploy(f)) for f in range(121)]
    arm, _, held, geometry2 = recover(deployment, times, (0, 36, 60), -1)
    stored, extended, reset = (arm.pose(deploy(f)) for f in (0, 60, 120))
    travel = sum((y - x) * n for x, y, n in zip(stored[0], extended[0], axis))
    reset_error = max(map(dist, stored, reset))
    require(abs(travel - 0.048) < 1e-12 and reset_error < 1e-12, (travel, reset_error))
    require(arm.pose(deploy(80)) == extended and arm.pose(deploy(12)) == stored, 'Lost dwell')
    return dict(
        A05_pivot_link_m=max(geometry_error, geometry2),
        A05_unseen_pose_m=error,
        A05_branch_mm=1000 * split,
        A05_deployment_m=held,
        A05_travel_mm=1000 * travel,
        A05_reset_m=reset_error,
    )


def cam_test():
    base, roller, lift, span = 0.030, 0.006, 0.020, pi / 2

    def cycloid(theta):
        quadrant, u = divmod((theta % tau) / span, 1)
        if quadrant in (1, 3):
            return (lift if quadrant == 1 else 0), 0, 0
        sign = 1 if quadrant == 0 else -1
        s = lift * (u - sin(tau * u) / tau)
        return (
            s if sign == 1 else lift - s,
            sign * lift * (1 - cos(tau * u)) / span,
            sign * lift * tau * sin(tau * u) / span**2,
        )

    angles = [tau * j / 3600 for j in range(3600)]
    samples = [mech.cam_pitch_envelope(a, cycloid, base, roller) for a in angles]
    require(not any(p.undercut for p in samples), 'False undercut')
    normal_error = max(abs(dist(p.pitch, p.profile) - roller) for p in samples)
    require(normal_error < 1e-14, normal_error)

    # Recover the outside roller centre by rotating each discrete contour.
    # The test uses no derivatives, normals or known contact-point indices.
    def forward_error(points):
        peak = 0.0
        for j in range(719):
            a = tau * (j + 0.5) / 719
            c, s = cos(a), sin(a)
            centre = max(
                x * c - y * s + sqrt(roller**2 - off**2)
                for x, y in points if abs(off := x * s + y * c) < roller
            )
            peak = max(peak, abs(centre - (base + roller + cycloid(a)[0])))
        return peak

    exact = forward_error([p.profile for p in samples])
    radial = [base + cycloid(a)[0] for a in angles]
    naive = forward_error([(r * cos(a), -r * sin(a)) for r, a in zip(radial, angles)])
    require(exact < 1.8e-7 and 0.00099 < naive < 0.001, (exact, naive))

    def fast(a):
        return 0.01 * (1 + cos(8 * a)), -0.08 * sin(8 * a), -0.64 * cos(8 * a)

    crest, valley = [mech.cam_pitch_envelope(a, fast, base, roller) for a in (0, pi / 8)]
    require(0 < crest.rho < roller and crest.undercut, crest)
    require(-roller < valley.rho < 0 and not valley.undercut, valley)
    cusp = mech.cam_pitch_envelope(0, lambda _: (0, 0, -0.12), base, 0.01)
    require(abs(cusp.rho - 0.01) < 1e-15 and cusp.undercut, cusp)
    rejects(mech.check_unilateral_contact, crest, 1, 9.81)
    # A06: at the crest of a 20 mm harmonic lift, zero pressure angle,
    # a 200 g follower and a restoring acceleration of 9.81 m/s².
    top = mech.cam_pitch_envelope(0, lambda a: (0.02, 0, -0.01), base, roller)
    slow, quick = [mech.check_unilateral_contact(top, tau * hz, 9.81) for hz in (2, 6)]
    forces = [0.2 * p.normal_per_mass for p in (slow, quick)]
    require(not slow.lift_off and quick.lift_off and dist(forces, (1.646, -0.880)) < 0.001, forces)
    boundary = mech.check_unilateral_contact(top, 10, 1)
    require(not boundary.lift_off and boundary.normal_per_mass == 0, boundary)
    slope = samples[450]
    braking = mech.check_unilateral_contact(slope, 0, 1, angular_acceleration=-50)
    require(braking.lift_off and braking.normal_per_mass < braking.acceleration + 1, braking)
    return dict(
        A06_envelope_mm=exact * 1000,
        A06_radial_mm=naive * 1000,
        A06_undercut_rho_mm=1000 * crest.rho,
        A06_required_N=forces,
    )


def moving_pair_test():
    # Orthogonal 10 mm square sliders. Both frozen-counterpart sweeps clear.
    def a(t):
        return 0.1 * (t - 0.5), 0

    def b(t):
        return 0, 0.1 * (t - 0.5)

    def gap(p, q):
        return max(abs(p[0] - q[0]), abs(p[1] - q[1])) - 0.01

    sweep = mech.swept_clearance_moving_pair
    for t in (0, 1):
        require(sweep(a, lambda _: b(t), gap, 0, 1, 0.1, 0).status == 'clear', 'Frozen B')
        require(sweep(lambda _: a(t), b, gap, 0, 1, 0, 0.1).status == 'clear', 'Frozen A')
    hit = sweep(a, b, gap, 0, 1, 0.1, 0.1)
    require(hit.status == 'collision' and hit.time == 0.5 and hit.gap == -0.01, hit)
    late = sweep(a, lambda t: b(t - 0.3), gap, 0, 1, 0.1, 0.1)
    require(late.status == 'clear' and 0 < late.lower <= 0.005 + 1e-12, late)
    # Neither the endpoints nor the midpoint catches this short crossing.
    narrow = sweep(
        lambda t: (0.1 * t, 0), lambda t: (0.0346 - 0.1 * t, 0),
        lambda p, q: dist(p, q) - 0.0002, 0, 1, 0.1, 0.1,
    )
    require(narrow.status == 'collision' and abs(narrow.time - 0.173) < 0.001, narrow)
    rejects(sweep, a, b, gap, 0, 1, -0.1, 0.2)
    return dict(
        A06_pair_mm=hit.gap * 1000,
        A06_pair_early=narrow.time,
        A06_delayed_lower_mm=late.lower * 1000,
    )


def planet_error(master, carrier, slot, local_spin):
    # At zero input, planet 0 presents the gap between pins 0 and 1
    # to the sun. Each station advances the calibrated mark in carrier space.
    s, p, r = DRIVE.sun, DRIVE.planet, DRIVE.ring
    zero = pi - pi / p + (s + p) * slot / p
    return max(
        mech.marked_tooth_error(master - carrier, local_spin, -s / p, s, p, zero),
        mech.marked_tooth_error(-carrier, local_spin, r / p, r, p, zero),
    )


def mechanics_test():
    def tip(t):
        return (0.10 * cos(pi * t / 6), 0.10 * sin(pi * t / 6))

    obs = tip(0.5)
    ends = min(dist(tip(t), obs) - 0.002 for t in (0.0, 1.0))
    hit = mech.sweep_spheres(tip, 0.001, lambda t: obs, 0.001, 0.0, 1.0, 0.1 * pi / 6)
    truth = phase.arc_gap(0.1, 0.001, obs, 0.001, 0.0, pi / 6)
    require(
        ends > 0.020
        and hit.status == 'collision'
        and hit.time == 0.5
        and hit.gap < 0
        and abs(hit.gap - truth[0]) < 1.0e-12,
        hit,
    )

    # Midpoint-only testing misses a narrow early contact. Also reject under-sampling.
    def moving(t):
        return tip(0.173)

    early = mech.sweep_spheres(tip, 0.0001, moving, 0.0001, 0.0, 1.0, 0.1 * pi / 6)
    require(early.status == 'collision' and abs(early.time - 0.173) < 0.004, early)
    require(mech.sweep(lambda t: 0.005, 0.0, 1.0, 1.0, budget=3).status == 'unresolved', 'Budget')
    safe = mech.sweep_spheres(tip, 0.001, lambda t: (0.125, 0.0), 0.001, -12.0, 24.0, 0.1 * pi / 6)
    require(safe.status == 'clear' and 0 < safe.lower <= 0.023 + 1.0e-12, safe)
    bounds = DRIVE.clearance()
    require(min(bounds.values()) > 0, bounds)
    # A01's independent 20:40 example. Full wheel turns preserve the mark.
    for f in (0, 12, 48, 96):
        master, output = tau * f / 48, -tau * f / 96
        require(mech.marked_tooth_error(master, output + tau, -0.5, 20, 40) < 1e-12, f)
        slip = mech.marked_tooth_error(master, output + tau / 40, -0.5, 20, 40)
        require(abs(slip - tau / 40) < 1e-12, slip)
    rejects(mech.marked_tooth_error, 0, 0, -0.5, 24, 18)
    worst = marked = old_shifted = 0.0
    least_shifted = tau
    pitch = tau / DRIVE.planet
    for j in range(-100, 401):
        angle = j / 40 * tau
        parts = DRIVE.solve(angle)
        c = parts['Carrier'].angle
        require(abs(c - 2 * angle / 7) < 1.0e-12, 'Ratio')
        for i in range(4):
            az = c + i * pi / 2
            local = parts[f'Planet {i}'].angle
            spin = local + c
            worst = max(
                worst,
                abs(remainder(24 * (az - angle) + 18 * (az + pi - spin) - pi, tau)),
                abs(remainder(60 * az - 18 * (az - spin) - pi, tau)),
            )
            old_shifted = max(
                old_shifted,
                abs(remainder(24 * (az - angle) + 18 * (az + pi - spin - pitch) - pi, tau)),
                abs(remainder(60 * az - 18 * (az - spin - pitch) - pi, tau)),
            )
            slot = i * pi / 2
            marked = max(marked, planet_error(angle, c, slot, local))
            shifted = planet_error(angle, c, slot, local + pitch)
            require(abs(shifted - pitch) < 1e-12, ('Accepted a one-tooth slip', shifted))
            least_shifted = min(least_shifted, shifted)
        u = (c / tau) % 1
        if 0.20 < u < 0.40:
            require(abs(parts['Pawl'].xy[0] / DRIVE.module - 64.5) < 1.0e-9, 'Advance while locked')
    require(worst < 1.0e-9 and DRIVE.solve(7 * tau)['Sun'].angle == 7 * tau, worst)
    require(max(old_shifted, marked) < 1e-9 < least_shifted, (old_shifted, marked, least_shifted))
    cycle = [DRIVE.solve(u * 3.5 * tau) for u in (0, 0.27, 0.5, 0.7, 1)]
    for name in ('Follower', 'Blade 0'):
        a, b, c, d, e = [parts[name].xy[0] for parts in cycle]
        require(a < b < c and c > d > e and abs(a - e) < 1.0e-10, name)
    require(abs(cycle[-1]['Index'].angle - tau / 12) < 1.0e-10, 'Missed index')
    ik = mech.TwoLink(0.3, 0.3)
    wrists = [(0.45 * cos(t * pi / 96), 0.45 * sin(t * pi / 96)) for t in range(193)]
    path = ik.track(wrists)
    errors = []
    for (x, y), ((u, v), a, b) in zip(wrists, path):
        require(x * v - y * u > 0, 'Elbow branch')
        errors.append(
            dist((0.3 * cos(a) + 0.3 * cos(a + b), 0.3 * sin(a) + 0.3 * sin(a + b)), (x, y))
        )
    require(
        max(errors) < 1.0e-12 and max(abs(b[1] - a[1]) for a, b in zip(path, path[1:])) < 0.04,
        'R07',
    )
    try:
        ik.solve((0.6, 0))
    except ValueError:
        pass
    else:
        raise AssertionError('Allowed straight joint')
    other = mech.TwoLink(0.3, 0.3, -1).solve(wrists[0])
    reach = 0.6 * cos(0.5 * (other[1] + path[0][1]))
    require(abs(reach - 0.45 - 0.15) < 1.0e-10, 'Missing R07 negative control')
    return dict(
        A05_phase_rad=worst,
        A01_marked_rad=marked,
        A01_old_shifted_rad=old_shifted,
        A01_min_shifted_deg=least_shifted * 360 / tau,
        A06_endpoint_mm=ends * 1000,
        A06_mid_mm=hit.gap * 1000,
        A06_early=early.time,
        A06_lower_mm={k: round(v * 1000, 6) for k, v in bounds.items()},
        R07_max_m=max(errors),
        R07_cross_branch_mm=round((reach - 0.45) * 1000),
    )


def cpu():
    t = perf_counter()
    result = {}
    for test in (camera_test, zenith_test, motion_test, mechanics_test,
                 fourbar_test, cam_test, moving_pair_test):
        result.update(test())
    result['elapsed_s'] = round(perf_counter() - t, 4)
    print('CPU', json.dumps(result), flush=True)


def projection_test(scene):
    import bpy
    from mathutils import Vector
    from bpy_extras.object_utils import world_to_camera_view

    data = bpy.data.cameras.new('M07 probe')
    camera = bpy.data.objects.new('M07 probe', data)
    scene.collection.objects.link(camera)
    camera.location = (1.23, -2.1, 0.75)
    camera.rotation_euler = (1.38, -0.22, 0.36)
    camera.scale = (1.7, 0.9, 1.1)
    data.sensor_width, data.sensor_height = 36.0, 24.0
    r = scene.render
    r.resolution_percentage = 100
    peak = 0.0
    cases = 0
    for w, h, ax, ay in (
        (1920, 1080, 1, 1),
        (1080, 1920, 1, 1),
        (2048, 900, 1, 1.3),
        (1080, 1080, 1.8, 1),
    ):
        r.resolution_x, r.resolution_y = w, h
        r.pixel_aspect_x, r.pixel_aspect_y = ax, ay
        for fit in ('AUTO', 'HORIZONTAL', 'VERTICAL'):
            data.sensor_fit = fit
            for lens, sx, sy in ((36.0, 0.0, 0.0), (58.0, 0.12, -0.08), (24.0, -0.13, 0.14)):
                data.lens, data.shift_x, data.shift_y = lens, sx, sy
                bpy.context.view_layer.update()
                p = cine.Pinhole.from_blender(scene, camera)
                for local in (
                    (0.5, 0.25, -2),
                    (-0.2, -0.07, -1.1),
                    (0.9, -1.0, -7.0),
                    (0.0, 0.0, -3.0),
                    (0.12, 0.05, 2.0),
                ):
                    point = camera.matrix_world.normalized() @ Vector(local)
                    ref = world_to_camera_view(scene, camera, point)
                    x, y, z = p.project(point, camera.matrix_world)
                    peak = max(peak, hypot(x - w * ref.x, y - h * (1 - ref.y)))
                    require(abs(z - ref.z) < 1.0e-5, 'Signed depth')
                    cases += 1
    require(peak < 0.05, ('Projection px', peak))
    r.resolution_x, r.resolution_y = 1920, 1080
    r.pixel_aspect_x, r.pixel_aspect_y = 1, 1
    return cases, peak


def curves(obj):
    ad = obj.animation_data
    bag = ad.action.layers[0].strips[0].channelbag(ad.action_slot)
    require(
        all(k.interpolation == 'LINEAR' for fc in bag.fcurves for k in fc.keyframe_points),
        'Unexpected interpolation',
    )
    return bag.fcurves


def mesh_probe(objects):
    """Native Blender triangle checks between distinct rigid parts, including subframes."""
    from mathutils.bvhtree import BVHTree

    geometry = {}
    for name, obj in objects.items():
        mesh = obj.data
        mesh.calc_loop_triangles()
        geometry[name] = (
            [v.co.copy() for v in mesh.vertices],
            [tuple(tri.vertices) for tri in mesh.loop_triangles],
        )

    def check(matrix):
        trees = {}
        for name, (points, triangles) in geometry.items():
            world = matrix(objects[name])
            trees[name] = BVHTree.FromPolygons(
                [world @ v for v in points], triangles, all_triangles=True
            )
        return [(a, b) for a, b in combinations(trees, 2) if trees[a].overlap(trees[b])]

    return check


def sample_contact_test():
    """Exercise the actual scene helpers under Blender without building either scene."""
    from runpy import run_path

    samples = ROOT.parent / 'samples'
    original = sys.path[:]
    try:
        first = run_path(str(samples / 'firstlight/source/scene.py'))
        key = run_path(str(samples / 'key/source/scene.py'))
    finally:
        sys.path[:] = original
    profile = first['pawl_clearance_profile']()
    release = next(f for f in range(120) if profile[f]['clearance_mm'] > 0)
    opening = next(f for f in range(120) if profile[f]['shutter_mm'] > 1e-10)
    require(release == 46 and opening == 55, (release, opening))
    require(
        abs(profile[46]['clearance_mm'] - 0.8478515625) < 1e-10
        and profile[44]['withdrawal_mm'] < profile[45]['withdrawal_mm'] < profile[46]['withdrawal_mm'],
        profile[46],
    )
    for order, pickup in (('take_first', 104), ('linger', 166)):
        contact = key['contact_clearance_audit'](order)
        require(
            contact['pickup'] == pickup and contact['held_frames'] == 216 - pickup
            and contact['grip_m'] < 1e-12
            and abs(contact['clearance_m'] + 0.000591690220068) < 1e-12
            and abs(contact['nearest_m'] + 0.000574545877103) < 1e-12,
            contact,
        )
    return dict(
        A06_release_frame=release,
        A06_opening_frame=opening,
        A06_F46_mm=profile[46]['clearance_mm'],
        R07_ferrule_mm=1000 * contact['clearance_m'],
        R07_nearest_mm=1000 * contact['nearest_m'],
        R07_grip_m=contact['grip_m'],
    )


def overhead_camera(collection):
    target = (0, 0, 0)
    angles = [pi / 4 + f * pi / 96 for f in FRAMES]
    eyes = [(cos(a), 0, sin(a)) for a in angles]
    worlds = cine.transport_frame_sequence(eyes, [target] * len(eyes))
    keys = [
        cine.Key(f, eye, target, cine.Pinhole(), 1.0, tuple(row[1] for row in world[:3]))
        for f, eye, world in zip(FRAMES, eyes, worlds)
    ]
    return cine.camera(collection, 'Overhead', keys)


def blender():
    import bpy
    from mathutils import Vector

    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('Use a fresh factory background process')
    t = perf_counter()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 24
    cases, peak = projection_test(scene)
    collection = scene.collection
    tracks = [rail(), rail(True)]
    cams = [
        cine.camera(collection, name, keys)
        for name, keys in zip(('Pin to disc', 'Listener'), tracks)
    ]
    scene.camera = cams[0]
    n_curves = 0
    for cam, keys in zip(cams, tracks):
        n_curves += len(curves(cam)) + len(curves(cam.data))
        fcs = {fc.data_path: fc for fc in curves(cam.data)}
        require(set(fcs) == {'lens', 'shift_x', 'shift_y', 'dof.focus_distance'}, 'Camera channels')
        for k in keys:
            require(
                abs(fcs['dof.focus_distance'].evaluate(k.frame) - k.focus) < 1.0e-5, 'Focus key'
            )
    require(n_curves == 22, 'Camera F-Curves')
    overhead = overhead_camera(collection)
    g = grip()
    hand, prop = motion.bake_attachment(collection, 'Clasp', g, FRAMES)
    objects = mech.build_mechanism(collection, DRIVE)
    baked = mech.bake(objects, DRIVE, [(0, 0.0), (48, tau * 3.5)])
    require(all(len(curves(obj)) == 3 for obj in objects.values()), 'Joint curves')
    clouds = scatter()
    kept = set(cine.corridor(tracks[0], clouds, near=NEAR, far=FAR, rect=RECT))
    # Analytic tip counterexample drives a real Blender object between two integer keys.
    tip = bpy.data.objects.new('A06 tip', None)
    collection.objects.link(tip)
    mech.bake({'Sun': tip}, DRIVE, [(0, 0.0), (1, pi / 6)])
    deps = bpy.context.evaluated_depsgraph_get()

    def at(f):
        scene.frame_set(floor(f), subframe=f - floor(f))

    def matrix(obj):
        return obj.evaluated_get(deps).matrix_world.copy()

    def actual_gap(f):
        at(f)
        point = matrix(tip) @ Vector((0.1, 0.0, 0.0))
        return dist(point, (0.1 * cos(pi / 12), 0.1 * sin(pi / 12), 0.0)) - 0.002

    ends = min(actual_gap(0), actual_gap(1))
    hit = mech.sweep(actual_gap, 0.0, 1.0, pi / 60 + 1.0e-6)
    require(ends > 0.020 and hit.status == 'collision' and abs(hit.gap + 0.002) < 1.0e-7, hit)
    before = after = 0
    probe = mesh_probe(objects)
    checked = mesh_hits = 0
    drift = location_error = marked = right_error = 0.0
    for i in range(193):
        f = i / 4
        at(f)
        right = matrix(overhead).to_3x3().col[0]
        right_error = max(right_error, dist(right, (0, 1, 0)))
        if i % 3 == 0:
            contacts = probe(matrix)
            mesh_hits += len(contacts)
            require(not contacts, (f, contacts))
            checked += 1
        cam = cams[0].evaluated_get(deps)
        n, m = intrusions(cam.matrix_world, cine.Pinhole.from_blender(scene, cam), clouds, kept)
        before += n
        after += m
        if g.first <= f <= g.last:
            local = matrix(hand).inverted() @ matrix(prop)
            for anchor in ANCHORS:
                drift = max(drift, dist(local @ Vector(anchor), g.local.point(anchor)))
        # Evaluate actual satellite orbits, not just stored Euler angles.
        master = tau * 3.5 * f / 48
        parts = DRIVE.solve(master)
        for j in range(DRIVE.count):
            name = f'Planet {j}'
            a = parts['Carrier'].angle + j * pi / 2
            r = (DRIVE.sun + DRIVE.planet) * DRIVE.module / 2
            planet = matrix(objects[name])
            location_error = max(
                location_error,
                dist(planet.translation, (r * cos(a), r * sin(a), 0.0)),
            )
            # The transformed local +X axis points to tooth #0, even after full turns.
            carrier = parts['Carrier'].angle
            spin = atan2(planet[1][0], planet[0][0])
            marked = max(marked, planet_error(master, carrier, j * pi / 2, spin - carrier))
        require(
            abs(objects['Sun'].evaluated_get(deps).rotation_euler.z - master) < 1.0e-5,
            'Wrapped shaft',
        )
    require(right_error < 1.0e-6, ('Overhead camera roll', right_error))
    require(
        location_error < 1.0e-6 and marked < 1e-5 and drift < 1.0e-6 and before > 0 and after == 0,
        (location_error, marked, drift, before, after),
    )

    def snapshot(f):
        at(f)
        row = []
        for obj in (*cams, overhead, hand, prop, *objects.values()):
            ev = obj.evaluated_get(deps)
            row.extend(x for r in ev.matrix_world for x in r)
            if obj.type == 'CAMERA':
                d = ev.data
                row.extend((d.lens, d.shift_x, d.shift_y, d.dof.focus_distance))
            elif obj.type == 'MESH':
                row.append(ev.rotation_euler.z)
        return row

    seek = motion.seek_error(snapshot, [i / 2 for i in range(97)])
    require(seek == 0.0, ('Seek drift', seek))
    result = dict(
        version=bpy.app.version_string,
        projection_cases=cases,
        max_px=peak,
        camera_curves=n_curves,
        A04_overhead_right_error=right_error,
        mechanism_parts=len(objects),
        bake_keys=baked,
        M03_max=seek,
        P08_max_m=drift,
        P03_kept=len(kept),
        P03_hits=[before, after],
        A06_endpoint_mm=1000 * ends,
        A06_mid_mm=1000 * hit.gap,
        A05_orbit_m=location_error,
        A01_marked_rad=marked,
        A06_mesh_samples=checked,
        A06_mesh_hits=mesh_hits,
        **sample_contact_test(),
        elapsed_s=round(perf_counter() - t, 4),
    )
    print('BLENDER', json.dumps(result), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--cpu', '--test', action='store_true', help='Standard library CPU checks')
    modes.add_argument(
        '--blender', action='store_true', help='Run via Blender -b -P ... -- --blender'
    )
    opts = parser.parse_args(
        sys.argv[sys.argv.index('--') + 1 :] if '--' in sys.argv else sys.argv[1:]
    )
    cpu()
    if opts.blender:
        blender()
