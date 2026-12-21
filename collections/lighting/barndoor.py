"""Cycles area-light filters in native Blender 5.2 nodes. Unit object scale, -Z emission.
BarnDoorLightFilter (OpenMoonRay 68c3dee5), projection and rounded-edge model.
Gobo slot / indexed rotation inspired by BlenderDMX 84c7dae6. No add-on required.
All aperture dimensions are metres at the focal plane. Angles in radians.
"""
import math
import bpy


class Nodes:
    """Lay out a scalar graph by dependency column so it stays editable."""
    def __init__(self, name, parameters, outputs):
        self.tree = bpy.data.node_groups.new(name, 'ShaderNodeTree')
        self.rows = {}
        for key, value in parameters.items():
            p = self.tree.interface.new_socket(name=key, in_out='INPUT', socket_type='NodeSocketFloat')
            p.default_value = value
            if key in ('Physical','Density','Round','Invert','Protect'):
                p.min_value, p.max_value = 0, 1
            if key.startswith('Soft') or key in ('Virtual back','Focus','Scale'):
                p.min_value = 0.
        for name in outputs:
            self.tree.interface.new_socket(name=name,in_out='OUTPUT',socket_type='NodeSocketFloat')
        self.p = self.node('NodeGroupInput','Controls').outputs

    def node(self, kind, title, level=0):
        n = self.tree.nodes.new(kind)
        n.label = title
        n.location = (level * 235, -self.rows.get(level,0))
        self.rows[level] = self.rows.get(level,0) + (730 if kind=='NodeGroupInput' else 410 if kind!='ShaderNodeMath' else 186)
        return n

    def feed(self, dest, v):
        if isinstance(v,(int,float)):
            dest.default_value=v
        else:
            self.tree.links.new(v, dest)

    def depth(self,*args):
        return int(max((round(x.node.location.x/235) for x in args if not isinstance(x,(int,float))),default=0))+1

    def math(self, op, *args, label=''):
        n=self.node('ShaderNodeMath',label or op.title(),self.depth(*args))
        n.operation=op
        for socket, value in zip(n.inputs,args):
            self.feed(socket,value)
        return n.outputs[0]

    def add(self,a,b): return self.math('ADD',a,b)
    def sub(self,a,b): return self.math('SUBTRACT',a,b)
    def mul(self,a,b): return self.math('MULTIPLY',a,b)
    def div(self,a,b): return self.math('DIVIDE',a,self.math('MAXIMUM',b,1e-8))
    def clamp(self,a,lo=0,hi=1): return self.math('MINIMUM',self.math('MAXIMUM',a,lo),hi)
    def mix(self,a,b,t): return self.add(a,self.mul(self.sub(b,a),t))
    def norm(self,x,y): return self.math('SQRT',self.add(self.mul(x,x),self.mul(y,y)))
    def rotate(self,x,y,angle):
        c,s=self.math('COSINE',angle),self.math('SINE',angle)
        return self.add(self.mul(x,c),self.mul(y,s)),self.sub(self.mul(y,c),self.mul(x,s))

    def finish(self,*values):
        n=self.node('NodeGroupOutput','Filter',self.depth(*values))
        for pin,v in zip(n.inputs,values):
            self.feed(pin,v)
        return self.tree


