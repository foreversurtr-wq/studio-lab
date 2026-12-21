"""隙光 / The Sun Wheel. Native millwork, repoussé relief and independently keyed light."""
import math, random, sys, json
from math import sin,cos,pi,sqrt,radians
from pathlib import Path
import bpy, bmesh
from mathutils import Vector as V
from bpy_extras.object_utils import world_to_camera_view
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'collections/lighting'))
import barndoor as bd
import lightkit as lk

TAU=2*pi
rng=random.Random(8597)
Z=.044
SUN=.078
FRONT=.091
groups=('Courtyard','Lattice','Glint','Inlay')
def collection(title):
    c=bpy.data.collections.new(title)
    s.collection.children.link(c)
    return c

def obj(name,data,group,at=(0,0,0),parent=None):
    o=bpy.data.objects.new(name,data)
    group.objects.link(o)
    if parent is not None:
        o.parent=parent
    o.location=at
    return o

def mesh(name,pts,faces,m,c,smooth=True,parent=None):
    geo=bpy.data.meshes.new(name)
    geo.from_pydata(pts,[],faces)
    geo.update()
    geo.materials.append(m)
    if smooth:
        geo.polygons.foreach_set('use_smooth',[True]*len(geo.polygons))
    return obj(name,geo,c,parent=parent)

