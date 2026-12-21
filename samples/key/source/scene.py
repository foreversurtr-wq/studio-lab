"""The Key. Metric puppet stage, absolute frames, baked native animation."""
import sys
sys.dont_write_bytecode = True
from math import cos, sin, pi, dist, sqrt
from pathlib import Path
from random import Random

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/"collections"))
from animation import motion
from animation.motion import Pose, axis_angle
from mechanics.kinematics import TwoLink
from camera import cine
from lighting import microsurface

FRAMES = range(216)
CAMERAS = ("Cam_Wide", "Cam_Hands", "Cam_Listener")
SMOKE = dict(zip(CAMERAS, (118, 96, 112)))
Z = (0, 0, 1)
# Key origin at the centre of the bow, bottom face exactly on the counter.
TABLE = Pose((-.024, -.034, 0))
GIVE = Pose((-.018, 0, .005))
TAKE = Pose((.058, 0, .005), axis_angle(Z, pi))
LIP = (0, -.105, -.029)
BITE = (-.165, -.09, .22)
SILK = (.018, .031, .294)
TAIL = (-.2748, -.1626, .1756)  # collinear with BITE and SILK
RIB = (-.11, .126, .118)
VISITOR = (-.498, -.018, .415)
ARMS = {
    "Visitor": ((-.491, -.126, .231), .249, .24, -1),
    "Keeper": ((.474, -.021, .238), .235, .234, -1),
    "Offer": ((.492, .223, .234), .226, .226, 1),
}


def ease(f, a, b):
    t = min(1, max(0, (f-a)/(b-a)))
    return t*t*t*(10+t*(-15+6*t))


def mix(a, b, t):
    return tuple(u+(v-u)*t for u, v in zip(a, b))


def plus(a, b):
    return tuple(u+v for u, v in zip(a, b))


def mul(a, t):
    return tuple(u*t for u in a)


def unit(a):
    return mul(a, 1/sqrt(sum(u*u for u in a)))


def elbow(name, wrist, shoulder=None):
    """Solve the signed branch in a 3D plane set by the wrist ray and a fixed pole."""
    rest, upper, lower, branch = ARMS[name]
    shoulder = shoulder or rest
    axis = unit(plus(wrist, mul(shoulder, -1)))
    pole = (.07,1,.215) if name == "Visitor" else (0, 1, -.13*branch)
    normal = unit(plus(pole, mul(axis, -sum(a*b for a, b in zip(axis, pole)))))
    (u, v), _, _ = TwoLink(upper, lower, branch).solve((dist(shoulder, wrist), 0))
    return plus(shoulder, plus(mul(axis, u), mul(normal, v)))


