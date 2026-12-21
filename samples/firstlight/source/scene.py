"""First Light • native, seekable 24 fps Cycles set. Dimensions in metres."""
from math import cos, pi, sin, tau
from pathlib import Path
import sys

sys.dont_write_bytecode = True
LAB = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(LAB/'collections'/p) for p in ('camera','animation','mechanics','lighting')]
import bpy
from mathutils import Vector
import cine, motion, kinematics as kin
import microsurface, volume, lightkit, optics_nodes, barndoor

GATE = Vector((.276,-.048,0))
DIAL = Vector((.396,-.168,-.300))
NAMES = ('Cam_Mech','Cam_Dial')
GROUPS = ('MorningSun','RimBronze','HallFill')


def xyz(r,a,z=0):
    return (r*cos(a),r*sin(a),z)


def group(name):
    c=bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    return c


def finish(name, color, metal, rough, texture=0., glow=0.):
    m=bpy.data.materials.new(name)
    m.diffuse_color=(*color,1)
    t=m.node_tree
    bs=t.nodes.get('Principled BSDF')
    bs.inputs['Base Color'].default_value=(*color,1)
    bs.inputs['Metallic'].default_value=metal
    bs.inputs['Roughness'].default_value=rough
    if glow:
        bs.inputs['Emission Color'].default_value=(*color,1)
        bs.inputs['Emission Strength'].default_value=glow
    if texture:
        noise=t.nodes.new('ShaderNodeTexNoise')
        noise.location=(-680,80)
        noise.inputs['Scale'].default_value=texture
        noise.inputs['Detail'].default_value=5
        noise.inputs['Roughness'].default_value=.63
        tex=t.nodes.new('ShaderNodeTexCoord')
        tex.location=(-910,80)
        t.links.new(tex.outputs['Object'],noise.inputs['Vector'])
        ramp=t.nodes.new('ShaderNodeValToRGB')
        ramp.location=(-420,240)
        for p,v,e in zip((.26,.74),(.35,1.3),ramp.color_ramp.elements):
            e.position=p
            e.color=(*(k*v for k in color),1.)
        t.links.new(noise.outputs['Fac'],ramp.inputs[0])
        t.links.new(ramp.outputs[0],bs.inputs['Base Color'])
        bump=t.nodes.new('ShaderNodeBump')
        bump.location=(-350,-60)
        bump.inputs['Distance'].default_value=.00017
        bump.inputs['Strength'].default_value=.25
        t.links.new(noise.outputs['Fac'],bump.inputs['Height'])
        t.links.new(bump.outputs['Normal'],bs.inputs['Normal'])
    return m


def metric_uv(mesh):
    uv=mesh.uv_layers.new(name='UVMap')
    for f in mesh.polygons:
        n=f.normal
        axis=max(range(3),key=lambda i:abs(n[i]))
        for i in f.loop_indices:
            p=mesh.vertices[mesh.loops[i].vertex_index].co
            uv.data[i].uv=(p[(axis+1)%3],p[(axis+2)%3]*(1 if n[axis]>0 else -1))


def bevel(obj,r):
    if r:
        mod=obj.modifiers.new('Hand broken edge','BEVEL')
        mod.width=r
        mod.segments=3
        mod.harden_normals=True
        mod.limit_method='ANGLE'
        obj.modifiers.new('Face normals','WEIGHTED_NORMAL')


def solid(c,name,p,verts,faces,mat,r=0.,parent=None,spin=0.):
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],faces)
    mesh.update()
    if mat.get('slope_filter'):metric_uv(mesh)
    mesh.materials.append(mat)
    o=bpy.data.objects.new(name,mesh)
    c.objects.link(o)
    if parent:o.parent=parent
    o.location=p
    o.rotation_euler.z=spin
    bevel(o,r)
    return o


def plate(c,name,p,path,h,mat,r=0.,parent=None,spin=0.):
    n=len(path)
    vs=[(x,y,z) for z in (-h/2,h/2) for x,y in path]
    faces=[tuple(reversed(range(n))),tuple(range(n,2*n))]
    faces.extend((i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n))
    return solid(c,name,p,vs,faces,mat,r,parent,spin)


