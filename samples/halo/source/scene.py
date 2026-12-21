"""《照梅》 / Plum lantern. One real emitting surface, two distinct losses of visibility.

Positive Y is depth. The 45 mm lens stays level on a lateral rail. Layout distances
are metres, with a perspective drafting helper for detailing at a chosen depth.
"""
from math import cos, sin, pi, sqrt, acos
from pathlib import Path
import random
import sys

WIDTH, HEIGHT = 1280, 720
FOCAL = WIDTH * 45 / 36
DEPTH = 2.
CENTER = (550.,304.)
RADIUS = 30.
RADIANCE = (20.,7.2,1.65)
POST_X, POST_Y, POST_WIDTH, POST_DEPTH = 770., .87, 164., .052
WIRE_X, WIRE_Y, SCREEN_Y = 683., 304., .60
WIRE_D = SCREEN_Y - .0031
BLACK_Y = 657.


def travel(frame):
    t = frame / 47.
    return 882.*t*(.35 + .65*t)


def layout(frame):
    """Predicted optical geometry, including the source *outside* the gate.

    The occluder is a rectangular solid spanning the vertical field. Its
    perspective silhouette is bounded by the extrema of its four corners.
    Integrate the actual circular segment, not the source bounding rectangle.
    """
    d = travel(frame)
    x = CENTER[0]-d
    corners = [640 + ((POST_X-640+sign*POST_WIDTH/2)*POST_Y - DEPTH*d)/depth
               for sign in (-1,1) for depth in (POST_Y, POST_Y+POST_DEPTH)]
    def area(u):
        q = min(1.,max(-1.,(u-x)/RADIUS))
        return (acos(-q)+q*sqrt(1.-q*q))/pi
    return dict(center=[x, CENTER[1]], radius=RADIUS, color=list(RADIANCE),
                visible=1.-(area(max(corners))-area(min(corners))),
                wire=[WIRE_X-.53*d, WIRE_Y], black=[WIRE_X-.53*d, BLACK_Y])