def barn_tree():
    b = Nodes('SL • Four leaves',dict(Physical=1.,Focus=.6,Protect=1.,
              **{'Virtual back':0.,'Shift X':0.,'Shift Y':0.,'Twist':0.,
                 'Left':.09,'Right':.09,'Bottom':.06,'Top':.06,
                 'Soft L':0.,'Soft R':0.,'Soft B':0.,'Soft T':0.,
                 'Round':0.,'Density':1.,'Invert':0.}),['Mask','U','V','Active'])
    p=b.p
    geo=b.node('ShaderNodeNewGeometry','Emitter sample')
    def local(pin,kind):
        vt=b.node('ShaderNodeVectorTransform','Lamp local '+kind,1)
        vt.vector_type=kind
        vt.convert_from='WORLD'
        vt.convert_to='OBJECT'
        b.feed(vt.inputs[0],geo.outputs[pin])
        sep=b.node('ShaderNodeSeparateXYZ',pin,2)
        b.feed(sep.inputs[0],vt.outputs[0])
        return sep.outputs[:3]
    x,y,z=local('Position','POINT')
    u,v,w=local('Incoming','VECTOR')
    length=b.node('ShaderNodeLightPath','Path length').outputs['Ray Length']
    forward=b.mul(w,-1)
    focus=b.math('MAXIMUM',p['Focus'],1e-5)
    depth=b.sub(b.mul(forward,length),z)
    t=b.div(b.add(focus,z),forward)
    k=b.div(b.add(focus,p['Virtual back']),b.add(depth,p['Virtual back']))
    def project(origin,d,shift):
        actual=b.add(origin,b.mul(d,t))
        central=b.mul(b.add(origin,b.mul(d,length)),k)
        return b.sub(b.mix(central,actual,p['Physical']),shift)
    a,c=b.rotate(project(x,u,p['Shift X']),project(y,v,p['Shift Y']),p['Twist'])
    # Nearest inner rectangle. The four feather controls expand only the outer ellipse.
    width,height=b.add(p['Left'],p['Right']),b.add(p['Bottom'],p['Top'])
    radius=b.mul(b.mul(.5,p['Round']),b.math('MINIMUM',width,height))
    def corner(coord,lo,hi):
        diff=b.sub(coord,b.clamp(coord,b.sub(radius,p[lo]),b.sub(p[hi],radius)))
        outer=b.add(radius,b.mix(p['Soft '+hi[0]],p['Soft '+lo[0]],b.math('LESS_THAN',diff,0)))
        return diff,b.div(diff,outer)
    dx,sx=corner(a,'Left','Right')
    dy,sy=corner(c,'Bottom','Top')
    r=b.norm(dx,dy)
    r1=b.div(r,b.norm(sx,sy))
    fraction=b.clamp(b.div(b.sub(r,radius),b.sub(r1,radius)))
    # Finite normal CDF sampled into an editable native Float Curve.
    curve=b.node('ShaderNodeFloatCurve','Gaussian CDF  /  variance 0.1',b.depth(fraction))
    mapping=curve.mapping
    mapping.initialize()
    pts=mapping.curves[0].points
    pts[0].location=(0,1)
    pts[-1].location=(1,0)
    limit=math.erf(1/math.sqrt(.2))
    for i in range(1,32):
        f=i/32
        pts.new(f,.5+.5*math.erf((1-2*f)/math.sqrt(.2))/limit)
    for point in pts:
        point.handle_type='VECTOR'
    mapping.update()
    b.feed(curve.inputs['Value'],fraction)
    # Explicit hard-edge branch also handles zero radii and empty corners.
    m=b.mix(1.,curve.outputs[0],b.math('GREATER_THAN',r,radius))
    m=b.mix(m,b.sub(1,m),p['Invert'])
    valid=b.math('GREATER_THAN',forward,1e-6)
    active=b.mul(valid,b.mix(1.,b.math('GREATER_THAN',depth,focus),p['Protect']))
    mask=b.mul(valid,b.mix(1.,m,b.mul(active,p['Density'])))
    return b.finish(mask,a,c,active)


def wheel_tree(images):
    """White passes light. Packed monochrome images, zero-based slot and indexed angle."""
    if not images:
        raise ValueError('Empty gobo wheel')
    b=Nodes('SL • Pattern wheel',{'U':0.,'V':0.,'Active':1.,'Span X':.18,'Span Y':.12,
                        'Slot':0.,'Index':0.,'Phase':0.},['Mask'])
    p=b.p
    x,y=b.rotate(p['U'],p['V'],b.add(p['Index'],p['Phase']))
    u=b.add(.5,b.div(x,p['Span X']))
    v=b.add(.5,b.div(y,p['Span Y']))
    uv=b.node('ShaderNodeCombineXYZ','Gate UV',b.depth(u,v))
    b.feed(uv.inputs[0],u)
    b.feed(uv.inputs[1],v)
    mask=0.
    slot=b.math('ROUND',p['Slot'])
    for i,image in enumerate(images):
        # These are transmission coefficients. Use a dedicated image data-block
        # if the same file is also needed as a colour texture in another shader.
        if image.colorspace_settings.name!='Non-Color':
            image.colorspace_settings.name='Non-Color'
        tex=b.node('ShaderNodeTexImage','Slot %02d'%i,b.depth(uv.outputs[0]))
        tex.image=image
        tex.extension='CLIP'
        tex.interpolation='Linear'
        b.feed(tex.inputs[0],uv.outputs[0])
        gate=b.math('COMPARE',slot,i,.1)
        mask=b.add(mask,b.mul(gate,tex.outputs['Color']))
    return b.finish(b.mix(1.,mask,p['Active']))


