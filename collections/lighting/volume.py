"""Cycles 5.2 bounded media. Metres, scene-linear RGB, angles implicit in HG g.
Start and End are planes dot(world_position, Axis) in metres. No view-ray depth tricks.
"""
from math import isfinite, log
import bpy, bmesh
from mathutils import Vector
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from barndoor import Nodes

def extinction(transmission,distance):
    if not (0<transmission<=1 and 0<distance and isfinite(distance)):
        raise ValueError('Require 0 < T <= 1 and a finite positive path length')
    return -log(transmission)/distance

def sampling(scene,*,bounces=0,biased=False,step=1.,maximum=1024):
    if not (0<=bounces<=1024 and .01<=step<=100 and 2<=maximum<=65536):
        raise ValueError('Invalid volume settings')
    c=scene.cycles
    c.volume_bounces=bounces
    c.volume_biased=biased
    c.volume_step_rate=step
    c.volume_max_steps=maximum

def shader():
    b=Nodes('SL • Stratified fog',{},[])
    t=b.tree
    def pin(name,value,low=-1000.,high=1000.):
        kind='NodeSocketVector' if isinstance(value,tuple) else 'NodeSocketFloat'
        q=t.interface.new_socket(name=name,in_out='INPUT',socket_type=kind)
        q.min_value,q.max_value=low,high
        q.default_value=value
    pin('T',.66,.0001,1.)
    pin('Distance',10.,.001)
    pin('Albedo',.82,0.,1.)
    pin('Scatter RGB',(1.,1.,1.),0.,10.)
    pin('Absorb RGB',(1.,1.,1.),0.,10.)
    pin('Anisotropy',.55,-.99,.99)
    pin('Floor',0.)
    pin('Height scale',3.,.001)
    pin('Top',5.)
    pin('Top fade',.6,.001)
    pin('Axis',(0.,1.,0.))
    pin('Start',0.)
    pin('End',20.)
    pin('Edge',.55,.001)
    pin('Camera clear',0.,0.)
    pin('Clear fade',.6,.001)
    pin('Texture',.18,0.,1.)
    pin('Frequency',.8,.001)
    pin('Velocity',(.025,0.,.009))
    pin('Seconds',0.,-1e6,1e6)
    t.interface.new_socket(name='Volume',in_out='OUTPUT',socket_type='NodeSocketShader')
    t.interface.new_socket(name='Relative density',in_out='OUTPUT',socket_type='NodeSocketFloat')
    b.rows[0]=1560
    p=b.p
    def vec(op,a,c=None):
        n=b.node('ShaderNodeVectorMath',op.title(),b.depth(a,c or 0.))
        n.operation=op
        b.feed(n.inputs[0],a)
        if c is not None:
            b.feed(n.inputs['Scale'] if op=='SCALE' else n.inputs[1],c)
        return n.outputs['Value' if op in ('DOT_PRODUCT','LENGTH') else 'Vector']
    def edge(x,width):
        node=b.node('ShaderNodeMapRange','Smooth boundary',b.depth(x,width))
        node.interpolation_type='SMOOTHSTEP'
        b.feed(node.inputs[0],x)
        b.feed(node.inputs[2],width)
        return node.outputs[0]
    pos=b.node('ShaderNodeNewGeometry','World space').outputs['Position']
    sep=b.node('ShaderNodeSeparateXYZ','World elevation',1)
    b.feed(sep.inputs[0],pos)
    z=sep.outputs['Z']
    height=b.math('MAXIMUM',0.,b.sub(z,p['Floor']))
    falloff=b.math('EXPONENT',b.mul(-1.,b.div(height,p['Height scale'])))
    top=edge(b.sub(p['Top'],z),p['Top fade'])
    depth=vec('DOT_PRODUCT',pos,vec('NORMALIZE',p['Axis']))
    near=edge(b.sub(depth,p['Start']),p['Edge'])
    far=edge(b.sub(p['End'],depth),p['Edge'])
    cam=b.node('ShaderNodeVectorTransform','World point to camera sphere',1)
    cam.vector_type='POINT'
    cam.convert_from='WORLD'
    cam.convert_to='CAMERA'
    b.feed(cam.inputs[0],pos)
    radius=vec('LENGTH',cam.outputs[0])
    ramp=edge(b.sub(radius,p['Camera clear']),p['Clear fade'])
    clear=b.mix(1.,ramp,b.math('GREATER_THAN',p['Camera clear'],0.))
    advect=vec('SUBTRACT',pos,vec('SCALE',p['Velocity'],p['Seconds']))
    tex=b.node('ShaderNodeTexNoise','Advect in world metres',b.depth(advect))
    tex.noise_dimensions='3D'
    tex.inputs['Detail'].default_value=1.6
    b.feed(tex.inputs['Vector'],advect)
    b.feed(tex.inputs['Scale'],p['Frequency'])
    # Unit mean around a noise value of 0.5, never negative.
    n=b.mix(1.,b.mul(2.,tex.outputs['Fac']),p['Texture'])
    density=b.mul(b.mul(falloff,top),b.mul(b.mul(near,far),b.mul(clear,n)))
    sigma=b.div(b.mul(-1.,b.math('LOGARITHM',p['T'],2.718281828459)),p['Distance'])
    mass=b.mul(density,sigma)
    sc=vec('SCALE',p['Scatter RGB'],b.mul(mass,p['Albedo']))
    ab=vec('SCALE',p['Absorb RGB'],b.mul(mass,b.sub(1.,p['Albedo'])))
    co=b.node('ShaderNodeVolumeCoefficients','HG • per metre',b.depth(ab,sc))
    for name,value in [('Absorption Coefficients',ab),('Scatter Coefficients',sc),('Anisotropy',p['Anisotropy'])]:
        b.feed(co.inputs[name],value)
    return b.finish(co.outputs[0],density)

