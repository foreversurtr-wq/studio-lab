#!/usr/bin/env python3
"""CPU preflight for Wave 4-B. Run with --test, no scene or file I/O."""
import argparse
from dataclasses import replace
from math import cos, exp, pi, sin, sqrt, tau

import numpy as np

if __package__:
    from . import choreography as ch
else:
    import choreography as ch


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def reject(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError("Accepted invalid input to %s" % fn.__name__)


def seeks(fn, frames):
    """Compare every field, including phase strings, with the first pass."""
    original = [fn(f) for f in frames]
    require(original[0] != original[-1], "Static seek fixture")
    order = np.arange(len(frames))
    for indices in (order[::-1], np.random.default_rng(410).permutation(order)):
        for i in indices:
            require(fn(frames[i]) == original[i], "Seek drift at frame %r" % frames[i])


def oscillator():
    dt, w, target = 1e-4, 17.3, -.8
    errors = []
    for z in (.25, 1., 1.6):
        x0, v0 = 1.3, -2.4
        x, v = x0, v0

        def rhs(q, u):
            return u, -w*w*(q-target)-2*z*w*u

        worst = 0.
        for i in range(10001):
            if i % 13 == 0 or i == 10000:
                xx, vv = ch.analytical_spring_step(i*dt, x0, v0, target, w, z)
                worst = max(worst, abs(xx-x), abs(vv-v))
            a, b = rhs(x, v)
            c, d = rhs(x+dt*a/2, v+dt*b/2)
            e, g = rhs(x+dt*c/2, v+dt*d/2)
            h, j = rhs(x+dt*e, v+dt*g)
            x += dt*(a+2*c+2*e+h)/6
            v += dt*(b+2*d+2*g+j)/6
        require(worst < 1e-5, "RK4 mismatch at zeta=%g" % z)
        errors.append(worst)
    # Large hyperbolic arguments and almost repeated roots.
    near = [ch.analytical_spring_step(.12, 1., 2., 0., w, z)
            for z in (1-1e-10, 1., 1+1e-10)]
    require(np.max(np.ptp(near, axis=0)) < 1e-8, "Discontinuous critical limit")
    slow, _ = ch.analytical_spring_step(1., 1., 0., 0., 20., 100.)
    require(.90 < slow < .91, "Unstable overdamped slow pole")
    print("RK4 max |x,v| error (ζ=.25,1,1.6)  %.3g  %.3g  %.3g" % tuple(errors))


def mass_and_phases():
    fps = 30.
    p = ch.PartSpec('leaf', .5, -1.6, 1.8)
    peaks, depths, frequencies = [], [], []
    for part in (p, replace(p, mass_kg=4.5)):
        schedule = ch.stagger_cascade([part], 1.8, fps=fps)

        def state(f):
            return ch.evaluate_cascade(schedule, f, fps)['leaf']

        samples = [state(f) for f in np.linspace(-1., 55., 2801)]
        phases = list(dict.fromkeys(s.phase for s in samples))
        require(phases == ['idle', 'anticipation', 'drive', 'overshoot', 'settle', 'locked'],
                "Wrong phase order or missing phase")
        require(state(54.) == (p.travel, 0., 0., 'locked'), "Lock did not hold")
        peaks.append(max(abs(s.accel) for s in samples)*fps**2)
        depths.append(max(s.pos for s in samples))
        frequencies.append(part.omega_n/tau)
        for f in (2.71, 15.23, 29.32, 45.61, 50.89):
            h = .0005
            left, mid, right = state(f-h), state(f), state(f+h)
            require(abs((right.pos-left.pos)/(2*h)-mid.vel) < 1e-7, "Bad per-frame velocity")
            require(abs((right.vel-left.vel)/(2*h)-mid.accel) < 1e-7, "Bad per-frame acceleration")
            double = ch.evaluate_cascade(schedule, 2*f, 2*fps)['leaf']
            require(double == (mid.pos, mid.vel/2, mid.accel/4, mid.phase), "Time base drift")
    require(peaks[0] > peaks[1] and depths[0] < depths[1], "Mass response reversed")
    require(abs(frequencies[0]/frequencies[1]-3) < 1e-12, "Expected inverse square root")
    # A short fade after a large excursion must not dominate the heavy stroke.
    for duration, overshoot, masses in ((.5, .35, (4., 10.)), (1., .06, (256., 1024.))):
        maxima = []
        for mass in masses:
            rib = replace(p, mass_kg=mass, open_duration_s=duration, overshoot_frac=overshoot)
            slot, = ch.stagger_cascade([rib], duration)
            maxima.append(max(abs(slot.sample(f, fps).accel)
                              for f in np.linspace(0., fps*duration, 1001)))
        require(maxima[0] > maxima[1], "Fade acceleration reversed the mass cue")
    print("Light/heavy peak acceleration %.4f / %.4f, natural Hz %.4f / %.4f" %
          tuple(peaks+frequencies))


def cadences():
    parts = [ch.PartSpec(str(i), 1+i*.2, (-1.)**i, 1., clearance_group=i % 2,
                         min_lead_s=.34) for i in range(9)]
    frames = np.linspace(-1., 126., 121)
    cv = {}
    for name in ('uniform', 'golden', 'accelerating', 'wave', 'breath'):
        schedule = ch.stagger_cascade(parts, 5., cadence=name)
        require(len(schedule) == len(parts), "Missing intervals")
        for i, s in enumerate(schedule):
            require(0 <= s.start_s < s.end_s <= 5. and abs(s.end_s-s.start_s-1) < 1e-12,
                    "Stroke clipped")
            if i >= 2:
                require(s.start_s-schedule[i-2].start_s >= .34-1e-12,
                        "Interleaved group lost its head start")
        gaps = np.diff([s.start_s for s in schedule])
        require(gaps.min() > 0, "Lost onset order")
        cv[name] = gaps.std()/gaps.mean()
        seeks(lambda f: ch.evaluate_cascade(schedule, f), frames)
    require(cv['uniform'] < 1e-12 and min(v for k, v in cv.items() if k != 'uniform') > .1,
            "Cadence collapsed to CAD timing")
    # A greedy forward placement would miss the deadline of the final pair.
    a = replace(parts[0], clearance_group=None, min_lead_s=0.)
    b = replace(parts[1], min_lead_s=.85)
    c = replace(b, name='last')
    tight = ch.stagger_cascade([a, b, c], 2., cadence='uniform')
    require(tight[2].start_s-tight[1].start_s >= .85 and tight[2].end_s <= 2.,
            "Feasible clearance missed")
    reject(ch.stagger_cascade, [a, b, c], 1.84)
    print("Inter-onset CV  " + "  ".join("%s %.4f" % item for item in cv.items()))


def follow():
    # Exact independent unit step, plus steady ramp lag 2ζ/ω. Long history
    # makes the finite-window correction smaller than the error budgets.
    w, z, fps = 18., .32, 24.
    wd = w*sqrt(1-z*z)

    def response(key, f):
        return ch.hybrid_keyframe_dynamics(key, f, fps, omega_n=w, zeta=z, history_s=3.5)

    worst, peak = 0., 0.
    for f in (-1., 0., .21, 1., 3., 4.37, 5., 7.82, 9., 13., 24.):
        t = max(0., f/fps)
        expected = 1-exp(-w*z*t)*(cos(wd*t)+w*z/wd*sin(wd*t))
        actual = response(lambda x: float(x >= 0.), f)
        worst = max(worst, abs(actual-expected))
        peak = max(peak, actual)
    lag = 2.-response(lambda f: f/fps, 48.)
    require(worst < 1e-7 and peak > 1.3, "Step inertia or overshoot missing")
    require(abs(lag-2*z/w) < 1e-7, "Wrong steady ramp lag")
    for damping in (.4, 1., 2.):
        dc = ch.hybrid_keyframe_dynamics(lambda f: 3.7, 11.41, zeta=damping, history_s=.024)
        require(abs(dc-3.7) < 1e-12, "Truncated window changed DC gain")
    # This exact grid knot rounds up on multiplication by 11.
    knot = 25/11
    result = ch.hybrid_keyframe_dynamics(lambda f: f, knot, omega_n=64.)
    require(abs(result-(knot-2*z*fps/64.)) < 1e-7, "Zero-width convolution segment")
    # Auto-sized default history_s preserves accurate low-damping overshoot without truncation.
    for low_z in (.1, .05):
        phys_peak = 1. + exp(-pi * low_z / sqrt(1. - low_z * low_z))
        t_peak = pi / (w * sqrt(1. - low_z * low_z))
        actual_peak = ch.hybrid_keyframe_dynamics(lambda x: float(x >= 0.), t_peak * fps, fps,
                                                  omega_n=w, zeta=low_z)
        require(abs(actual_peak - phys_peak) < 5e-3, (low_z, actual_peak, phys_peak))
    print("Step error %.3g, peak %.4f, ramp lag %.6f s" % (worst, peak, lag))


def seams():
    def key(f):
        return .025*f+sin(.12*f)

    worst = 0.
    for a, b, history in ((40., 56., 1.2), (40.13, 56.043, 1.2), (40., 56.1, .001)):
        def blended(f):
            return ch.hybrid_keyframe_dynamics(key, f, mode='c1_blend', history_s=history,
                                               blend_window_frames=(a, b))

        def dynamic(f):
            return ch.hybrid_keyframe_dynamics(key, f, history_s=history)

        h = .0001
        for f, source in ((a, key), (b, dynamic)):
            require(blended(f) == source(f), "C0 endpoint mismatch")
            left = (blended(f)-blended(f-h))/h
            right = (blended(f+h)-blended(f))/h
            worst = max(worst, abs(right-left))
        # Bézier midpoint of the unique Hermite cubic, using independent tangents.
        va = .025+.12*cos(.12*a)
        vb = (dynamic(b+h)-dynamic(b-h))/(2*h)
        mid = .5*(key(a)+dynamic(b))+(b-a)*(va-vb)/8
        require(abs(blended((a+b)/2)-mid) < 1e-6, "Transition is not the requested cubic")
    require(worst < 1e-3, "Velocity kink at a handoff")
    print("C1 max seam velocity jump %.3g /frame" % worst)


def impacts():
    lock, fps, w, z, restitution = 20., 24., 18., .32, .35
    peak, penetration, tail = 0., 0., 0.
    for sign in (-1., 1.):
        limit = 2.+sign  # Negative travel also ends at a positive coordinate.

        def gap(f):
            x = ch.hybrid_keyframe_dynamics(lambda t: 2.+sign*t/lock, f, fps, mode='lock_impact',
                                            lock_frame=lock, lock_limit=limit, restitution=restitution,
                                            omega_n=w, zeta=z)
            return sign*(limit-x)

        gaps = np.array([gap(f) for f in np.linspace(-1., 95., 1921)])
        penetration = max(penetration, -gaps.min())
        require(gap(lock) == 0 and penetration == 0., "Stop penetration")
        require(abs(gap(lock+1e-5)*lock/1e-5-restitution) < 1e-5, "Wrong rebound velocity")
        period = pi*fps/(w*sqrt(1-z*z))
        first = gap(lock+period*.5)
        second = gap(lock+period*1.5)
        require(first > .005 and 0 < second < first and
                abs(second/first-restitution*exp(-z*w*period/fps)) < 1e-10,
                "Missing damped secondary contact")
        peak = max(peak, first)
        tail = max(tail, gaps[-200:].max())
    require(tail < 1e-3, "Latch still moving")
    # Offset shot timeline (e.g. F1001..F1080) must infer lock side from pre-lock approach, not F0.
    shift_lock = 1040.
    shift_fn = lambda t: 5.0 if t < 1000. else (t - 1000.) / 40.
    for f in (1020., 1040., 1045., 1080.):
        val = ch.hybrid_keyframe_dynamics(shift_fn, f, fps, mode='lock_impact',
                                          lock_frame=shift_lock, lock_limit=1.0,
                                          restitution=restitution, omega_n=w, zeta=z)
        require(val <= 1.0 + 1e-12, (f, val))
    require(ch.hybrid_keyframe_dynamics(shift_fn, shift_lock + period * .5, fps, mode='lock_impact',
                                        lock_frame=shift_lock, lock_limit=1.0,
                                        restitution=restitution, omega_n=w, zeta=z) < 0.995,
            "Missing rebound on shifted timeline")
    print("Lock penetration %.1f, half-cycle gap %.5f, tail %.3g" % (penetration, peak, tail))


def hybrid_seeks():
    frames = np.unique(np.r_[np.linspace(-.5, 89.75, 117), 40., 56., 60.])
    for mode in ('spring_follow', 'c1_blend', 'lock_impact'):
        def run(f):
            return ch.hybrid_keyframe_dynamics(lambda t: .02*t, f, mode=mode,
                                               lock_frame=60., lock_limit=1.2)
        seeks(run, frames)
    print("Forward/reverse/shuffled drift 0.0 (5 cadences, 3 hybrid modes)")


def validation():
    p = ch.PartSpec('panel', 1., 1., 1.)
    for field, value in (('name', '  '), ('mass_kg', 0), ('mass_kg', True),
                         ('travel', float('inf')), ('travel', 0), ('open_duration_s', -1),
                         ('anticipation_frac', -1), ('overshoot_frac', 1), ('settle_hz', 0),
                         ('damping_ratio', 0), ('clearance_group', []), ('min_lead_s', -.1)):
        reject(replace, p, **{field: value})
    for args in (dict(overlap=-.1), dict(overlap=1.), dict(fps=0), dict(cadence='flat')):
        reject(ch.stagger_cascade, [p], 1., **args)
    for parts, total in (([], 1.), ([p, p], 2.), ([p], .99), ([p], float('nan'))):
        reject(ch.stagger_cascade, parts, total)
    reject(ch.evaluate_cascade, (), float('nan'))
    reject(ch.analytical_spring_step, -.1, 0., 0., 1., 1., 1.)
    reject(ch.analytical_spring_step, .1, 0., 0., 1., 0., 1.)
    reject(ch.analytical_spring_step, .1, 0., 0., 1., 1., -1.)
    for args in (dict(mode='no'), dict(zeta=0), dict(omega_n=-1), dict(history_s=0),
                 dict(mode='c1_blend', blend_window_frames=(2., 2.)),
                 dict(mode='lock_impact', lock_frame=1.), dict(restitution=1.1),
                 dict(fps=float('inf'))):
        reject(ch.hybrid_keyframe_dynamics, lambda f: f, 0., **args)
    reject(ch.hybrid_keyframe_dynamics, lambda f: float('nan'), 4.)
    reject(ch.pavilion_unfold_study, 1)


def test():
    oscillator()
    mass_and_phases()
    cadences()
    follow()
    seams()
    impacts()
    hybrid_seeks()
    validation()
    study = ch.pavilion_unfold_study()
    require(study['onset_cv'] > study['cad_onset_cv']+.1 and
            study['peak_mean_velocity'] > 2*study['cad_peak_mean_velocity'] and
            study['mass_frequency_corr'] < -.8 and study['clearance_margin_s'] >= 0 and
            study['lock_penetration'] == study['seek_drift'] == 0., "Pavilion preflight")
    print("Pavilion  " + "  ".join("%s %.6g" % item for item in study.items()))
    print("PASS  CPU only, zero skips")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true', required=True)
    parser.parse_args()
    test()
