"""G10/G11 | metres, scene-linear RGB. NumPy ray transport + native Cycles construction.
No bpy or third party geometry library is needed for the transport functions.
"""
from dataclasses import dataclass
from functools import lru_cache
from math import pi,cos,sin,radians
import numpy as np

C,D,F=656.27,587.56,486.13
BANDS=(C,546.07,F)
ND,VD=1.805,25.0
def index(wavelength,nd=ND,vd=VD):
    """Two-term Cauchy from the Fraunhofer C, d and F lines. Input in nm."""
    l=np.asarray(wavelength,dtype=float)
    if not (nd>1 and vd>0 and np.isfinite([nd,vd]).all() and np.isfinite(l).all() and (l>0).all()):
        raise ValueError('Invalid wavelength, n_d or Abbe V_d')
    return nd+(nd-1)/vd*(l**-2-D**-2)/(F**-2-C**-2)

def unit(v):
    v=np.asarray(v,float)
    norm=np.linalg.norm(v,axis=-1,keepdims=True)
    if (norm<1e-15).any():raise ValueError('Degenerate normal')
    return v/norm
def dot(a,b):return np.einsum('...i,...i->...',a,b)
RAY=unit((.49,-.34,-.80))
def snell(direction,normal,eta):
    """Opposing normals, eta=n_from/n_to. Unpolarised Fresnel including total reflection."""
    ci=np.clip(-dot(direction,normal),0.,1.)
    k=1.-eta*eta*(1-ci*ci)
    ct=np.sqrt(np.maximum(k,0.))
    transmitted=eta*direction+(eta*ci-ct)[...,None]*normal
    reflected=direction+2*ci[...,None]*normal
    rs=(eta*ci-ct)/np.maximum(eta*ci+ct,1e-15)
    rp=(ci-eta*ct)/np.maximum(ci+eta*ct,1e-15)
    fresnel=np.where(k<=0.,1.,.5*(rs*rs+rp*rp))
    return transmitted,reflected,fresnel,k<=0.

@lru_cache(maxsize=4)
def cut(radius=.035):
    """Closed convex two-tier crown, octagonal table, finite girdle and pavilion.
    Merge coplanar supporting triangles before tracing or creating a flat-shaded mesh.
    """
    from itertools import combinations
    if radius<=0:raise ValueError('Radius')
    points=[]
    for n,r,z,phase in [(8,.55,.333,0),(8,.815,.195,pi/8),(16,1,.025,0),
                        (16,1,-.025,0),(8,.42,-.567,pi/8)]:
        for k in range(n):
            a=2*pi*k/n+phase
            points.append((r*cos(a),r*sin(a),z))
    points.append((0.,0.,-.922))
    p=np.asarray(points)
    ids=np.array(list(combinations(range(len(p)),3)))
    a,b,c=p[ids].transpose(1,0,2)
    cross=np.cross(b-a,c-a)
    good=np.linalg.norm(cross,axis=1)>1e-8
    normals=unit(cross[good])
    normals*=np.where(dot(a[good],normals)<0,-1.,1.)[:,None]
    gap=normals@p.T-dot(a[good],normals)[:,None]
    faces={}
    for i in np.flatnonzero(gap.max(1)<1e-8):
        ix=tuple(map(int,np.flatnonzero(abs(gap[i])<1e-8)))
        if ix in faces:continue
        q=p[list(ix)]
        v=q-q.mean(0)
        u=unit(v[0])
        order=np.argsort(np.arctan2(v@np.cross(normals[i],u),v@u))
        faces[ix]=[ix[int(j)] for j in order]
    live=sorted(set(k for face in faces.values() for k in face))
    fs=[tuple(live.index(k) for k in face) for face in faces.values()]
    return radius*p[live],fs