class Action:
    def __init__(self, order):
        if order not in ("linger", "take_first"):
            raise ValueError(order)
        self.order = order
        self.placement, self.release, self.thread_cut = 28, 96, 128
        self.pickup = 166 if order == "linger" else 104
        self.offer_start = (self.pickup if self.pickup < self.thread_cut else self.release) + 4
        self.offer_end = self.thread_cut - 10
        self.first = motion.attach(self.visitor, lambda f: TABLE, 0, self.release, local=GIVE.inverse())
        # attach creates a detach curve. Switch explicitly to the free table track on release.
        self.free = motion.detach(self.visitor, self.first.local, self.release, lambda f: TABLE)
        self.second = motion.attach(self.keeper, self.free, self.pickup, 215, local=TAKE.inverse())

    def visitor(self, f):
        delivery = Pose((-.191, -.072, .104), axis_angle(Z, -.38))
        p = delivery.blend(TABLE, ease(f, 0, self.placement))
        p = Pose((*p.position[:2], .104*(1-ease(f, self.placement/4, self.placement))), p.rotation)
        # Lift vertically before reaching for the offered end. The key is already free.
        lift = ease(f, self.release, self.release+7)
        reach = ease(f, self.offer_start, self.offer_end)
        away = motion.weight("pause", max(0, f-self.thread_cut-2), last=36).value
        hand = (p @ GIVE).blend(Pose((-.085,-.069,.085)), lift)
        return hand.blend(Pose(TAIL, axis_angle(Z,.24)), reach).blend(
            Pose((-.307,-.108,.08), axis_angle(Z,.18)), away)

    def keeper(self, f):
        t = ease(f, max(self.release,self.pickup-22), self.pickup)
        u = ease(f, self.pickup, self.pickup+24)
        waiting = Pose((.234, -.097, .066), axis_angle(Z, pi+.16))
        grasp = TABLE @ TAKE
        lifted = Pose((.230, -.089, .119), axis_angle(Z, pi-.50))
        pose = waiting.blend(grasp, t).blend(lifted, u)
        return Pose(plus(pose.position, (0, 0, .018*sin(pi*u)+.026*sin(pi*t))), pose.rotation)

    def key(self, f):
        return self.first(f) if f <= self.release else self.second(f)

    def offer(self, f):
        rest = Pose((.163, .108, .126), axis_angle(Z, pi-.26))
        out = ease(f, self.offer_start, self.offer_end)
        back = ease(f, self.thread_cut+3, self.thread_cut+24)
        return rest.blend(Pose(SILK, axis_angle(Z, pi+.18)), out-back)

    def lean(self, f):
        return ease(f,self.offer_start+3,self.thread_cut-1)-ease(f,self.thread_cut+2,self.thread_cut+24)

    def head(self, f):
        t = self.lean(f)
        down = ease(f,self.release-15,self.release)-ease(f,self.release+1,self.offer_end)
        leave = ease(f, max(self.pickup,self.thread_cut), max(self.pickup,self.thread_cut)+20)
        pitch = .24+.32*down+.14*leave+.30*t
        turn = 1.27-.26*t+.08*down
        q = Pose(rotation=axis_angle(Z,turn)) @ Pose(rotation=axis_angle((1,0,0),pitch))
        target = plus(BITE, mul(q.point(LIP), -1))
        return Pose(mix(VISITOR, target, t), q.rotation)

    def coat(self, f):
        # Pivot the coat with the neck, and carry the IK shoulder with it.
        q = Pose(rotation=axis_angle(Z,1.18)) @ Pose(rotation=axis_angle((1,0,0),.72*self.lean(f)))
        neck = self.head(f).position
        return Pose(plus(neck, mul(q.point((.009,-.036,.415)), -1)),q.rotation)

    def shoulder(self, name, f):
        if name == "Visitor":
            return self.coat(f).point((-.116,-.091,.232))
        return ARMS[name][0]

    def thread(self, f):
        """Two half-lines. The free tail meets the visitor at the end of the offer."""
        u = ease(f,self.offer_start,self.offer_end)
        right = self.offer(f).position
        left = mix((.076,.06,.072), self.visitor(f).position, u)
        joint = mix(left,right,.375)
        release = ease(f,self.thread_cut-1,self.thread_cut+3)
        kick = sin(pi*ease(f,self.thread_cut-1,self.thread_cut+7))
        pieces = []
        for sign, end in ((-1,left),(1,right)):
            tip = mix(joint,end,.67*release)
            tip = plus(tip,(0,-.024*kick,sign*.035*kick-.045*release))
            pieces.append([plus(mix(end,tip,i/8),(0,0,-.013*release*sin(pi*i/8)))
                           for i in range(9)])
        return pieces

    def pose(self, name, f):
        return {"Visitor": self.visitor, "Keeper": self.keeper, "Offer": self.offer}[name](f)

    def wrist(self, name, f):
        return self.pose(name, f).point((-.131,.009,.033))

    def snapshot(self, f):
        k = self.key(f)
        row = [*k.position, *k.rotation, *self.head(f).position]
        for name in ARMS:
            w = self.wrist(name, f)
            row.extend((*w, *elbow(name, w, self.shoulder(name,f))))
        for half in self.thread(f):
            row.extend(half[-1])
        return row

    def smoke_frames(self, name):
        return sorted({SMOKE[name],self.release, self.release+7, self.offer_end,
                       self.thread_cut-1,self.thread_cut,self.thread_cut+3,self.pickup+8})

    def check(self):
        drift = bones = 0.
        for f in FRAMES:
            key = self.key(f)
            hand, socket = ((self.visitor(f), GIVE) if f <= self.release else
                            (self.keeper(f), TAKE) if f >= self.pickup else (TABLE, Pose()))
            locked = hand @ socket.inverse()
            for mark in [(0, 0, 0), (.08, 0, .005), (0, .02, .005)]:
                drift = max(drift, dist(locked.point(mark), key.point(mark)))
            if 28 <= f <= self.pickup:
                drift = max(drift, dist(key.position, TABLE.position))
            for name, (_, a, b, _) in ARMS.items():
                w = self.wrist(name, f)
                s = self.shoulder(name,f)
                e = elbow(name, w, s)
                if e[2] < .048:
                    raise ValueError(f"Elbow clips counter: {name} F{f}")
                bones = max(bones, abs(dist(e, s)-a), abs(dist(e, w)-b))
        jump = motion.seek_error(self.snapshot, FRAMES)
        # Independent post-save world-matrix verification runs in render.py / inspect_rig.
        f = self.thread_cut-1
        contact = max(dist(p[-1],self.head(f).point(LIP)) for p in self.thread(f))
        gap = dist(*(p[-1] for p in self.thread(self.thread_cut+3)))
        if contact > 1e-12 or gap < .1 or self.visitor(self.release+6).position[2] < .06:
            raise ValueError("Missing release, mouth contact or thread separation")
        if max(drift, bones) >= 1e-12 or jump:
            raise ValueError((drift, bones, jump))
        return dict(order=self.order, release=self.release, pickup=self.pickup, frames=216,
                    grip_m=drift, ik_m=bones, seek=jump, offer=[self.offer_start,self.offer_end],
                    thread_cut=self.thread_cut, lip_m=contact, parted_m=gap)


