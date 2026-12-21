"""G05/P05. Tangent slopes in metres per metre. Pure NumPy until a node builder is called."""
from pathlib import Path
from math import pi
import sys
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent))
import slopes

def detail_tradeoff(raw,filtered):
    """Compare temporal high-pass differences and spatial contrast on one patch.

    A lower temporal RMS alone can be achieved by erasing the texture. Keep
    both signed changes, including regressions, and reject an empty reference.
    """
    before,after=np.array([[edit['rms_255'],edit['contrast_255']]
                           for edit in (raw,filtered)],dtype=float)
    if not (np.isfinite([before,after]).all() and (before>0).all() and (after>=0).all()):
        raise ValueError('Expected finite, nonnegative RMS and contrast with positive Raw baselines')
    shimmer,contrast=after/before
    return dict(rms_reduction=float(1-shimmer),detail_retention=float(contrast),
                detail_softened=bool(contrast<1.))

def hammer(n=256, pitch=0.000061, angle=26., rms=.09, seed=54051):
    """Seamless height, with overlapping elongated strikes and fine drawn lines.
    Angle in degrees describes the wide *slope* axis, perpendicular to the scratches.
    """
    if n<32 or pitch<=0 or rms<=0: raise ValueError('Invalid tile size, pitch or RMS')
    rng=np.random.default_rng(seed)
    ky,kx=np.meshgrid(np.fft.fftfreq(n),np.fft.fftfreq(n),indexing='ij')
    a=np.deg2rad(angle)
    u,v=kx*np.cos(a)+ky*np.sin(a),ky*np.cos(a)-kx*np.sin(a)
    def band(f,w,l):
        filt=np.exp(-.5*(((abs(u)-f)/w)**2+(v/l)**2))
        h=np.fft.ifft2(np.fft.fft2(rng.normal(size=(n,n)))*filt).real
        return h/h.std()
    # Broader shallow peens plus irregular fine scratches.
    dents=band(.038,.023,.021)
    h=.81*(dents-.25*dents*dents)+band(.143,.041,.024)+.18*band(.272,.062,.022)
    dx,dy=derivatives(h,(pitch,pitch))
    return (h-h.mean())*(rms/(dx*np.cos(a)+dy*np.sin(a)).std())

def derivatives(height,pitch):
    h=np.asarray(height,dtype=np.float64)
    p=np.asarray(pitch,dtype=float)
    if h.ndim!=2 or min(h.shape)<3 or p.shape!=(2,) or not np.isfinite(h).all() or not np.isfinite(p).all() or min(p)<=0:
        raise ValueError('Expected periodic 2D linear heights and two finite positive spacings')
    return tuple((np.roll(h,-1,i)-np.roll(h,1,i))/(2*s) for i,s in zip((1,0),p))

def pyramid(height,pitch,levels=(0,1,2,4,8,16,32)):
    """Periodic Gaussian footprint in input texels. Row zero is V=0. No log or gamma.
    Maintain the (x, y, xx, xy, yy) convention from slopes.py. Filter raw products.
    """
    x,y=derivatives(height,pitch)
    if len(levels)<2 or levels[0]!=0 or not all(np.isfinite(levels)) or min(np.diff(levels))<=0:
        raise ValueError('Start with the unfiltered level and increase widths')
    raw=np.stack([x,y,x*x,x*y,y*y],axis=-1)
    f=np.fft.rfft2(raw,axes=(0,1))
    h,w=x.shape
    yy,xx=np.ogrid[:h,:w]
    r2=np.minimum(yy,h-yy)**2+np.minimum(xx,w-xx)**2
    result={0:raw}
    for k in levels[1:]:
        # A positive wrapped kernel preserves positive semidefinite covariance.
        g=np.exp(-.5*r2/(.46*k)**2)
        filt=np.fft.rfft2(g/g.sum())
        result[k]=np.fft.irfft2(f*filt[:,:,None],s=(h,w),axes=(0,1))
    return result