def box(c,name,p,size,mat,r=.0003,parent=None,spin=0.):
    x,y,z=size
    return plate(c,name,p,[(i*x/2,j*y/2) for i,j in ((-1,-1),(1,-1),(1,1),(-1,1))],
                 z,mat,r,parent,spin)


def ring(c,name,p,outer,inner,h,mat,r=.00012,parent=None,n=128):
    if not inner:
        return plate(c,name,p,[xyz(outer,i*tau/n)[:2] for i in range(n)],h,mat,r,parent)
    vs=[xyz(rad,i*tau/n,z) for i in range(n)
        for rad,z in ((inner,-h/2),(outer,-h/2),(outer,h/2),(inner,h/2))]
    faces=[]
    for i in range(n):
        for j in range(4):
            a,b=i*4,(i+1)%n*4
            k=(j+1)%4
            faces.append((a+j,b+j,b+k,a+k))
    return solid(c,name,p,vs,faces,mat,r,parent)


def marks(c,name,p,radius,count,length,width,h,mat,*,every=1,phase=0,parent=None):
    """A single editable mesh with discrete dial teeth, measured from the outer edge."""
    vs,fs=[],[]
    for i in range(count):
        a=phase+tau*i/count
        l=length*(1 if i%every==0 else .47)
        w=width*(1 if i%every==0 else .55)
        j=len(vs)
        for z in (-h/2,h/2):
            for x,y in ((radius-l,-w),(radius,-w),(radius,w),(radius-l,w)):
                vs.append((x*cos(a)-y*sin(a),x*sin(a)+y*cos(a),z))
        for face in ((3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)):
            fs.append(tuple(j+k for k in face))
    return solid(c,name,p,vs,fs,mat,min(width*.28,h*.28),parent)


def line(c,name,p,path,mat,r):
    data=bpy.data.curves.new(name,'CURVE')
    data.dimensions='3D'
    data.bevel_depth=r
    data.bevel_resolution=3
    data.use_fill_caps=True
    spline=data.splines.new('POLY')
    spline.points.add(len(path)-1)
    for pt,v in zip(spline.points,path):pt.co=(*v,1.)
    o=bpy.data.objects.new(name,data)
    o.location=p
    c.objects.link(o)
    data.materials.append(mat)
    return o


def palette():
    tile=microsurface.assets(pitch=.000079,angle=24)
    bronze=microsurface.bronze(tile,'Filtered')
    bronze['slope_filter']=True
    controls=bronze.node_tree.nodes['Controls'].inputs
    for k,v in [('Patina',.72),('Scratches',.77),('Roughness',.265),('Contact',.91)]:
        controls[k].default_value=v
    for pair in tile['maps'].values():
        for image in pair:image.pack()
    wood=microsurface.timber()
    wood.node_tree.nodes['Controls'].inputs['Ring pitch'].default_value=.0022
    return dict(bronze=bronze,wood=wood,
                gold=finish('Pale gold • chased',(.82,.445,.117),.86,.245,255),
                brass=finish('Smoked brass',(.405,.163,.038),.73,.34,125),
                dark=finish('Oil black • cast iron',(.029,.033,.034),.65,.37,180),
                blue=finish('Malachite lacquer',(.014,.088,.083),.48,.4,77),
                ground=finish('Blue black • hammered back',(.018,.040,.047),.52,.44,100),
                cinnabar=finish('Cinnabar',(.37,.029,.007),.21,.27,148),
                ember=finish('Amber • recessed pilot slits',(1.,.266,.04),.25,.24,glow=2.8))


def t01(t):
    t=min(1.,max(0.,t))
    return t*t*(3-2*t)


def load(f):
    # Stone is at its first motion at native F8 and seats at F42.
    return motion.weight('stone',8+(f-6)*34/38).value


