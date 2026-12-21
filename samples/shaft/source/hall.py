"""穿廊  /  The Archive at Dusk. All dimensions in metres, +Y into the hall."""
import bpy,math,sys,random
from math import pi,cos,sin
from mathutils import Vector as V
from pathlib import Path
from bpy_extras.object_utils import world_to_camera_view
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'collections/lighting'),str(ROOT/'samples/slit/source')]
import volume as fog,lightkit as lk,slit as sl
from slit import obj,mesh,box,dot,stroke,collection
rng=random.Random(216)
def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s=sl.s=bpy.context.scene
    sl.spheres.clear()
    device=lk.device(s)
    s.name='穿廊   /   The Archive at Dusk'
    s.frame_start,s.frame_end=0,95
    r=s.render
    r.resolution_x,r.resolution_y,r.resolution_percentage=1600,800,100
    r.fps=24
    r.fps_base=1.
    r.use_persistent_data=True
    r.use_motion_blur=True
    r.motion_blur_shutter=.34
    r.use_compositing=False
    r.filepath='//takes/'
    c=s.cycles
    c.samples=20
    c.use_adaptive_sampling=True
    c.adaptive_threshold=.048
    c.adaptive_min_samples=10
    c.use_denoising=False
    c.max_bounces=3
    c.diffuse_bounces=1
    c.glossy_bounces=2
    c.caustics_reflective=c.caustics_refractive=False
    c.seed=1387
    c.sample_clamp_indirect=5.
    fog.sampling(s)
    s.view_settings.view_transform='AgX'
    s.view_settings.look='AgX - Medium High Contrast'
    s.view_settings.exposure=-.28
    s.world=bpy.data.worlds.new('Twilight')
    s.world.node_tree.nodes['Background'].inputs[1].default_value=0.
    s.world.lightgroup='Sky'
    l=s.view_layers[0]
    lk.groups(l,('Beam','Sky','Practical'))
    l.cycles.use_pass_volume_direct=l.cycles.use_pass_volume_indirect=True
    l.use_pass_object_index=True
    rig=sl.rig=collection('01 • Camera and light')
    arc=collection('02 • Mortise and tenon')
    win=collection('03 • High window and moving shutter')
    hall=collection('04 • Slate and moon gate')
    setd=collection('05 • Manuscripts')
    fire=collection('06 • Silk lanterns')
    dust=collection('07 • Air')
    def area(name,at,target,dims,w,col,group='Sky'):
        o=sl.lamp(name,group,at,target,dims,w,col)
        o.visible_volume_scatter=False
        return o
    def surface(name,color,rough=.6,metal=0):
        m=bpy.data.materials.new(name)
        b=m.node_tree.nodes['Principled BSDF']
        b.inputs[0].default_value=(*color,1.)
        b.inputs['Metallic'].default_value=metal
        b.inputs['Roughness'].default_value=rough
        m.diffuse_color=(*color,1.)
        return m
    def silk(name,rgb,power,falloff=False):
        m=bpy.data.materials.new(name)
        t=m.node_tree
        t.nodes.clear()
        add=t.nodes.new
        link=t.links.new
        out=add('ShaderNodeOutputMaterial')
        em=add('ShaderNodeEmission')
        em.location=(-220,0)
        em.inputs[0].default_value=(*rgb,1.)
        light=add('ShaderNodeLightPath')
        light.location=(-740,-160)
        mult=add('ShaderNodeMath')
        mult.operation='MULTIPLY'
        mult.inputs[1].default_value=power
        mult.location=(-460,-120)
        link(light.outputs['Is Camera Ray'],mult.inputs[0])
        link(mult.outputs[0],em.inputs[1])
        if falloff:
            uv=add('ShaderNodeTexCoord')
            uv.location=(-1000,240)
            sep=add('ShaderNodeSeparateXYZ')
            sep.location=(-810,240)
            ramp=add('ShaderNodeValToRGB')
            ramp.location=(-560,240)
            cr=ramp.color_ramp
            for i,(pos,mul) in enumerate([(.0,.085),(.42,1.),(1.,.075)]):
                p=cr.elements[i] if i<2 else cr.elements.new(pos)
                p.position=pos
                p.color=(*(x*mul for x in rgb),1.)
            link(uv.outputs['Generated'],sep.inputs[0])
            link(sep.outputs['Z'],ramp.inputs[0])
            link(ramp.outputs[0],em.inputs[0])
        link(em.outputs[0],out.inputs[0])
        m.cycles.emission_sampling='NONE'
        return m
    def glow(o):
        o.lightgroup='Practical'
        o.visible_shadow=o.visible_glossy=o.visible_diffuse=o.visible_volume_scatter=False
        return o
    wood=sl.timber('Dark nanmu',2,.61)
    lintel=sl.timber('Lacquer',0,.76)
    ash=surface('Burnished edges',(.042,.013,.006),.31)
    ink=surface('Ink wash',(.012,.021,.027),.59)
    gold=sl.metal('Aged brass',[(.08,.036,.015),(.31,.135,.05),(.66,.36,.091),(.75,.52,.18)],.32,.83,.00028,6)
    bronze=surface('Oxide',(.084,.047,.023),.35,.59)
    plaster=surface('Limewash',(.25,.218,.167))
    tile=sl.metal('Oiled slate',[(.012,.017,.019),(.056,.068,.078),(.092,.104,.109),(.186,.17,.15)],.365,.13,.0028,2.1)
    base=surface('Carved plinth',(.062,.068,.076),.56)
    verm=surface('Cinnabar',(.33,.021,.009))
    paper=surface('Mulberry paper',(.64,.44,.22),.83)
    vellum=silk('Amber silk',(1.,.244,.045),5.,True)
    sky=silk('Storm sky',(.16,.51,1.),.85,True)
    sun=silk('Ochre sky',(1.,.52,.187),2.1,True)
    def lathe(name,at,profile,mat,grp,n=48,idx=0):
        pts=[(r*cos(i*2*pi/n),r*sin(i*2*pi/n),z) for r,z in profile for i in range(n)]
        faces=[(j*n+i,j*n+(i+1)%n,(j+1)*n+(i+1)%n,(j+1)*n+i)
               for j in range(len(profile)-1) for i in range(n)]
        o=mesh(name,pts,faces,mat,grp)
        o.location=at
        o.pass_index=idx
        return o
    box('Subfloor',(0,4,-.122),(10,25,.221),ink,hall,0)
    for j in range(-4,13):
        for i in range(-3,4):
            box('Slate',((i+.5*(j%2))*1.24,j*1.02,-.052),(1.235,1.015,.1),tile,hall,.007)
    for x in [-1.89,1.89]:
        box('Brass runner',(x,4,.001),(.018,20,.003),gold,hall,0)
    box('Roof',(0,4,4.97),(6.5,21,.2),ash,arc)
    for j in range(-5,15):
        box('Rafter',(0,j,4.68),(6.1,.13,.38),lintel,arc,.009)
    def column(x,y,r,idx=0):
        at=(x,y,0)
        lathe('Pillar',at,[(r,.12),(r,3.84),(r*1.07,4.32),(r,4.7)],wood,arc,64,idx)
        lathe('Lotus foot',at,[(r*1.5,0),(r*1.5,.14),(r*1.46,.17),(r*1.19,.188),
          (r*1.16,.21),(r*1.31,.245),(r*1.32,.32),(r*1.18,.37),(r*1.17,.4),(r,.42)],base,arc)
        for z,w in [(.424,.06),(.535,.012),(3.54,.046),(3.62,.011),(3.94,.10)]:
            lathe('Inlaid collar',at,[(r,z),(r+.009,z+.004),(r+.009,z+w),(r,z+w+.004)],gold,arc)
        for k in range(3):
            box('Bracket',(x,y,3.95+.235*k),(.54+.39*k,.53+.31*k,.213),lintel,arc,.018)
    column(-.22,-1.54,.205,31)
    for y in [-.33,2.37,6.82,9.8]:
        for x in [-2.66,2.66]:
            column(x,y,.163)
        box('Lintel',(0,y,4.52),(5.48,.32,.495),lintel,arc,.019)
        for z in [4.31,4.4]:
            box('Pin stripe',(0,y-.166,z),(5.31,.016,.015),gold,arc)
    # Only this high opening admits the key. A slit behind the moving panel breaks into shafts.
    for x in (-3.,3.):
        for a,b in [(-7,2.65),(6.54,13)] if x<0 else [(-7,13)]:
            box('Wall',(x,(a+b)/2,2.45),(.23,b-a,4.9),wood,arc)
        box('Dado',(x,4,.692),(.42,20,1.38),ash,arc)
    for z,h in [(.946,1.905),(4.58,.84)]:
        box('Window wall',(-3,4.595,z),(.22,4.01,h),wood,win)
    for z,h in [(1.92,.14),(2.36,.048),(3.76,.048),(4.15,.12)]:
        box('Transom',(-2.92,4.595,z),(.25,3.91,h),lintel,win)
    for j in range(10):
        y=2.65+j*3.89/9
        box('Light cut',(-2.92,y,3.07),(.16,.058 if j%3 else .116,2.22),wood,win)
        if j==9:break
        for z in (2.12,3.94):
            box('Fret',(-2.92,y+.216,z),(.115,.032,.326),wood,win)
    for a,b in [(2.63,3.34),(4.69,6.57)]:
        box('Casement',(-3.06,(a+b)/2,3.),(.11,b-a,2.35),wood,win)
    for a,b in [(1.87,2.18),(2.38,2.66),(3.,3.38),(3.53,4.23)]:
        box('Horizontal blind',(-3.06,4.,(a+b)/2),(.09,1.39,b-a),lintel,win,.004)
    glow(box('Last light',(-7.94,7.38,5.24),(.07,11,8),sun,win,0))
    panel=obj('Moving leaf',None,win)
    panel.empty_display_type='CUBE'
    panel.empty_display_size=.13
    for f,y in [(0,5.45),(44,5.45),(86,1.64),(95,1.64)]:
        panel.location=(-1.89,y,0)
        panel.keyframe_insert(data_path='location',frame=f)
    for d in (-.525,.525):
        box('Stile',(0,d,1.955),(.125,.118,3.91),wood,win,.006,panel)
        box('Stripe',(.065,d,1.92),(.01,.012,3.72),gold,win,.002,panel)
    box('Solid leaf',(0,0,1.91),(.085,1.,3.82),wood,win,.01,panel).pass_index=32
    for z in (.13,.98,1.13,3.25,3.68):
        box('Rail',(0,0,z),(.144,1.13,.083),lintel,win,.006,panel)
    for z in (1.37,2.99):
        box('Cloud',(.05,0,z),(.033,.36,.36),bronze,win,.012,panel).rotation_euler.x=pi/4
        dot((.082,0,z),(.04,.065,.065),gold,win,panel)
    box('Track',(-1.89,4.13,3.997),(.17,5.5,.18),ash,arc)
    # Circular opening cut directly into the rear plaster screen.
    for side in (-1,1):
        pts=[]
        for j in range(81):
            a=-pi*.5+pi*j/80
            z=1.67+1.54*sin(a)
            pts.extend([(side*1.54*cos(a),10.6,z),(side*3.25,10.6,z)])
        mesh('Moon door',pts,[(2*i,2*i+1,2*i+3,2*i+2) for i in range(80)],plaster,hall,False)
    for z,h in [(.065,.131),(4.105,1.79)]:box('Rear wall',(0,10.68,z),(6.5,.16,h),plaster,hall)
    for rr,w,m in ((1.54,.076,wood),(1.64,.019,gold),(1.73,.024,ash)):
        stroke('Moon ring',[[(rr*cos(j*pi/80),10.56,1.67+rr*sin(j*pi/80)) for j in range(160)]],w,m,hall,True)
    glow(box('Cold sky',(0,16,2.45),(9,.04,6.4),sky,hall,0))
    for i in range(18):
        x=rng.uniform(-2.9,2.9)
        y=rng.uniform(11.5,15.)
        a=rng.uniform(-.28,.28)
        r0=rng.uniform(.014,.05)
        stroke('Bamboo',[[(x+a*z,y,z,1-z*.09) for z in range(6)]],r0,ink,hall)
        for j in range(5):
            z=rng.uniform(.25,4.)
            u=x+a*z
            b=rng.choice([-1,1])*.48
            paths=[[(u,y,z),(u+.6*b,y,z+.16),(u+b,y,z+.17)]]
            stroke('Twig',paths,.008,ink,hall)
            for k in range(5):
                xx=u+b*rng.uniform(.42,1.)
                zz=z+.14
                dx=b*rng.uniform(.3,.85)
                dz=rng.uniform(-.41,.21)
                mesh('Leaf',[(xx,y,zz),(xx+dx*.45,y,zz+dz*.42+.03),(xx+dx,y,zz+dz),(xx+dx*.43,y,zz+dz*.42-.024)],[(0,1,2,3)],ink,hall,False)
    # Stacks and low writing tables along the right wall.
    for y in [1.,4.55,8.32]:
        for j in range(7):
            z=.17+j*.529
            box('Shelf',(2.59,y,z),(.74,2.43,.065),lintel,setd,.009)
            for k in range(4):
                yy=y+(k-1.5)*.578
                for h in range(rng.randint(2,6)):
                    xx=2.39+rng.uniform(-.025,.045)
                    o=box('Bound volume',(xx,yy,z+.072+h*.068),(.31,.46,.066),rng.choice([ink,wood,bronze,ash]),setd,.007)
                    box('Spine label',(xx-.157,yy-.08,z+.072+h*.068),(.007,.18,.039),paper,setd)
        for k in [-1,0,1]:box('Bookcase',(2.58,y+1.2*k,1.91),(.74,.088,3.82),wood,setd,.008)
    x,y=1.47,3.29
    for z,h in [(.87,.091),(.756,.106),(.651,.026)]:
        box('Writing table',(x,y,z),(.82,2.77,h),lintel,setd,.014)
    for d in (-1,1):
        for e in (-1,1):box('Foot',(x+.318*d,y+1.22*e,.37),(.093,.09,.74),wood,setd,.007)
    for j in range(8):
        u=y+.53+j*.069
        zz=.952+(j%3)*.046
        o=lathe('Scroll',(x-.22,u,zz),[(.03,0),(.03,.53)],paper,setd)
        o.rotation_euler.y=pi*.5
        dot((x-.22,u,zz),(.026,.024,.024),ash,setd)
    box('Unfinished poem',(x,y-.23,.918),(.51,.84,.005),paper,setd)
    lathe('Brush pot',(x+.16,y-.79,.916),[(.086,0),(.094,.225),(.082,.224),(.081,.006)],bronze,setd)
    for k in range(12):
        stroke('Bamboo pen',[[(x+.16,y-.79,.946),(x+.16+rng.uniform(-.145,.145),y-.79+rng.uniform(-.115,.115),rng.uniform(1.28,1.49))]],.009,wood,setd)
    def lantern(x,y,z,v):
        origin=(x,y,z)
        rings=[(.205*v*(1-.34*abs(j/12)**4),j*.024*v) for j in range(-12,13)]
        glow(lathe('Paper lantern',origin,rings,vellum,fire))
        lines=[[(x+r*cos(i*pi/32),y+r*sin(i*pi/32),z+d) for i in range(64)] for r,d in rings[::2]]
        stroke('Split cane',lines,.003*v,ash,fire,True)
        stroke('Spine',[[(x+(r+.003)*cos(k*pi/5),y+(r+.003)*sin(k*pi/5),z+d) for r,d in rings] for k in range(10)],.005*v,bronze,fire)
        for d in [-1.,1.]:
            lathe('Cap',origin,[(a*v,b*d*v) for a,b in [(0,.28),(.158,.28),(.159,.304),(.096,.31),(.094,.34),(.03,.355),(0,.355)]],bronze,fire)
        stroke('Cord',[[(x,y,z+.303*v),(x,y,4.7)],[(x,y,z-.316*v),(x,y,z-.53*v)]],.008,ash,fire)
        dot((x,y,z-.43*v),(.037*v,)*3,gold,fire)
        lathe('Red knot',origin,[(.035*v,-.526*v),(.025*v,-.55*v),(.047*v,-.814*v)],verm,fire)
        area('Lamp pool',(x,y,z-.1*v),(x+.49,y,1.),(.35,.35),48*v,(1.,.261,.066),'Practical')
    for u,z,v in [(1.18,2.35,1.14),(4.56,2.66,.99),(7.4,2.6,.96),(9.6,2.44,.73)]:lantern(1.67,u,z,v)
    lantern(-1.69,8.37,2.38,.88)
    area('Blue courtyard',(0,9.96,2.94),(.24,4.7,1.),(3.,2.1),285,(.26,.58,1.))
    area('Bounce',(.4,6.1,2.36),(0,10.5,1.3),(3,2.6),112,(.23,.5,1.))
    area('Overcast',(.2,-2.9,3.6),(0,2,.86),(4.,3.1),68,(.29,.49,.83))
    area('Rim',(-2.33,1.5,3.),(.2,-1.4,1.5),(1.5,2.8),55,(1.,.41,.127),'Practical')
    beam=sl.lamp('Last sun','Beam',(-7.5,7.35,5.21),(.58,1.12,.81),(.105,.105),22800,(1.,.432,.125))
    cfg=dict(T=.52,Distance=10.,Albedo=.88,Anisotropy=.43)
    medium,node=fog.material('Mist • world',**cfg,Start=-1.1,End=13.8,Edge=1.,Top=4.65,
        Height_scale=3.5,Top_fade=.52,Texture=.26,Frequency=.95,Velocity=(.028,-.007,.018))
    fog.clock(s,node,0,95)
    domain=fog.domain(dust,(-2.84,-1.13,-.18),(2.83,13.94,4.83),medium)
    # Small physical dust grains. Their diffuse radiance is controlled by
    # shadow rays from the actual emitter (separate from the OIDN volume pass).
    motes=obj('Drifting dust',None,dust)
    motes.empty_display_size=.02
    grains=surface('Mica',(.85,.77,.65),.48)
    for i in range(1010):
        xx=rng.uniform(-1.76,1.94)
        yy=1.55-.89*xx+rng.uniform(-1.88,1.88)
        zz=1.34-.49*xx+rng.uniform(-1.18,1.18)
        if zz<.12:continue
        size=.0011+.0069*rng.random()**3
        o=dot((xx,yy,zz),(size,size,size),grains,dust,motes)
        o.name='Dust'
        o.visible_shadow=False
    for f in (0,95):
        motes.location=V((.028,-.007,.018))*(f/24)
        motes.keyframe_insert(data_path='location',frame=f)
    a=motes.animation_data
    for fc in a.action.layers[0].strips[0].channelbag(a.action_slot).fcurves:
        for k in fc.keyframe_points:k.interpolation='LINEAR'
    cam=s.camera=obj('Crossing',bpy.data.cameras.new('Anamorphic crop'),rig)
    cam.data.lens=29.
    cam.data.dof.use_dof=True
    cam.data.dof.aperture_fstop=4.8
    cam.data.dof.aperture_blades=9
    cam.data.dof.focus_distance=6.4
    for f,xx,yy,zz,tx,tz in [(0,-1.24,-4.04,1.44,-1.45,1.88),(95,1.14,-2.98,1.61,.58,1.47)]:
        cam.location=(xx,yy,zz)
        lk.aim(cam,(tx,5,tz))
        for path in ['location','rotation_euler']:cam.keyframe_insert(data_path=path,frame=f)
    for name,f in [('Near post',40),('Shutter',67),('Open',85)]:
        s.timeline_markers.new(name,frame=f)
    s.frame_set(21)
    for screen in bpy.data.screens:
        for ar in screen.areas:
            if ar.type=='VIEW_3D':ar.spaces.active.region_3d.view_perspective='CAMERA'
    return s,device,beam,domain,cfg,panel
def coords(s,beam,panel):
    def ndc(at):return list(world_to_camera_view(s,s.camera,V(at)))
    return dict(camera=list(s.camera.location),lamp=ndc(beam.location),opening=ndc((-2.92,4.55,3.07)),
        post=ndc((-.22,-1.54,1.55)),shutter=ndc(panel.location+V((0,0,2.05))),
        door=ndc((0,10.56,1.67)),leaf_y=panel.location.y)