def parameters(moments,roughness=.18,strength=1.,retention=1.,gain=1.65):
    """Numerical counterpart of the node graph. Return normal, r, anisotropy, turns.
    Finite-width heuristic for GGX. Infinite-tail GGX does not have finite slope variance.
    """
    m=np.asarray(moments,float).copy()
    if m.shape[-1]!=5 or not 0<=retention<=1 or not 0<roughness<=1 or gain<0 or strength<0:
        raise ValueError('Invalid distribution')
    m[...,:2]*=strength*retention
    m[...,2:]*=strength**2
    major,minor,angle=slopes.distribution(m)
    ax,ay=[np.minimum(1,np.sqrt(roughness**4+gain*d*d)) for d in (major,minor)]
    n=np.concatenate((-m[...,:2],np.ones_like(m[...,0:1])),axis=-1)
    n/=np.linalg.norm(n,axis=-1,keepdims=True)
    return n,(ax*ay)**.25,np.clip((1-ay/ax)/.9,0,1),.5+angle/(2*pi)

def assets(height=None,pitch=.000061,angle=26.,levels=(0,1,2,4,8,16,32)):
    """One reusable pair of signed floating-point RGB textures per level, in memory."""
    import bpy
    if height is None:height=hammer(pitch=pitch,angle=angle)
    data=pyramid(height,(pitch,pitch),levels)
    h,w=data[0].shape[:2]
    maps={}
    for i,m in data.items():
        pair=[]
        for name,channels in (('Mean',m[:,:,:2]),('Products',m[:,:,2:])):
            im=bpy.data.images.new(f'SL {name} {i}px',width=w,height=h,float_buffer=True,alpha=False)
            im.colorspace_settings.name='Non-Color'
            rgba=np.ones((h,w,4),np.float32)
            rgba[:,:,:channels.shape[2]]=channels
            im.pixels.foreach_set(rgba.ravel())
            im.update()
            pair.append(im)
        maps[i]=pair
    return dict(maps=maps,pitch=pitch,size=(w,h),mean=data[0].mean((0,1)),angle=angle)

# Small helpers for native node graphs. Lazy bpy import keeps the math importable in a plain interpreter.
class Graph:
    def __init__(self,name,params,outputs):
        import bpy
        self.tree=bpy.data.node_groups.new(name,'ShaderNodeTree')
        self.rows={}
        for k,v in params.items():
            kind='Vector' if isinstance(v,tuple) else 'Float'
            q=self.tree.interface.new_socket(name=k,in_out='INPUT',socket_type='NodeSocket'+kind)
            if kind=='Float':
                value,q.min_value,q.max_value=v
                q.default_value=value
            else:q.default_value=v
        for k,kind in outputs.items():
            self.tree.interface.new_socket(name=k,in_out='OUTPUT',socket_type='NodeSocket'+kind)
        self.p=self.node('NodeGroupInput','Parameters').outputs
        self.rows[0]=len(params)*40+265
    def node(self,k,label,*args):
        col=max([int(round(x.node.location.x/246))+1 for x in args if hasattr(x,'node')]+[0])
        n=self.tree.nodes.new(k)
        n.location=(246*col,-self.rows.get(col,0))
        self.rows[col]=self.rows.get(col,0)+(182 if k=='ShaderNodeMath' else 470)
        n.label=label
        if k=='ShaderNodeGroup':n.width=212
        return n
    def feed(self,q,v):
        if hasattr(v,'node'):self.tree.links.new(v,q)
        else:q.default_value=v
    def math(self,op,*vals):
        n=self.node('ShaderNodeMath',op.title(),*vals)
        n.operation=op
        for q,v in zip(n.inputs,vals):self.feed(q,v)
        return n.outputs[0]
    def add(self,x,y):return self.math('ADD',x,y)
    def sub(self,x,y):return self.math('SUBTRACT',x,y)
    def mul(self,x,y):return self.math('MULTIPLY',x,y)
    def div(self,x,y):return self.math('DIVIDE',x,y)
    def sq(self,x):return self.mul(x,x)
    def root(self,x):return self.math('SQRT',self.math('MAXIMUM',0.,x))
    def clamp(self,x):return self.math('MINIMUM',1.,self.math('MAXIMUM',0.,x))
    def mix(self,x,y,t):return self.add(x,self.mul(self.sub(y,x),t))
    def ramp(self,x,a,b):return self.clamp(self.div(self.sub(x,a),self.sub(b,a)))
    def vec(self,op,x,y=None):
        n=self.node('ShaderNodeVectorMath',op.title(),x,y)
        n.operation=op
        self.feed(n.inputs[0],x)
        if y is not None:self.feed(n.inputs['Scale'] if op=='SCALE' else n.inputs[1],y)
        return n.outputs['Value' if op in ('LENGTH','DOT_PRODUCT') else 'Vector']
    def combine(self,*args):
        n=self.node('ShaderNodeCombineXYZ','Axes',*args)
        for q,v in zip(n.inputs,args):self.feed(q,v)
        return n.outputs[0]
    def xyz(self,x):
        n=self.node('ShaderNodeSeparateXYZ','Components',x)
        self.feed(n.inputs[0],x)
        return n.outputs[:3]
    def blend(self,x,y,t):return self.vec('ADD',x,self.vec('SCALE',self.vec('SUBTRACT',y,x),t))
    def noise(self,x,scale,detail=2.):
        n=self.node('ShaderNodeTexNoise','3D grain',x,scale)
        self.feed(n.inputs['Vector'],x)
        self.feed(n.inputs['Scale'],scale)
        self.feed(n.inputs['Detail'],detail)
        return n.outputs['Fac']
    def end(self,*values):
        out=self.node('NodeGroupOutput','Output',*values)
        for q,v in zip(out.inputs,values):self.feed(q,v)
        return self.tree