def shaft(f):
    # The pawl withdraws 5.65 mm in F44..46. The cam still dwells at .14.
    phase=.014+.066*load(f)+.06*t01((f-44)/2)
    phase+=.25*t01((f-54)/32)+.045*t01((f-86)/33)
    return tau*3.5*phase


def pawl_clearance_profile():
    """Measure the release and shutter travel at each integer frame without building a set.

    F46 is the pawl release cue, the first frame of positive clearance (+0.848 mm).
    Withdrawal starts after F44. There is no fresh seating impact at F46. The
    release permits shutter opening after the cam dwell through F54.

    clearance_mm measures the pawl tip along +X relative to the swept tooth
    crest (12 modules in kin.build_mechanism). A negative margin places the tip
    inside the notch envelope and does not imply surface penetration.
    withdrawal_mm and shutter_mm are displacements from the F0 pose.
    """
    drive = kin.Drive()
    rest = drive.solve(shaft(0))
    profile = {}
    for f in range(120):
        joints = drive.solve(shaft(f))
        tip = joints['Pawl'].xy[0]
        crest = joints['Index'].xy[0] + 12 * drive.module
        profile[f] = dict(
            clearance_mm=1000 * (tip - crest),
            withdrawal_mm=1000 * (tip - rest['Pawl'].xy[0]),
            shutter_mm=1000 * (joints['Blade 0'].xy[0] - rest['Blade 0'].xy[0]),
        )
    return profile


def linear(o):
    ad=o.animation_data
    for fc in ad.action.layers[0].strips[0].channelbag(ad.action_slot).fcurves:
        for pt in fc.keyframe_points:pt.interpolation='LINEAR'
        fc.update()