def contact_clearance_audit(order="linger"):
    """Keeper index pad at the centre of the last brass ferrule's flat top.

    Minimum signed gaps in metres during the locked Action frames. The axial
    gap along the cap normal is about -0.592 mm (soft-puppet compliance).
    nearest_m is the signed Euclidean distance from that same point to the
    faceted pad. Neither measures maximum penetration across the whole cap.
    grip_m tracks rigid markers separately. The saved linger rig's ~3.5e-8 m
    baked marker drift (render.inspect_rig) says nothing about pad compression.
    """
    from math import tan

    action = Action(order)
    # brass_key: centre z=.003 plus half the height, clear of the edge bevel.
    cap = (.061, 0, .006)
    # palm / oval: the actual 16-band, 24-sided lathe, including flat chords.
    rx, ry, rz = .010, .0078, .008
    profile = [(rx*sin(i*pi/16), rz*(1-cos(i*pi/16))) for i in range(9)]
    k = rx/ry*tan(pi/24)
    gaps, nearest = [], []
    drift = 0.
    for f in range(action.pickup, FRAMES.stop):
        hand, key = action.keeper(f), action.key(f)
        for mark in ((0,0,0), (.077,0,0), (0,.018,0)):
            drift = max(drift, dist(hand.point(mark), key.point(TAKE.point(mark))))

        # Fold by symmetry onto the sector adjacent to the pad's X meridian.
        x, y, z = hand.inverse().point(key.point(cap))
        x, y = abs(x), abs(y)
        u = x + k*y  # constant on each ring's straight edge in this sector
        for (a, h), (b, j) in zip(profile, profile[1:]):
            if a <= u <= b:
                slope = (j-h)/(b-a)
                gap = h + slope*(u-a) - z
                norm = sqrt(1 + slope**2*(1 + k**2))
                # The perpendicular foot must stay inside the same facet.
                dx = -gap*slope/norm**2
                if (0 <= y <= (ry/rx)*tan(pi/12)*x
                        and 0 <= y+k*dx <= (ry/rx)*tan(pi/12)*(x+dx)
                        and a <= u+(1+k*k)*dx <= b):
                    gaps.append(gap)
                    nearest.append(gap/norm)
                    break
        else:
            raise ValueError(f"Ferrule left the audited pad facet at F{f}")
    return dict(order=order, pickup=action.pickup, held_frames=len(gaps),
                clearance_m=min(gaps), compliance_m=max(0., -min(gaps)),
                nearest_m=min(nearest), grip_m=drift)


if __name__ == "__main__":
    for which in ("linger", "take_first"):
        print(Action(which).check())


# Native mesh primitives. The local coordinates stay in metres for the timber and brass shaders.
M = {}
TAU = 2*pi


def section(label):
    global group
    group = bpy.data.collections.new(label)
    bpy.context.scene.collection.children.link(group)


def obj(name, data=None, pos=(0, 0, 0), parent=None):
    o = bpy.data.objects.new(name, data)
    group.objects.link(o)
    o.parent = parent
    o.location = pos
    if not data:
        o.empty_display_size = .014
    return o


def mesh(name, verts, faces, mat, pos=(0, 0, 0), parent=None, bevel=0, smooth=False):
    data = bpy.data.meshes.new(name)
    data.from_pydata(verts, [], faces)
    data.update()
    data.materials.append(M[mat])
    o = obj(name, data, pos, parent)
    if smooth:
        for face in data.polygons:
            face.use_smooth = True
    if mat == "brass":
        uv = data.uv_layers.new(name="UVMap")
        for poly in data.polygons:
            axis = max(range(3), key=lambda i: abs(poly.normal[i]))
            for k in poly.loop_indices:
                v = data.vertices[data.loops[k].vertex_index].co
                uv.data[k].uv = (v[(axis+1) % 3], v[(axis+2) % 3])
    if bevel:
        b = o.modifiers.new("Edge light", "BEVEL")
        b.width, b.segments, b.harden_normals = bevel, 3, True
    return o


def extrude(name, loop, height, mat, pos, parent=None, bevel=0):
    n = len(loop)
    if sum(a[0]*b[1]-a[1]*b[0] for a, b in zip(loop, loop[1:]+loop[:1])) < 0:
        loop = loop[::-1]
    verts = [(x, y, z) for z in (-height/2, height/2) for x, y in loop]
    faces = [tuple(reversed(range(n))), tuple(range(n, 2*n))]
    faces += [(j, (j+1)%n, n+(j+1)%n, n+j) for j in range(n)]
    return mesh(name, verts, faces, mat, pos, parent, bevel)


def box(name, pos, size, mat, edge=.002, parent=None):
    a, b, h = size[0]/2, size[1]/2, size[2]
    return extrude(name, [(-a,-b), (a,-b), (a,b), (-a,b)], h, mat, pos, parent, edge)


def lathe(name, pos, profile, mat, parent=None, n=32, closed=False, smooth=True):
    verts = [(r*cos(TAU*i/n), r*sin(TAU*i/n), z) for r, z in profile for i in range(n)]
    faces = []
    for j in range(len(profile) if closed else len(profile)-1):
        a, b = n*j, n*((j+1)%len(profile))
        faces.extend((a+i, a+(i+1)%n, b+(i+1)%n, b+i) for i in range(n))
    if not closed:
        faces.extend([tuple(reversed(range(n))), tuple(range(len(verts)-n, len(verts)))])
    return mesh(name, verts, faces, mat, pos, parent, smooth=smooth)


def oval(name, pos, scale, mat, parent=None):
    profile = [(cos(i*pi/16), sin(i*pi/16)) for i in range(-8, 9)]
    o = lathe(name, pos, profile, mat, parent, 24)
    o.scale = scale
    return o


def ring(name, pos, r, wire, mat, parent=None):
    return lathe(name, pos, [(r+wire*cos(i*pi/6), wire*sin(i*pi/6)) for i in range(12)],
                 mat, parent, 48, True)