def attitude(degrees,tilt=22.,lean=-9.):
    a,b,c=map(radians,(degrees,tilt,lean))
    rz=np.array([[cos(a),-sin(a),0],[sin(a),cos(a),0],[0,0,1.]])
    rx=np.array([[1.,0,0],[0,cos(b),-sin(b)],[0,sin(b),cos(b)]])
    ry=np.array([[cos(c),0,sin(c)],[0,1.,0],[-sin(c),0,cos(c)]])
    return ry@rx@rz

def waves(x,y,t=0.):
    # Calibrated amplitudes (combined focal length ~70 mm matching the 69 mm bed) so Cycles
    # single-path MNEE recovers 73.9% (flat) / 68.5% (stepped) of flat-water flux (remaining loss
    # reflects single-path MNEE + Cycles mnee.h:851 geometry clamp G <= 2.0 at >2x peaks).
    z=0.
    for amp,period,angle,hz,phase in [(.00068,.039,.43,1.02,0.),(.00052,.032,1.94,.81,1.4),
                (.00028,.026,-.54,1.29,2.3),(.00027,.055,1.35,-.67,.77)]:
        z=z+amp*np.sin(2*pi*((x*cos(angle)+y*sin(angle))/period-t*hz)+phase)
    return z

def floor_z(x,y,curved=True):
    if not curved:return x*0-.069
    u=np.clip((x+.017+.31*y)/.009,0,1)
    v=np.clip((np.hypot(x,y)-.090)/.012,0,1)
    return -.069+1.01*(x*x+.82*y*y)+.017*u*u*(3-2*u)+.010*v*v*(3-2*v)

def water_probe(n=141):
    """Same refracted samples intersect the flat datum or the stepped bottom.
    A vertical decal would keep flat XY. Return its actual world-space registration error.
    """
    x,y=np.meshgrid(np.linspace(-.084,.036,n),np.linspace(-.048,.093,n))
    z=waves(x,y)
    eps=1.e-6
    dx=(waves(x+eps,y)-waves(x-eps,y))/(2*eps)
    dy=(waves(x,y+eps)-waves(x,y-eps))/(2*eps)
    normal=unit(np.stack([-dx,-dy,np.ones_like(z)],-1))
    ray,_,_,_=snell(RAY,normal,1/1.333)
    origin=np.stack([x,y,z],-1)
    flat=origin+ray*((-.069-z)/ray[...,2])[...,None]
    lo,hi=np.zeros_like(z),np.full_like(z,.13)
    for _ in range(23):
        mid=.5*(lo+hi)
        p=origin+ray*mid[...,None]
        above=p[...,2]>floor_z(p[...,0],p[...,1])
        lo,hi=np.where(above,mid,lo),np.where(above,hi,mid)
    err=np.linalg.norm((p-flat)[...,:2],axis=2)*1000.
    valid=(np.abs(p[...,:2])<.066).all(-1)
    return dict(median_mm=float(np.median(err[valid])),p95_mm=float(np.percentile(err[valid],95)),
                peak_mm=float(err[valid].max()),rays=int(valid.sum()))