def mechanism(c,m):
    drive=kin.Drive()
    joints=kin.build_mechanism(c,drive,'FL')
    for key,obj in joints.items():
        material=('blue' if key=='Carrier' else 'gold' if key in ('Pawl','Follower')
                  else 'dark' if key.startswith('Blade') else 'bronze')
        obj.data.materials[0]=m[material]
        if material=='bronze':metric_uv(obj.data)
        bevel(obj,.000115 if key.startswith(('Planet','Sun','Ring')) else .00021)
        obj['joint']=key
    kin.bake(joints,drive,[(f,shaft(f)) for f in range(120)])
    # A radial hardwood pull-rod ends at the pawl. Before release the spring
    # compresses in its collar. The collar clears the full stroke.
    pawl=joints['Pawl']
    box(c,'Keeper • shoulder',(.014,0,.0027),(.004,.006,.005),m['brass'],.00045,pawl)
    tongue=box(c,'Sliding key • oak',(.034,0,.0027),(.005,.005,.036),m['wood'],.0004,pawl)
    tongue.rotation_euler.y=pi/2
    ring(c,'Lock pin',(.014,0,.0061),.00175,0,.0018,m['gold'],.00018,pawl,n=32)
    box(c,'Scribe • pawl',(.014,0,.00708),(.0025,.00043,.00016),m['dark'],0,pawl,.36)
    beam=box(c,'Stringer • strain',(0,.048,.003),(.018,.021,.152),m['wood'],.001)
    beam.rotation_euler.y=pi/2
    # Visible lost motion inside a hollow sleeve surrounding the sliding oak tongue.
    for f in range(120):
        beam.location.x=.337+.005*load(f)
        beam.keyframe_insert(data_path='location',index=0,frame=f)
    linear(beam)
    for side in (-1,1):
        box(c,'Mortise cheek',(.0,side*.005,-.089),(.009,.003,.026),m['wood'],.0003,beam)
    for x in (-.099,-.084):
        box(c,'Ferrule bridge',(-.0054,0,x),(.0016,.013,.003),m['gold'],.0003,beam)
        box(c,'Ferrule sole',(.0054,0,x),(.0016,.013,.003),m['brass'],.0003,beam)
    # A captured coil takes up the lost motion. Ends seat against the two oak faces.
    spring=line(c,'Return spring',(.05236,0,.0027),
                [(i*.024/208,.00237*cos(i*tau/26),.00237*sin(i*tau/26))
                 for i in range(209)],m['gold'],.00036)
    spring.parent=pawl
    for f in range(120):
        gap=.337+.005*load(f)-.076-drive.solve(shaft(f))['Pawl'].xy[0]-.052
        spring.scale.x=gap/(.024+.00072)
        spring.location.x=.052+.00036*spring.scale.x
        for prop in ('scale','location'):spring.keyframe_insert(data_path=prop,index=0,frame=f)
    linear(spring)
    for name,rad in [('Sun',.026),('Index',.025),('Cam',.023)]+[(f'Planet {i}',.017) for i in range(4)]:
        parent=joints[name]
        height=.006 if name in ('Index','Cam') else .003
        for r,ratio,mat in ((rad, .94,'gold'),(rad*.925,.67,'blue'),(rad*.64,.59,'brass')):
            ring(c,'Wheel • inlay',(0,0,height+.00038),r,r*ratio,.00074,m[mat],parent=parent,n=72)
        marks(c,'Division',(0,0,height+.00086),rad*.90,36,rad*.175,.00033,.00044,m['gold'],every=3,parent=parent)
        ring(c,'Axle',(0,0,height+.00097),rad*.46,0,.00194,m['brass'],.0005,parent,n=64)
        ring(c,'Hex cap',(0,0,height+.00255),rad*.25,0,.00125,m['gold'],.00018,parent,n=6)
        box(c,'Slot',(0,0,height+.0032),(rad*.32,.00075,.00010),m['dark'],.00002,parent,.55)
    for i in range(8):
        blade=joints[f'Blade {i}']
        box(c,'Amber seam',(.030,.006,.00191),(.021,.00055,.00022),m['brass'],.000075,blade)
    # An actual through-hole. Neither this annulus nor the shutter is a gobo card.
    ring(c,'Light well',(*GATE.xy,-.013),.188,.029,.005,m['dark'],.0006)
    for rad,inner,z,h,mat in ((.053,.032,.0075,.006,'brass'),(.050,.033,.011,.001,'blue'),
                            (.034,.031,.011,.002,'gold'),(.052,.051,.011,.0015,'gold')):
        ring(c,'Gate • lip',(*GATE.xy,z),rad,inner,h,m[mat],.0003)
    marks(c,'Gate • divisions',(*GATE.xy,.0118),.048,96,.009,.00057,.00055,m['gold'],every=4)
    for i in range(8):
        x,y,z=GATE+Vector(xyz(.043,i*pi/4+.16,.0126))
        ring(c,'Gate • rivet',(x,y,z),.00225,0,.0021,m['brass'],.0005,n=16)
    for x in (.110,.204):
        box(c,'Bed • rail',(x,.002,-.027),(.026,.236,.022),m['wood'],.0015)
    box(c,'Lacquer bed',(.064,0,-.008),(.312,.244,.004),m['ground'],.0015)
    for y in (.134,-.134):
        box(c,'End beam',(.097,y,.001),(.020,.023,.394),m['wood'],.001).rotation_euler.y=pi/2
        box(c,'Banding',(.097,y,.0116),(.391,.002,.0012),m['brass'])
    # A dark bridge under the wheels picks out the transmission axis. Keep the
    # structural depth below the lowest moving gear, well clear of the aperture.
    for y in (-.083,.083):
        box(c,'Bridge shoe',(.162,y,-.0049),(.106,.008,.002),m['blue'])
        box(c,'Bridge thread',(.162,y,-.0038),(.099,.00063,.00023),m['brass'],.00006)
        for x in (.114,.21):
            ring(c,'Bridge bolt',(x,y,-.0022),.0027,0,.0034,m['gold'],.00026,n=8)
    for offset in (-.002,.002):
        box(c,'Fluted cradle',(.105+offset,0,-.0041),(.0013,.127,.0036),m['brass'])
    for x in (.114,.209):
        for y in (-.066,.066):
            ring(c,'Pivot',(x,y,-.0045),.0046,0,.003,m['brass'],.0004,n=32)
            ring(c,'Set screw',(x,y,-.0021),.00235,0,.0018,m['gold'],.00025,n=6)
    box(c,'Rear sill',(.094,.192,-.042),(.674,.087,.044),m['ground'],.002)
    return joints,drive