def rod(name, a, b, radius, mat, parent=None, end=None):
    d = dist(a, b)
    top = end if end is not None else radius
    o = lathe(name, a, [(radius*.88, 0), (radius, d*.07), (top, d*.94), (top*.88, d)],
              mat, parent, 16)
    o.rotation_mode = "QUATERNION"
    o.rotation_quaternion = (Vector(b)-Vector(a)).to_track_quat('Z', 'Y')
    return o


def line(name, points, radius, mat, parent=None):
    data = bpy.data.curves.new(name, "CURVE")
    data.dimensions = "3D"
    data.bevel_depth = radius
    data.bevel_resolution = 2
    data.use_fill_caps = True
    spline = data.splines.new("POLY")
    spline.points.add(len(points)-1)
    for p, co in zip(spline.points, points):
        p.co = (*co, 1)
    data.materials.append(M[mat])
    return obj(name, data, parent=parent)


def material(name, rgb, rough=.5, metal=0, glow=0):
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*rgb, 1)
    p = m.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value = (*rgb, 1)
    p.inputs["Roughness"].default_value = rough
    p.inputs["Metallic"].default_value = metal
    if glow:
        p.inputs["Emission Color"].default_value = (*rgb, 1)
        p.inputs["Emission Strength"].default_value = glow
    M[name] = m


def palette():
    M.clear()
    for name, rgb in {
        "lacquer": (.051,.016,.009), "oak": (.24,.085,.028), "ink": (.009,.008,.011),
        "jade": (.014,.132,.128), "leaf": (.008,.071,.079), "navy": (.015,.034,.045),
        "rust": (.36,.052,.018), "saffron": (.71,.28,.054), "linen": (.66,.46,.25),
        "skin": (.57,.25,.105), "maple": (.75,.385,.177), "porcelain": (.81,.66,.43),
        "silver": (.27,.225,.175), "umber": (.085,.031,.013), "wall": (.042,.064,.068)
    }.items():
        material(name, rgb)
    material("gold", (.8,.45,.115), .23, .82)
    material("iron", (.27,.34,.4), .23, .86)
    material("edge", (.73,.81,.86), .16, .74)
    material("filament", (1,.41,.084), glow=10)
    material("rain", (.1,.34,.53), glow=1.85)
    material("glass", (.028,.103,.175), glow=.88)
    material("thread", (.99,.095,.017), glow=.35)
    material("pearl", (1,.74,.4), glow=.32)
    wood = M["wood"] = microsurface.timber()
    c = wood.node_tree.nodes["Controls"].inputs
    c["Spring growth"].default_value = (.165,.054,.019)
    c["Late growth"].default_value = (.036,.009,.004)
    c["Ring pitch"].default_value = .007
    c["Wax"].default_value = .23
    tile = microsurface.assets(microsurface.hammer(n=128))
    for pair in tile["maps"].values():
        for image in pair:
            image.pack()
    key = M["brass"] = microsurface.bronze(tile)
    key.name = "Key / burnished brass"
    c = key.node_tree.nodes["Controls"].inputs
    c["Patina"].default_value = .32
    c["Alloy"].default_value = (.87,.48,.096)
    c["Polish"].default_value = (1,.76,.29)
    c["Roughness"].default_value = .24


def brass_key(root):
    # A real open bow, chased borders, milled bit and stepped wards.
    ring_profile = [(.0144,0), (.0206,0), (.0217,.001), (.0217,.004),
                    (.0206,.005), (.0144,.005), (.0135,.004), (.0135,.001)]
    lathe("Bow", (0,0,0), ring_profile, "brass", root, 64, True, False)
    for r in (.0146, .0204):
        ring("Chasing", (0,0,.00494), r, .00034, "gold", root)
    teeth = [(.019,-.004), (.065,-.004), (.065,-.013), (.069,-.013), (.069,-.008),
             (.073,-.008), (.073,-.016), (.078,-.016), (.078,-.011),
             (.082,-.011), (.082,-.016), (.086,-.016), (.086,.004), (.019,.004)]
    extrude("Key wards", teeth, .005, "brass", (0,0,.0025), root, .00054)
    for x in (.023,.026,.061):
        box("Ferrule", (x,0,.003), (.002,.011,.006), "brass", .00075, root)
    box("Flute", (.041, .0014, .00505), (.025,.00065,.00014), "gold", .00005, root)
    for i in range(13):
        a = (i-6)*.35
        if abs(a) > .3:
            oval("Stamp", (.0176*cos(a),.0176*sin(a),.005), (.0008,.0008,.00022), "umber", root)


