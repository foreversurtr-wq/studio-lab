"""Four seconds of original stereo foley. Reed air, sliding mortise, a suspended bronze tongue."""
import sys,wave,json
from pathlib import Path
import numpy as np
dst=Path(sys.argv[1])/'audio'
dst.mkdir(exist_ok=False)
rng=np.random.default_rng(917)
rate=48000
n=rate*4
t=np.arange(n)/rate
freq=np.fft.rfftfreq(n,1/rate)
tau=np.pi*2
def noise(lo,hi):
    b=np.exp(-(freq/hi)**2)*(1-np.exp(-(freq/lo)**2))
    x=np.fft.irfft(np.fft.rfft(rng.normal(size=n))*b)
    return x/x.std()
def pan(x,p):
    return x[:,None]*np.column_stack((np.sqrt(.5-.5*p),np.sqrt(.5+.5*p)))
def modes(start,parts,attack=.002):
    v=np.maximum(t-start,0)
    return sum(a*np.sin(tau*f*v)*np.exp(-v/d) for f,a,d in parts)*(-np.expm1(-v/attack))
def room(x):
    y=x.copy()
    for j,(lag,k) in enumerate([(17,.17),(32,.15),(49,-.123),(76,.106),(99,.078),(159,.067)]):
        a=round(rate*lag*.001)
        y[a:]+=k*x[:-a,::(-1 if j%2==0 else 1)]
    a=rng.normal(size=(rate,2))*np.exp(-np.arange(rate)[:,None]/(rate*.233))
    a[:1500]=0
    a*=.19/np.sqrt((a*a).sum(0))
    tail=np.fft.irfft(np.fft.rfft(x,2*n,axis=0)*np.fft.rfft(a,2*n,axis=0),axis=0)
    return y+tail[:n]
def g(at,w):return np.exp(-((t-at)/w)**2)
wind=sum(pan(.032*noise(48,231)+.015*noise(235,650)+.004*noise(980,3500),p)
    for p in (-.8,.8))
wind*= (.49+.39*g(.77,.62)+.24*g(2.9,.8))[:,None]
wind+=pan(.007*noise(1480,3820)*(g(.8,.27)+.56*g(1.25,.19)+.49*g(3.23,.28)),-.66)
ring=modes(.192,[(293.4,.071,1.21),(585.6,.043,1.32),(589.,.026,.94),(880.1,.027,.83),
                  (1393.2,.011,.41),(2211.1,.011,.3),(3210,.005,.28)],.011)
ring+=modes(.201,[(1173,.009,1.31),(1175.4,.011,1.74),(220,.018,1.21)],.061)
ring+=modes(3.39,[(293.4,.024,.56),(880.1,.012,.47),(1386,.007,.29)],.038)
bronze=room(pan(ring,.4-.1*t))
v=np.clip((t-44/24)/(42/24),0,1)
speed=4*v*(1-v)
leaf=(.033*noise(65,208)+.014*noise(275,611)+.004*noise(1771,4410))*speed
leaf*=1+.21*np.sin(tau*(15*v-2.4*np.sin(tau*v)))+.24*noise(2,13)
for start,amp in ((1.914,.68),(2.19,.31),(2.76,.22),(3.13,.27),(3.51,1.),(3.567,.36)):
    leaf+=amp*modes(start,[(81,.18,.12),(145,.24,.09),(230,.115,.065),(428,.062,.05),
                             (702,.081,.024),(891,.05,.016)],.0013)
    leaf+=amp*noise(900,4400)*g(start+.002,.005)*.044
leaf+=.031*np.sin(tau*(171*t+.32*np.sin(19*t)+7*(t-2.7)**2))*g(2.6,.26)
timber=room(pan(leaf,-.29-.52*v))
env=(np.minimum(t/.14,1.)*np.minimum((4-t)/.29,1.))[:,None]
env=np.sin(np.pi*.5*env)**2
mix=wind+bronze+timber
scale=.69/np.max(abs(mix*env))
stats={}
for name,a in [('Air',wind),('Bell',bronze),('Shutter',timber),('Hall',mix)]:
    x=a*env*scale
    stats[name]=dict(peak=float(abs(x).max()),rms_db=float(20*np.log10(np.mean(x*x)**.5)))
    with wave.open(str(dst/(name+'.wav')),'wb') as wf:
        wf.setparams((2,2,rate,n,'NONE','NONE'))
        wf.writeframes(np.rint(x*32767).astype('<i2').tobytes())
print(stats)