def sundial(c,m):
    # Inlaid rays grow out of the hammered field. No animated material switches.
    def at(z):return DIAL+Vector((0,0,z))
    box(c,'Oxidised field',at(-.023),(.73,.55,.022),m['ground'],.006)
    for sign in (-1,1):
        x=DIAL.x+sign*.171
        box(c,'Tenon', (x,DIAL.y,-.308),(.037,.027,.49),m['wood'],.002).rotation_euler.x=pi/2
        for y in (-.102,.102):
            box(c,'Binding',(x,DIAL.y+y,-.308),(.038,.014,.029),m['brass'],.001)
        for off in (.116,.127):
            box(c,'Ruling',(DIAL.x+sign*off,DIAL.y,-.311),(.0014,.46,.0017),m['brass'])
    for outer,inner,z,h,mat in [
            (.098,0,-.008,.008,'brass'),(.096,.079,-.002,.004,'bronze'),
            (.093,.082,.0002,.0006,'blue'),(.095,.094,.0006,.0015,'gold'),
            (.081,.0785,.0002,.002,'gold'),(.078,0,-.0021,.0036,'ground'),
            (.076,.074,.0005,.0016,'bronze'),(.068,.0673,.00005,.0007,'gold'),
            (.049,.0483,.00025,.0011,'brass'),(.034,.0315,.001,.0026,'gold'),
            (.031,.026,.00045,.0015,'blue'),(.026,.024,.001,.0026,'brass')]:
        ring(c,'Dial • concentric chase',at(z),outer,inner,h,m[mat],min(h*.25,.00042),n=192)
    marks(c,'Ninety-six divisions',at(.00098),.092,96,.008,.00076,.00095,m['gold'],every=4)
    marks(c,'Heart • minute cuts',at(.00175),.030,60,.0032,.00049,.0011,m['gold'],every=5)
    # Sculpted, folded spear points. Each ridge sends its two flanks to different lights.
    for i in range(24):
        a=i*tau/24+.04
        long=i%2==0
        tip=.065 if long else .051
        w=.0056 if long else .0028
        verts=[(.0345,0,.0001),(.042,-w,.0001),(tip,.0015,.0001),(.041,w,.0001),
               (.043,.0006,.0041 if long else .002)]
        faces=[(0,3,2,1),(0,1,4),(1,2,4),(2,3,4),(3,0,4)]
        solid(c,'Solar relief',DIAL,verts,faces,m['bronze' if long else 'gold'],.00015,spin=a)
        if not long:
            path=[xyz(.054+.010*t,a-.048*sin(pi*t),.00046) for t in (j/18 for j in range(19))]
            line(c,'Flame • filigree',DIAL,path,m['brass'],.00064)
        ring(c,'Calendar pearl',DIAL+Vector(xyz(.071,a,.00055)),.00145,0,.00165,
             m['cinnabar' if i%6==0 else 'gold'],.00043,n=18)
    target=ring(c,'Sun • burnished heart',at(.00165),.0238,0,.0039,m['bronze'],.00125,n=144)
    for rad in (.019,.0215):
        ring(c,'Incised line',at(.00369),rad,rad-.00055,.00024,m['gold'],.00008)
    # Low ridge of paired cloud-scrolls outside the reading circle.
    for side in (-1,1):
        for j in (-1,0,1):
            center=DIAL+Vector((side*.119,j*.072,-.0106))
            for sign in (-1,1):
                path=[]
                for k in range(121):
                    t=k/120
                    a=t*2.65*pi
                    radius=.022*(1-.84*t)
                    path.append((side*(radius*cos(a)-.001),sign*(.021+radius*sin(a)),0))
                line(c,'Cloud • spiral',center,path,m['brass'],.00122)
    # Small fixed practicals feed only the Emit pass. The dial has no emission.
    for side in (-1,1):
        for j in range(5):
            p=DIAL+Vector((side*.145,(j-2)*.019,-.0111))
            box(c,'Amber • inset',p,(.0011,.009,.0014),m['ember'],.00028)
    return target