def palm(root, role, action):
    # The bottom of the index pad is the local (0,0,0) contact marker.
    skin = "maple" if role == "Visitor" else "skin"
    oval("Carved palm", (-.091,.009,.034), (.048,.037,.021), skin, root)
    for j, (y, x, z) in enumerate([(0,0,0), (.018,-.013,.007), (.034,-.03,.012), (.048,-.047,.016)]):
        base = (-.081, y*.88,.034)
        joint = (x*.5-.036, y, .026+z*.65)
        pad = (x, y, .008+z)
        rod("Proximal", base, joint, .010 if j < 2 else .008, skin, root, .0083)
        oval("Knuckle", joint, (.0093,.0084,.0083), skin, root)
        rod("Distal", joint, pad, .0079, skin, root, .007)
        oval("Index pad" if not j else "Pad", pad, (.010,.0078,.008), skin, root)
        oval("Nail", (x-.001,y,.0148+z), (.006,.0049,.0016), "linen", root)
    if role == "Visitor":
        # The thumb hooks the outside of the bow during delivery, then relaxes
        # as the forefinger stays planted. No finger enters the tabletop.
        thumb = obj("Thumb release", parent=root)
        rod("Thumb", (-.085,-.015,.03), (-.037,-.027,.012), .012, skin, thumb, .009)
        rod("Hook", (-.037,-.027,.012), (-.003,-.018,.002), .009, skin, thumb, .006)
        oval("Thumb pad", (-.003,-.018,.002), (.006,.006,.006), skin, thumb)
        for f in FRAMES:
            t = -.46*ease(f,action.placement,action.placement+8)
            t += .04*sin(pi*ease(f,action.release-34,action.release-15))
            t += .60*ease(f,action.release+3,action.offer_end)
            thumb.rotation_euler.z = t
            thumb.location = (-.08+.08*cos(t),.08*sin(t),0)
            thumb.keyframe_insert(data_path="location",frame=f)
            thumb.keyframe_insert(data_path="rotation_euler",frame=f)
    else:
        rod("Thumb", (-.102,-.009,.03), (-.059,-.028,.016), .014, skin, root, .009)
        oval("Thumb pad", (-.057,-.028,.016), (.014,.009,.009), skin, root)
    if role == "Keeper":
        # A small pair of opposing wooden finger pads seat against the shaft on lift.
        for direction in (-1, 1):
            tip = (0, direction*.009, -.0025)
            rod("Pinch", (-.039,direction*.017,.025), tip, .006, skin, root, .004)
            oval("Pinch pad", tip, (.005,.005,.0025), skin, root)


def dress(name, centre, angle, cloth):
    body = obj(name+" / coat", pos=centre)
    body.rotation_euler.z = angle
    coat = lathe("Twill", (0,0,0), [(.155,-.34),(.139,.095),(.157,.221),
                   (.144,.257),(.084,.304),(.059,.31)], cloth, body)
    coat.scale.y = .71
    rod("Neck", (0,0,.28), (0,0,.401), .051, "skin", body)
    lathe("Collar", (0,0,.296), [(.078,0),(.066,.036),(.062,.04)], "navy", body)
    ring("Bound edge", (0,0,.333), .064, .003, "linen", body)
    for sign in (-1,1):
        line("Lapels", [(sign*.068,-.035,.31), (sign*.036,-.092,.265),
                        (-sign*.014,-.111,.218),(-sign*.056,-.096,.165)], .006, "linen", body)
    for i in range(4):
        z = .185-.046*i
        rod("Frog closure", (-.036,-.108,z), (.022,-.108,z), .003, "oak", body)
        oval("Knot", (.018,-.11,z), (.007,.005,.007), "gold", body)
    return body


def face(name, centre, keeper=False):
    skin = "skin" if keeper else "maple"
    head = obj(name+" / gaze", pos=centre)
    oval("Carved face", (0,0,.034), (.107,.097,.13), skin, head)
    oval("Chin", (0,-.026,-.018), (.079,.075,.071), skin, head)
    oval("Nose", (0,-.098,.016), (.014,.023,.026), skin, head)
    eyes = []
    for sign in (-1,1):
        x = sign*.043
        oval("Ear", (sign*.101,0,.018), (.019,.015,.028), skin, head)
        if not keeper:
            oval("Copper drop", (sign*.11,-.006,-.014), (.007,.007,.015), "gold", head)
        eye = obj("Eye", pos=(x,-.091,.037), parent=head)
        eyes.append(eye)
        oval("Eye bead", (0,-.004,0), (.008,.006,.011), "ink", eye)
        oval("Eye glint", (.002,-.009,.004), (.0025,.0018,.0026), "pearl", eye)
        brow = oval("Brow", (x,-.089,.059), (.024,.005,.004), "umber", head)
        brow.rotation_euler.y = sign*.16
        if keeper:
            lens = ring("Brass spectacles", (x,-.105,.033), .032, .0025, "gold", head)
            lens.rotation_euler.x = pi/2
            rod("Temple", (sign*.074,-.105,.04), (sign*.109,.006,.043), .002, "gold", head)
            oval("Moustache", (sign*.016,-.102,-.011), (.024,.008,.009), "silver", head)
    if keeper:
        rod("Bridge", (-.012,-.106,.038), (.012,-.106,.038), .0025, "gold", head)
        oval("Goatee", (0,-.077,-.065), (.034,.017,.032), "silver", head)
        oval("Cap", (0,.006,.109), (.117,.108,.077), "navy", head)
        lathe("Hat band", (0,.003,.081), [(.116,0),(.12,.009),(.12,.029)], "leaf", head)
        oval("Knot", (0,.006,.185), (.014,.014,.01), "rust", head)
        oval("Cap stud", (0,-.117,.095), (.008,.003,.008), "gold", head)
    else:
        oval("Hair", (0,.033,.065), (.117,.105,.128), "ink", head)
        for sign in (-1,1):
            bang = oval("Fringe", (sign*.049,-.061,.115), (.067,.035,.044), "ink", head)
            bang.rotation_euler.y = sign*.32
        oval("Bun", (0,.115,.142), (.073,.073,.071), "ink", head)
        rod("Hairpin", (-.107,.125,.128), (.115,.125,.177), .0045, "gold", head)
        oval("Hairpin bead", (.115,.125,.177), (.014,.014,.014), "rust", head)
    line("Mouth", [(-.019,-.099,-.032), (0,-.101,-.029), (.019,-.099,-.031)],
         .0021, "umber", head)
    return head, eyes