@dataclass(frozen=True)
class Tray:
    """An actual tessellated, curved saddle. The transport and Blender share its triangles."""
    x:float=.158
    y:float=-.012
    z:float=.006
    width:float=.184
    height:float=.218
    ax:float=2.05
    ay:float=.85
    cells:int=112
    def uv(self,p):return (p[...,:2]-(self.x,self.y))/(self.width,self.height)+.5
    def height_at(self,x,y):
        return self.z+self.ax*(x-self.x)**2+self.ay*(y-self.y)**2
    def grid(self):
        x,y=np.meshgrid(self.x+np.linspace(-.5,.5,self.cells+1)*self.width,
                        self.y+np.linspace(-.5,.5,self.cells+1)*self.height)
        return np.stack([x,y,self.height_at(x,y)],-1)
    def plane(self,p):
        # A separable quadratic has coplanar corners in each rectangular cell.
        grid=np.clip(np.floor(self.uv(p)*self.cells),0,self.cells-1)
        step=np.array([self.width,self.height])/self.cells
        q=(grid-.5*self.cells)*step
        grad=(2*q+step)*(self.ax,self.ay)
        z=self.z+(q*q*(self.ax,self.ay)).sum(-1)+dot(p[:,:2]-(self.x,self.y)-q,grad)
        return z,grad
    def hit(self,p,d):
        # Clip ray to XY first. A convex graph has at most one downward crossing
        # from above. Solve the exact cell planes by interval refinement.
        t=((self.x,self.y)-p[:,:2])/np.where(abs(d[:,:2])>1e-14,d[:,:2],1e-14)
        dt=.5*np.array([self.width,self.height])/np.maximum(abs(d[:,:2]),1.e-14)
        lo=np.maximum(0.,(t-dt).max(1))
        hi=(t+dt).min(1)
        def residual(s):
            a=p+d*s[:,None]
            return a[:,2]-self.plane(a)[0]
        mask=(hi>lo)&(residual(lo)>=0)&(residual(hi)<=0)
        ix=np.flatnonzero(mask)
        p,d,lo,hi=p[ix],d[ix],lo[ix],hi[ix]
        for _ in range(13):
            mid=.5*(lo+hi)
            above=residual(mid)>0.
            lo,hi=np.where(above,mid,lo),np.where(above,hi,mid)
        a=p+d*lo[:,None]
        z,g=self.plane(a)
        a+=d*((a[:,2]-z)/np.maximum(dot(g,d[:,:2])-d[:,2],1e-12))[:,None]
        return ix,a

@lru_cache(maxsize=8)
def facets(radius,quality):
    v,faces=cut(radius)
    ns,ps,ws,which=[],[],[],[]
    for i,f in enumerate(faces):
        a=v[f[0]]
        ns.append(unit(np.cross(v[f[1]]-a,v[f[2]]-a)))
        for j in range(1,len(f)-1):
            b,c=v[f[j]]-a,v[f[j+1]]-a
            area=.5*np.linalg.norm(np.cross(b,c))
            count=max(8,int(np.ceil(quality*area/(pi*radius*radius))))
            # Stratified low-discrepancy samples stick to the facet during rotation.
            k=np.arange(count)
            u=np.sqrt((k+.5)/count)
            w=((k+.5)*.61803398875)%1.
            ps.append(a+(u*(1-w))[:,None]*b+(u*w)[:,None]*c)
            ws.extend([area/count]*count)
            which.extend([i]*count)
    normals=np.array(ns)
    offsets=dot(normals,np.array([v[f[0]] for f in faces]))
    return np.concatenate(ps),np.array(ws),np.array(which),normals,offsets

def trace(rotation,ior,*,position=(.128,.035,.067),radius=.035,ray=RAY,quality=4096,depth=22):
    """Collimated illumination. Split transmitted and internally reflected power at every hit.
    Return exit points, directions and flux / normal irradiance, plus an energy ledger.
    """
    pos,area,face,n,h=facets(radius,quality)
    ray=unit(ray)@rotation
    mu=-n@ray
    live=mu[face]>1.e-8
    p=pos[live]
    ids=face[live]
    w=area[live]*mu[ids]
    incident=w.sum()
    d,_,f,_=snell(ray,n[ids],1./ior)
    entrance=float(w@f)
    w*=1.-f
    exit_p,exit_d,flux=[],[],[]
    tir=0
    tail=0.
    for _ in range(depth):
        if not len(p):break
        # Convex polyhedron. First outward supporting plane is the next facet.
        denom=np.einsum('ij,kj->ik',d,n)
        dist=h-np.einsum('ij,kj->ik',p,n)
        np.divide(dist,denom,out=dist,where=denom>1e-10)
        dist[denom<=1.e-10]=np.inf
        dist[np.arange(len(p)),ids]=np.inf
        ids=dist.argmin(1)
        steps=dist[np.arange(len(p)),ids]
        if not np.isfinite(steps).all() or steps.min()<-1.e-8:raise ValueError('Nonconvex cut')
        p=p+d*steps[:,None]
        out,d,f,total=snell(d,-n[ids],ior)
        tir+=int(total.sum())
        exit_p.append(p[~total])
        exit_d.append(out[~total])
        flux.append((w*(1-f))[~total])
        w*=f
        live=w>1.e-5*incident/quality
        tail+=w[~live].sum()
        p,d,w,ids=p[live],d[live],w[live],ids[live]
    power=np.concatenate(flux)
    loss=tail+w.sum()
    ledger=dict(incident=float(incident),entry_reflection=entrance,escaped=float(power.sum()),
                residual=float(loss),residual_fraction=float(loss/incident),tir_events=tir,
                balance_error=float(abs(entrance+power.sum()+loss-incident)/incident))
    return np.concatenate(exit_p)@rotation.T+position,np.concatenate(exit_d)@rotation.T,power,ledger