def phase_keys(scene, wheel, keys, phase=0.):
    """Integrate piecewise constant radians/s across (frame, speed) keys. No drivers."""
    schedule=[]
    previous=None
    seconds=scene.render.fps_base/scene.render.fps
    for f,rate in keys:
        if not all(math.isfinite(v) for v in (f,rate,phase)):
            raise ValueError('Phase and speed keys must be finite')
        if previous is not None:
            if f<=previous:
                raise ValueError('Phase frames must increase')
            phase+=(f-previous)*speed*seconds
        if not math.isfinite(phase):
            raise ValueError('Phase overflow')
        schedule.append((f,phase))
        previous,speed=f,rate
    if not schedule:
        raise ValueError('Empty phase schedule')
    pin=wheel.inputs['Phase']
    for f,value in schedule:
        pin.default_value=value
        if not pin.keyframe_insert(data_path='default_value',frame=f):
            raise RuntimeError(f'Could not key wheel at frame {f}')
    ad=wheel.id_data.animation_data
    for fc in ad.action.layers[0].strips[0].channelbag(ad.action_slot).fcurves:
        if fc.data_path==pin.path_from_id('default_value'):
            for kp in fc.keyframe_points:
                kp.interpolation='LINEAR'


def install(lamp,mode='physical',*,tree=None,images=None,replace=False,**settings):
    """Install in a fresh area light. Returns the two editable group instances."""
    if lamp.type!='LIGHT' or lamp.data.type!='AREA' or any(abs(x-1)>1e-5 for x in lamp.scale):
        raise ValueError('Expected a unit-scale Area light')
    bpy.context.view_layer.update()
    basis=lamp.matrix_world.to_3x3()
    gram=basis.transposed() @ basis
    if (abs(basis.determinant()-1.)>3e-5 or
        any(abs(gram[i][j]-float(i==j))>2e-5 for i in range(3) for j in range(3))):
        raise ValueError('Lamp world transform must be rigid, including parents')
    if mode not in ('physical','analytic'):
        raise ValueError(mode)
    data=lamp.data
    if data.use_nodes and not replace:
        raise ValueError('Use a fresh lamp or explicitly replace its tree')
    group=tree or barn_tree()
    data.use_nodes=True
    nt=data.node_tree
    nt.nodes.clear()
    node=nt.nodes.new('ShaderNodeGroup')
    node.name=node.label='Aperture'
    node.node_tree=group
    node.width=234
    node.location=(-610,200)
    node.inputs['Physical'].default_value=float(mode=='physical')
    for key,value in settings.items():
        node.inputs[key.replace('_',' ')].default_value=value
    mask=node.outputs['Mask']
    wheel=None
    if images:
        wheel=nt.nodes.new('ShaderNodeGroup')
        wheel.name=wheel.label='Gobo'
        wheel.node_tree=wheel_tree(images)
        wheel.location=(-318,-12)
        for key in ['U','V','Active']:
            nt.links.new(node.outputs[key],wheel.inputs[key])
        mul=nt.nodes.new('ShaderNodeMath')
        mul.operation='MULTIPLY'
        mul.location=(-61,200)
        nt.links.new(mask,mul.inputs[0])
        nt.links.new(wheel.outputs[0],mul.inputs[1])
        mask=mul.outputs[0]
    emit=nt.nodes.new('ShaderNodeEmission')
    emit.location=(154,200)
    out=nt.nodes.new('ShaderNodeOutputLight')
    out.location=(415,200)
    nt.links.new(mask,emit.inputs['Strength'])
    nt.links.new(emit.outputs[0],out.inputs[0])
    return node,wheel