def umbrella(action):
    # A ribbed canopy on a repair mandrel. The front rib carries the real cut cord.
    cx, cy = -.11, .348
    def point(i, u):
        a = TAU*i/24-pi/2
        r = .222*(1.25*u-.25*u*u)
        return (cx+r*cos(a), cy+r*sin(a), .48-.362*(.65*u+.35*u*u))
    rod("Bamboo mast", (cx,cy,0), (cx,cy,.525), .009, "oak")
    for i in range(24):
        verts = [point(i+k, t/10) for t in range(11) for k in (0,1)]
        mesh("Oiled paper", verts, [(j,j+2,j+3,j+1) for j in range(0,20,2)],
             "jade" if i%3 else "leaf")
        line("Spoke", [point(i,t/10) for t in range(11)], .00135, "oak")
        for u, r in [(.892,.001),(.92,.002),(1,.0025),(.24,.0014)]:
            rod("Printed border", point(i,u), point(i+1,u), r, "saffron" if u != 1 else "rust")
        line("Stay", [(cx,cy,.19),point(i,.72)], .002, "oak")
        oval("Rib tip", point(i,1), (.003,.003,.005), "gold")
    oval("Finial", (cx,cy,.484), (.022,.022,.019), "gold")
    # The strand runs from the last rib through the keeper's far hand to Xiao Yu.
    for n, name in enumerate(("Silk / visitor", "Silk / keeper", "Silk / hem")):
        strand = line(name, [(0,0,0)]*9, .0024 if n < 2 else .0014, "thread")
        for f in FRAMES:
            if n == 2:
                points = [plus(mix(RIB,action.offer(f).position,k/8),(0,0,-.012*sin(pi*k/8)))
                          for k in range(9)]
            else:
                points = action.thread(f)[n]
            for p, co in zip(strand.data.splines[0].points,points):
                p.co = (*co,1)
                p.keyframe_insert(data_path="co", frame=f)
        for curve in curves(strand.data):
            for k in curve.keyframe_points:
                k.interpolation = 'LINEAR'


def stage(action):
    rng = Random(217)
    section("01 | Rain on the transom")
    box("Back wall", (0,1.2,.3), (4,.05,3), "wall")
    box("Night window", (0,1.12,.58), (2.65,.024,1.45), "glass")
    for i in range(13):
        box("Mullion", ((i-6)*.211,1.0,.55), (.019,.046,1.5), "lacquer")
    for j in range(6):
        box("Transom", (0,1.0,j*.244-.09), (2.65,.05,.022), "lacquer")
    for i in range(35):
        x,z = rng.uniform(-1.23,1.23),rng.uniform(.15,.96)
        r = rng.uniform(.005,.031)
        oval("Distant lantern", (x,1.081,z), (r,.004,r), "filament" if i%4==0 else "rain")
    for i in range(4):
        drops = obj("Rain layer")
        for j in range(55):
            x,z = rng.uniform(-1.25,1.25),rng.uniform(-.1,2.4)
            line("Rain", [(x,1.04,z),(x+.007,1.04,z+rng.uniform(.022,.08))],
                 rng.uniform(.00048,.0013), "rain", drops)
        for f in [0,215]:
            drops.location.z = -.006*f*(.65+i*.12)
            drops.keyframe_insert(data_path="location",frame=f)
    for side in (-1,1):
        box("Side wall", (side*1.38,.22,.35), (.03,2.06,2.25), "wall")
        for j in range(4):
            z = .01+.216*j
            box("Shelf", (side*1.23,.37,z), (.32,1.48,.024), "oak")
            for k in range(8):
                x, y = side*1.18, -.255+k*.176
                h = rng.uniform(.08,.165)
                lathe("Lacquer canister", (x,y,z+.012), [(.047,0),(.053,.02),(.052,h),(.045,h+.007)],
                      rng.choice(["navy", "leaf", "rust", "oak"]))
                ring("Lid", (x,y,z+h+.006), .052,.003, "gold")
    section("02 | Joinery")
    # A sheet of glass over dark wood, upper face at the zero-height contact plane.
    material("Display glass", (.82,.945,.95), .085)
    bs = M["Display glass"].node_tree.nodes.get("Principled BSDF")
    bs.inputs["Transmission Weight"].default_value = 1
    bs.inputs["IOR"].default_value = 1.46
    box("Glass countertop", (0,.084,-.002), (.822,.847,.004), "Display glass", .0012)
    box("Counter carcass", (0,.09,-.32), (.80,.756,.56), "lacquer", .009)
    for j in range(6):
        plank = box("Old elm", (0,-.271+.142*j,-.0292), (.05,.141,.824), "wood", .002)
        plank.rotation_euler.y = pi/2
    for i in range(4):
        x = -.2925+i*.195
        box("Drawer", (x,-.296,-.14), (.19,.025,.126), "oak", .007)
        box("Inset", (x,-.311,-.14), (.17,.009,.103), "umber", .004)
        oval("Pull", (x,-.335,-.14), (.021,.014,.014), "gold")
    for x in (-.37,.38):
        for j, mat in enumerate(("rust","linen","leaf")):
            y = .321+j*.064
            rod("Spool core", (x,y,0), (x,y,.08), .011, "oak")
            rod("Spool of silk", (x,y,.008), (x,y,.07), .024, mat)
            for z in (.008,.07):
                ring("Bobbin rim", (x,y,z), .024,.003,"gold")
    for i in range(3):
        box("Repair slips", (-.325,-.21,.002+i*.0012), (.105,.071,.001), "linen", .00025).rotation_euler.z = .12*i
    for x in (-.391,.255,.305):
        rod("Bamboo splint", (x,-.29,.005), (x+.075,-.149,.005), .0036, "oak")
    section("03 | Oiled paper and red silk")
    umbrella(action)
    section("04 | Task lamp")
    x,y = .206,.29
    lathe("Lamp base", (x,y,0), [(.084,0),(.085,.009),(.065,.021),(.015,.035)], "iron")
    rod("Stem", (x,y,.023),(x,y,.59), .008,"gold")
    rod("Arm", (x,y,.59),(.117,.14,.65), .008,"gold")
    shade = obj("Enamel shade", pos=(.117,.14,.65))
    shade.rotation_euler = (-.18,.17,0)
    lathe("Jade enamel", (0,0,0), [(.125,-.124),(.126,-.119),(.062,-.048),(.033,-.02),
                                    (.027,.012),(.022,.012),(.028,-.024),(.122,-.124)],
          "leaf", shade, 64, True)
    ring("Gilt rim", (0,0,-.124), .125, .003, "gold", shade)
    oval("Tungsten", (0,0,-.114), (.045,.045,.044), "filament", shade)


