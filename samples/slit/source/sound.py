"""Four-second stereo Foley. Deterministic air, sliding timber and a small mortise rattle."""
import numpy as np
from pathlib import Path
import wave,sys,json
out=Path(sys.argv[1])/'audio'
out.mkdir(parents=True,exist_ok=False)
rng=np.random.default_rng(39014)
rate=48000
t=np.arange(rate*4)/rate
n=len(t)
f=np.fft.rfftfreq(n,1/rate)
def noise(lo,hi):
    x=rng.normal(size=n)
    y=np.fft.irfft(np.fft.rfft(x)*np.exp(-(f/hi)**2)*(1-np.exp(-(f/lo)**2)))
    return y/y.std()
def ring(at,modes):
    u=np.maximum(t-at,0)
    return sum(a*np.sin(2*np.pi*k*u)*np.exp(-u/fall)*(1-np.exp(-u*2200)) for k,a,fall in modes)
def pan(x,p):
    return x[:,None]*np.column_stack([np.sqrt((1-p)/2),np.sqrt((1+p)/2)])
def room(x):
    # Sparse stereo early reflections and a diffuse tail.
    y=x.copy()
    for delay,gain in [(.011,.15),(.022,.12),(.031,-.07),(.047,.06),(.071,.055)]:
        k=round(delay*rate)
        y[k:]+=x[:-k,::-1]*gain
    for ch in [0,1]:
        h=rng.normal(size=n//3)*np.exp(-t[:n//3]*6.9)*(t[:n//3]>.042)
        y[:,ch]+=.0021*np.fft.irfft(np.fft.rfft(h,2*n)*np.fft.rfft(x[:,ch],2*n))[:n]
    return y
wind=noise(48,145)*.005+noise(206,1378)*.0018
air=np.column_stack([wind+.0016*noise(104,555) for _ in range(2)])*(.64+.27*np.cos(t*2.1))[:,None]
air+=pan(ring(.032,[(174.6,.008,1.5),(349.8,.006,1.35),(525,.005,.65),(883,.003,.61)]),np.full(n,-.15))
v=np.sin(t*np.pi/4)**2
slide=(noise(154,649)*.007+noise(933,3770)*.004)*(1+.21*noise(9,31)+.16*noise(2,5))*((.035+.965*v)*(.51+.49*np.sin(.4+t*3.96)**2))
phase=np.cumsum((257+33*v+6*noise(7,21))*2*np.pi/rate)
slide+=(np.sin(phase)+.37*np.sin(phase*2.01))*.0016*v
for at in np.arange(.34,3.75,.07):
    slide+=ring(at+rng.uniform(-.023,.023),[(323,rng.uniform(.001,.006),.019),(960,.0027,.008)])*v
for at,strength in [(.47,.25),(.546,.10),(1.944,.49),(2.004,.75),(2.098,.25),(3.592,.53),(3.689,.19)]:
    slide+=strength*(ring(at,[(138,.086,.087),(327,.13,.058),(546,.079,.036),
                               (961,.044,.021),(1928,.028,.015),(2626,.012,.093)])+
                     noise(720,3600)*.047*np.exp(-((t-at-.003)/.0034)**2))
# A short squeak at each light change of pressure on the runners.
for onset,length,start,change,amp in [(.61,.18,718,-110,.006), (1.86,.23,397,173,.005),
                                        (2.88,.16,748,130,.002), (3.32,.29,553,-118,.003)]:
    u=(t-onset)/length
    arc=np.sin(np.pi*np.clip(u,0,1))**2
    ph=2*np.pi*np.cumsum(start+change*np.clip(u,0,1)+noise(11,22)*6)/rate
    slide+=arc*amp*(np.sin(ph)+.34*np.sin(2*ph)+.3*noise(1024,1632))
wood=room(pan(slide,.63*np.cos(t*np.pi/4)))
fade=np.minimum(1,t/.23)*np.clip((4-t)/.32,0,1)
air*=fade[:,None]
wood*=fade[:,None]
gain=.61/abs(air+wood).max()
info={}
for name,src in [('Air',air),('Wood',wood),('Slit',air+wood)]:
    y=src*gain
    assert np.isfinite(y).all() and abs(y).max()<1
    with wave.open(str(out/(name+'.wav')),'wb') as wav:
        wav.setparams((2,3,rate,n,'NONE','NONE'))
        wav.writeframes(np.round(y*8388607).astype('<i4').view(np.uint8).reshape(-1,4)[:,:3].tobytes())
    info[name]=dict(peak=float(abs(y).max()),rms_dbfs=float(20*np.log10(np.sqrt(np.mean(y*y)))))
print(info)