def deposit(tray,p,d,w,res=256,blur=.00115):
    """Bilinear flux splat with normalized finite reconstruction and actual receiver area."""
    ix,hits=tray.hit(p,d)
    power=w[ix]
    st=tray.uv(hits)*res-.5
    xy=np.floor(st).astype(int)
    u,v=(st-xy).T
    grid=np.zeros((res,res),float)
    for j,a in enumerate([1-v,v]):
        for i,b in enumerate([1-u,u]):
            x,y=np.clip(xy+(i,j),0,res-1).T
            grid+=np.bincount(y*res+x,weights=power*a*b,minlength=res*res).reshape(res,res)
    for axis,size in enumerate([tray.height,tray.width]):
        sigma=blur*res/size
        if sigma<=0:continue
        r=int(np.ceil(3.5*sigma))
        weights=np.exp(-.5*(np.arange(-r,r+1)/sigma)**2)
        grid=np.apply_along_axis(lambda z:np.convolve(z,weights/weights.sum(),mode='same'),axis,grid)
    uv=(np.arange(res)+.5)/res-.5
    x,y=np.meshgrid(tray.x+uv*tray.width,tray.y+uv*tray.height)
    _,grad=tray.plane(np.stack([x,y],-1).reshape(-1,2))
    area=tray.width*tray.height/res**2*np.sqrt(1+dot(grad,grad)).reshape(res,res)
    stats=dict(caught=float(power.sum()),after_filter=float(grid.sum()),count=len(ix),
               peak=float((grid/area).max()),centre_m=np.average(hits,axis=0,weights=power).tolist() if len(ix) else None)
    return grid/area,stats

def spectrum(angle,tray=Tray(),*,quality=4096,res=256,compare=False,nd=ND,vd=VD,
             rotation=None,**kwargs):
    from dataclasses import replace
    rot=attitude(angle) if rotation is None else rotation
    maps,stats=[],[]
    for l in BANDS:
        n=float(index(l,nd,vd))
        p,d,w,info=trace(rot,n,quality=quality,**kwargs)
        a,hit=deposit(tray,p,d,w,res)
        info.update(wavelength=l,ior=n,**hit)
        if compare:
            flat=replace(tray,ax=0.,ay=0.)
            b,_=deposit(flat,p,d,w,res)
            info['flat_relative_l1']=float(abs(a-b).sum()/max(a.sum(),1.e-18))
            ix,q=tray.hit(p,d)
            keep=d[ix,2]<-1e-6
            delta=(tray.z-q[keep,2])/d[ix[keep],2]
            flat_xy=q[keep,:2]+d[ix[keep],:2]*delta[:,None]
            valid=(abs(flat.uv(flat_xy)-.5)<.5).all(1)
            if valid.any():
                error=np.linalg.norm(flat_xy-q[keep,:2],axis=-1)
                info['flat_registration_mm']=float(1000*np.average(error[valid],weights=w[ix[keep][valid]]))
        maps.append(a)
        stats.append(info)
    return np.stack(maps,-1).astype(np.float32),stats