def light(scene):
    from lighting import lightkit
    names = ["Tungsten", "Monsoon", "Bounce", "Glint"]
    lightkit.groups(scene.view_layers[0], names)
    world = scene.world = bpy.data.worlds.new("Night / zero environment")
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0
    for name, p, target, size, power, rgb in [
        ("Tungsten", (.09,.096,.492), (0,-.015,0), .168, 9, (1,.57,.255)),
        ("Monsoon", (-.21,.85,.78), (.05,.04,.25), .78, 31, (.18,.55,1)),
        ("Bounce", (-.38,-.69,.69), (.15,.02,.26), .74, 6, (1,.63,.391)),
        ("Glint", (.71,-.4,.76), (.33,.045,.38), .43, 7, (.41,.7,1)),
    ]:
        data = bpy.data.lights.new(name, "AREA")
        data.shape, data.size, data.energy, data.color = "DISK", size, power, rgb
        o = obj(name, data, p)
        o.lightgroup = name
        lightkit.aim(o, target)


def curves(o):
    ad = o.animation_data
    return ad.action.layers[0].strips[0].channelbag(ad.action_slot).fcurves


def keyed_pose(o, p, f):
    o.rotation_mode = 'QUATERNION'
    o.location, o.rotation_quaternion = p.position, p.rotation
    o.keyframe_insert(data_path="location",frame=f)
    o.keyframe_insert(data_path="rotation_quaternion",frame=f)


