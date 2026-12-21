"""云雷 / Cloud key. Cast bronze mirror, braided cord, and two half-lapped feet.
Geometry in metres. The decorated back faces -Y. All timber grows along local Z.
"""
from math import sin, cos, tau, pi, sqrt, radians
import bpy
from mathutils import Vector as V, Matrix

R, H = .139, .210
PATCH = (-.055, -.019 + .055**2 + .044**2, .044)


def build(scene, bronze, timber):
    def collection(name):
        c = bpy.data.collections.new(name)
        scene.collection.children.link(c)
        return c

    cast = collection('01    云雷  /  Chased back')
    stand = collection('02    榫座  /  Cross lap')
    stage = collection('03    暮色  /  Dusk')

    def obj(name, data, group, at=(0, 0, 0)):
        o = bpy.data.objects.new(name, data)
        group.objects.link(o)
        o.location = at
        return o

    def material(name, rgb, rough, metal=0.):
        m = bpy.data.materials.new(name)
        m.diffuse_color = (*rgb, 1.)
        bs = m.node_tree.nodes['Principled BSDF']
        for key, v in [('Base Color', (*rgb, 1.)), ('Roughness', rough), ('Metallic', metal)]:
            bs.inputs[key].default_value = v
        return m

    rim = material('Burnished gold wire', (.56, .258, .061), .285, .90)
    antique = material('Blackened bronze', (.119, .052, .024), .365, .78)
    jade = material('Inset stone', (.009, .124, .102), .29, .16)
    cord = material('Silk core', (.178, .005, .003), .62)
    braid = material('Cinnabar silk', (.465, .018, .007), .43)
    velvet = material('Ink blue silk sweep', (.006, .013, .018), .64)

    def mesh(name, vs, fs, mat, group, at=(0, 0, 0), smooth=True, uv=False):
        me = bpy.data.meshes.new(name)
        me.from_pydata(vs, [], fs)
        me.materials.append(mat)
        me.update()
        if smooth:
            me.polygons.foreach_set('use_smooth', [True]*len(me.polygons))
        if uv:
            layer = me.uv_layers.new(name='UVMap')
            layer.data.foreach_set('uv', [c for l in me.loops
                                          for c in (vs[l.vertex_index][0], vs[l.vertex_index][2])])
        return obj(name, me, group, at)

    def tubes(name, paths, width, mat, cyclic=False, resolution=1):
        geo = bpy.data.curves.new(name, 'CURVE')
        geo.dimensions = '3D'
        geo.bevel_depth, geo.bevel_resolution = width, resolution
        geo.materials.append(mat)
        for path in paths:
            sp = geo.splines.new('POLY')
            sp.points.add(len(path)-1)
            sp.points.foreach_set('co', [v for p in path for v in (*p, 1.)])
            sp.use_cyclic_u = cyclic
        return obj(name, geo, cast, (0, 0, H))

    def spin(name, profile, mat, at, n=64, group=cast, uv=False):
        vs, fs, prev = [], [], None
        for r, y in profile:
            j = len(vs)
            if r:
                vs.extend((r*cos(tau*i/n), y, r*sin(tau*i/n)) for i in range(n))
            else:
                vs.append((0., y, 0.))
            if prev is not None:
                for i in range(n):
                    k = (i+1) % n
                    if j == prev+1:
                        fs.append((prev, j+i, j+k))
                    elif r == 0.:
                        fs.append((prev+i, j, prev+k))
                    else:
                        fs.append((prev+i, j+i, j+k, prev+k))
            prev = j
        return mesh(name, vs, fs, mat, group, at, uv=uv)

    # Continuous polished field. The rolled mouldings, grooves and bevels
    # physically meet the field, so curvature and contact AO are meaningful.
    profile = [(0, -.023), (.012, -.023), (.014, -.0227), (.015, -.021),
               (.016, -.020), (.018, -.020), (.020, -.021), (.021, -.021),
               (.022, -.0195), (.031, -.0195), (.032, -.0208), (.034, -.0208),
               (.0355, -.019), (.036, -.0177), (.037, -.01763)]
    profile += [(r, -.019+r*r) for r in (i*.001 for i in range(38, 98))]
    profile += [(.098, -.0094), (.0986, -.0103), (.099, -.0126), (.100, -.0136),
                (.1013, -.0138), (.102, -.013), (.103, -.011), (.104, -.0105),
                (.105, -.0119), (.106, -.012), (.107, -.011), (.108, -.0106),
                (.123, -.0106), (.124, -.011), (.125, -.0125), (.126, -.0127),
                (.127, -.011), (.128, -.0102), (.1292, -.0103), (.130, -.0123),
                (.132, -.0148), (.1345, -.0155), (.136, -.0151), (.1375, -.0141),
                (.1387, -.012), (R, -.0104), (R, .0013), (.1383, .0037),
                (.136, .005), (.133, .0046), (.130, .0025), (.129, .002), (0, .002)]
    mirror = spin('Cloud key • bronze field', profile, bronze, (0, 0, H), 384, uv=True)

    def polar(r, y, a):
        return r*cos(a), y, r*sin(a)

    tubes('Drawn wire', [[polar(r, y, j*tau/384) for j in range(384)] for r, y in
          [(.0329, -.02063), (.1008, -.01351), (.1256, -.01241), (.1346, -.01525)]],
          .00049, rim, True)
    # Double returning spirals separated by eight stone-set flanges.
    keys, borders, petals = [], [], []
    for i in range(8):
        a = tau*i/8
        x, y, z = polar(.1155, -.01035, a)
        spin('Bezel', [(0, -.0039), (.005, -.0039), (.006, -.0045),
                       (.0068, -.0038), (.0082, 0), (.0081, .0008), (0, .0008)],
             antique, (x, y, H+z), 36)
        spin('Cabochon', [(0, -.0065), (.0023, -.0061), (.0038, -.0054),
                          (.0046, -.0045), (.00475, -.0036), (0, -.0035)],
             jade, (x, y, H+z), 36)
        borders.append([(x+.0057*cos(k*tau/32), -.01473, z+.0057*sin(k*tau/32)) for k in range(32)])
        for j in range(4):
            c = a+.151+j*.161
            for sign in (-1, 1):
                keys.append([polar(.1155+.001*v, -.01095, c+sign*u/.1155*.001)
                             for u, v in ((.3, -6), (7.65, -6), (7.65, 6), (1.35, 6),
                                          (1.35, -2.8), (4.6, -2.8), (4.6, 2.5))])
        for j in range(2):
            c = a+j*pi/8
            petals.append([polar(.0257+.00425*cos(u), -.01979, c+.132*sin(u)*(.87-.18*cos(u)))
                           for u in (k*tau/24 for k in range(24))])
    tubes('Cloud key • paired thunder scroll', keys, .00093, bronze)
    tubes('Jade setting', borders, .00037, rim, True)
    tubes('Lobed sun', petals, .00089, bronze, True)
    # The arched handle leaves a real aperture for a twin twisted cord.
    tubes('Bridge', [[(0., -.021-.018*sin(a), .0089*cos(a))
                      for a in (pi*k/28 for k in range(29))]], .0058, bronze, resolution=3)
    for side in (-1, 1):
        pts = [V((side*.013*i/14, -.030, .001)) for i in range(14)]
        for k in range(81):
            a = pi*k/80
            pts.append(V((side*(.013+.009*sin(a)-.0129*(k/80)**2),
                          -.030-.003*sin(a), .001-.0185*(1-cos(a)))))
        tubes('Cord', [pts], .00183, cord)
        twist = []
        for j in range(2):
            thread, arc = [], 0.
            for k, p in enumerate(pts):
                t = (pts[min(k+1, len(pts)-1)]-pts[max(0, k-1)]).normalized()
                u = t.cross(V((0,-1,0))).normalized()
                if k:
                    arc += (p-pts[k-1]).length
                a = arc*tau/.007+j*pi
                thread.append(p+.00172*(u*cos(a)+t.cross(u)*sin(a)))
            twist.append(thread)
        tubes('Ply', twist, .00053, braid)
    for i in range(5):
        tubes('Binding', [[(.0043*cos(tau*j/24), -.030+.0035*sin(tau*j/24), -.033-.0011*i)
                           for j in range(24)]], .00072, rim if i in [0,4] else braid, True)
    tubes('Fringe', [[(.0028*cos(i*2.41)+.0035*sin(k*.43+i)*k/10,
                       -.030+.0018*sin(i*2.41)+k*.00072,
                       -.037-.0027*k*(1+.11*cos(i))) for k in range(11)]
                      for i in range(27)], .00055, braid)

    # Extrude a real half-lap profile along its breadth. Build in world
    # coordinates first, then rotate into the mill's local grain frame.
    def plank(name, outline, offset, width, along_x, fillet=.0013):
        count = len(outline)
        lo = min(u for u,v in outline)
        hi = max(u for u,v in outline)
        z = .5*(min(v for u,v in outline)+max(v for u,v in outline))
        axis = 'Y' if along_x else 'X'
        rot = Matrix.Rotation(pi/2 if along_x else -pi/2, 3, axis)
        ctr = V(((lo+hi)/2, offset, z) if along_x else (offset, (lo+hi)/2, z))
        pts = []
        for w in (-width/2, width/2):
            for u,v in outline:
                world = (u, offset+w, v) if along_x else (offset+w, u, v)
                pts.append(rot.transposed()@(V(world)-ctr))
        fs = [tuple(range(count)), tuple(reversed(range(count, 2*count)))]
        for k in range(count):
            j = (k+1) % count
            fs.append((k, k+count, j+count, j))
        if not along_x:
            fs = [tuple(reversed(face)) for face in fs]
        o = mesh(name, pts, fs, timber, stand, ctr, smooth=False)
        o.rotation_euler = rot.to_euler()
        bevel = o.modifiers.new('Planed arrises', 'BEVEL')
        bevel.width, bevel.segments, bevel.harden_normals = fillet, 3, True
        return o

    for sign in (-1., 1.):
        x = sign*.086
        plank('Long foot • cross-cut', [(-.093,.001),(-.050,.001),(-.044,.009),(.046,.009),
              (.051,.001),(.083,.001),(.083,.049),(.076,.055),(.0321,.055),(.0321,.043),
              (-.0321,.043),(-.0321,.055),(-.086,.055),(-.093,.049)], x, .053, False)
        xs = [x-.019+j*.0038 for j in range(11)]
        notch = [(u, H-sqrt(R*R-u*u)) for u in xs]
        plank('Curved seat', [(xs[0],.067),(xs[-1],.067)]+notch[::-1], -.004, .024, True)
        for y in [-.021,.013]:
            plank('Saddle cheek', [(xs[0],.067),(xs[-1],.067)]+[(u,v+.009) for u,v in notch[::-1]],
                  y, .009, True)
        spin('Through peg', [(0,-.003),(.005,-.003),(.006,-.001),(.006,.002),(0,.002)],
             antique, (x,-.025,.083), 32, stand)
        spin('Peg centre', [(0,-.004),(.0026,-.0036),(.003,-.0029),(0,-.0029)],
             rim, (x,-.025,.083), 32, stand)
    plank('Housed rail', [(-.148,.035),(-.140,.029),(-.1126,.029),(-.1126,.043),
          (-.0594,.043),(-.0594,.029),(-.047,.029),(-.036,.039),(.036,.039),(.047,.029),
          (.0594,.029),(.0594,.043),(.1126,.043),(.1126,.029),(.140,.029),(.148,.035),
          (.148,.064),(.140,.067),(-.140,.067),(-.148,.064)], 0., .064, True)
    # Continuous horizon, with a soft pool of cool reflected light.
    sweep = [(-1.,0.),(.21,0.)]+[(.21+.24*sin(i*pi/48),.24*(1-cos(i*pi/48))) for i in range(1,25)]+[(.45,1.2)]
    mesh('Infinity', [(x,y,z) for y,z in sweep for x in (-1.6,1.6)],
         [(i,i+1,i+3,i+2) for i in range(0,len(sweep)*2-2,2)], velvet, stage)

    cam = scene.camera = obj('Dolly arc', bpy.data.cameras.new('62 mm • back plate'), stage)
    cam.data.lens, cam.data.sensor_width, cam.data.clip_start = 62., 36., .01
    # Deliberately pin focus: the two edits must resolve identical detail.
    cam.data.dof.use_dof = False
    for f in range(48):
        t = f/47
        u = t*t*(3-2*t)*.56+.44*t
        theta, elev = radians(-1.5+20*u), radians(7.8+1.4*u)
        dist = .545+.735*u
        target = V((-.016*(1-u), -.013*(1-u), .217-.056*u))
        cam.location = target+dist*V((sin(theta)*cos(elev),-cos(theta)*cos(elev),sin(elev)))
        cam.rotation_euler = (target-cam.location).to_track_quat('-Z','Y').to_euler('XYZ',cam.rotation_euler)
        for attr in ('location','rotation_euler'):
            cam.keyframe_insert(data_path=attr, frame=f)

    def area(name, pos, aim, dims, watts, rgb):
        data = bpy.data.lights.new(name, 'AREA')
        data.energy, data.color = watts, rgb
        data.shape = 'DISK' if len(dims)==1 else 'RECTANGLE'
        data.size = dims[0]
        if len(dims)>1:
            data.size_y = dims[1]
        o = obj(name, data, stage, pos)
        o.rotation_euler = (V(aim)-o.location).to_track_quat('-Z','Y').to_euler()
        return o

    # Round emitter keeps its own elongation out of the brushed highlight.
    area('Honey disc', (-.298885,-.553,.306467), (PATCH[0],PATCH[1],H+PATCH[2]),
         (.062,), .82, (1.,.67,.353))
    area('Blue window', (.405,-.326,.524), (0,0,.173), (.31,.49), 4.65, (.39,.69,1.))
    area('Silk return', (-.122,-.668,.840), (0,0,H), (.68,.44), 4.1, (1.,.79,.56))
    area('Sun on shoulder', (-.37,.166,.504), (0,0,.18), (.115,.35), 7.3, (1.,.48,.168))
    area('End grain', (.247,-.458,.136), (0,-.06,.036), (.26,.107), 1.45, (1.,.62,.32))
    area('Pool', (-.35,.08,.337), (-.19,.42,.16), (.41,.19), 2.45, (.16,.48,.61))
    scene.frame_set(0)
    return dict(mirror=mirror, radius=R, focus=PATCH, patch_radius=.020)