# Blender side. Keep the numerical path importable with NumPy alone.
def mesh(name,points,faces,mat=None,*,smooth=False,uv=None,at=(0,0,0)):
    import bpy
    shape=bpy.data.meshes.new(name)
    shape.from_pydata(np.asarray(points).tolist(),[],faces)
    shape.update()
    if smooth:shape.polygons.foreach_set('use_smooth',[True]*len(shape.polygons))
    if uv is not None:
        layer=shape.uv_layers.new(name='UVMap')
        ids=np.empty(len(shape.loops),np.int32)
        shape.loops.foreach_get('vertex_index',ids)
        layer.data.foreach_set('uv',np.asarray(uv,np.float32)[ids].ravel())
    if mat:shape.materials.append(mat)
    o=bpy.data.objects.new(name,shape)
    bpy.context.scene.collection.objects.link(o)
    o.location=at
    return o

def grid_mesh(name,xyz,mat,uv=None,at=(0,0,0)):
    h,w,_=xyz.shape
    faces=[]
    for j in range(h-1):
        for i in range(w-1):
            k=j*w+i
            faces.extend(((k,k+1,k+w+1),(k,k+w+1,k+w)))
    return mesh(name,xyz.reshape(-1,3),faces,mat,smooth=True,uv=uv,at=at)

def node_material(name,kind):
    import bpy
    m=bpy.data.materials.new(name)
    t=m.node_tree
    t.nodes.clear()
    out=t.nodes.new('ShaderNodeOutputMaterial')
    out.location=(340,0)
    node=t.nodes.new(kind)
    if kind!='ShaderNodeGroup':t.links.new(node.outputs[0],out.inputs['Surface'])
    return m,node

def solid(name,rgb,rough=.3,metal=0.):
    m,b=node_material(name,'ShaderNodeBsdfPrincipled')
    b.inputs['Base Color'].default_value=(*rgb,1.)
    b.inputs['Roughness'].default_value=rough
    b.inputs['Metallic'].default_value=metal
    m.diffuse_color=(*rgb,1.)
    return m

def water_material():
    m,g=node_material('Water • single boundary','ShaderNodeBsdfGlass')
    g.distribution='GGX'
    g.inputs['Color'].default_value=(.993,1.,1.,1.)
    g.inputs['Roughness'].default_value=.006
    g.inputs['IOR'].default_value=1.333
    return m

def dispersive(nd=ND,vd=VD):
    """Constant wavelength per complete transport path, no random band changes at exit.
    The driver combines the three independent linear renders with the RGB projector basis.
    """
    import bpy
    index(D,nd,vd)
    t=bpy.data.node_groups.new('SL • Dispersive gem','ShaderNodeTree')
    for name,value,a,b in [('Wavelength nm',D,380.,780.),('n d',nd,1.01,3.5),('Abbe V d',vd,1.,120.),
                           ('Roughness',.009,0.,1.)]:
        q=t.interface.new_socket(name=name,in_out='INPUT',socket_type='NodeSocketFloat')
        q.min_value=a
        q.max_value=b
        q.default_value=value
    for key,kind in [('Glass','Shader'),('IOR','Float')]:
        t.interface.new_socket(name=key,in_out='OUTPUT',socket_type='NodeSocket'+kind)
    make=t.nodes.new
    link=t.links.new
    src=make('NodeGroupInput')
    src.location=(-1100,50)
    p=src.outputs
    def op(label,key,a,b,x,y):
        n=make('ShaderNodeMath')
        n.label=label
        n.operation=key
        n.location=(x,y)
        for pin,v in zip(n.inputs,(a,b)):
            if hasattr(v,'node'):link(v,pin)
            else:pin.default_value=v
        return n.outputs[0]
    # micrometres keep reciprocal squares away from small-value cutoffs
    um=op('µm','MULTIPLY',p['Wavelength nm'],.001,-875,250)
    inv=op('Inverse square','POWER',um,-2.,-670,250)
    delta=op('Relative to d','SUBTRACT',inv,(D*.001)**-2,-460,250)
    spread=op('Index span','SUBTRACT',p['n d'],1.,-875,-80)
    spread=op('nF − nC','DIVIDE',spread,p['Abbe V d'],-670,-80)
    coeff=op('Cauchy B','DIVIDE',spread,(F*.001)**-2-(C*.001)**-2,-460,-80)
    shift=op('Spectral offset','MULTIPLY',delta,coeff,-250,180)
    ior=op('Index at wavelength','ADD',p['n d'],shift,-40,180)
    glass=make('ShaderNodeBsdfGlass')
    glass.location=(170,330)
    glass.distribution='GGX'
    glass.inputs['Color'].default_value=(1.,1.,1.,1.)
    link(ior,glass.inputs['IOR'])
    link(p['Roughness'],glass.inputs['Roughness'])
    output=make('NodeGroupOutput')
    output.location=(450,300)
    link(glass.outputs[0],output.inputs[0])
    link(ior,output.inputs[1])
    m,group=node_material('Flint • spectral','ShaderNodeGroup')
    group.node_tree=t
    group.name='Dispersion'
    group.width=235
    m.node_tree.links.new(group.outputs[0],next(k for k in m.node_tree.nodes if k.type=='OUTPUT_MATERIAL').inputs[0])
    return m,group