def cameras(c):
    keys=[[],[]]
    for f in range(120):
        t=t01(f/119)
        eye=(.108+.078*t,-.307+.078*t,.229-.04*t)
        aim=(.161+.056*t,.004-.017*t,.003)
        world=cine.look_at(eye,aim)
        focus=cine.pull_focus(f,10,41,world,(.11,-.048,.002),(.198,.048,.004))
        if f>46:
            focus=cine.pull_focus(f,46,72,world,(.198,.048,.004),GATE)
        keys[0].append(cine.Key(f,eye,aim,cine.Pinhole(fit='HORIZONTAL',lens=46+3*t),focus))
        eye=(.177+.137*t,-.442+.047*t,.157-.061*t)
        aim=DIAL+Vector((-.033*(1-t),.012*(1-t),.016*(1-t)))
        world=cine.look_at(eye,aim)
        focus=cine.pull_focus(f,45,76,world,DIAL+Vector((-.075,-.039,.017)),DIAL)
        keys[1].append(cine.Key(f,eye,aim,cine.Pinhole(fit='HORIZONTAL',lens=47+7*t),focus))
    cams=[]
    for name,track,fstop in zip(NAMES,keys,(8.8,7.1)):
        cam=cine.camera(c,name,track,fstop=fstop)
        cam.data.clip_start=.006
        cam.data.clip_end=8.
        cams.append(cam)
    return cams


def lamp(c,name,group,p,aim,width,height,energy,rgb):
    data=bpy.data.lights.new(name,'AREA')
    data.shape='RECTANGLE'
    data.size=width
    data.size_y=height
    data.color=rgb
    data.energy=energy
    o=bpy.data.objects.new(name,data)
    c.objects.link(o)
    o.location=p
    o.lightgroup=group
    lightkit.aim(o,aim)
    return o


def add_build_options(parser):
    parser.add_argument('--no-stylized-sweep', action='store_true',
                        help='Build a new scene without the 0.038 W medallion accent.')