def slope_tree(tile,mode,uv='UVMap'):
    """Use metre-based UVs. The cone width is an isotropic upper estimate at grazing incidence."""
    if mode not in ('Raw','Naive','Filtered'):raise ValueError(mode)
    b=Graph('SL • Tangent moments / '+mode,{
        'Base':[.18,.025,1.],'Strength':[1.,0.,3.],'Gain':[1.65,0.,5.],
        'Pixel scale':[.001,1e-9,100.],'Ortho':[0.,0.,1.],'Fade':[.38,0.,1.]},
        {'Normal':'Vector','Roughness':'Float','Anisotropy':'Float','Turns':'Float','Footprint':'Float'})
    p=b.p
    geo=b.node('ShaderNodeNewGeometry','Local view')
    view=b.node('ShaderNodeCameraData','Camera')
    z=b.math('ABSOLUTE',view.outputs['View Z Depth'])
    cos=b.math('ABSOLUTE',b.vec('DOT_PRODUCT',geo.outputs['Normal'],geo.outputs['Incoming']))
    width=b.mul(p['Pixel scale'],b.mix(z,1.,p['Ortho']))
    fp=b.div(width,b.mul(tile['pitch'],b.math('MAXIMUM',.16,cos)))
    base=p['Base']
    if mode=='Naive':
        tr=.5*float(tile['mean'][2]+tile['mean'][4])
        r=b.root(b.root(b.add(b.sq(b.sq(base)),b.mul(b.mul(p['Gain'],tr),b.sq(p['Strength'])))))
        return b.end(geo.outputs['Normal'],b.clamp(r),0.,0.,fp)
    coord=b.node('ShaderNodeUVMap','Metric UV')
    coord.uv_map=uv
    w,h=tile['size']
    st=b.vec('MULTIPLY',coord.outputs[0],(1/(tile['pitch']*w),1/(tile['pitch']*h),1.))
    def sample(im):
        n=b.node('ShaderNodeTexImage',im.name,st)
        n.image=im
        n.extension='REPEAT'
        n.interpolation='Linear'
        b.feed(n.inputs['Vector'],st)
        return n.outputs['Color']
    maps=tile['maps']
    mean=sample(maps[0][0])
    strength=p['Strength']
    if mode=='Raw':
        r,an,rot=base,0.,0.
        mu=b.vec('SCALE',mean,strength)
    else:
        products=sample(maps[0][1])
        last=0
        for k,(a,c) in list(maps.items())[1:]:
            t=b.ramp(fp,last,k)
            mean=b.blend(mean,sample(a),t)
            products=b.blend(products,sample(c),t)
            last=k
        # Reducing the resolved mean transfers slope energy into covariance.
        retain=b.sub(1.,b.mul(p['Fade'],b.ramp(fp,2.,16.)))
        mu=b.vec('SCALE',mean,b.mul(strength,retain))
        x,y,_=b.xyz(mu)
        xx,xy,yy=b.xyz(b.vec('SCALE',products,b.sq(strength)))
        u,v,t=b.sub(xx,b.sq(x)),b.sub(xy,b.mul(x,y)),b.sub(yy,b.sq(y))
        dx,dy=b.sub(u,t),b.mul(2.,v)
        diff=b.root(b.add(b.sq(dx),b.sq(dy)))
        trace=b.add(u,t)
        def alpha(val):
            spread=b.mul(.5,b.math('MAXIMUM',0.,val))
            return b.clamp(b.root(b.add(b.sq(b.sq(base)),b.mul(p['Gain'],spread))))
        ax,ay=alpha(b.add(trace,diff)),alpha(b.sub(trace,diff))
        r=b.root(b.root(b.mul(ax,ay)))
        an=b.clamp(b.div(b.sub(1.,b.div(ay,ax)),.9))
        rot=b.add(.5,b.mul(1/(4*pi),b.math('ARCTAN2',dy,dx)))
    sx,sy,_=b.xyz(mu)
    tangent=b.vec('NORMALIZE',b.combine(b.mul(-1.,sx),b.mul(-1.,sy),1.))
    color=b.vec('ADD',b.vec('SCALE',tangent,.5),(.5,.5,.5))
    n=b.node('ShaderNodeNormalMap','Right-handed tangent normal',color)
    n.space='TANGENT'
    n.uv_map=uv
    b.feed(n.inputs['Color'],color)
    return b.end(n.outputs['Normal'],r,an,rot,fp)