def shadow(light,casters,receivers,enabled=True):
    """Cycles 5.2 uses plural 'caustics'. MNEE needs smooth triangle caster normals."""
    import bpy
    bpy.context.scene.cycles.caustics_refractive=enabled
    for o in casters:
        if o.type!='MESH' or not all(p.use_smooth for p in o.data.polygons):
            raise ValueError('Smooth mesh caster required by Cycles MNEE')
        o.cycles.is_caustics_caster=enabled
        o.update_tag()
    for o in receivers:
        o.cycles.is_caustics_receiver=enabled
        o.update_tag()
    light.data.cycles.is_caustics_light=enabled
    light.data.update_tag()
    light.update_tag()

def update_wave(o,points,t):
    p=points.copy()
    p[:,2]=waves(p[:,0],p[:,1],t)
    o.data.vertices.foreach_set('co',p.astype(np.float32).ravel())
    o.data.update()

def basin(surface,floor,*,curved=True,center=(0.,0.,0.),span=.16,cells=128,circular=False):
    if circular:
        # Square-to-disk map shared by surface and bed. No coincident polar seam.
        u,v=np.meshgrid(np.linspace(-1,1,cells+1),np.linspace(-1,1,cells+1))
        x=span*u*np.sqrt(1-.5*v*v)
        y=span*v*np.sqrt(1-.5*u*u)
    else:x,y=np.meshgrid(*[np.linspace(-span,span,cells+1)]*2)
    top=np.stack([x,y,waves(x,y)],-1)
    bottom=np.stack([x,y,floor_z(x,y,curved)],-1)
    w=grid_mesh('01 • Ripples',top,surface,at=center)
    bed=grid_mesh('02 • Underwater steps' if curved else '02 • Datum',bottom,floor,at=center)
    return w,bed,top.reshape(-1,3)

def gem(mat,position=(.128,.035,.067),radius=.035):
    p,fs=cut(radius)
    o=mesh('03 • Star cut',p,fs,mat,at=position)
    o.rotation_mode='QUATERNION'
    # Its lamp-to-receiver transport is integrated explicitly. Retain real sun shadows.
    o.visible_diffuse=False
    o.visible_shadow=True
    return o

def aim_gem(o,angle):
    from mathutils import Matrix
    o.rotation_quaternion=Matrix(attitude(angle).tolist()).to_quaternion()