def lighting(s,c,target,*,stylized_sweep=True):
    # The 6.8 W morning sun (01 • Aperture key in MorningSun) is physically
    # occluded by the eight shutter blades. Its power stays fixed as they open.
    lightkit.groups(bpy.context.view_layer,GROUPS)
    sun=lamp(c,'01 • Aperture key','MorningSun',GATE+.35*(GATE-DIAL),DIAL,
             .0045,.0045,6.8,(1.,.619,.264))
    barndoor.install(sun,'physical',replace=True,Protect=0.,Focus=.080,Left=.023,Right=.023,Top=.023,Bottom=.023,
                     Soft_L=.002,Soft_R=.002,Soft_T=.002,Soft_B=.002,Round=.83)
    lamp(c,'02 • East clerestory','RimBronze',(.079,.185,.17),(.155,0,.003),
         .225,.052,1.65,(1.,.578,.273))
    lamp(c,'03 • Steel sky','HallFill',(.25,-.105,.265),(.13,.002,0),
         .38,.15,1.2,(.47,.724,1.))
    lamp(c,'04 • Edge shaft','RimBronze',(.354,.06,.085),(.20,.048,.004),
         .036,.055,.34,(1.,.422,.128))
    lamp(c,'05 • Spill under lintel','HallFill',(.565,-.25,-.089),DIAL,
         .26,.086,.49,(.35,.633,1.))
    lamp(c,'06 • Reflected sky','HallFill',(.405,.046,-.163),DIAL,
         .24,.022,.12,(.30,.65,.82))
    # 07 • Sweep is a 0.038 W stylized specular accent for medallion readability.
    # It sits below the shutter, separate from the physically occluded morning beam.
    if stylized_sweep:
        strip=lamp(c,'07 • Sweep','RimBronze',(.42,-.12,-.1),DIAL,.10,.009,.038,(1.,.66,.34))
        graph=bpy.context.evaluated_depsgraph_get()
        point=DIAL+Vector((0,0,.00360))
        binding=lightkit.bind_surface(target,graph,point,(0,0,1))
        report=lightkit.sweep_strip(s,graph,strip,binding,(64,92,119),distance=.195,width=.039,
                                   length=.44,axis=(.3,1,0),speed=.47,easing='SMOOTH')
        if any(r['camera_blocker'] for r in report):
            raise RuntimeError('Blocked sun-dial sightline')
        # Confine the moving strip to the medallion, never the surrounding timber.
        barndoor.install(strip,'physical',replace=True,Protect=0.,Focus=.134,Left=.058,Right=.058,Top=.058,Bottom=.058,
                         Soft_L=.02,Soft_R=.02,Soft_T=.02,Soft_B=.02,Round=.66)
    # No clear sphere riding with the camera. Keep the foreground dry in world space.
    fog,node=volume.material('First Light • dust',T=.69,Distance=.30,Albedo=.91,Anisotropy=.15,
                             Floor=-.317,Height_scale=.57,Top=-.007,Top_fade=.03,
                             Axis=(0,1,0),Start=-.252,End=.048,Edge=.05,
                             Texture=.34,Frequency=18.,Velocity=(.005,-.002,.002))
    volume.clock(s,node,0,119)
    volume.domain(c,(.16,-.26,-.329),(.62,.058,-.004),fog)


def compositor(s,width):
    layer=bpy.context.view_layer
    layer.use_pass_emit=True
    layer.cycles.use_pass_volume_direct=True
    layer.update_render_passes()
    node=optics_nodes.install(s,width=width)
    tree=s.compositing_node_group
    src=next(n for n in tree.nodes if n.type=='R_LAYERS')
    out=next(n for n in tree.nodes if n.type=='GROUP_OUTPUT')
    emit=next(o for o in src.outputs if o.enabled and o.name in ('Emit','Emission'))
    tree.links.new(src.outputs['Image'],node.inputs['Beauty'])
    tree.links.new(emit,node.inputs['Emission'])
    tree.links.new(node.outputs['Image'],out.inputs['Image'])
    node.inputs['Diffusion'].default_value=.10
    node.inputs['Halation'].default_value=.054
    node.location=(-85,0)
    s.render.use_compositing=True


def build(width,height,samples,*,stylized_sweep=True):
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('Build only in a fresh background process')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s=bpy.context.scene
    s.name='First Light'
    s.frame_start,s.frame_end=0,119
    s.render.fps,s.render.fps_base=24,1.
    s.render.engine='CYCLES'
    s.render.resolution_x,s.render.resolution_y=width,height
    s.render.resolution_percentage=100
    s.render.image_settings.file_format='PNG'
    s.render.image_settings.color_mode='RGB'
    s.render.image_settings.color_depth='16'
    s.render.filepath='//renders/'
    s.cycles.samples=samples
    s.cycles.max_bounces=5
    s.cycles.use_denoising=True
    s.cycles.denoiser='OPENIMAGEDENOISE'
    s.cycles.use_adaptive_sampling=False
    s.cycles.shading_system=False
    volume.sampling(s,bounces=0)
    s.view_settings.view_transform='AgX'
    s.view_settings.look='AgX - Medium High Contrast'
    s.world=bpy.data.worlds.new('No ambient lift')
    s.world.node_tree.nodes.get('Background').inputs['Strength'].default_value=0.
    m=palette()
    joints,drive=mechanism(group('01  /  Bronze train'),m)
    target=sundial(group('02  /  Solar relief'),m)
    cams=cameras(group('03  /  Cameras'))
    s.camera=cams[1]
    s.frame_set(92)
    lighting(s,group('04  /  Dawn'),target,stylized_sweep=stylized_sweep)
    compositor(s,width)
    for f,name in [(6,'Strain'),(44,'Seat'),(46,'Latch'),(54,'First gap'),(76,'Read'),
                   (86,'Open')]:
        s.timeline_markers.new(name,frame=f)
    if stylized_sweep:s.timeline_markers.new('Glint',frame=92)
    s['firstlight_version']=1
    s['bpm']=96
    s['clearance_m']=min(drive.clearance().values())
    s['lab_bronze']=m['bronze'].name
    s['audio_rate']=48000
    microsurface.calibrate(m['bronze'],s)
    bpy.ops.file.pack_all()
    return s