def material(tree):
    import bpy
    m=bpy.data.materials.new(tree.name)
    t=m.node_tree
    t.nodes.clear()
    group=t.nodes.new('ShaderNodeGroup')
    group.node_tree=tree
    group.name='Controls'
    group.width=265
    out=t.nodes.new('ShaderNodeOutputMaterial')
    out.location=(410,0)
    t.links.new(group.outputs['BSDF'],out.inputs['Surface'])
    return m

def calibrate(m,scene):
    """Call after changing the camera, zoom or resolution. Horizontal fit, square pixels."""
    r=scene.render
    cam=scene.camera.data
    width=r.resolution_x*r.resolution_percentage/100
    if cam.type not in ('ORTHO','PERSP') or r.pixel_aspect_x!=r.pixel_aspect_y:
        raise ValueError('Need a square-pixel perspective or orthographic camera')
    if cam.sensor_fit=='VERTICAL' or (cam.sensor_fit=='AUTO' and r.resolution_y>r.resolution_x):
        raise ValueError('Use horizontal sensor fit')
    ortho=cam.type=='ORTHO'
    unit=cam.ortho_scale if ortho else cam.sensor_width/cam.lens
    q=m.node_tree.nodes['Controls'].inputs
    if not np.isclose(q['Pixel scale'].default_value,unit/width,atol=1e-12,rtol=1e-7):
        q['Pixel scale'].default_value=unit/width
    if q['Ortho'].default_value!=float(ortho):q['Ortho'].default_value=float(ortho)
    return unit/width