def landing(tray,res=256,color=(.42,.47,.37),sun=6.,neutral=False):
    """Linear irradiance on this tray, converted to diffuse radiance with rho/pi."""
    import bpy
    im=bpy.data.images.new('Exit irradiance • RGB',width=res,height=res,alpha=False,float_buffer=True)
    im.colorspace_settings.name='Non-Color'
    m,bs=node_material('Celadon • curved landing','ShaderNodeBsdfDiffuse')
    m.cycles.emission_sampling='NONE'
    nt=m.node_tree
    link=nt.links.new
    make=nt.nodes.new
    bs.location=(10,380)
    tex=make('ShaderNodeTexImage')
    tex.location=(-550,-10)
    tex.image=im
    tex.extension='EXTEND'
    uv=make('ShaderNodeTexCoord')
    uv.location=(-790,0)
    link(uv.outputs['UV'],tex.inputs['Vector'])
    pigment=make('ShaderNodeRGB')
    pigment.location=(-530,410)
    pigment.outputs[0].default_value=(*color,1.)
    paint=pigment.outputs[0]
    if not neutral:paint=stone(nt,paint,uv.outputs['Object'])
    link(paint,bs.inputs['Color'])
    mul=make('ShaderNodeVectorMath')
    mul.operation='MULTIPLY'
    mul.location=(-220,10)
    link(tex.outputs[0],mul.inputs[0])
    link(paint,mul.inputs[1])
    glow=make('ShaderNodeEmission')
    glow.location=(10,0)
    glow.label='Irradiance × albedo / π'
    link(mul.outputs[0],glow.inputs['Color'])
    glow.inputs['Strength'].default_value=sun/pi
    add=make('ShaderNodeAddShader')
    add.location=(250,220)
    link(bs.outputs[0],add.inputs[0])
    link(glow.outputs[0],add.inputs[1])
    out=next(n for n in nt.nodes if n.type=='OUTPUT_MATERIAL')
    out.location=(470,220)
    link(add.outputs[0],out.inputs['Surface'])
    grid=tray.grid()
    o=grid_mesh('04 • Prismatic landing',grid,m,tray.uv(grid.reshape(-1,3)))
    return o,im

def upload(image,a):
    h,w=a.shape[:2]
    if tuple(image.size)!=(w,h) or a.shape!=(h,w,3) or not np.isfinite(a).all():
        raise ValueError('Irradiance map')
    rgba=np.ones((h,w,4),np.float32)
    rgba[:,:,:3]=a
    image.pixels.foreach_set(rgba.ravel())
    image.update()
    image.update_tag()

def stone(t,base,pos):
    link=t.links.new
    n=t.nodes.new('ShaderNodeTexNoise')
    n.location=(-1120,550)
    link(pos,n.inputs['Vector'])
    n.inputs['Scale'].default_value=43
    n.inputs['Detail'].default_value=4.
    n.inputs['Distortion'].default_value=.48
    mix=t.nodes.new('ShaderNodeMapRange')
    mix.location=(-920,540)
    link(n.outputs[0],mix.inputs[0])
    mix.inputs[3].default_value=.36
    mix.inputs[4].default_value=1.29
    scale=t.nodes.new('ShaderNodeVectorMath')
    scale.operation='SCALE'
    scale.location=(-260,480)
    link(base,scale.inputs[0])
    link(mix.outputs[0],scale.inputs['Scale'])
    return scale.outputs[0]

def stone_material(rgb):
    m,n=node_material('Slate • beneath the water','ShaderNodeBsdfDiffuse')
    t=m.node_tree
    uv=t.nodes.new('ShaderNodeTexCoord')
    uv.location=(-1360,480)
    c=t.nodes.new('ShaderNodeRGB')
    c.location=(-560,500)
    c.outputs[0].default_value=(*rgb,1.)
    t.links.new(stone(t,c.outputs[0],uv.outputs['Object']),n.inputs['Color'])
    return m

