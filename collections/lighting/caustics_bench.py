"""G10/G11. Sixteen Metal renders. --test runs without bpy, --graph builds data only."""
from pathlib import Path
import json,math,sys,time
import numpy as np
LIB=Path(__file__).resolve().parent
sys.path.insert(0,str(LIB))
import caustics as c
DEST=LIB.parents[1]/'samples/caustic/candidates/05'
def Y(a):return a@np.array([.2126,.7152,.0722])
def energy(a):
    a=Y(a)
    q=np.sort(a.ravel())
    return dict(mean=float(a.mean()),peak=float(q[-1]),p99=float(np.percentile(a,99)),
        peak_mean=float(q[-1]/a.mean()) if a.mean()>1e-12 else None,
        top10_share=float(q[-max(1,len(q)//10):].sum()/q.sum()) if q.sum()>0 else None,
        quadrants=[float(x.sum()) for b in np.array_split(a,2) for x in np.array_split(b,2,axis=1)])
def diff(a,b):return float(abs(a-b).sum()/max(1.e-12,abs(a).sum()))
def gems(a):
    # The incidence-independent core is inside the apparent girdle at all three poses.
    y,x=np.mgrid[:a.shape[0],:a.shape[1]]
    mask=(x+.5-a.shape[1]/2)**2+(y+.5-a.shape[0]/2)**2 < (a.shape[1]*.173)**2
    rgb=a[mask].clip(min=0.)
    bright=Y(rgb)
    chroma=rgb.max(1)-rgb.min(1)
    return dict(white_Y=float(bright.mean()),p95=float(np.percentile(bright,95)),
                fire=float(chroma.sum()/max(rgb.max(1).sum(),1e-12)),
                bright_coloured_fraction=float(((chroma>.15*rgb.max(1))&(bright>bright.mean())).mean())),bright
def transport(angle):
    m,stats=c.spectrum(angle,compare=True,quality=6144)
    for r in stats:
        if not (0<=r['balance_error']<1.e-10 and 0<r['caught']<r['escaped']
                and 0<=r['after_filter']<=r['caught']+1.e-12):
            raise AssertionError(f'Gem flux imbalance at {angle} degrees: {r}')
    p=stats[0]['centre_m']
    q=stats[2]['centre_m']
    return m,dict(angle=angle,bands=stats,
            resolved_fraction=[1-r['residual_fraction'] for r in stats],
            red_blue_centre_mm=float(np.linalg.norm(np.subtract(p,q))*1000),
            red_blue_relative_l1=diff(m[:,:,0],m[:,:,2]))
def verify_render(water,rgb,scint):
    """Enforce the measured controls even when Python assertions are disabled."""
    flux=water['flux_vs_flat']
    observed=dict(
        mnee_flat_n2=abs(water['flat_vs_mnee_ratio']-1.)<.08,
        # Fixed-crop recovery against flat-on, with the same 8% headroom for excess.
        # Cycles caps G at 2 (mnee.h:851), so this is a regression test, not strict conservation.
        mnee_plane=.70<=flux['plane']<=1.08,
        mnee_steps=.65<=flux['steps']<=1.08,
        white_spread_below_3pct=max(rgb)-min(rgb)<.03,
        white_return_above_90pct=min(rgb)>.90,
        # A uniform gain passes both tests above. Allow 3% sampling tolerance at unit white.
        white_no_excess=len(rgb)==3 and all(map(math.isfinite,rgb)) and max(rgb)<=1.03,
        varying=math.isfinite(scint) and scint>1.e-4)
    failed=[k for k,v in observed.items() if not v]
    if failed:
        raise AssertionError(f'Caustics failed {failed}: flat={water["flat_vs_mnee_ratio"]}, '
                             f'flux={flux}, white={rgb}, scintillation={scint}')
    return observed
def check():
    from collections import Counter
    if not __debug__:raise RuntimeError('Run the CPU checks with assertions enabled')
    for p in [*LIB.glob('caustics*.py'),*(DEST.parents[1]/'source').glob('*.py')]:
        compile(p.read_text(encoding="utf-8"),str(p),'exec')
    v,f=c.cut()
    edges=Counter((i,j) for face in f for i,j in zip(face,face[1:]+face[:1]))
    assert all(k==1 and edges[j,i]==1 for (i,j),k in edges.items())
    assert len(v)-len(edges)//2+len(f)==2
    for face in f:
        a,b,d=v[list(face[:3])]
        assert (v-a).dot(c.unit(np.cross(b-a,d-a))).max()<1e-10
    n=c.index(np.array(c.BANDS))
    assert n[0]<n[1]<n[2] and abs(c.index(c.D)-c.ND)<1e-12
    assert abs((c.ND-1)/(n[2]-n[0])-c.VD)<1.e-10
    assert np.array_equal(c.combine([np.ones((2,3,3))]*3),np.ones((2,3,3)))
    # CPU controls exercise the same gates as the real EXRs.
    ref=dict(flat_vs_mnee_ratio=1.,flux_vs_flat=dict(plane=.74,steps=.68))
    verify_render(ref,[1.]*3,.1)
    for rgb in ([.90]*3,[1.05]*3,[1.,.96,1.],[1.,math.nan,1.]):
        with np.testing.assert_raises(AssertionError):verify_render(ref,rgb,.1)
    for plane,steps in ((.69,.68),(.74,.64),(1.20,.68)):
        bad=dict(ref,flux_vs_flat=dict(plane=plane,steps=steps))
        with np.testing.assert_raises(AssertionError):verify_render(bad,[1.]*3,.1)
    normal=np.array([0.,0.,1.])
    a,b,fr,tir=c.snell(c.unit([1,0,-1]),normal,1.8)
    assert tir and fr==1 and b[2]>0
    par=c.snell(-normal,normal,1/1.8)
    np.testing.assert_allclose(par[2],(.8/2.8)**2)
    maps=[]
    records=[]
    for deg in (0.,11.,23.):
        m,stats=transport(deg)
        for r in stats['bands']:
            assert r['tir_events'] and r['flat_registration_mm']>0
        assert np.isfinite(m).all() and m.min()>=0 and stats['red_blue_relative_l1']>0
        maps.append(m)
        records.append(stats)
    assert diff(maps[0],maps[1])>.01
    # Degenerate (dispersion-free) limit of the same three physical ray traces.
    neutral,_=c.spectrum(11.,quality=384,res=96,vd=1.e30)
    np.testing.assert_allclose(neutral[:,:,0],neutral[:,:,2],rtol=0.,atol=1e-7)
    # At a known internal angle below critical, blue bends farther from the normal.
    incidence=np.deg2rad(25)
    out=[c.snell(np.array([np.sin(incidence),0.,-np.cos(incidence)]),normal,a)[0] for a in n]
    np.testing.assert_allclose([r[0] for r in out],n*np.sin(incidence))
    assert out[2][0]>out[0][0]
    t=c.Tray()
    ix,h=t.hit(np.array([[t.x,t.y,.1],[.90,.57,.1]]),np.array([[0.,0.,-1.]]*2))
    assert ix.tolist()==[0] and abs(h[0,2]-t.z)<1e-10
    w=c.water_probe()
    assert w['median_mm']>0
    return dict(vertices=len(v),facets=len(f),indices=n.tolist(),water_registration=w,
                critical_deg=np.degrees(np.arcsin(1/n)).tolist(),
                emergence_at_25_deg=np.degrees(np.arcsin(n*np.sin(np.deg2rad(25)))).tolist(),
                flux=records,turn_change=diff(maps[0],maps[1]))
def run(cpu=False):
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s,env=c.setup(384,384,cpu=cpu)
    s.render.use_persistent_data=False
    cam=s.camera=c.object_at('Top down',bpy.data.cameras.new('Orthographic'),(0,0,.45))
    cam.data.type='ORTHO'
    cam.data.ortho_scale=.144
    cam.data.clip_start=.001
    key=c.sun()
    folder=DEST/'bench'
    if not cpu:folder.mkdir(parents=True,exist_ok=True)
    times={}
    def shot(tag):
        if cpu:return np.ones((384,384,3),np.float32)
        start=time.monotonic()
        im=c.plate(s,folder/(tag+'.exr'))
        times[tag]=time.monotonic()-start
        c.display(folder/(tag+'.png'),im,-.35)
        print(tag,round(times[tag],3),'s',flush=True)
        return im
    water={}
    plates={}
    slate=c.solid('Neutral stone',(.37,.37,.37),.79)
    # A constant black-level reference allows meaningful off-state ratios.
    b=slate.node_tree.nodes.get('Principled BSDF')
    b.inputs['Emission Color'].default_value=(1.,1.,1.,1.)
    b.inputs['Emission Strength'].default_value=.012
    # Analytic flat-water diffuse radiance (and Cycles 5.2 single-interface MNEE 1/n^2 factor).
    ci=-float(c.RAY[2])
    eta=1./1.333
    ct=math.sqrt(1.-eta*eta*(1.-ci*ci))
    rs=(eta*ci-ct)/(eta*ci+ct)
    rp=(ci-eta*ct)/(ci+eta*ct)
    fresnel=.5*(rs*rs+rp*rp)
    analytic_air=6.*ci*(1.-fresnel)*.37/math.pi
    analytic_mnee=analytic_air/(1.333**2)
    # Zero-wave flat-water MNEE reference plate (empirically verifies Cycles' 1/n^2 underwater
    # radiance scaling when the camera bypasses the outgoing water interface via visible_camera=False).
    orig_waves=c.waves
    c.waves=lambda x,y,t=0.:x*0.
    try:
        wf,bedf,_=c.basin(c.water_material(),slate,curved=False,cells=48)
        wf.visible_camera=False
        c.shadow(key,[wf],[bedf],True)
        flat_im=shot('flat-on')
        wf.hide_render=bedf.hide_render=True
    finally:
        c.waves=orig_waves
    flat_net=float(Y(flat_im).mean())-.012
    water['flat-on']=energy(flat_im)
    water['analytic_air']=analytic_air
    water['analytic_mnee_1_over_n2']=analytic_mnee
    water['flat_vs_mnee_ratio']=flat_net/analytic_mnee
    for label in ('plane','steps'):
        w,bed,_=c.basin(c.water_material(),slate,curved=label=='steps',cells=144)
        # Same orthographic world-XY view, remove camera refraction and reflection.
        # Keep transmission/shadow visibility on the caster.
        w.visible_camera=False
        for on in [False,True]:
            c.shadow(key,[w],[bed],on)
            k=label+('-on' if on else '-off')
            plates[k]=shot(k)
            water[k]=energy(plates[k])
        w.hide_render=bed.hide_render=True
    # Clamp off-state plates to prevent single-pixel firefly skew (Minor 1).
    off_p=np.minimum(plates['plane-off'],1.)
    off_s=np.minimum(plates['steps-off'],1.)
    a=plates['plane-on']-off_p
    d=plates['steps-on']-off_s
    water['plane_reuse_error']=diff(d,a)
    water['direct_change']={k:float(Y(plates[k+'-on']-np.minimum(plates[k+'-off'],1.)).mean()) for k in ('steps','plane')}
    water['flux_vs_flat']={k:water['direct_change'][k]/max(flat_net,1e-9) for k in ('plane','steps')}
    key.hide_render=True
    w.hide_render=False
    w.visible_camera=True
    reflection=c.card((.032,.014,.185),(0.,0.,0.),.12,.024,(1.,1.,1.),8.)
    water['reflection_only']=energy(shot('mirror-only'))
    reflection.hide_render=w.hide_render=True
    # White furnace. Three equal cuts with fixed red/green/blue wavelengths, full RGB output.
    bg=s.world.node_tree.nodes['Background']
    bg.inputs[0].default_value=(1.,1.,1.,1.)
    bg.inputs[1].default_value=1.
    cam.data.ortho_scale=.24
    cam.location=(0,0,.45)
    furnace=[]
    for i,wl in enumerate(c.BANDS):
        m,g=c.dispersive()
        g.inputs[0].default_value=wl
        o=c.gem(m,((i-1)*.08,0,0))
        c.aim_gem(o,0)
        furnace.append(o)
    s.cycles.samples=64
    white=shot('white-furnace')
    rgb=[float(white[163:221,35+128*j:93+128*j,j].mean()) for j in range(3)]
    for o in furnace:o.hide_render=True
    bg.inputs[1].default_value=.065
    s.cycles.samples=32
    key.hide_render=False
    key.data.cycles.is_caustics_light=False
    cam.location=(.128,.035,.45)
    cam.data.ortho_scale=.128
    tray=c.Tray()
    dish,tex=c.landing(tray,neutral=True,color=(.32,)*3)
    m,g=c.dispersive()
    o=c.gem(m)
    c.card((.28,.27,.237),o.location,.052,.21,(1,1,1),6.)
    c.card((-.021,-.23,.055),o.location,.12,.166,(1,1,1),3.1)
    gem_stats=[]
    samples=[]
    receivers=[]
    for i,deg in enumerate((0.,11.,23.)):
        c.aim_gem(o,deg)
        flux,report=transport(deg)
        c.upload(tex,flux)
        bands=[]
        for label,l in zip('RGB',c.BANDS):
            g.inputs['Wavelength nm'].default_value=l
            bands.append(shot(f'gem-{i}-{label}'))
        combined=c.combine(bands)
        if not cpu:c.display(folder/f'gem-{i}.png',combined,-.35)
        measured,patch=gems(combined)
        measured['green_reference_fire']=gems(bands[1])[0]['fire']
        measured['transport']=report
        gem_stats.append(measured)
        samples.append(patch)
        yy,xx=np.mgrid[:384,:384]
        receivers.append(combined[(xx-191.5)**2+(yy-191.5)**2>123**2])
    if cpu:return
    scint=float(np.mean(np.diff(samples,axis=0)**2)**.5)
    assert len(times)==16
    n=c.index(c.BANDS)
    results=dict(engine=env,wall_s=times,count=len(times),water=water,
        wavelengths_nm=c.BANDS,ior=n.tolist(),critical_deg=np.degrees(np.arcsin(1/n)).tolist(),
        exit_at_25_deg=np.degrees(np.arcsin(n*np.sin(np.deg2rad(25)))).tolist(),
        water_ray_reference=c.water_probe(),gem=gem_stats,white_rgb=rgb,
        white_spread=max(rgb)-min(rgb),white_mean=float(np.mean(rgb)),
        scintillation_rms=scint,scintillation_relative=scint/max(float(np.mean(samples)),1e-9),
        receiver_turn_relative_l1=diff(receivers[0],receivers[1]),
        config=dict(resolution=[s.render.resolution_x,s.render.resolution_y],samples=32,white_spp=64,film_cap=32,adaptive_min=6,
                    profile='fixed benchmark, adaptive film, 22 internal hits for receiver'),
        observed=verify_render(water,rgb,scint))
    (folder/'metrics.json').write_text(json.dumps(results,indent=2,allow_nan=False), encoding="utf-8")
    print(results['observed'],rgb,scint,round(sum(times.values()),2),'s',flush=True)
if __name__=='__main__':
    if '--test' in sys.argv:
        r=check()
        print('CPU',r['vertices'],r['facets'],r['indices'],r['water_registration'],r['turn_change'])
        for k in r['flux']:print(k['angle'],k['red_blue_centre_mm'],k['red_blue_relative_l1'])
    else:run('--graph' in sys.argv)