def bronze(tile,mode='Filtered',*,coupon=False,uv='UVMap',multiscatter=True):
    """Oxide coverage, separate alloy exposure and contact polish. AO is a cavity proxy.
    coupon=True isolates the three specular filters from colour, bevel wear and clear coat.
    """
    title='SL • Worn bronze' if mode=='Filtered' else 'SL • Worn bronze / '+mode
    b=Graph(title,{
        'Alloy':(.52,.225,.066),'Polish':(.86,.51,.18),'Oxide':(.073,.024,.009),
        'Verdigris':(.028,.174,.123),'Contact':[.77,0.,1.],'Cavity radius':[.004,.0001,.1],
        'Curvature':[9.,0.,40.],'Patina':[.85,0.,1.],'Coat':[.045,0.,1.],
        'Roughness':[.163 if coupon else .19,.03,.84],'Scratches':[1.,0.,3.],
        'Variance gain':[1.65,0.,5.],'Fade':[.38,0.,1.],
        'Pixel scale':[.001,1.e-9,100.],'Ortho':[0.,0.,1.]},
        {'BSDF':'Shader','Base roughness':'Float','Effective roughness':'Float',
         'Wear':'Float','Oxide coverage':'Float','Footprint':'Float'})
    p=b.p
    geo=b.node('ShaderNodeNewGeometry','Cast surface')
    if coupon:
        wear,oxide,base,metal,col,coat=0.,0.,p['Roughness'],1.,p['Alloy'],0.
    else:
        ao=b.node('ShaderNodeAmbientOcclusion','Open surface / contact shadow',p['Cavity radius'])
        ao.samples=3
        b.feed(ao.inputs['Distance'],p['Cavity radius'])
        opened=ao.outputs['AO']
        curve=b.mul(p['Curvature'],b.sub(geo.outputs['Pointiness'],.5))
        convex=b.clamp(curve)
        recess=b.clamp(b.add(b.mul(-1.,curve),b.mul(1.65,b.sub(1.,opened))))
        co=b.node('ShaderNodeTexCoord','Casting coordinates').outputs['Object']
        streak=b.noise(b.vec('MULTIPLY',co,(1.,1.,2.4)),43.,3.)
        pits=b.noise(co,316.,2.5)
        polish=b.mul(p['Contact'],b.add(.42,b.mul(.73,streak)))
        wear=b.clamp(b.mul(b.mul(convex,opened),polish))
        coverage=b.clamp(b.add(b.mul(1.45,recess),b.mul(.48,b.ramp(streak,.56,.735))))
        oxide=b.mul(p['Patina'],b.mul(coverage,b.sub(1.,wear)))
        green=b.mul(b.ramp(b.add(pits,b.mul(.17,streak)),.515,.795),b.add(.13,b.mul(.85,recess)))
        exposed=b.blend(p['Alloy'],p['Polish'],wear)
        film=b.blend(p['Oxide'],p['Verdigris'],green)
        col=b.blend(exposed,film,oxide)
        metal=b.sub(1.,b.mul(.96,oxide))
        base=b.mix(b.mix(p['Roughness'],.105,wear),.61,oxide)
        coat=b.mul(p['Coat'],metal)
    strength=b.mul(p['Scratches'],b.mul(b.sub(1.,b.mul(.88,oxide)),b.sub(1.,b.mul(.55,wear))))
    micro=b.node('ShaderNodeGroup','Slope distribution',base,strength)
    micro.node_tree=slope_tree(tile,mode,uv)
    for key,v in [('Base',base),('Strength',strength),('Gain',p['Variance gain']),('Fade',p['Fade']),
                  ('Pixel scale',p['Pixel scale']),('Ortho',p['Ortho'])]:
        b.feed(micro.inputs[key],v)
    tang=b.node('ShaderNodeTangent','U axis')
    tang.direction_type='UV_MAP'
    tang.uv_map=uv
    m=micro.outputs
    bs=b.node('ShaderNodeBsdfPrincipled','Alloy and weathering',col,m['Normal'])
    bs.distribution='MULTI_GGX' if multiscatter else 'GGX'
    aniso=next(k for k in ('Anisotropic IOR Level','Anisotropic') if bs.inputs.get(k) is not None)
    for k,v in [('Base Color',col),('Metallic',metal),('Roughness',m['Roughness']),
                ('Coat Weight',coat),('Coat Roughness',.26),('Normal',m['Normal']),
                (aniso,m['Anisotropy']),('Anisotropic Rotation',m['Turns']),('Tangent',tang.outputs[0])]:
        b.feed(bs.inputs[k],v)
    return material(b.end(bs.outputs[0],base,m['Roughness'],wear,oxide,m['Footprint']))