def material(name='Air',*,uniform=False,tree=None,**params):
    """Uniform creates constant coefficients, without any spatial inputs."""
    m=bpy.data.materials.new(name)
    nt=m.node_tree
    nt.nodes.clear()
    out=nt.nodes.new('ShaderNodeOutputMaterial')
    out.location=(300,200)
    if uniform:
        a=params.get('Albedo',.82)
        g=params.get('Anisotropy',.55)
        if not (0.<=a<=1. and -1.<g<1.):
            raise ValueError('Require 0 <= Albedo <= 1 and -1 < Anisotropy < 1')
        sigma=extinction(params.get('T',.66),params.get('Distance',10.))
        node=nt.nodes.new('ShaderNodeVolumeCoefficients')
        for key,tint,v in [('Absorption','Absorb',1-a),('Scatter','Scatter',a)]:
            node.inputs[key+' Coefficients'].default_value=tuple(
                x*sigma*v for x in params.get(tint+'_RGB',(1.,)*3))
        node.inputs['Anisotropy'].default_value=g
    else:
        node=nt.nodes.new('ShaderNodeGroup')
        node.node_tree=tree or shader()
        node.width=240
        node.name=node.label='Air controls'
        extinction(params.get('T',.66),params.get('Distance',10.))
        for k,v in params.items():
            node.inputs[k.replace('_',' ')].default_value=v
        if Vector(node.inputs['Axis'].default_value).length<1.e-6 or node.inputs['Start'].default_value>=node.inputs['End'].default_value:
            raise ValueError('Need a nonzero depth axis and an ordered world interval')
    node.location=(-180,200)
    nt.links.new(node.outputs[0],out.inputs['Volume'])
    return m,node

def clock(scene,node,start,end):
    """Integrate seconds exactly for constant world velocity, with editable linear keys."""
    if end<=start:raise ValueError('Reversed shot')
    socket=node.inputs['Seconds']
    for f in (start,end):
        socket.default_value=(f-start)*scene.render.fps_base/scene.render.fps
        socket.keyframe_insert(data_path='default_value',frame=f)
    ad=node.id_data.animation_data
    for curve in ad.action.layers[0].strips[0].channelbag(ad.action_slot).fcurves:
        if curve.data_path==socket.path_from_id('default_value'):
            curve.extrapolation='LINEAR'
            for key in curve.keyframe_points:key.interpolation='LINEAR'

def domain(collection,lo,hi,m,name='Local atmosphere',*,allow_overlap=False):
    """Construct a closed outward-facing world box. Reject touching or overlapping Lab domains."""
    if not all(isfinite(a) and isfinite(b) and a<b for a,b in zip(lo,hi)):
        raise ValueError('Invalid bounds')
    bpy.context.view_layer.update()
    if not allow_overlap:
        for o in bpy.context.scene.objects:
            if not o.get('sl_volume'):continue
            corners=[o.matrix_world@Vector(v) for v in o.bound_box]
            if all(min(p[i] for p in corners)<=hi[i]+1.e-5 and max(p[i] for p in corners)>=lo[i]-1.e-5 for i in range(3)):
                raise ValueError('Intersecting volume bounds: '+o.name)
    bm=bmesh.new()
    try:
        bmesh.ops.create_cube(bm,size=1.)
        for v in bm.verts:
            v.co=Vector([(b-a)*x+(b+a)*.5 for x,a,b in zip(v.co,lo,hi)])
        bm.normal_update()
        if not all(e.is_manifold for e in bm.edges) or bm.calc_volume(signed=True)<=0:
            raise ValueError('Nonclosed or inverted volume')
        mesh=bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
    finally:bm.free()
    o=bpy.data.objects.new(name,mesh)
    collection.objects.link(o)
    mesh.materials.append(m)
    o.display_type='WIRE'
    o['sl_volume']=True
    # No surface closure. Keep real attenuation on light paths.
    o.visible_shadow=True
    return o