def box(name,at,size,m,c,bevel=.002,parent=None):
    a,b,d=[x/2 for x in size]
    pts=[(x,y,z) for z in (-d,d) for x,y in [(-a,-b),(a,-b),(a,b),(-a,b)]]
    quads=[(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]
    o=mesh(name,pts,quads,m,c,False,parent)
    o.location=at
    if bevel:
        mod=o.modifiers.new('Planed corners','BEVEL')
        mod.width=bevel
        mod.segments=3
        mod.harden_normals=True
    return o

def stroke(name,paths,rad,m,c,cyclic=False,parent=None):
    geo=bpy.data.curves.new(name,'CURVE')
    geo.dimensions='3D'
    geo.bevel_depth=rad
    geo.bevel_resolution=2
    geo.resolution_u=1
    geo.materials.append(m)
    for line in paths:
        a=geo.splines.new('POLY')
        a.points.add(len(line)-1)
        a.points.foreach_set('co',[u for p in line for u in (*p[:3],1)])
        a.use_cyclic_u=cyclic
        if len(line[0])==4:
            a.points.foreach_set('radius',[v[3] for v in line])
    return obj(name,geo,c,parent=parent)

spheres={}
def dot(at,scale,m,c,parent=None):
    if m.name not in spheres:
        geo=bpy.data.meshes.new('Hammered head')
        b=bmesh.new()
        bmesh.ops.create_icosphere(b,subdivisions=2,radius=1)
        b.to_mesh(geo)
        b.free()
        geo.materials.append(m)
        geo.polygons.foreach_set('use_smooth',[True]*len(geo.polygons))
        spheres[m.name]=geo
    o=obj('Pin',spheres[m.name],c,at,parent)
    o.scale=scale
    return o

def metal(name,colors,rough=.34,alloy=.88,bump=.00006,scale=23):
    m=bpy.data.materials.new(name)
    m.diffuse_color=(*colors[1],1)
    t=m.node_tree
    p=t.nodes.get('Principled BSDF')
    p.inputs['Roughness'].default_value=rough
    p.inputs['Metallic'].default_value=alloy
    p.inputs['Coat Weight'].default_value=.12
    p.inputs['Coat Roughness'].default_value=.24
    add=t.nodes.new
    link=t.links.new
    uv=add('ShaderNodeTexCoord')
    uv.location=(-1040,80)
    for k,sc in enumerate([scale,920]):
        nn=add('ShaderNodeTexNoise')
        nn.location=(-810,180-k*410)
        nn.inputs['Scale'].default_value=sc
        nn.inputs['Detail'].default_value=5 if not k else 2.5
        nn.inputs['Roughness'].default_value=.69
        link(uv.outputs['Object'],nn.inputs[0])
        if not k:
            ramp=add('ShaderNodeValToRGB')
            ramp.location=(-568,205)
            ramp.label='Oxides  /  worn alloy'
            cr=ramp.color_ramp
            cr.elements.remove(cr.elements[1])
            for i,(a,rgb) in enumerate(zip((.29,.465,.58,.72),colors)):
                e=cr.elements.new(a) if i else cr.elements[0]
                e.position=a
                e.color=(*rgb,1)
            link(nn.outputs[0],ramp.inputs[0])
            link(ramp.outputs[0],p.inputs['Base Color'])
            mapnode=add('ShaderNodeMapRange')
            mapnode.location=(-560,-99)
            mapnode.inputs['To Min'].default_value=rough+.11
            mapnode.inputs['To Max'].default_value=max(.08,rough-.11)
            link(nn.outputs[0],mapnode.inputs[0])
            link(mapnode.outputs[0],p.inputs['Roughness'])
        elif bump:
            relief=add('ShaderNodeBump')
            relief.location=(-280,-280)
            relief.inputs['Strength'].default_value=.27
            relief.inputs['Distance'].default_value=bump
            link(nn.outputs[0],relief.inputs['Height'])
            link(relief.outputs[0],p.inputs['Normal'])
    return m

def timber(name,axis,dark):
    m=bpy.data.materials.new(name)
    t=m.node_tree
    bs=t.nodes.get('Principled BSDF')
    bs.inputs['Coat Weight'].default_value=.19
    bs.inputs['Coat Roughness'].default_value=.35
    bs.inputs['Roughness'].default_value=.46
    add=t.nodes.new
    wire=t.links.new
    uv=add('ShaderNodeTexCoord')
    uv.location=(-1200,0)
    coords=add('ShaderNodeVectorMath')
    coords.location=(-1000,0)
    coords.operation='MULTIPLY'
    dims=[1,1,1]
    dims[axis]=.085
    coords.inputs[1].default_value=dims
    wire(uv.outputs['Object'],coords.inputs[0])
    wave=add('ShaderNodeTexWave')
    wave.location=(-780,158)
    wave.wave_type='RINGS'
    wave.rings_direction='X' if axis==0 else 'Z'
    wave.inputs['Scale'].default_value=19
    wave.inputs['Distortion'].default_value=5.
    wave.inputs['Detail Scale'].default_value=1.8
    wire(coords.outputs[0],wave.inputs[0])
    noise=add('ShaderNodeTexNoise')
    noise.location=(-780,-290)
    noise.inputs['Scale'].default_value=295
    noise.inputs['Detail'].default_value=3.5
    wire(coords.outputs[0],noise.inputs[0])
    blend=add('ShaderNodeMixRGB')
    blend.location=(-530,-18)
    blend.inputs[0].default_value=.78
    wire(wave.outputs[0],blend.inputs[1])
    wire(noise.outputs[0],blend.inputs[2])
    palette=add('ShaderNodeValToRGB')
    palette.location=(-300,135)
    cr=palette.color_ramp
    for endpoint,col,v in zip(cr.elements,[(.014,.004,.003),(.28,.093,.029)],[.28,.72]):
        endpoint.position=v
        endpoint.color=(*(x*dark for x in col),1)
    wire(blend.outputs[0],palette.inputs[0])
    wire(palette.outputs[0],bs.inputs['Base Color'])
    bump=add('ShaderNodeBump')
    bump.location=(-300,-190)
    bump.inputs['Strength'].default_value=.32
    bump.inputs['Distance'].default_value=.00027
    wire(blend.outputs[0],bump.inputs['Height'])
    wire(bump.outputs[0],bs.inputs['Normal'])
    return m

def materials():
    global bronze,aged,blue,edge,gold,bright,enamel,sun,slate,satin,oak,dark,grain,scarlet
    aged=metal('04 • Verdigris',[(.008,.012,.009),(.013,.049,.041),(.047,.182,.137),(.16,.082,.029)],.44,.62,.00025)
    bronze=metal('02 • Chased bronze',[(.022,.051,.036),(.153,.060,.021),(.369,.167,.047),(.552,.235,.086)],.31,.89,.00016)
    edge=metal('05 • Raised edges',[(.17,.053,.012),(.446,.185,.045),(.713,.404,.135),(.82,.50,.19)],.265,.93)
    gold=metal('06 • Leaf',[(.31,.118,.023),(.621,.29,.058),(.88,.492,.141),(.948,.637,.30)],.26,.94)
    bright=metal('07 • Burnished lip',[(.38,.132,.038),(.768,.389,.113),(.867,.53,.225),(.97,.71,.308)],.20,.94,.00004)
    sun=metal('01 • Planished sun',[(.45,.135,.024),(.717,.283,.049),(.87,.492,.112),(.96,.57,.189)],.198,.96,.000045,57)
    blue=metal('08 • Malachite',[(.005,.011,.014),(.008,.052,.054),(.024,.154,.128),(.075,.31,.229)],.385,.41,.00015,35)
    enamel=metal('09 • Kingfisher blue',[(.004,.009,.008),(.008,.025,.032),(.018,.081,.097),(.034,.18,.163)],.32,.55,.00012)
    slate=metal('10 • Niello',[(.003,.003,.004),(.008,.009,.015),(.02,.028,.027),(.069,.048,.019)],.38,.62)
    satin=metal('11 • Russet',[(.039,.009,.007),(.148,.036,.014),(.301,.097,.026),(.43,.19,.044)],.35,.78)
    scarlet=metal('12 • Lacquer',[(.02,.004,.003),(.145,.012,.004),(.277,.032,.008),(.38,.074,.02)],.36,.14)
    oak=timber('Timber • stiles',2,.48)
    grain=timber('Timber • tenons',0,.92)
    dark=timber('Timber • recess',2,.26)

def polar(r,a,h,zc=0):
    return (r*cos(a),-h,zc+r*sin(a))

def turned(name,profile,m,zc=0,n=240,ribs=0,ripple=0):
    verts=[]
    faces=[]
    for j,(r,h) in enumerate(profile):
        for i in range(n):
            a=i*TAU/n
            verts.append(polar(r,a,h+ripple*cos(ribs*a),zc))
            if j:
                u=(j-1)*n+i
                v=(j-1)*n+(i+1)%n
                faces.append((u,u+n,v+n,v))
    return mesh(name,verts,faces,m,disc)

def ring(name,r,h,th,m,zc=0):
    return turned(name,[(r-th*cos(i*TAU/10),h+th*sin(i*TAU/10)) for i in range(11)],m,zc)

def field(x,z):
    return .055-.31*(x*x+z*z)

def dial():
    turned('Oxidised sky',[(.0001+.238*i/48,field(.238*i/48,0)) for i in range(49)],aged)
    turned('Inner shadow',[(.224,.038),(.234,.041),(.239,.057),(.247,.061),(.268,.059),(.296,.038),(.304,.002)],bronze)
    turned('Engraved apron',[(.244,.061),(.25,.064),(.263,.064),(.269,.058),(.275,.053),(.284,.047),(.293,.044)],slate)
    turned('Reeded casing',[(.271,.055),(.277,.057),(.284,.053),(.291,.046),(.296,.043)],bronze,n=1152,ribs=192,ripple=.0014)
    for r,h,th,m in [(.225,.041,.0016,edge),(.232,.044,.003,edge),(.239,.056,.0038,gold),(.246,.062,.0016,bright),
                     (.268,.060,.0024,edge),(.272,.056,.0013,edge),(.295,.044,.005,edge),(.302,.033,.003,bronze)]:
        ring('Rim',r,h,th,m)
    key=[]
    for i in range(64):
        coords=[(0,0),(.84,0),(.84,.81),(.29,.81),(.29,.39),(.57,.39)]
        key.append([polar(.250+.014*y,TAU*(i+x)/64,.0654) for x,y in coords])
    stroke('Fret / repeating thunder',key,.00112,edge,disc)
    for i in range(96):
        dot(polar(.2198,i*TAU/96,.041),(.0019,.0022,.0019),edge,disc)
    for i in range(8):
        a=i*TAU/8+pi/8
        dot(polar(.257,a,.065),(.010,.005,.010),bronze,disc)
        dot(polar(.257,a,.069),(.006,.003,.006),bright,disc)
    rays=[]
    for i in range(37):
        a=(i-2)*pi/32
        r0=.092+.006*(i%2)
        r1=-Z*sin(a)+sqrt(.211**2-Z**2*cos(a)**2)
        def pt(r,b,f):
            x=r*cos(b)
            z=Z+r*sin(b)
            return (x,-field(x,z)-.0015,z,f)
        if r1>r0 and i%3!=0:
            rays.append([pt(r0+(r1-r0)*k/14,a+.010*sin(k*pi/14),1.4-.98*k/14) for k in range(15)])
    stroke('Hand cut rays',rays,.00097,edge,disc)
    # A real convex reflector. Do not flatten the reflected stripe in compositing.
    surface=turned('Sun • optical target',[(max(.000001,r),FRONT-r*r/(2*.276)) for r in np.linspace(0,SUN,61)]+
                   [(.079,.078),(.080,.073),(.079,.056)],sun,Z,n=240)
    for r,h,t,m in [(.080,.078,.0026,bright),(.084,.068,.0035,bronze),(.087,.065,.0013,gold)]:
        ring('Celestial rim',r,h,t,m,Z)
    for i in range(62):
        a=i*TAU/62
        dot(polar(.084,a,.071,Z),(.0015,.0018,.0015),gold,disc)
    return surface


def ridgeline(name,summits,back,layer,material,border):
    # Rolled crest, steep bevel and a shallow curved enamel field.
    outline=[]
    for (x0,z0),(x1,z1) in zip(summits,summits[1:]):
        for i in range(12):
            t=i/12
            x=x0+t*(x1-x0)
            z=z0+t*(z1-z0)+.0015*sin(t*pi)*sin(242*x+layer)
            outline.append((x,z))
    outline.append(summits[-1])
    v=[]
    faces=[]
    for i,(x,z) in enumerate(outline):
        floor=-math.sqrt(max(.00001,.214**2-x*x))
        z=max(floor,min(-floor,z))
        h=back-.48*x*x
        for j,(height,depth) in enumerate([(z,-.006),(z,-.0015),(z-.002,0),
                                          (z-.005,.0008),(.58*z+.42*floor,-.002),(floor,-.004)]):
            v.append((x,-h-depth,height))
            if i and j:
                k=i*6+j
                faces.append((k-7,k-6,k,k-1))
    mesh(name,v,faces,material,disc)
    line=[(x,-back+.48*x*x-.0016,z) for x,z in outline]
    stroke(name+' • gilt ridge',[line],.00145,border,disc)
    folds=[]
    for i,(x,z) in enumerate(summits[1:-1]):
        if z<max(summits[i][1],summits[i+2][1]):continue
        for j in range(4):
            pts=[]
            for k in range(21):
                f=k/20
                xx=x+.001*j+(f**.8)*(.002+j*.005)*(-1 if i%2 else 1)+.0011*sin(f*12+i)
                zz=z-.004-(.016+.012*j)*f
                if xx*xx+zz*zz<.21**2:
                    pts.append((xx,-back+.48*xx*xx-.002,zz,max(.08,1-f)))
            if len(pts)>1:folds.append(pts)
    stroke(name+' • fine engraving',folds,.00072,border,disc)


def landscape():
    ridgeline('Dawn', [(-.214,0),(-.188,.031),(-.147,.066),(-.128,.048),(-.105,.069),
      (-.071,.009),(-.038,-.018),(.013,-.027),(.036,-.013),(.072,.013),(.105,.063),(.116,.052),
      (.145,.085),(.167,.042),(.18,.046),(.214,0)],.094,0,blue,gold)
    ridgeline('Pass', [(-.214,0),(-.195,.011),(-.183,.035),(-.175,.023),(-.162,.031),(-.126,-.005),
      (-.087,.018),(-.055,-.017),(-.046,-.012),(-.018,-.042),(.031,-.025),(.081,.009),(.093,-.004),
      (.126,.024),(.153,.003),(.192,.027),(.214,0)],.101,1,enamel,edge)
    ridgeline('Headland', [(-.214,0),(-.19,-.006),(-.155,-.028),(-.129,-.017),
      (-.114,-.028),(-.094,-.021),(-.064,-.046),(-.022,-.063),(.051,-.053),(.086,-.025),
      (.102,-.034),(.148,.004),(.173,-.017),(.214,0)],.108,2,blue,bronze)
    shore=[(-.207,-.052),(-.172,-.062),(-.103,-.058),(-.062,-.066),(.057,-.066),(.088,-.061),(.157,-.053),(.207,-.052)]
    ridgeline('The river',shore,.116,3,enamel,edge)
    water=[]
    for j in range(20):
        z=-.073-j*.0068
        xmax=sqrt(.211**2-z*z)
        x=-xmax
        while x<xmax-.012:
            end=min(xmax,x+rng.uniform(.025,.128))
            amp=rng.uniform(.001,.004)
            water.append([(u,-.118+.46*u*u,z+amp*sin(u*65+j*.62),.13+sin(i*pi/22)**.55)
                         for i,u in enumerate(np.linspace(x,end,23))])
            x=end+rng.uniform(.003,.019)
    stroke('Ripples',water,.00076,edge,disc)
    for i in range(11):
        x=.006*sin(i*7)
        z=-.071-i*.010
        r=.033-.002*i
        stroke('Sun fleck',[[(x+r*cos(a),-.120,z+.001*sin(a),1.) for a in np.linspace(0,TAU,25)]],.00067,gold,disc)
    # Two gilded sails in low relief, edges taper where the leaf meets the river.
    def panel(name,xz,h,m):
        o=mesh(name,[(x,-h-.21*(z+.11),z) for x,z in xz],[tuple(range(len(xz)))],m,disc,False)
        mod=o.modifiers.new('Emboss','SOLIDIFY')
        mod.thickness=.0013
        mod=o.modifiers.new('Lip','BEVEL')
        mod.width=.00036
        mod.segments=2
        return o
    panel('Reed boat',[(.023,-.109),(.034,-.116),(.085,-.116),(.096,-.107),(.074,-.110),(.045,-.110)],.123,gold)
    panel('Main sail',[(.059,-.106),(.061,-.039),(.081,-.061),(.084,-.079),(.081,-.101)],.124,edge)
    panel('Fore sail',[(.035,-.103),(.055,-.065),(.055,-.105)],.124,bright)
    battens=[[(.058,-.126,-.110),(.060,-.1415,-.037)]]
    for j in range(5):
        z=-.100+j*.0087
        battens.append([(.060,-.126-.21*(z+.11),z),(.082,-.127-.21*(z+.11),z+.004)])
    stroke('Mast and battens',battens,.0008,bright,disc)
    birds=[]
    for x,z,rad in [(-.139,.112,.015),(-.116,.127,.010),(-.105,.113,.0065)]:
        birds.append([(x+rad*t,-field(x+rad*t,z)-.003,z+rad*(.48*abs(t)**.7+.18*t-.18*t*t),
                       .12+1.3*(1-abs(t))) for t in np.linspace(-1,1,28)])
    stroke('Return',birds,.00127,gold,disc)
    # Cloud curls on the outer spandrels
    for flip in (-1,1):
        for x,z,rr in [(.165,.084,.011),(.099,.122,.013),(.135,.101,.007)]:
            path=[]
            for t in np.linspace(0,2.55*pi,56):
                radius=rr*(.12+.84*t/(2.55*pi))
                u=flip*(x+radius*cos(t))
                v=z+radius*sin(t)*.66
                path.append((u,-field(u,v)-.004,v))
            stroke('Cloud curl',[path],.00125,gold,disc)
            stroke('Cloud trail',[[(u,-field(u,v)-.004,v),(u+flip*.038,-field(u+flip*.038,v)-.004,v)]],.00116,gold,disc)


def joinery():
    box('Lacquered leaf',(0,.043,0),(2.4,.068,1.48),dark,case)
    for side in (-1,1):
        for idx,(x,wide,h,m) in enumerate([(.363,.036,.042,oak),(.413,.072,.029,dark),
                                          (.463,.029,.058,oak),(.555,.131,.028,scarlet),(.65,.05,.063,oak)]):
            box('Pilaster',(x*side,.009-h/2,0),(wide,h,1.4),m,case,.0028)
            if idx in (0,2):
                box('Bronze fillet',((x-.008)*side,.008-h,0),(.0023,.003,1.35),bronze,case,.00056)
        for j in range(-5,6):
            dot((.536*side,-.019,.098*j),(.011,.009,.011),bronze,case)
        # Pierced corner brackets, traced over the recessed field.
        for t in (-1,1):
            strokes=[]
            for j in range(3):
                a=.333-j*.008
                b=.287-j*.008
                strokes.append([(side*x,-.018,t*z) for x,z in [
                    (a,.088),(a,b),(a-.056,b),(a-.056,b-.043),(a-.032,b-.043),
                    (a-.032,b-.021),(a-.044,b-.021)]])
            stroke('Bracket',strokes,.002,bronze,case)
    # Fixed foreground battens and the sole moving mullion are separate timbers.
    for side in (-1,1):
        for x,width in [(.492,.043),(.564,.08),(.688,.056)]:
            box('Fixed screen',(x*side,-.224,0),(width,.036,1.24),oak,grille,.003)
    for z in [-.352,.357]:
        box('Mortise rail',(0,-.252,z),(2.58,.049,.061),grain,grille,.003)
    mover=obj('Passing stile • F48',None,grille)
    mover.empty_display_type='PLAIN_AXES'
    mover.empty_display_size=.045
    box('Stile • 36 mm',(0,0,0),(.079,.036,1.08),oak,grille,.0034,mover)
    for sign in (-1,1):
        box('Edge strip',(.034*sign,-.018,0),(.006,.004,1.05),dark,grille,.001,mover)
        box('Inset brass',(.0275*sign,-.018,0),(.0015,.0016,1.05),bronze,grille,.00035,mover)
        for z in (.191,.238):
            box('Cut tenon',(0,-.019,sign*z),(.047,.007,.017),grain,grille,.0015,mover)
            dot((0,-.023,sign*z),(.004,.003,.004),edge,grille,mover)
    for i in range(4):
        r=.022-.0048*i
        stroke('Inlaid lozenge',[[(x,-.0185,.044+z) for x,z in [(0,r*1.72),(r,0),(0,-r*1.72),(-r,0)]]],
               .00084,edge if i==0 else bronze,grille,True,mover)
    return mover


def lamp(label,group,at,target,dimensions,watts,color):
    d=bpy.data.lights.new(label,'AREA')
    d.shape='RECTANGLE'
    d.size,d.size_y=dimensions
    d.energy=watts
    d.color=color
    o=obj(label,d,rig,at)
    o.lightgroup=group
    lk.aim(o,target)
    return o


def camera_track(point,mover):
    lens=bpy.data.cameras.new('76 mm • courtyard')
    cam=s.camera=obj('Slow dolly',lens,rig)
    lens.lens=76
    lens.dof.use_dof=True
    lens.dof.aperture_fstop=4
    lens.dof.aperture_blades=9
    for f in range(-2,99):
        t=f/96
        cam.location=(-.37+.52*t,-2.91+.49*t,.192-.146*t)
        lk.aim(cam,(.042-.079*t,-.077,.018-.018*t))
        lens.dof.focus_distance=(point-cam.location).length+.026
        lens.dof.keyframe_insert(data_path='focus_distance',frame=f)
        cam.keyframe_insert(data_path='location',frame=f)
        cam.keyframe_insert(data_path='rotation_euler',frame=f)
        y=-.324
        x=cam.location.x*(y-point.y)/(cam.location.y-point.y)
        mover.location=(x+.818*cos(t*pi),y,0)
        mover.keyframe_insert(data_path='location',frame=f)
    return cam


def build(hit):
    global s,case,disc,grille,rig
    bpy.ops.wm.read_factory_settings(use_empty=True)
    spheres.clear()
    rng.seed(8597)
    s=bpy.context.scene
    device=lk.device(s)
    s.name='隙光 • '+str(hit)
    s.frame_start,s.frame_end=0,95
    r=s.render
    r.resolution_x,r.resolution_y,r.resolution_percentage=1600,800,100
    r.fps=24
    r.use_persistent_data=True
    r.use_motion_blur=True
    r.motion_blur_shutter=.28
    r.use_compositing=False
    r.image_settings.file_format='PNG'
    r.image_settings.color_mode='RGB'
    r.image_settings.color_depth='16'
    r.image_settings.compression=15
    r.filepath='//renders/'
    c=s.cycles
    c.samples=18
    c.use_adaptive_sampling=True
    c.adaptive_threshold=.046
    c.adaptive_min_samples=6
    c.use_denoising=True
    c.denoiser='OPENIMAGEDENOISE'
    c.denoising_use_gpu=(s.cycles.device=='GPU')
    c.max_bounces=3
    c.diffuse_bounces=2
    c.glossy_bounces=2
    c.caustics_reflective=c.caustics_refractive=False
    c.seed=1387
    c.sample_clamp_indirect=8.
    s.view_settings.exposure=-.28
    s.view_settings.view_transform='AgX'
    s.view_settings.look='AgX - Medium High Contrast'
    s.world=bpy.data.worlds.new('Blue hour')
    s.world.color=(.012,.026,.046)
    if s.world.node_tree:
        b=s.world.node_tree.nodes['Background']
        b.inputs['Color'].default_value=(.012,.026,.046,1.)
        b.inputs['Strength'].default_value=.65
    lk.groups(s.view_layers[0],groups)
    s.world.lightgroup='Courtyard'
    disc=collection('01 • Chased bronze')
    case=collection('02 • Lacquer')
    grille=collection('03 • Openwork')
    rig=collection('04 • Courtyard')
    materials()
    surface=dial()
    landscape()
    mover=joinery()
    for i,col in enumerate((disc,case,grille),1):
        for ob in col.objects:
            ob.pass_index=i
    point=V((0,-FRONT,Z))
    cam=camera_track(point,mover)
    lamp('Sky','Courtyard',(-.84,-1.13,1.05),(0,0,.06),(1.25,.82),45,(.29,.64,1.))
    lamp('Water','Courtyard',(.42,-.95,-.53),(0,0,-.15),(1.04,.17),4.2,(.21,.53,.76))
    key=lamp('Low sun','Lattice',(1.81,-1.73,1.41),(-.055,0,.02),(.271,.158),138,(1.,.51,.208))
    tree=bd.barn_tree()
    bd.install(key,tree=tree,replace=True,Focus=.83,Left=.18,Right=.139,Bottom=.108,Top=.126,
               Soft_L=.029,Soft_R=.016,Soft_B=.02,Soft_T=.04,Twist=.31,Round=.36)
    lamp('Grazing light','Inlay',(-1.,-.53,.21),(-.14,0,0),(.09,.42),16,(1.,.62,.23))
    lamp('Inner lintel','Inlay',(.22,-.158,.111),(.45,-.236,.12),(.024,.19),1.35,(1.,.65,.38))
    blade=lamp('Glint • F'+str(hit),'Glint',(0,-1,0),point,(1,.10),0,(1.,.63,.28))
    bd.install(blade,tree=tree,replace=True,Focus=1.155,Left=.087,Right=.087,Bottom=.036,Top=.036,
               Soft_B=.022,Soft_T=.022,Soft_L=.018,Soft_R=.018,Round=.26)
    # A dedicated highlight pass. Keep the physical iris and all original
    # occluders. Linking only controls which surface receives this accent.
    receivers=bpy.data.collections.new('Glint • sun only')
    receivers.objects.link(surface)
    blade.light_linking.receiver_collection=receivers
    s.frame_set(hit)
    g=bpy.context.evaluated_depsgraph_get()
    binding=lk.bind_surface(surface,g,point,V((0,-1,0)))
    params=dict(distance=1.30,width=.10,length=.68,speed=-1.10,roll=.07)
    track=lk.sweep_strip(s,g,blade,binding,(hit-12,hit,hit+12),**params)
    for offset,value in [(-13,0),(-7,21),(7,21),(13,0)]:
        blade.data.energy=value
        blade.data.keyframe_insert(data_path='energy',frame=hit+offset)
    for f,title in [(hit,'Sun'),(48,'Stile')]:
        s.timeline_markers.new(title,frame=f)
    rays=[]
    for f in range(96):
        s.frame_set(f)
        ray=point-cam.location
        vis=s.ray_cast(g,cam.location,ray.normalized(),distance=ray.length-.0002)
        info=dict(frame=f,camera_blocker=vis[4].name if vis[0] else None,
                  uv=list(world_to_camera_view(s,cam,point))[:2],
                  light=lk.sightlines(s,g,point,blade.evaluated_get(g)),
                  watts=blade.data.energy,stile_x=mover.location.x)
        rays.append(info)
        if f in (36,48,60):
            print('CHECK',hit,info,flush=True)
    assert all(rays[f]['camera_blocker'] is None for f in (36,60)) and rays[48]['camera_blocker']
    assert not any(rays[hit]['light'].values())
    s.frame_set(hit)
    for area in bpy.context.screen.areas:
        if area.type=='VIEW_3D':
            area.spaces.active.region_3d.view_perspective='CAMERA'
            area.spaces.active.overlay.show_overlays=False
    return s,dict(hit=hit,glint_receiver=surface.name,device=device,blender=bpy.app.version_string,parameters=params,track=track,rays=rays)