def setup(width,height,*,cpu=False):
    import bpy,lightkit
    s=bpy.context.scene
    backend,dev=lightkit.configure_device(s,use_metal=not cpu)
    if cpu:
        dev='Graph only'
    elif s.cycles.device!='GPU':
        raise RuntimeError('No Cycles GPU device, stopping before render')
    s.world=bpy.data.worlds.new('Studio environment')
    s.world.node_tree.nodes['Background'].inputs[1].default_value=0.
    r=s.render
    r.resolution_x,r.resolution_y,r.resolution_percentage=width,height,100
    r.fps,r.fps_base=24,1.
    r.use_persistent_data=True
    r.use_motion_blur=False
    r.use_compositing=False
    r.image_settings.file_format='OPEN_EXR'
    r.image_settings.color_depth='32'
    r.image_settings.color_mode='RGB'
    r.image_settings.exr_codec='NONE'
    c=s.cycles
    c.samples=32
    c.seed=507
    c.use_animated_seed=False
    c.use_adaptive_sampling=False
    c.use_denoising=False
    c.max_bounces=16
    c.diffuse_bounces=2
    c.glossy_bounces=12
    c.transmission_bounces=14
    c.caustics_refractive=True
    c.caustics_reflective=False
    c.blur_glossy=0.
    c.sample_clamp_indirect=0.
    s.view_settings.view_transform='AgX'
    s.view_settings.look='AgX - Medium High Contrast'
    return s,dict(device=dev,engine='CYCLES',build=bpy.app.build_hash.decode(),version=bpy.app.version_string,
                  backend=backend,seed=c.seed)

def object_at(name,data,at):
    import bpy
    o=bpy.data.objects.new(name,data)
    bpy.context.scene.collection.objects.link(o)
    o.location=at
    return o
def sun(power=6.,color=(1.,1.,1.)):
    import bpy
    from mathutils import Vector
    o=object_at('Sun • MNEE',bpy.data.lights.new('Slant light','SUN'),tuple(-RAY))
    o.rotation_euler=Vector(RAY).to_track_quat('-Z','Y').to_euler()
    o.data.angle=.0093
    o.data.energy=power
    o.data.color=color
    return o

def light(at,target,dims,power,color=(1.,1.,1.)):
    import bpy,lightkit
    o=object_at('Soft return',bpy.data.lights.new('Return','AREA'),at)
    o.data.shape='RECTANGLE'
    o.data.size,o.data.size_y=dims
    o.data.energy=power
    o.data.color=color
    lightkit.aim(o,target)
    return o

def card(at,target,width,height,color,strength):
    """A real off-camera reflector seen only by glossy rays, not a beam texture."""
    import lightkit
    m,n=node_material('Bounce silk','ShaderNodeEmission')
    n.inputs[0].default_value=(*color,1.)
    n.inputs[1].default_value=strength
    m.cycles.emission_sampling='NONE'
    o=mesh('Silk',[(i*width/2,j*height/2,0.) for i,j in [(-1,-1),(1,-1),(1,1),(-1,1)]],
           [(0,1,2,3)],m,at=at)
    lightkit.aim(o,target)
    o.visible_camera=o.visible_diffuse=o.visible_transmission=o.visible_shadow=False
    return o
def plate(s,path):
    import bpy,OpenImageIO as oi
    s.render.filepath=str(path)
    if 'FINISHED' not in bpy.ops.render.render(write_still=True):raise RuntimeError(str(path))
    im=oi.ImageBuf(str(path))
    pixels=im.get_pixels(oi.FLOAT)
    if pixels is None or pixels.ndim!=3 or pixels.shape[2]<3 or not np.isfinite(pixels).all():
        raise ValueError('Bad EXR '+str(path))
    return pixels[:,:,:3].copy()
def display(path,a,ev=0):
    import bpy,relight,OpenImageIO as oi
    config=bpy.utils.system_resource('DATAFILES',path='colormanagement/config.ocio')
    relight._store(path,relight.view(a,ev,config),('R','G','B'),oi.UINT8)
def combine(plates):
    """One fixed wavelength per path, three diagonal sensor projectors, sum = identity."""
    if len(plates)!=3:raise ValueError('Need red, green and blue measurements')
    return np.stack([p[:,:,i] for i,p in enumerate(plates)],-1)