def preflight(s):
    """Measure aperture coverage, keyed rigid motion and inter-part overlaps before saving."""
    from mathutils.bvhtree import BVHTree
    from itertools import combinations
    parts=[o for o in s.objects if o.get('joint')]
    if len(parts)!=19:raise ValueError('Incomplete mechanism')
    def snapshot(f):
        s.frame_set(f)
        row=[v for o in parts for r in o.matrix_world for v in r]
        for name in NAMES:
            cam=s.objects[name]
            row.extend([cam.data.lens,cam.data.dof.focus_distance])
            row.extend(v for r in cam.matrix_world for v in r)
        return row
    drift=motion.seek_error(snapshot,range(120))
    if drift:raise RuntimeError(('Seek drift',drift))
    # Bevel is inward. Check the outer uncut meshes, including actual fractional keys.
    geo={}
    # Test the moving train against the stage as well as against itself.
    stage=[o for o in parts[0].users_collection[0].objects
           if o.type=='MESH' and not o.parent and not o.get('joint')]
    for o in parts+stage:
        o.data.calc_loop_triangles()
        geo[o]=([v.co.copy() for v in o.data.vertices],[tuple(f.vertices) for f in o.data.loop_triangles])
    pairs=list(combinations(parts,2))+[(a,b) for a in parts for b in stage]
    for i in range(239):
        s.frame_set(i//2,subframe=(i%2)/2)
        trees={o:BVHTree.FromPolygons([o.matrix_world@p for p in vs],ts,all_triangles=True)
               for o,(vs,ts) in geo.items()}
        for a,b in pairs:
            if trees[a].overlap(trees[b]):raise RuntimeError(('Interference',a.name,b.name,i/2))
    graph=bpy.context.evaluated_depsgraph_get()
    area={}
    for f in (0,46,54,70,86,119):
        s.frame_set(f)
        src=s.objects['01 • Aperture key'].location
        hits=[]
        for i in range(-12,13):
            for j in range(-12,13):
                if i*i+j*j>144:continue
                ray=GATE+Vector((i*.0015,j*.0015,0))-src
                hit=s.ray_cast(graph,src,ray.normalized(),distance=ray.length+.0025)
                hits.append(not hit[0])
        area[str(f)]=sum(hits)/len(hits)
    if area['54']>=.1:raise RuntimeError(area)
    if not area['54']<area['70']<area['86'] or area['86']<.80:raise RuntimeError(area)
    # Store actual Lab calibrations for the standalone renderer, without auto-run scripts.
    for name in NAMES:
        s.camera=s.objects[name]
        scale=[]
        for f in range(120):
            s.frame_set(f)
            scale.append(microsurface.calibrate(bpy.data.materials[s['lab_bronze']],s))
        s.camera['pixel_scale']=scale
    s['table_width']=s.render.resolution_x
    s.frame_set(92)
    microsurface.calibrate(bpy.data.materials[s['lab_bronze']],s)
    return dict(seek_max=drift,parts=len(parts),bvh_times=239,pairs_per_sample=len(pairs),intersections=0,
                aperture_open=area,clearance_m=s['clearance_m'])


if __name__ == '__main__':
    # Share one CLI with render.py. Only a fresh --build-blend may change lighting.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import render
    render.run()