def puppet(action):
    section("05 | Two strangers")
    coat = dress("Visitor", (-.535,-.013,0), 1.18, "rust")
    dress("Keeper", (.527,.104,0), -1.14, "jade")
    visitor, visitor_eyes = face("Visitor", (-.498,-.018,.415))
    keeper, eyes = face("Keeper", (.49,.074,.413), True)
    mouth = obj("Visitor / lip",pos=LIP,parent=visitor)
    jaw = oval("Lower lip", (0,-.102,-.034),(.017,.004,.003),"rust",visitor)
    section("06 | Hands and key")
    arms = {}
    for name, (s, a, b, branch) in ARMS.items():
        root = obj(name+" / grip")
        palm(root, name, action)
        if name == "Offer":
            rod("Silk grip",(-.049,-.006,.018),(0,-.005,-.005),.009,"skin",root,.0055)
        cloth = "rust" if name == "Visitor" else "jade"
        upper = rod("Upper sleeve", (0,0,0), (0,0,a), .062, cloth, end=.047)
        lower = rod("Forearm", (0,0,0), (0,0,b), .048, cloth, end=.034)
        upper.name, lower.name = name+" / upper", name+" / forearm"
        joint = oval("Elbow", (0,0,0), (.047,.047,.047), cloth)
        for dz, mat in ((.026,"navy"),(.018,"linen"),(.009,"navy")):
            ring("Cuff", (0,0,b-dz), .034, .0049, mat, lower)
        oval("Wrist", (0,0,b), (.025,.025,.025), "skin", lower)
        arms[name] = (root, upper, lower, joint)
    key = obj("Key / rigid body")
    brass_key(key)
    for f in FRAMES:
        keyed_pose(key, action.key(f), f)
        for name, (root, upper, lower, joint) in arms.items():
            keyed_pose(root, action.pose(name, f), f)
            w = action.wrist(name, f)
            shoulder = action.shoulder(name, f)
            e = elbow(name, w, shoulder)
            joint.location = e
            joint.keyframe_insert(data_path="location",frame=f)
            for o, a,b in ((upper, shoulder, e), (lower, e, w)):
                q = (Vector(b)-Vector(a)).to_track_quat("Z","Y")
                if f and q.dot(o.rotation_quaternion) < 0:
                    q.negate()
                keyed_pose(o, Pose(a, q), f)
        r, cut, take = action.release, action.thread_cut, action.pickup
        keyed_pose(coat, action.coat(f), f)
        keyed_pose(visitor, action.head(f), f)
        jaw.location.z = -.034-.006*(ease(f,cut-9,cut-4)-ease(f,cut-3,cut))
        jaw.keyframe_insert(data_path="location",frame=f)
        invite = ease(f,action.offer_start-4,action.offer_end)-ease(f,cut+2,cut+17)
        nod = ease(f,take-9,take)-ease(f,take,take+14)
        glance = ease(f,r-34,r-16)-ease(f,r-10,r+1)
        keeper.rotation_euler = (.55-.36*glance-.29*invite+.13*nod, .045*invite,
                                 -1.22-.14*invite-.11*glance+.12*nod)
        keeper.keyframe_insert(data_path="rotation_euler",frame=f)
        for eye in eyes+visitor_eyes:
            time = r+1 if eye in eyes else cut+2
            eye.scale.z = 1-.94*(ease(f,time-2,time)-ease(f,time,time+3))
            eye.keyframe_insert(data_path="scale",frame=f)
            base = .043 if eye.location.x > 0 else -.043
            eye.location.x = base + (-.004*invite+.003*nod if eye in eyes else .003*action.lean(f))
            eye.location.z = (.032+.006*invite+.006*glance-.003*nod if eye in eyes
                              else .035-.005*action.lean(f))
            eye.keyframe_insert(data_path="location",frame=f)
    for o in group.objects:
        if o.animation_data:
            for curve in curves(o):
                for k in curve.keyframe_points:
                    k.interpolation = 'LINEAR'
                curve.update()


def cameras(scene, action):
    section("07 | D04")
    r, c, t = action.release, action.thread_cut, action.pickup
    size = (scene.render.resolution_x, scene.render.resolution_y)
    for name, stop in zip(CAMERAS, (5.6, 8, 4)):
        keys = []
        for f in FRAMES:
            dolly = ease(f,0,FRAMES[-1])
            up = ease(f,r+1,action.offer_end)-ease(f,c+5,c+25)
            if name == "Cam_Wide":
                eye = mix((-.077,-2.04,.677),(.075,-1.918,.64),dolly)
                target, lens = (0,.046,.208), 44
                marks = (action.placement-15, action.placement+19, (-.49,-.02,.46), TABLE.position)
            elif name == "Cam_Hands":
                eye = mix((-.016,-.47,.378),(-.021,-.711,.328),up)
                target = mix((.003,.014,.027),(-.117,-.054,.211),up)
                lens = 52-6*up
                marks = ((r+3,action.offer_end,TABLE.position,BITE) if f < c+5 else
                         (c+5,c+25,BITE,TABLE.position))
            else:
                # See the giver in profile and the keeper's reaction in the same line of sight.
                eye = mix((-.61,-1.14,.49),(-.55,-1.04,.455),dolly)
                target = mix((.229,.038,.339),(.107,.013,.307),up)
                lens = 42-4*up
                marks = ((r-18,r+1,TABLE.position,(.401,.049,.444)) if f < r+2 else
                         (r+2,c-2,(.401,.049,.444),BITE))
            optics = cine.Pinhole(size, lens, fit="HORIZONTAL")
            world = cine.look_at(eye,target)
            focus = cine.pull_focus(f,*marks[:2],world,*marks[2:])
            keys.append(cine.Key(f,eye,target,optics,focus))
        cam = cine.camera(group, name, keys, fstop=stop)
        cam.data.clip_start = .005
        cam.data.dof.aperture_blades = 7
        cam.data.display_size = .1
    scene.camera = bpy.data.objects[CAMERAS[0]]


def build(order="linger", resolution=(1280,720)):
    global bpy, Vector
    import bpy
    from mathutils import Vector
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.name = "KEY | " + order
    s.render.engine = "CYCLES"
    s.render.fps, s.render.fps_base = 24, 1
    s.frame_start, s.frame_end = 0, 215
    s.render.resolution_x, s.render.resolution_y = resolution
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = 'PNG'
    s.render.image_settings.color_mode = 'RGB'
    s.render.image_settings.color_depth = '8'
    s.render.filepath = "//frames/"
    s.cycles.max_bounces = 5
    s.cycles.use_denoising = True
    s.cycles.use_adaptive_sampling = False
    s.view_settings.view_transform = 'AgX'
    s.view_settings.look = 'AgX - Medium High Contrast'
    s["order"] = order
    action = Action(order)
    action.check()
    palette()
    stage(action)
    light(s)
    puppet(action)
    cameras(s,action)
    for f, name in [(action.placement,"Placement"), (action.release,"Release"), (action.offer_start,"Offer"),
                    (action.thread_cut,"Bite"), (action.pickup,"Pickup")]:
        s.timeline_markers.new(name,frame=f)
    s.frame_set(action.release)
    microsurface.calibrate(M["brass"], s)
    return s
