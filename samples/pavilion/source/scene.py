"""Pavilion Unfold. Absolute-frame mechanics in metres and radians, Z up."""
import argparse
from functools import lru_cache
import json
from math import ceil, cos, dist, pi, radians, sin, tau
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORK = Path(os.environ.get('PAVILION_WORK', ROOT / '.work/pavilion')).resolve()
sys.path.insert(0, str(ROOT / 'collections'))

import numpy as np
from animation.choreography import (PartSpec, evaluate_cascade, hybrid_keyframe_dynamics,
                                    stagger_cascade)
from animation.motion import seek_error
from art import nature
from camera import moves
from post import color_audit, shot_audit

CAD, CINEMA = MODES = ('CAD_Uniform', 'Cinema_Choreo')
FRAMES, FPS, RES = 144, 24, (1280, 720)
SMOKE = (0, 48, 96, 143)
SPAN = range(FRAMES)
N, STROKE, LAST = 12, 32, 131
HINGE_R = 3.15
# Binary-exact stops, including when keyed as Blender single precision.
PIN_BASE, THROW, APPROACH = 5.0, .375, 5
STOP = PIN_BASE + THROW
PIN_R, POST_R = 1.064, 1.055
SHAFT, CUFF = .073, .088
LOOK = 'AgX - Medium High Contrast'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def azimuth(i):
    # Four stations per tier. Offset the next tier by one tooth.
    return radians(-155 + 90*(i % 4) + 30*(i//4))


def radial(r, theta, z):
    return r*cos(theta), r*sin(theta), z


def post_angle(i):
    # Centre each lantern post between the two sliding shanks above it.
    return radians(10) + tau*i/N


def hinge_z(tier):
    return 1.92 - .12*tier


@lru_cache(None)
def schedule(mode):
    require(mode in MODES, mode)
    parts = [PartSpec(f'Petal {i+1:02d}', .6 * 10**(i/11), radians(69+14*(i//4)),
                      STROKE/FPS, anticipation_frac=.031, overshoot_frac=.064,
                      settle_hz=3.4, damping_ratio=.29, clearance_group='crown',
                      min_lead_s=3/FPS) for i in range(N)]
    if mode == CAD:
        return stagger_cascade(parts, LAST/FPS, cadence="uniform", overlap=1-9/STROKE, fps=FPS)
    return stagger_cascade(parts, LAST/FPS, cadence="golden", overlap=.72, fps=FPS)


def events(mode):
    """One source for pin strokes, foley and telemetry. Seat at the first settled frame."""
    return [dict(index=i, name=s.part.name, mass_kg=s.part.mass_kg, azimuth=azimuth(i),
                 start_frame=s.start_s*FPS, lock_frame=ceil(s.end_s*FPS-1e-9),
                 impact_mps=THROW*FPS/APPROACH*(2 if mode == CINEMA else 1))
            for i, s in enumerate(schedule(mode))]


def pin(mode, lock, f):
    def key(t):
        u = min(1., max(0., 1 + (t-lock)/APPROACH))
        return PIN_BASE + THROW*(u*u if mode == CINEMA else u)
    if mode == CAD:
        return key(f)
    return hybrid_keyframe_dynamics(key, f, FPS, mode="lock_impact", lock_frame=lock,
                                    lock_limit=STOP, restitution=.30, omega_n=23., zeta=.27)


def angles(mode, f):
    slots = schedule(mode)
    if mode == CAD:
        # Even a PartSpec with zero anticipation would still ease in and out.
        return tuple(s.part.travel*min(1., max(0., (f-s.start_s*FPS)/STROKE)) for s in slots)
    states = evaluate_cascade(slots, f, FPS)
    return tuple(states[s.part.name].pos for s in slots)


def camera(mode, f):
    """Linear survey arc vs an eased azimuth and independently rising boom."""
    t = f/(FRAMES-1)
    if mode == CAD:
        return radial(18., radians(-122+64*t), 7.4), (0., 0., 3.4), 34., 0.
    u = moves.ease_in_out(t)
    lift = moves.ease_in_out(u)
    eye = radial(15.8+1.1*u, radians(-163+151*u), .95+12.65*lift)
    return eye, (0., 0., 3.74-1.45*lift), 33.8-2.8*u, 0.


def pose(mode, f):
    eye, aim, lens, roll = camera(mode, f)
    return (*angles(mode, f), *(pin(mode, e['lock_frame'], f) for e in events(mode)),
            *eye, *aim, lens, roll)


def check_sidecar():
    doc = json.loads((HERE.parent/'sidecar.json').read_text(encoding='utf8'))
    color_audit.validate_shot_sidecar(doc)
    target = dict(codec_name='h264', profile='High', level=41, crf=16, pix_fmt='yuv420p',
                  **shot_audit.DISPLAY_TAGS)
    require(doc['shot'] == 'pavilion' and doc['frame_range'] == [0, FRAMES]
            and doc['frame'] == FRAMES-1 and doc['fps'] == FPS and tuple(doc['resolution']) == RES
            and doc['display'] == 'sRGB' and LOOK in doc['view']
            and all(doc['viewing_target'][k] == v for k, v in target.items()), 'P05 mismatch')
    return doc


def test_mode(mode):
    slots = schedule(mode)
    locks = [e['lock_frame'] for e in events(mode)]
    gaps = np.diff([s.start_s for s in slots])
    margin = min(gap-max(a.part.min_lead_s, b.part.min_lead_s)
                 for gap, a, b in zip(gaps, slots, slots[1:]))
    cv = float(gaps.std()/gaps.mean())
    mass = [s.part.mass_kg for s in slots]
    hz = [s.part.omega_n/tau for s in slots]
    corr = float(np.corrcoef(mass, hz)[0, 1])
    require(margin > 0 and len(set(locks)) == N and locks[-1] == LAST, (mode, margin, locks))
    require(abs(mass[0]-.6) < 1e-12 and mass[-1] == 6. and corr < -.89
            and np.ptp(np.array(hz)*np.sqrt(mass)) < 1e-12, 'Mass coupling')
    drift = seek_error(lambda f: pose(mode, f), SPAN)
    require(drift == 0., (mode, drift))
    ratios, penetration = [], 0.
    for i, (s, lock) in enumerate(zip(slots, locks)):
        # Measure the same trajectory we bake, on 128 equal active-stroke intervals.
        a = np.array([angles(mode, f)[i] for f in np.linspace(s.start_s*FPS, s.end_s*FPS, 129)])
        speed = np.abs(np.diff(a))
        ratios.append(speed.max()/speed.mean())
        require(abs(a[0]) < 1e-12 and abs(a[-1]-s.part.travel) < 1e-12, (mode, i))
        require(a.min() >= -.04*s.part.travel and a.max() <= 1.07*s.part.travel, 'Hinge envelope')
        samples = [pin(mode, lock, t) for t in np.arange(0, FRAMES, 1/8)]
        penetration = max(penetration, max(samples)-STOP)
        require(min(samples) == PIN_BASE and samples.index(STOP) == 8*lock, (mode, i, lock))
        v = (STOP-pin(mode, lock, lock-1e-5))*FPS*1e5
        require(abs(v-events(mode)[i]['impact_mps']) < 1e-4, 'Foley velocity')
        if mode == CINEMA:
            require(a.min() < -.02 and a.max() > s.part.travel*1.05
                    and pin(mode, lock, lock+1) < STOP-.01, 'Missing anticipation or recoil')
        else:
            require(np.ptp(np.diff(a)) < 1e-12, 'CAD easing')
    require(penetration == 0., (mode, penetration))
    contrast = float(np.mean(ratios))
    z = [camera(mode, f)[0][2] for f in SPAN]
    if mode == CINEMA:
        require(cv > .28 and min(ratios) > 2.5 and np.ptp(np.diff(locks)) >= 6
                and z[-1]-z[0] > 12 and min(np.diff(z)) > 0, (mode, cv, contrast, z[-1]))
    else:
        eyes = np.array([camera(mode, f)[0] for f in SPAN])
        require(cv < 1e-12 and max(ratios) < 1.0000001 and locks == list(range(32, 132, 9))
                and np.ptp(np.linalg.norm(np.diff(eyes, axis=0), axis=1)) < 1e-12,
                (mode, cv, contrast, locks))
    return dict(seek_drift=drift, lock_penetration=penetration, onset_cv=cv,
                peak_mean_velocity=contrast, mass_frequency_corr=corr if mode == CINEMA else None,
                clearance_margin_s=float(margin), lock_frames=locks,
                camera_rise_m=z[-1]-z[0])


def test():
    check_sidecar()
    gap = clearance()
    shaft_gap = min(dist(radial(PIN_R, azimuth(i), 0.), radial(POST_R, post_angle(j), 0.))
                    for i in range(N) for j in range(N)) - SHAFT - CUFF
    require(shaft_gap > .10, ('Pin near lantern post', shaft_gap))
    return {mode: dict(test_mode(mode), sector_margin_m=gap, pin_post_gap_m=shaft_gap,
                       min_border_px=framing(mode))
            for mode in MODES}


class Mesh:
    """Sweep closed sections. Keep metalwork and stone in the same local hinge space."""
    def __init__(self):
        self.verts, self.faces, self.materials = [], [], []

    def sweep(self, mat, rows, closed=False):
        first, width = len(self.verts), len(rows[0])
        last = first + (len(rows)-1)*width
        for row in rows:
            self.verts.extend(row)
        count = len(self.faces)
        for k in range(first, last + int(closed), width):
            m = first if k == last else k+width
            for i in range(width):
                j = (i+1) % width
                self.faces.append((k+i, k+j, m+j, m+i))
        if not closed:
            self.faces.extend((tuple(reversed(range(first, first+width))), tuple(range(last, last+width))))
        self.materials.extend([mat]*(len(self.faces)-count))

    def lathe(self, mat, profile, sides=64, closed=False):
        self.sweep(mat, [[radial(r, tau*i/sides, z) for i in range(sides)]
                         for r, z in profile], closed)

    def band(self, mat, r, z, w, h, sides=96):
        self.lathe(mat, [(r-w, z-h), (r+w, z-h), (r+w, z+h), (r-w, z+h)], sides, True)

    def tube(self, mat, path, radius, sides=8):
        p = np.array(path, float)
        tangent = np.gradient(p, axis=0)
        tangent /= np.linalg.norm(tangent, axis=1)[:, None]
        # All rails here run either along a leaf or across its axle.
        ref = (1, 0, 0) if abs(tangent[0, 1]) > .95 else (0, 1, 0)
        u = np.cross(tangent, ref)
        u /= np.linalg.norm(u, axis=1)[:, None]
        v = np.cross(tangent, u)
        a = np.arange(sides)[None, :, None]*(tau/sides)
        self.sweep(mat, (p[:, None] + radius*(u[:, None]*np.cos(a)+v[:, None]*np.sin(a))).tolist())

    def bake(self, name, mats):
        import bpy
        data = bpy.data.meshes.new(name)
        data.from_pydata(self.verts, [], self.faces)
        keys = list(dict.fromkeys(self.materials))
        for key in keys:
            data.materials.append(mats[key])
        data.polygons.foreach_set('material_index', [keys.index(k) for k in self.materials])
        data.polygons.foreach_set('use_smooth', [True]*len(self.faces))
        data.update()
        data.set_sharp_from_angle(angle=radians(36))
        return data


@lru_cache(None)
def petal(tier):
    """Two-sided fluted shell. The brass outline continues onto the exposed reverse."""
    mesh = Mesh()

    def surface(t, v, face):
        r = HINGE_R+.68*sin(pi*t)-1.40*t*t
        width = r*.229*(.52+.48*sin(pi*t)**.55)*(1-.86*t**7)
        flute = (.13*(1-v*v)+.027*cos(3*pi*v))*sin(pi*t)
        return (r-HINGE_R+flute+face*.057, v*width, t*(4.4-.39*tier))

    ts = np.linspace(0., 1., 49)
    vs = np.linspace(-1., 1., 21)
    mesh.sweep('bronze', [[surface(t, v, side) for side in (1, -1) for v in vs[::side]]
                          for t in ts])
    for sign in (-1, 1):
        # Gilded bevel, inner fillet, paired veins and the dark load-bearing spine.
        for v in (-.96, .96, -.78, .78):
            mesh.tube('gold', [surface(t, v, sign) for t in ts],
                      .031 if abs(v) > .9 else .011)
        mesh.tube('gold' if tier == 0 else 'stone', [surface(t, 0., sign) for t in ts], .064)
        for hand in (-1, 1):
            for start in (.09, .28, .47, .66):
                mesh.tube('gold', [surface(start+.23*u, hand*.78*sin(u*pi/2), sign)
                                   for u in np.linspace(0., 1., 15)], .014)
    mesh.tube('stone', [(0, -.49, 0), (0, .49, 0)], .155, 24)
    for hand in (-1, 1):
        mesh.tube('gold', [(0, hand*.35, 0), (0, hand*.46, 0)], .179, 24)
    return mesh


def clearance():
    """A disjoint 30° sector for every leaf, including rails and caps.

    For each vertex, bound x cos(a) + z sin(a) over the full hinge sweep.
    A linear half-space also bounds every face between the vertices.
    """
    gap = float('inf')
    for tier in range(3):
        x, y, z = np.asarray(petal(tier).verts).T
        travel = schedule(CINEMA)[4*tier].part.travel
        lo, hi = -.04*travel, 1.07*travel
        r = np.minimum(x*cos(lo)+z*sin(lo), x*cos(hi)+z*sin(hi))
        argmin = (np.arctan2(z, x)+pi-lo) % tau + lo
        r = HINGE_R + np.where(argmin <= hi, -np.hypot(x, z), r)
        gap = min(gap, float((r*sin(pi/N)-np.abs(y)*cos(pi/N)).min()))
        require(r.min() > 1.31, 'Leaf too close to the crown')
    require(gap > .01, ('Sector clearance', gap))
    return gap


def palette():
    import bpy

    def metalwork(name, a, b, metal, rough, scale):
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = (*a, 1.)
        tree = mat.node_tree
        link = tree.links.new
        p = tree.nodes['Principled BSDF']
        p.inputs['Metallic'].default_value = metal
        p.inputs['Roughness'].default_value = rough
        coord = tree.nodes.new('ShaderNodeTexCoord')
        coord.location = (-980, 60)

        def noise(freq, y):
            n = tree.nodes.new('ShaderNodeTexNoise')
            n.location = (-730, y)
            n.inputs['Scale'].default_value = freq
            n.inputs['Detail'].default_value = 5.
            n.inputs['Roughness'].default_value = .69
            link(coord.outputs['Object'], n.inputs['Vector'])
            return n.outputs['Fac']

        ramp = tree.nodes.new('ShaderNodeValToRGB')
        ramp.location = (-440, 300)
        for e, x, rgb in zip(ramp.color_ramp.elements, (.43, .59), (a, b)):
            e.position, e.color = x, (*rgb, 1.)
        link(noise(scale, 320), ramp.inputs[0])
        link(ramp.outputs[0], p.inputs['Base Color'])
        bump = tree.nodes.new('ShaderNodeBump')
        bump.location = (-400, -100)
        bump.inputs['Strength'].default_value = .26
        bump.inputs['Distance'].default_value = .004 if metal else .012
        link(noise(74., -110), bump.inputs['Height'])
        link(bump.outputs[0], p.inputs['Normal'])
        return mat

    mats = dict(bronze=metalwork('Verdigris / worn bronze', (.34, .135, .045), (.034, .22, .19),
                               .77, .34, 2.2),
                gold=metalwork('Fire gilt brass', (.52, .218, .046), (.98, .62, .19), .91, .24, 5.),
                stone=metalwork('Inkstone / basalt', (.014, .021, .031), (.087, .113, .13), 0., .39, 1.8),
                floor=metalwork('Polished slate', (.022, .036, .054), (.083, .113, .135), .18, .27, .48))
    for name, power in (('silk', 5.8), ('ember', 2.2)):
        mat = mats[name] = bpy.data.materials.new(name)
        p = mat.node_tree.nodes['Principled BSDF']
        p.inputs['Base Color'].default_value = (.82, .31, .06, 1.)
        p.inputs['Emission Color'].default_value = (1., .37, .065, 1.)
        p.inputs['Emission Strength'].default_value = power
        # Dedicated lamps carry the lighting. Avoid sampling hundreds of tiny accents.
        mat.cycles.emission_sampling = 'NONE'
    return mats


def link(col, name, data, loc=(0., 0., 0.), theta=0.):
    import bpy
    obj = bpy.data.objects.new(name, data)
    col.objects.link(obj)
    obj.location, obj.rotation_euler.z = loc, theta
    return obj


def sanctum():
    m = Mesh()
    # Terraced basalt drum, rebated bronze courses and an engraved astronomical dial.
    m.lathe('floor', [(39., -.4), (39., 0.)], 128)
    for i in range(4):
        r, z = 4.86-.47*i, i*.285
        m.lathe('stone', [(r-.08, z), (r, z+.05), (r, z+.23), (r-.05, z+.285)], 96)
        m.band('gold' if i == 3 else 'bronze', r, z+.185, .012, .023)
    for r in (5.35, 5.48, 7.93, 8.16, 11.8):
        m.band('bronze', r, .002, .035, .004, 192)
    m.lathe('stone', [(2.95, 1.14), (2.95, 1.38), (2.81, 1.49), (2.81, 1.65),
                      (1.55, 1.65), (1.28, 2.14), (1.22, 2.24)])
    m.band('gold', 2.95, 1.3, .03, .035)
    m.band('ember', 2.81, 1.55, .012, .018)
    for i in range(96):
        a = tau*i/96
        m.tube('gold', [radial(r, a, .009) for r in (5.58, 6.12 if i % 4 == 0 else 5.8)], .018)
        m.tube('bronze', [radial(2.946, a, z) for z in (1.15, 1.27)], .046)
    # Claw brackets reach the hinge shafts at their three levels.
    for i in range(N):
        a = azimuth(i)
        m.tube('bronze', [radial(2.7, a, 1.25), radial(HINGE_R, a, hinge_z(i//4))], .172, 12)
    # Lantern, flared cornices and crown. The brass pin heads meet the underside at STOP.
    m.lathe('gold', [(1.26, 2.24), (1.3, 2.29), (1.3, 2.36), (.83, 2.48)])
    m.lathe('silk', [(.63, 2.48), (.81, 2.83), (.85, 3.54), (.81, 4.27), (.63, 4.64)], 24)
    for i in range(24):
        a = tau*i/24
        m.tube('gold', [radial(r, a, z) for r, z in ((.67, 2.45), (.84, 2.83), (.88, 3.54),
                                                      (.84, 4.27), (.67, 4.65))], .019)
    for i in range(N):
        a = post_angle(i)
        m.tube('stone', [radial(POST_R, a, z) for z in (2.32, 4.69)], .062, 12)
        for z in (2.56, 4.45):
            m.tube('gold', [radial(POST_R, a, h) for h in (z-.065, z+.065)], CUFF, 12)
    for z in (2.85, 4.25):
        m.band('gold', .86, z, .042, .029)
    m.lathe('bronze', [(.8, 4.57), (1.27, 4.64), (1.27, 4.8), (.62, 4.91),
                       (.58, 5.45), (1.24, 5.52), (1.29, 5.61), (.85, 5.76),
                       (.52, 6.04), (.93, 6.12), (.95, 6.18), (.44, 6.38), (.18, 6.78)])
    m.band('gold', .96, STOP+.047, .29, .047)
    for r, z in ((1.27, 4.72), (1.29, 5.6), (.95, 6.16), (.185, 6.76)):
        m.band('gold', r, z, .029, .033)
    m.lathe('gold', [(.13, 6.76), (.24, 6.94), (.22, 7.08), (.124, 7.19), (.012, 7.54)], 16)
    return m


def court(col, mats):
    """An open colonnade beyond the camera rail. Pools of amber give orbit parallax."""
    from mathutils import Vector
    import bpy
    link(col, 'Celestial dial / sanctum', sanctum().bake('Sanctum', mats))
    pier = Mesh()
    pier.lathe('stone', [(.86, 0.), (.86, .46), (.72, .58), (.72, 1.27), (.52, 1.49),
                         (.48, 10.6), (.65, 10.9), (.65, 11.28), (1.13, 11.55), (1.13, 12.)], 24)
    for r, z in ((.73, 1.15), (.51, 1.72), (.49, 10.36), (.66, 11.2)):
        pier.band('bronze', r, z, .04, .06, 24)
    pier_data = pier.bake('Gallery pier', mats)
    votive = Mesh()
    votive.lathe('bronze', [(.47, 0.), (.47, .17), (.26, .27), (.22, .91), (.46, 1.16), (.44, 1.26)], 8)
    votive.lathe('ember', [(.29, 1.26), (.29, 1.83)], 8)
    votive.lathe('gold', [(.48, 1.83), (.48, 1.87), (.16, 2.04), (.02, 2.21)], 8)
    votive_data = votive.bake('Offering lamp', mats)
    for i in range(36):
        a = tau*i/36
        link(col, 'Pier', pier_data, radial(23., a, 0.), a)
        link(col, 'Lamp', votive_data, radial(21.4, a, 0.), a)
    wall = Mesh()
    wall.band('stone', 23., 12., 1.4, .33)
    wall.band('bronze', 23., 11.71, 1.45, .047)
    wall.band('stone', 33., 9., .6, 9.)
    link(col, 'Far cloister', wall.bake('Outer shell', mats))

    def light(name, pos, rgb, watts, size, aim=None):
        data = bpy.data.lights.new(name, 'AREA' if aim else 'POINT')
        data.energy, data.color = watts, rgb
        lamp = link(col, name, data, pos)
        if aim:
            data.shape, data.size = 'DISK', size
            lamp.rotation_euler = (Vector(aim)-Vector(pos)).to_track_quat('-Z', 'Y').to_euler()
        else:
            data.shadow_soft_size = size

    light('Cool clerestory', (-6, -6, 12), (.61, .8, 1.), 3200, 7., (0, 0, 2.))
    light('Bronze rim', (4, 7, 10), (1., .62, .28), 4600, 5., (0, 0, 3.5))
    light('Pearl return', (10, -4, 7), (.53, .8, 1.), 1900, 6., (0, 0, 3.))
    light('Upper court', (0, 0, 18), (.43, .61, 1.), 8500, 17., (0, 0, 0))
    for i in range(4):
        light('Lamp spill', radial(1.23, tau*(i+.5)/4, 3.5), (1., .32, .065), 92, .48)


def framing(mode):
    """Minimum border around the moving mesh and spire, in pixels at delivery size."""
    leaves = [np.array(petal(t).verts).T for t in range(3)]
    border = float('inf')
    for f in SPAN:
        key = moves.camera_key(lambda t: camera(mode, t), f, RES)
        right, up, back, _ = zip(*key.world[:3])
        fx, fy, cx, cy = key.optics.intrinsics()
        for i, angle in enumerate(angles(mode, f)):
            theta, tier = azimuth(i), i//4
            x, y, z = leaves[tier]
            r = HINGE_R+x*cos(angle)+z*sin(angle)
            dx = r*cos(theta)-y*sin(theta)-key.eye[0]
            dy = r*sin(theta)+y*cos(theta)-key.eye[1]
            dz = hinge_z(tier)+z*cos(angle)-x*sin(angle)-key.eye[2]

            def dot(axis):
                return dx*axis[0]+dy*axis[1]+dz*axis[2]

            d = -dot(back)
            require(d.min() > 0., 'Camera crossed rig')
            border = min(border, cx-fx*np.max(abs(dot(right)/d)), cy-fy*np.max(abs(dot(up)/d)))
        border = min(border, key.optics.project((0, 0, 7.54), key.world)[1])
    require(border > 12., (mode, 'Clipped dome', border))
    return float(border)


def rig(mode):
    """Curves used on both the contact sheet and the frame-by-frame conform."""
    travel = np.array([s.part.travel for s in schedule(mode)])
    return dict(mean_open=[float(np.mean(angles(mode, f)/travel)) for f in SPAN],
                camera_z=[camera(mode, f)[0][2] for f in SPAN])


def curves(owner):
    ad = owner.animation_data
    return ad.action.layers[0].strips[0].channelbag(ad.action_slot).fcurves


def build():
    import bpy
    require(bpy.app.background and not bpy.data.filepath, 'Use a fresh -b --factory-startup')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    hall = bpy.data.collections.new('Pavilion / shared court')
    mats = palette()
    court(hall, mats)
    leaves = [petal(t).bake(name, mats) for t, name in enumerate(('Fins', 'Fans', 'Leaves'))]
    pin_mesh = Mesh()
    pin_mesh.lathe('gold', [(SHAFT, -.77), (SHAFT, -.23), (.136, -.18),
                            (.136, -.07), (.108, -.042), (.108, 0.)], 12)
    pin_mesh.band('bronze', .136, -.12, .006, .018, 12)
    brass = pin_mesh.bake('Lock / collar and shank', mats)
    world = nature.apply_weather_world(bpy.context.scene, "light_mist")
    for mode in MODES:
        s = bpy.context.scene if mode == CAD else bpy.data.scenes.new(mode)
        s.name, s.world = mode, world
        s.collection.children.link(hall)
        col = bpy.data.collections.new(mode+' / mechanism')
        s.collection.children.link(col)
        s.frame_start, s.frame_end = 0, FRAMES-1
        s.render.engine, s.cycles.device = 'CYCLES', 'CPU'
        s.cycles.samples, s.cycles.use_adaptive_sampling = 24, False
        s.cycles.max_bounces, s.cycles.diffuse_bounces, s.cycles.glossy_bounces = 5, 2, 3
        s.cycles.volume_bounces, s.cycles.volume_biased = 0, False
        s.cycles.sample_clamp_indirect, s.cycles.use_denoising = 6., True
        s.render.fps, s.render.fps_base = FPS, 1.
        s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage = *RES, 100
        s.render.image_settings.file_format = 'PNG'
        s.render.image_settings.color_mode, s.render.image_settings.color_depth = 'RGB', '8'
        s.render.filepath = '//manual/'+mode+'/'
        s.display_settings.display_device = 'sRGB'
        s.view_settings.view_transform, s.view_settings.look = 'AgX', LOOK
        s.view_settings.exposure, s.view_settings.gamma = 0., 1.
        name = mode+' / Camera'
        cam = link(col, name, bpy.data.cameras.new(name))
        moves.bake_camera_move(cam, lambda f: camera(mode, f), 0, FRAMES-1, fps=FPS)
        cam.data.clip_start, cam.data.clip_end = .05, 125.
        s.camera = cam
        keys = [angles(mode, f) for f in SPAN]
        for e in events(mode):
            i, a = e['index'], e['azimuth']
            label = mode+' / '+e['name']
            leaf = link(col, label, leaves[i//4], radial(HINGE_R, a, hinge_z(i//4)), a)
            leaf['mass_kg'] = e['mass_kg']
            bolt = link(col, label+' / Pin', brass, radial(PIN_R, a, PIN_BASE), a)
            bolt['lock_frame'] = e['lock_frame']
            for f in SPAN:
                leaf.rotation_euler.y = keys[f][i]
                bolt.location.z = pin(mode, e['lock_frame'], f)
                leaf.keyframe_insert(data_path='rotation_euler', index=1, frame=f)
                bolt.keyframe_insert(data_path='location', index=2, frame=f)
            for part in (leaf, bolt):
                for curve in curves(part):
                    for key in curve.keyframe_points:
                        key.interpolation = 'LINEAR'
                    curve.update()
        s.frame_set(0)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                area.spaces.active.region_3d.view_perspective = 'CAMERA'


def verify_blender():
    """Compare evaluated world matrices against the analytic rig after reopening."""
    import bpy
    require(bpy.data.filepath and set(bpy.data.scenes.keys()) == set(MODES), 'Reopen both scenes')
    require(not bpy.data.libraries and not any(i.source == 'FILE' for i in bpy.data.images),
            'Expected a standalone blend')
    results = test()
    shared = bpy.data.collections['Pavilion / shared court']
    for mode in MODES:
        s = bpy.data.scenes[mode]
        bpy.context.window.scene = s
        cam, r = s.camera, s.render
        require(shared.name in s.collection.children and s.world == bpy.data.scenes[CAD].world
                and s.world.get('sl_nature') and s.world.node_tree.nodes['Fog'].inputs['Density'].is_linked
                and s.view_settings.look == LOOK and s.view_settings.view_transform == 'AgX'
                and (s.frame_start, s.frame_end, r.fps, r.fps_base) == (0, FRAMES-1, FPS, 1.)
                and (r.resolution_x, r.resolution_y, r.resolution_percentage) == (*RES, 100)
                and r.engine == 'CYCLES' and s.cycles.samples == 24 and not s.cycles.use_adaptive_sampling,
                (mode, 'Setup changed'))
        marks = events(mode)
        labels = [mode+' / '+e['name'] for e in marks]
        leaves = [s.objects[n] for n in labels]
        bolts = [s.objects[n+' / Pin'] for n in labels]
        for obj in (*leaves, *bolts):
            require(obj.data == bpy.data.scenes[CAD].objects[obj.name.replace(mode, CAD)].data,
                    'Unlinked mesh')
        for obj in (*leaves, *bolts, cam, cam.data):
            channels = curves(obj)
            require(len(channels) == (7 if obj == cam else 2 if obj == cam.data else 1)
                    and all(len(c.keyframe_points) == FRAMES and
                            all(p.co.x == f and p.interpolation == 'LINEAR'
                                for f, p in enumerate(c.keyframe_points)) for c in channels), obj.name)

        def state(f):
            s.frame_set(f)
            return (*(v for obj in (*leaves, *bolts, cam) for row in obj.matrix_world for v in row),
                    cam.data.lens, cam.data.dof.focus_distance)

        drift = seek_error(state, SPAN)
        require(drift == 0., (mode, 'Baked seek drift', drift))
        max_error, penetration = 0., 0.
        strikes = [None]*N
        for f in SPAN:
            s.frame_set(f)
            key = moves.camera_key(lambda t: camera(mode, t), f, RES)
            max_error = max(max_error, float(np.abs(np.array(cam.matrix_world)-key.world).max()),
                            abs(cam.data.lens-key.optics.lens), abs(cam.data.dof.focus_distance-key.focus))
            for i, angle in enumerate(angles(mode, f)):
                e = marks[i]
                a = e['azimuth']
                x, y, z = radial(HINGE_R, a, hinge_z(i//4))
                expected = ((cos(a)*cos(angle), -sin(a), cos(a)*sin(angle), x),
                            (sin(a)*cos(angle), cos(a), sin(a)*sin(angle), y),
                            (-sin(angle), 0., cos(angle), z), (0., 0., 0., 1.))
                pos = bolts[i].matrix_world.translation
                max_error = max(max_error, float(np.abs(np.array(leaves[i].matrix_world)-expected).max()),
                                dist(pos, radial(PIN_R, a, pin(mode, e['lock_frame'], f))))
                penetration = max(penetration, pos.z-STOP)
                if pos.z == STOP and strikes[i] is None:
                    strikes[i] = f
        require(penetration == 0. and max_error < 4e-6 and strikes == results[mode]['lock_frames'],
                (mode, penetration, max_error, strikes))
        results[mode].update(baked_seek_drift=drift, baked_lock_penetration=penetration,
                             max_channel_error=max_error, **rig(mode))
        s.frame_set(0)
    bpy.context.window.scene = bpy.data.scenes[CAD]
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    task = parser.add_mutually_exclusive_group(required=True)
    task.add_argument('--test', action='store_true')
    task.add_argument('--test-blender', type=Path, metavar='TEMP_PARENT',
                      help='Build and reopen in a private temporary subdirectory. No rendering.')
    inside = 'bpy' in sys.modules
    argv = sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else ([] if inside else sys.argv[1:])
    args = parser.parse_args(argv)
    if args.test:
        results = test()
    elif not inside:
        from runtime import find_blender
        blender = find_blender() or "blender"
        os.execv(blender, [blender, '-b', '--factory-startup', '--python-exit-code', '1',
                           '-P', str(Path(__file__).resolve()), '--', *argv])
    else:
        import bpy
        with TemporaryDirectory(prefix='pavilion-', dir=args.test_blender) as temp:
            build()
            path = str(Path(temp)/'Pavilion.blend')
            require('FINISHED' in bpy.ops.wm.save_as_mainfile(filepath=path, compress=True), 'Save')
            require('FINISHED' in bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False),
                    'Reopen')
            results = verify_blender()
            for values in results.values():
                del values['mean_open'], values['camera_z']
    print('PASS', json.dumps(results, indent=2, allow_nan=False), flush=True)


if __name__ == '__main__':
    main()
