"""NumPy-only checks. No Blender session, file outputs or GPU."""
from pathlib import Path
import numpy as np
import sys
import microsurface as ms
import microsurface_bench as bench

def test():
    if not __debug__:raise RuntimeError('Assertions needed')
    files=[*bench.LIB.glob('microsurface*.py'),*(bench.LAB/'samples/glint/source').glob('*.py')]
    for f in files:compile(f.read_text(encoding="utf-8"),str(f),'exec')
    pitch=61e-6
    h=ms.hammer(pitch=pitch)
    data=ms.pyramid(h,(pitch,pitch))
    raw=data[0]
    for f,a in data.items():
        np.testing.assert_allclose(a.mean((0,1)),raw.mean((0,1)),atol=1.e-12)
        x,y,xx,xy,yy=np.moveaxis(a,-1,0)
        assert ((xx-x*x)*(yy-y*y)-(xy-x*y)**2).min()>-1.e-12
        assert (xx-x*x).min()>-1.e-12 and (yy-y*y).min()>-1.e-12
    assert data[16][:,:,:2].std()<raw[:,:,:2].std()*.1
    n,r,an,angle=ms.parameters(np.array([0.,0.,0.,0.,0.]))
    np.testing.assert_allclose(n,[0,0,1])
    np.testing.assert_allclose([r,an],[.18,0.])
    # Same mean but opposite nonzero slopes must not collapse to a mirror.
    theta=np.deg2rad(-32)
    x,y=.08*np.cos(theta),.08*np.sin(theta)
    m=np.array([0.,0.,x*x,x*y,y*y])
    n,r,an,a=ms.parameters(m)
    assert bench.angular_error(a*360,-32)<1.e-6
    aspect=np.sqrt(1-.9*an)
    np.testing.assert_allclose([r*r/aspect,r*r*aspect],[np.sqrt(.18**4+1.65*.08**2),.18**2])
    # A single plane has no unresolved slope. Dropping its normal transfers the energy.
    m[:2]=[x,y]
    n,r,an,a=ms.parameters(m)
    np.testing.assert_allclose(n,np.array([-x,-y,1])/np.sqrt(1+x*x+y*y))
    np.testing.assert_allclose([r,an],[.18,0.],atol=1e-10)
    assert ms.parameters(m,retention=.6)[2]>.2
    # Check axis conventions and coordinate registration on known moving ellipses.
    y,x=np.mgrid[:256,:256]-127.5
    drift=[(-.37*i,.23*i) for i in range(16)]
    def image(u,v):
        a,b=x-u,v-y
        return np.exp(-.5*(((a*np.cos(theta)+b*np.sin(theta))/15)**2+
                         ((b*np.cos(theta)-a*np.sin(theta))/5)**2))
    frames=[image(*uv) for uv in drift]
    q=bench.quantify(frames,drift,-32)
    assert abs(q['axis_ratio']-3)<1.e-4 and q['angle_error_deg']<1e-4 and q['relative_rms']<.001
    unstable=[f*(1+.1*(-1)**i) for i,f in enumerate(frames)]
    assert bench.quantify(unstable,drift,-32)['relative_rms']>.19
    sys.path.insert(0,str(bench.LAB/'samples/glint/source'))
    import render
    a=np.repeat(frames[0][70:135,70:135][None],48,axis=0)
    assert render.detail(a)['rms_255']==0
    print('PASS',len(files),'sources, seven PSD levels, GGX, signed turn, normal energy, lobe, motion, shot')
    print('Tile RMS and angle',ms.slopes.distribution(raw.mean((0,1)))[0:2],np.degrees(ms.slopes.distribution(raw.mean((0,1)))[2]))
    print('Synthetic ellipse',q['axis_ratio'],q['angle_error_deg'],q['relative_rms'])

if __name__=='__main__':test()