def timber():
    """A solid in local metres. Longitudinal Z is the trunk axis, including rotated tenons."""
    b=Graph('SL • Sawn timber',{
        'Spring growth':(.385,.159,.047),'Late growth':(.074,.021,.006),
        'Pith':(-.011,.007,0.),'Ring pitch':[.0035,.0003,.03],'Wander':[.0013,0.,.015],
        'Pores':[.59,0.,1.],'Saw marks':[.24,0.,1.],'Height':[.000135,0.,.002],
        'Roughness':[.405,.12,.82],'End roughness':[.56,.12,.88],'Wax':[.08,0.,1.]},
        {'BSDF':'Shader','End grain':'Float','Growth':'Float','Roughness':'Float'})
    p=b.p
    coord=b.node('ShaderNodeTexCoord','Local metres')
    geom=b.node('ShaderNodeNewGeometry','Cut direction')
    normal=b.node('ShaderNodeVectorTransform','Local normal',geom.outputs[0])
    normal.vector_type='NORMAL'
    normal.convert_from='WORLD'
    normal.convert_to='OBJECT'
    b.feed(normal.inputs[0],geom.outputs['Normal'])
    end=b.ramp(b.math('ABSOLUTE',b.xyz(normal.outputs[0])[2]),.38,.9)
    x=b.vec('SUBTRACT',coord.outputs['Object'],p['Pith'])
    elliptic=b.vec('MULTIPLY',x,(1.,1.15,0.))
    wander=b.sub(b.noise(b.vec('MULTIPLY',x,(1.,1.,.24)),32.,3.),.5)
    radius=b.add(b.vec('LENGTH',elliptic),b.mul(wander,p['Wander']))
    phase=b.mul(2*pi,b.div(radius,p['Ring pitch']))
    late=b.math('POWER',b.clamp(b.add(.5,b.mul(.5,b.math('SINE',phase)))),3.)
    fibres=b.noise(b.vec('MULTIPLY',x,(1.,1.,.038)),986.,2.1)
    pores=b.mul(p['Pores'],b.ramp(fibres,.50,.76))
    saw=b.noise(b.vec('MULTIPLY',x,(.14,1.,.27)),1720.,1.)
    tool=b.mul(b.mul(end,p['Saw marks']),b.sub(saw,.5))
    grain=b.clamp(b.add(b.add(.14,b.mul(.595,late)),b.add(pores,tool)))
    color=b.vec('SCALE',b.blend(p['Spring growth'],p['Late growth'],grain),b.sub(1.,b.mul(.28,end)))
    rough=b.clamp(b.add(b.mix(p['Roughness'],p['End roughness'],end),b.mul(.11,pores)))
    height=b.sub(b.add(tool,b.mul(.29,late)),b.mul(.58,pores))
    bump=b.node('ShaderNodeBump','Saw and open vessels',height)
    b.feed(bump.inputs['Height'],height)
    b.feed(bump.inputs['Distance'],p['Height'])
    b.feed(bump.inputs['Strength'],.32)
    bs=b.node('ShaderNodeBsdfPrincipled','Fibre and wax',color,bump.outputs[0])
    for k,v in [('Base Color',color),('Roughness',rough),('Normal',bump.outputs[0]),
                ('Coat Weight',b.mul(p['Wax'],b.sub(1.,end))),('Coat Roughness',.32)]:
        b.feed(bs.inputs[k],v)
    return material(b.end(bs.outputs[0],end,late,rough))
