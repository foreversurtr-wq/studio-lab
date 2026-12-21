"""漱玉 / Light in the basin. Native bronze ewer, evergreen slate, flint on a pivot."""
from math import sin,cos,pi,tau
import numpy as np
import bpy
from mathutils import Vector
import lightkit as lk
import caustics as ca
BOWL=(-.078,0.,0.)
GEM=(.128,.035,.067)
SUN=6.4

def ring(name,at,profile,mat,n=192,ribs=0):
    pts=[]; faces=[]
    for j,(rad,h) in enumerate(profile):
        for i in range(n):
            a=i*tau/n
            r=rad*(1+.009*cos(ribs*a)) if ribs else rad
            pts.append((r*cos(a),r*sin(a),h))
            if j:
                k=j*n+i
                u=j*n+(i+1)%n
                faces.append((k-n,u-n,u,k))
    return ca.mesh(name,pts,faces,mat,smooth=True,at=at)
def wire(name,paths,size,mat,closed=False):
    t=bpy.data.curves.new(name,'CURVE')
    t.dimensions='3D'
    t.bevel_depth=size
    t.bevel_resolution=2
    t.materials.append(mat)
    for p in paths:
        s=t.splines.new('POLY')
        s.points.add(len(p)-1)
        s.points.foreach_set('co',[u for v in p for u in (*v,1.)])
        s.use_cyclic_u=closed
    return ca.object_at(name,t,(0,0,0))
def block(at,size,m,bevel=.0018):
    bpy.ops.mesh.primitive_cube_add(size=1,location=at)
    o=bpy.context.object
    o.name='Plinth'
    for v in o.data.vertices:v.co=Vector([x*r for x,r in zip(v.co,size)])
    o.data.update()
    o.data.materials.append(m)
    mod=o.modifiers.new('Burnished edge','BEVEL')
    mod.width=bevel
    mod.segments=3
    return o
def cutter():
    # A physical black flag overhead. Project its circular hole along the source
    # onto a horizontal plane without changing the aperture as seen from the lamp.
    d=ca.RAY
    u=ca.unit(np.cross([0.,1.,0.],d))
    v=np.cross(d,u)
    def plane(point):return point+d*((.197-point[2])/d[2])
    vs=[]; fs=[]
    for i in range(128):
        a=i*tau/128
        inner=plane(np.array(GEM)+.0365*(cos(a)*u+sin(a)*v))
        centre=plane(np.array(GEM))
        delta=inner-centre
        t=min((edge/abs(k) for k,edge in zip(delta[:2],[.071,.21]) if abs(k)>1e-10))
        vs.extend([inner,centre+t*delta])
        j=2*((i+1)%128)
        fs.append((2*i,2*i+1,j+1,j))
    o=ca.mesh('Negative fill • sun aperture',vs,fs,ca.solid('Flag',(0.,0.,0.)))
    o.visible_camera=o.visible_glossy=o.visible_transmission=o.visible_diffuse=False
    o.visible_shadow=True
    o.display_type='WIRE'
    return o