def build():
    import bpy
    from mathutils import Vector
    from bpy_extras.object_utils import world_to_camera_view
    root=Path(__file__).resolve().parents[3]
    sys.path.insert(0,str(root/'samples/slit/source'))
    import slit as sl
    from slit import box, mesh, obj, stroke, dot, collection
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s=sl.s=bpy.context.scene
    sl.spheres.clear()
    s.name='照梅   /   Plum lantern'
    s.render.engine='CYCLES'
    s.frame_start,s.frame_end=0,47
    r=s.render
    r.resolution_x,r.resolution_y,r.resolution_percentage=WIDTH,HEIGHT,100
    r.pixel_aspect_x=r.pixel_aspect_y=1.
    r.fps,r.fps_base=24,1.
    r.use_motion_blur=False
    r.use_persistent_data=True
    c=s.cycles
    c.samples=16
    c.max_bounces=2
    c.diffuse_bounces=1
    c.glossy_bounces=1
    c.caustics_reflective=c.caustics_refractive=False
    c.sample_clamp_indirect=3.
    c.seed=1729
    s.world=bpy.data.worlds.new('Winter sky')
    bg=s.world.node_tree.nodes['Background']
    bg.inputs[0].default_value=(.017,.048,.098,1.)
    bg.inputs[1].default_value=.46
    s.view_settings.view_transform='AgX'
    s.view_settings.look='AgX - Medium High Contrast'
    rng=random.Random(3204)
    rail=sl.rig=collection('01 • Cross light')
    lantern=collection('02 • Paired crescents')
    frame=collection('03 • Sliding screen')
    garden=collection('04 • Water and rooftiles')
    plum=collection('05 • Plum blossom')
    cam=s.camera=obj('Dolly',bpy.data.cameras.new('45 mm'),rail)
    cam.data.lens=45.
    cam.data.sensor_width=36.
    cam.data.sensor_fit='HORIZONTAL'
    cam.data.dof.use_dof=False
    cam.rotation_euler=(pi*.5,0,0)
    cam.location=(0,0,1.5)

    def at(x,y,d):
        return ((x-WIDTH*.5)*d/FOCAL,d,1.5+(HEIGHT*.5-y)*d/FOCAL)
    def bar(name,x,y,w,h,d,t,m,group,bevel=.0009,parent=None):
        return box(name,at(x,y,d),(w*d/FOCAL,t,h*d/FOCAL),m,group,bevel,parent)
    def disc(name,x,y,radius,d,m,group,n=96):
        verts=[(radius*d/FOCAL*cos(i*2*pi/n),0,radius*d/FOCAL*sin(i*2*pi/n)) for i in range(n)]
        o=mesh(name,verts,[tuple(range(n))],m,group,False)
        o.location=at(x,y,d)
        return o
    def ring(name,x,y,radius,d,w,m,group,parent=None):
        return stroke(name,[[at(x+radius*cos(j*pi/48),y+radius*sin(j*pi/48),d)
                            for j in range(96)]],w*d/FOCAL,m,group,True,parent)
    def paint(name,rgb,rough=.46,metal=0.):
        m=bpy.data.materials.new(name)
        b=m.node_tree.nodes['Principled BSDF']
        b.inputs[0].default_value=(*rgb,1.)
        b.inputs['Metallic'].default_value=metal
        b.inputs['Roughness'].default_value=rough
        m.diffuse_color=(*rgb,1.)
        return m
    def diffuse(name,rgb):
        m=bpy.data.materials.new(name)
        nt=m.node_tree
        lambert=nt.nodes.new('ShaderNodeBsdfDiffuse')
        lambert.inputs[0].default_value=(*rgb,1.)
        nt.links.new(lambert.outputs[0],nt.nodes['Material Output'].inputs[0])
        return m
    timber=sl.timber('Blackwood',2,.32)
    wood=sl.timber('Oiled cherry',0,.63)
    ink=diffuse('Ink',(.003,.005,.008))
    lacquer=paint('Vermilion',(.32,.016,.003),.32)
    enamel=paint('Blue enamel',(.008,.064,.081),.4,.33)
    brass=sl.metal('Orpiment and copper',[(.051,.019,.005),(.27,.084,.024),
                    (.62,.262,.052),(.83,.449,.122)],.31,.77,.000055,46)
    gold=paint('Gilding',(.83,.394,.13),.29,.65)
    copper=paint('Copper wire',(.91,.412,.145),.33,.36)

    # Faceted silk lens. Only the circular window radiates in the Emit pass.
    cx,cy=CENTER
    fibre=diffuse('Dyed mulberry',(.76,.263,.054))
    ember=bpy.data.materials.new('Single source • honey')
    nt=ember.node_tree
    nt.nodes.clear()
    em=nt.nodes.new('ShaderNodeEmission')
    em.inputs[0].default_value=(*(v/RADIANCE[0] for v in RADIANCE),1.)
    em.inputs[1].default_value=RADIANCE[0]
    out=nt.nodes.new('ShaderNodeOutputMaterial')
    out.location=(250,0)
    nt.links.new(em.outputs[0],out.inputs[0])
    # Light the surrounding silk with one point instead of sampling the same
    # emitter twice. Direct camera rays still see the full, unclamped disc.
    ember.cycles.emission_sampling='NONE'
    source=disc('Aperture',cx,cy,RADIUS,DEPTH,ember,lantern,128)
    source.visible_diffuse=source.visible_glossy=source.visible_shadow=False
    ring('Fire lip',cx,cy,34,2.001,2.2,brass,lantern)
    ring('Hairline',cx,cy,38,2.004,.85,gold,lantern)
    # A warm diffuse silk bell, turned about its pendant axis.
    X,_,Z=at(cx,cy,DEPTH)
    scale=DEPTH/FOCAL
    def turn(label,profile,m,n=48):
        verts=[(X+a*scale*cos(2*pi*i/n),2.138+a*scale*sin(2*pi*i/n),Z+b*scale)
               for a,b in profile for i in range(n)]
        faces=[(j*n+i,j*n+(i+1)%n,(j+1)*n+(i+1)%n,(j+1)*n+i)
               for j in range(len(profile)-1) for i in range(n)]
        return mesh(label,verts,faces,m,lantern)
    def profile(h):return 92.*(1.-.33*(abs(h)/111.)**4)
    turn('Mulberry silk',[(profile(h),h) for h in range(-111,112,3)],fibre)
    rings=[]
    for h in range(-108,109,12):
        a=(profile(h)+.6)*scale
        rings.append([(X+a*cos(i*pi/32),2.138+a*sin(i*pi/32),Z+h*scale) for i in range(64)])
    stroke('Bamboo hoops',rings,.00086,brass,lantern,True)
    ribs=[]
    for i in range(10):
        a=2*pi*i/10
        ribs.append([(X+(profile(h)+1)*scale*cos(a),2.138+(profile(h)+1)*scale*sin(a),Z+h*scale)
                     for h in range(-111,112,3)])
    stroke('Split cane',ribs,.00187,brass,lantern)
    for sign in (-1,1):
        turn('Cap',sorted([(a,b*sign) for a,b in [(65,109),(68,114),(67,120),(51,121),
                        (47,126),(22,135),(11,146),(1,147)]],key=lambda q:q[1]),brass)
        turn('Gold edge',[(69,115*sign),(69,118*sign)],gold)
        turn('Silk knot',[(8,144*sign),(16,153*sign),(8,163*sign)],lacquer)
    stroke('Pendant', [[(X,2.138,Z+.192),(X,2.138,2.33)],[(X,2.138,Z-.19),(X,2.138,Z-.29)]],.0029,brass,lantern)
    for a,b,m in [(.236,.014,enamel),(.254,.007,gold),(.272,.012,lacquer)]:
        dot((X,2.138,Z-a),(b,b,b),m,lantern)
    tassels=[]
    for i in range(51):
        r0=rng.uniform(.002,.013)
        th=i*2.4
        h0=rng.uniform(.13,.16)
        tassels.append([(X+(1+t)*r0*cos(th)+.014*t*t,2.138+(1+t)*r0*sin(th),Z-.274-h0*t)
                       for t in [0,.2,.5,.8,1.]])
    stroke('Tassel',tassels,.0013,lacquer,lantern)

    # A rectangular solid across the entire source height. The brass inlays
    # above and below never overlap the optical aperture.
    post=box('Occulter',at(POST_X,360,POST_Y),(POST_WIDTH*POST_Y/FOCAL,POST_DEPTH,1.22),
             timber,frame,0)
    post.location.y+=POST_DEPTH/2
    for y in [85,569]:
        for off,h,mat in [(-14,3,gold),(0,17,brass),(14,3,gold)]:
            bar('Mount',POST_X,y+off,160,h,POST_Y-.001,.003,mat,frame,.00045)

    # A separate close screen slides along its own groove. Its inlay is a
    # real ~2 px ribbon over a recessed dark well, not an emission shader.
    leaf=obj('Sliding grille',None,frame)
    leaf.empty_display_size=.018
    u=WIRE_X
    d=SCREEN_Y
    bar('Stile',u,360,74,858,d+.012,.024,timber,frame,.0013,leaf)
    bar('Recess',u,360,40,848,d-.0004,.0005,ink,frame,.0002,leaf)
    for sign in [-1,1]:
        for dx,w,m in [(20,2,gold),(25,5,brass),(33,2,enamel)]:
            bar('Keyline',u+sign*dx,360,w,839,d-.0009,.0007,m,frame,.0001,leaf)
    for y in [75,508]:
        for rad,w,m in [(34,2,brass),(28,1.4,gold),(9,1.2,gold)]:
            ring('Rosette',u,y,rad,d-.003,w,m,frame,leaf)
        petals=[]
        for i in range(6):
            a=i*pi/3
            petals.append([at(u+16*cos(a)+10*cos(a)*cos(t)-4*sin(a)*sin(t),
                              y+16*sin(a)+10*sin(a)*cos(t)+4*cos(a)*sin(t),
                              d-.004) for t in (j*pi/12 for j in range(24))])
        stroke('Petals',petals,.00038,gold,frame,True,leaf)
        dot(at(u,y,d-.003),(.0026,.0023,.0026),lacquer,frame,leaf)
    wire=bar('Copper • 2 px',u,285,2.,311,WIRE_D,.00035,copper,frame,.00005,leaf)
    for y in [133,434]:
        dot(at(u,y,WIRE_D),(.00135,.001,.0023),gold,frame,leaf)
        for sign in (-1,1):
            stroke('Scroll',[[at(u+sign*(8.-8.*cos(j*pi/20)),y+sign*18*sin(j*pi/20),WIRE_D)
                                for j in range(38)]],.00027,brass,frame,False,leaf)
    # The dark lower shell has a matte black lacquer insert for metering.
    patch=bar('Lacquer • shadow',u,BLACK_Y,37,96,WIRE_D,.0004,
              diffuse('Carbon black',(.00068,.00076,.00087)),frame,.00008,leaf)
    for f in range(48):
        cam.location.x=travel(f)*DEPTH/FOCAL
        leaf.location.x=cam.location.x-.53*travel(f)*WIRE_D/FOCAL
        for o in (cam,leaf):o.keyframe_insert(data_path='location',frame=f)

    # Garden relief. A lit matte sky and a porcelain moon leave the emission
    # buffer entirely to the aperture. Layer depths create genuine parallax.
    sky=diffuse('Twilight',(.01,.06,.16))
    n=sky.node_tree.nodes
    connect=sky.node_tree.links.new
    grad=n.new('ShaderNodeValToRGB')
    ramp=grad.color_ramp
    ramp.elements[0].position=.25
    ramp.elements[0].color=(.16,.30,.39,1.)
    ramp.elements[1].position=.91
    ramp.elements[1].color=(.006,.016,.061,1.)
    ramp.elements.new(.56).color=(.018,.079,.16,1.)
    coords=n.new('ShaderNodeTexCoord')
    split=n.new('ShaderNodeSeparateXYZ')
    connect(coords.outputs['Generated'],split.inputs[0])
    connect(split.outputs['Z'],grad.inputs[0])
    connect(grad.outputs[0],next(o for o in n if o.type=='BSDF_DIFFUSE').inputs[0])
    bar('Dusk',735,342,2020,982,8.8,.03,sky,garden,0)
    porcelain=diffuse('Porcelain',(.74,.866,.887))
    disc('Winter moon',1158,184,82,8.72,porcelain,garden)
    mist=diffuse('Jade mist',(.018,.057,.089))
    peak=diffuse('Pine shadows',(.006,.025,.047))
    for k,(depth,m) in enumerate([(7.92,mist),(7.14,peak)]):
        ridge=[]
        for i in range(90):
            x=-230+i*26
            y=294+63*k+51*sin(i*.26+3*k)+18*sin(i*.65)+rng.uniform(-8,8)
            ridge.extend([at(x,620,depth),at(x,y,depth)])
        mesh('Distant ridge',ridge,[(2*i,2*i+2,2*i+3,2*i+1) for i in range(89)],m,garden,False)
    roof=paint('Glazed tile',(.012,.033,.046),.29,.27)
    white=diffuse('Limewash',(.21,.28,.275))
    water=paint('Still water',(.008,.033,.045),.205,.69)
    box('Pond',(0,5.25,.979),(11.,6.24,.036),water,garden,0)
    def eave(x,y,d,w):
        bar('Courtyard',x,y+98,w-26,193,d,.072,white,garden,.004)
        bar('Plinth',x,y+169,w,59,d-.079,.10,roof,garden)
        curve=[]
        for i in range(49):
            t=(i-24)/24
            pt=at(x+w*.56*t,y-49*abs(t)**5,d-.11)
            curve.append(pt)
            dot(pt,(.016,.018,.016),roof,garden)
        stroke('Drip tiles',[curve],.014,roof,garden)
        line=[at(x+w*.48*t,y-44-27*abs(t)**5,d) for t in ((i-24)/24 for i in range(49))]
        mesh('Flared eave',curve+line,[(i,i+1,i+50,i+49) for i in range(48)],roof,garden)
        stroke('Ridge cap',[line],.025,roof,garden)
        stroke('Tile rolls',[[a,b] for a,b in zip(curve,line)],.009,roof,garden)
        for j in range(-2,3):
            x0=x+j*w*.19
            bar('Window',x0,y+67,w*.131,84,d-.068,.036,ink,garden)
            for step in (-1,0,1):
                bar('Lath',x0+w*.031*step,y+67,3,86,d-.09,.015,wood,garden)
            bar('Latch',x0,y+74,w*.138,4,d-.09,.02,wood,garden)
    eave(241,324,5.62,617)
    eave(1371,366,5.87,497)
    for i in range(27):
        x=rng.uniform(-2.8,3.7)
        dot((x,rng.uniform(5.26,6.18),1.003),
            (rng.uniform(.06,.29),.16,rng.uniform(.036,.137)),roof,garden)
    # A cut-stone bridge spans the gap between the eaves.
    depth=5.18
    top,bottom=[],[]
    for i in range(55):
        a=pi*i/54
        x=859+277*cos(a)
        top.append(at(x,506-74*sin(a),depth))
        bottom.append(at(x,556-95*sin(a),depth))
    mesh('Bridge',bottom+top,[(i,i+55,i+56,i+1) for i in range(54)],mist,garden)
    rail_line=[(x,y,z+.114) for x,y,z in top]
    stroke('Bridge rails',[rail_line,top],.009,roof,garden)
    for i in range(3,54,4):
        stroke('Baluster',[[top[i],rail_line[i]]],.01,roof,garden)
        dot(rail_line[i],(.015,)*3,brass,garden)

    # Plum twigs, curved against the moon. Blossoms have layered petals,
    # cinnabar backs and flecks of warm pollen in the cold rim.
    bark=paint('Plum wood',(.021,.009,.012),.8)
    petal=paint('Petal',(.75,.21,.184),.65)
    blush=paint('Bud',(.49,.042,.046),.53)
    pollen=paint('Pollen',(.94,.48,.084),.56)
    tree_d=3.87
    def twig(points):
        stroke('Plum branch',[[(*at(x,y,tree_d),w) for x,y,w in points]],tree_d/FOCAL,bark,plum)
    main=[(1711,687,53),(1702,516,45),(1614,397,33),(1608,328,27),
          (1503,268,19),(1469,213,15),(1326,195,11),(1261,149,9),
          (1147,121,6),(1041,124,4),(952,78,2),(901,24,.5)]
    twig(main)
    twig([(1614,397,23),(1483,366,14),(1422,308,11),(1285,324,7),
          (1207,283,4),(1079,273,2),(986,282,.5)])
    twig([(1503,268,18),(1555,140,14),(1633,83,8),(1640,-42,3)])
    twig([(1147,121,5),(1113,68,3),(1013,14,1),(971,-32,.5)])
    twig([(1326,195,7),(1381,142,4),(1385,60,1.8),(1449,-22,.4)])
    branches=[]
    for x,y in [(1035,123),(1116,274),(1206,283),(1242,145),(1326,195),
                (1381,142),(1447,208),(1469,216),(1556,142),(1611,328),(1422,308),
                (1505,268),(1147,121),(1087,51),(1584,112),(1285,324),(1483,366)]:
        dx=rng.choice([-1,1])*rng.uniform(39,101)
        dy=rng.choice([-1,1])*rng.uniform(59,106)
        line=[(x,y,3),(x+dx*.31,y+dy*.14,2.2),(x+dx*.46,y+dy*.58,1.6),
              (x+dx*.79,y+dy*.67,1.),(x+dx,y+dy,.38)]
        twig(line)
        branches.extend(line[1:])
    for x,y,_ in branches:
        v=Vector(at(x,y,tree_d-.028))
        radius=rng.uniform(.011,.025)
        dot(v,(radius*.82,radius*.65,radius*.79),blush,plum)
        if rng.random()<.34:continue
        for j in range(5):
            a=j*2*pi/5+x
            p=v+Vector((radius*cos(a),-radius*.37,radius*sin(a)))
            dot(p,(radius*.81,radius*.39,radius*.84),petal,plum)
        dot(v-Vector((0,radius*.9,0)),(radius*.39,)*3,pollen,plum)
    # Interior rails and a second reveal at the far right of the track.
    for x in (-64,1878):
        bar('Fixed reveal',x,369,100,902,2.59,.082,timber,garden)
    for v in (22,687):
        bar('Window frame',930,v,2205,54,2.6,.08,wood,garden)
        bar('Inlay',930,v-15,2205,2,2.555,.004,brass,garden)
    for x in (8,1836):
        for j in range(3):
            u=x+34*j
            bar('Window lattice',u,343,12,661,2.61,.024,timber,garden)
        for y in range(58,655,80):
            bar('Window pattern',x+34,y,83,9,2.61,.024,timber,garden)

    def area(name,pos,target,dim,power,tint):
        return sl.lamp(name,'',pos,target,dim,power,tint)
    area('Sky wash',(.45,6.58,2.35),(.45,8.76,2.),(8.8,4.1),239.,(.51,.789,1.))
    area('Courtyard bounce',(-.46,3.27,3.47),(.15,5.22,1.39),(3.7,1.7),72.,(.32,.584,1.))
    area('Blossom edge',(2.38,2.58,2.38),(1.43,3.89,1.76),(.8,1.44),46.,(1.,.415,.194))
    area('Softbox',(.47,.126,1.717),(.48,.7,1.51),(1.47,.66),9.,(1.,.721,.469))
    area('Eaves',(-.443,1.62,2.28),(-.05,2.1,1.39),(.31,.58),12.,(.36,.672,1.))
    d=bpy.data.lights.new('Practical','POINT')
    d.energy=1.56
    d.shadow_soft_size=.018
    d.color=(1.,.371,.084)
    obj('Practical',d,rail,(X,1.947,Z))
    for name,f in [('Covered',15),('Revealed',23),('Gate',35),('Off chip',37)]:
        s.timeline_markers.new(name,frame=f)
    s.frame_set(0)

    def probe(f):
        s.frame_set(f)
        dg=bpy.context.evaluated_depsgraph_get()
        def project(point):
            p=world_to_camera_view(s,cam,point)
            return [float(p.x*WIDTH),float((1.-p.y)*HEIGHT)]
        row=layout(f)
        center=project(source.matrix_world.translation)
        marker=wire.matrix_world.translation.copy()
        marker.z=at(WIRE_X,WIRE_Y,WIRE_D)[2]
        points=dict(center=center,wire=project(marker),black=project(patch.matrix_world.translation))
        if any(abs(x-y)>.05 for k,v in points.items() for x,y in zip(v,row[k])):
            raise ValueError('Optical geometry drifted from the animated rig')
        row.update(points)
        # Check the centre against actual scene geometry even after it leaves
        # the sensor. The finite disc coverage comes from the segment formula.
        ray=source.matrix_world.translation-cam.location
        hit=s.ray_cast(dg,cam.location,ray.normalized(),distance=ray.length-.0001)
        if hit[0] and hit[4].name!=post.name:
            raise ValueError('Unexpected beam obstruction: '+hit[4].name)
        if abs(row['visible']-.5)>.02 and bool(hit[0])!=(row['visible']<.5):
            raise ValueError('Post silhouette and centre ray disagree')
        return row
    return s,source,probe