def build(s):
    s.name='漱玉   /   The shifting well'
    bg=s.world.node_tree.nodes['Background']
    bg.inputs[0].default_value=(.34,.55,.88,1)
    bg.inputs[1].default_value=.17
    s.frame_start,s.frame_end=0,47
    s.view_settings.exposure=-.46
    copper=ca.solid('Chased bronze',(.34,.126,.039),.275,.83)
    lip=ca.solid('Fire gilt',(.78,.415,.119),.216,.91)
    dark=ca.solid('Oxidised brass',(.034,.077,.075),.31,.61)
    silk=ca.solid('Night cloth',(.006,.013,.019),.69)
    crimson=ca.solid('Cinnabar',(.34,.012,.004),.38)
    base=ca.solid('Deep lacquer',(.029,.008,.004),.255)
    block((0,0,-.101),(2.7,2.7,.044),silk)
    # Lower shell, carved flutes, dark enamel channel between gilt fillets.
    ring('Foot',BOWL,[(.083,-.079),(.091,-.079),(.092,-.074),(.088,-.071),(.093,-.066)],lip)
    ring('Lotus flutes',BOWL,[(.092,-.073),(.104,-.072),(.124,-.062),(.137,-.05),(.141,-.036),(.142,-.019)],copper,384,32)
    ring('Basin',BOWL,[(.088,-.073),(.116,-.064),(.139,-.044),(.142,-.024),
        (.143,-.018),(.144,-.014),(.144,.002),(.143,.006),(.14,.009),(.136,.008),
        (.134,.005),(.134,-.009),(.134,-.061)],dark,256)
    for z,r,f in [(-.018,.143,.0013),(-.013,.144,.00072),(.001,.144,.0013),(.008,.141,.00165),(.007,.1355,.0011)]:
        ring('Drawn bead',BOWL,[(r+f*cos(tau*i/12),z+f*sin(tau*i/12)) for i in range(13)],lip,256)
    paths=[]
    for sign in [-1,1]:
        paths.append([(BOWL[0]+.14412*cos(a),.14412*sin(a),-.006+.0041*sign*sin(36*a)) for a in np.linspace(0,tau,864,endpoint=False)])
    wire('Interlocking wave',paths,.00048,lip,True)
    # The edge of the surface sits *inside* the wall. The steps are real.
    wet,bed,points=ca.basin(ca.water_material(),ca.stone_material((.106,.309,.282)),
                              center=BOWL,span=.1353,cells=144,circular=True)
    tray=ca.Tray()
    shelf,im=ca.landing(tray,color=(.37,.394,.32),sun=SUN)
    uv=tray.grid()
    outline=np.concatenate([uv[0,:-1],uv[:-1,-1],uv[-1,:0:-1],uv[:0:-1,0]])
    verts=[(x,y,d) for x,y,z in outline for d in (-.040,z)]
    n=len(outline)
    ca.mesh('Curved stone edge',verts,[(i*2,2*((i+1)%n),2*((i+1)%n)+1,2*i+1) for i in range(n)],
            ca.stone_material((.094,.13,.11)))
    wire('Lip',[outline,outline-(0.,0.,.004)],.00083,lip,True)
    x,y=tray.x,tray.y
    block((x,y,-.039),(.189,.223,.009),copper)
    block((x,y,-.055),(.174,.207,.026),base,.0032)
    block((x,y,-.069),(.182,.211,.004),lip)
    block((x,y,-.075),(.164,.20,.008),base)
    for sign in (-1,1):
        # Carved scroll on the vertical stone border.
        lines=[]
        for i in range(9):
            u=x-.078+.0195*i
            lines.append([(u+.001*a,y+sign*.1093,-.016+.001*b) for a,b in
                         [(-9,-6),(6,-6),(6,6),(-5,6),(-5,-2),(2,-2),(2,2)]])
        wire('Key fret',lines,.00057,lip)
    m,selector=ca.dispersive()
    gem=ca.gem(m,GEM)
    # Culet sits on a pin along the invariant local spin axis.
    bottom=np.array(GEM)+ca.attitude(0.)@np.array([0.,0.,-.922*.035])
    ring('Pivot',(bottom[0],bottom[1],0),[(.006,.008),(.006,.011),(.003,.014),(.0015,.016),
       (.00135,.031),(.0024,.034),(.00255,.036),(.001,.0376),(.00001,bottom[2])],lip,64)
    for j in range(48):
        ca.aim_gem(gem,spin(j))
        gem.keyframe_insert(data_path='rotation_quaternion',frame=j)
    # A small, dry sprig makes the scale and colour of the stone legible.
    stems=[]
    for side in range(3):
        root=np.array([-.239,.035,-.078])
        u=np.array([-.021+.025*side,.123,.012+.009*side])
        stems.append([root+u*t for t in np.linspace(0,1,10)])
        for k in range(7):
            mid=root+u*(.22+.104*k)
            direction=np.array([(-1)**k*.022,.016,.012])
            pts=[mid,mid+.4*direction+[-.008,.002,.002],mid+direction,
                 mid+.47*direction+[.007,-.004,.003],mid+.52*direction+[0,0,.004]]
            ca.mesh('Autumn leaf',pts,[(j,(j+1)%4,4) for j in range(4)],crimson)
    wire('Twig',stems,.0012,copper)
    key=ca.sun(SUN)
    cutter()
    ca.shadow(key,[wet],[bed],True)
    ca.light((-.26,-.31,.25),BOWL,(.39,.21),2.1,(1.,.56,.24))
    ca.light((.38,.18,.30),GEM,(.19,.27),2.7,(.34,.64,1.))
    fill=ca.light((-.082,.012,-.009),(-.078,0,-.064),(.144,.111),.021,(.27,.66,.84))
    fill.visible_camera=fill.visible_transmission=fill.visible_glossy=False
    # Reflected slats are real off-camera cards. No caustic map on the water.
    for k in range(3):
        ca.card((-.236+.029*k,.35,.34),BOWL,.009+.003*k,.26,(1.,.76,.44),2.15)
    ca.card((.085,.29,.36),GEM,.018,.23,(.84,.96,1.),3.)
    ca.card((.32,-.15,.17),GEM,.075,.24,(1.,.93,.8),4.)
    ca.card((.035,-.22,.11),GEM,.024,.145,(1.,1.,1.),4.25)
    cam=s.camera=ca.object_at('Slow crossing',bpy.data.cameras.new('50 mm'),(.02,-.55,.44))
    cam.data.lens=50.
    cam.data.clip_start=.004
    cam.data.dof.use_dof=False
    for j in range(48):
        u=j/47
        t=.55*u+.45*u*u*(3-2*u)
        cam.location=(.029+.061*t,-.59+.044*t,.508-.034*t)
        lk.aim(cam,(.012+.013*t,-.002,-.011+.004*t))
        for k in ('location','rotation_euler'):cam.keyframe_insert(data_path=k,frame=j)
    s.frame_set(0)
    return dict(water=wet,bed=bed,points=points,key=key,gem=gem,selector=selector,tray=tray,tray_obj=shelf,texture=im)

def spin(f):return 1.+34.*f/47
