"""Raw multipart EXR, linear direct-volume trims and OIDN RT with native Blender guides."""
from pathlib import Path
import numpy as np
import OpenImageIO as oi
import ctypes as ct
import sys
sys.path.insert(0,str(Path(__file__).parent))
import relight
import os
from ctypes.util import find_library
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime import find_blender


def load_oidn():
    candidates = []
    if override := os.getenv("OIDN_LIB"):
        candidates.append(override)
    elif binary := find_blender():
        base = Path(binary).resolve().parent
        for folder in (base / "lib", base.parent / "Resources/lib", base):
            for pattern in ("libOpenImageDenoise*.dylib", "libOpenImageDenoise.so*", "OpenImageDenoise.dll"):
                candidates.extend(str(p) for p in sorted(folder.glob(pattern)) if "_" not in p.name and p.is_file())
    if not override:
        candidates.append(find_library("OpenImageDenoise"))
    for lib in filter(None, candidates):
        try:
            return ct.CDLL(lib)
        except OSError:
            continue
    raise RuntimeError("Open Image Denoise unavailable. Set OIDN_LIB to the shared library path.")


def layers(path):
    h=oi.ImageInput.open(str(path))
    if not h:raise OSError(oi.geterror())
    result={}
    try:
        part=0
        while h.seek_subimage(part,0):
            channels=h.spec().channelnames
            arr=h.read_image(part,0,0,len(channels),oi.FLOAT)
            for k in set(v.split('.')[1] for v in channels if v.startswith('ViewLayer.')):
                keys=[ix for ix,v in enumerate(channels) if v.startswith('ViewLayer.'+k+'.')]
                if len(keys)==1:
                    a=arr[:,:,keys[0]].copy()
                else:
                    suffix='XYZ' if k=='Denoising Normal' else 'RGB'
                    ix=[channels.index(f'ViewLayer.{k}.{v}') for v in suffix]
                    a=np.ascontiguousarray(arr[:,:,ix])
                if k in result or not np.isfinite(a).all():raise ValueError((path,k))
                result[k]=a
            part+=1
    finally:h.close()
    return result

def check(a):
    return relight.error({k[9:]:v for k,v in a.items() if k.startswith('Combined_')},a['Combined'])

def trim(a,ev):
    return np.ascontiguousarray(a['Combined']+np.float32(2.**ev-1.)*a['Volume Direct'])

class Denoise:
    """Single-frame OIDN RT CPU. Inputs remain live through synchronous execution."""
    def __init__(self):
        self.dll = load_oidn()
        P,S,B,Z=ct.c_void_p,ct.c_char_p,ct.c_bool,ct.c_size_t
        def bind(key,res,*args):
            api=getattr(self.dll,'oidn'+key)
            api.argtypes=args
            api.restype=res
            return api
        self.new=bind('NewDevice',P,ct.c_int)
        self.commit=bind('CommitDevice',None,P)
        self.filter=bind('NewFilter',P,P,S)
        self.set=bind('SetSharedFilterImage',None,P,S,P,ct.c_int,Z,Z,Z,Z,Z)
        self.option=bind('SetFilterBool',None,P,S,B)
        self.prepare=bind('CommitFilter',None,P)
        self.execute=bind('ExecuteFilter',None,P)
        self.err=bind('GetDeviceError',ct.c_int,P,ct.POINTER(S))
        self.drop=bind('ReleaseFilter',None,P)
        self.free=bind('ReleaseDevice',None,P)
        self.device=self.new(1)
        self.validate()
        self.commit(self.device)
        self.validate()
        self.handle=None
    def validate(self):
        msg=ct.c_char_p()
        if self.err(self.device,ct.byref(msg)):raise RuntimeError(msg.value)
    def __call__(self,raw,passes):
        h,w,_=raw.shape
        if self.handle is None:
            self.buffers={k:np.empty((h,w,3),np.float32) for k in ('color','albedo','normal','output')}
            f=self.handle=self.filter(self.device,b'RT')
            self.option(f,b'hdr',True)
            self.option(f,b'cleanAux',False)
            for k,a in self.buffers.items():
                self.set(f,k.encode(),a.ctypes.data,3,w,h,0,12,w*12)
            self.prepare(f)
            self.validate()
        b=self.buffers
        b['color'][:]=raw
        b['albedo'][:]=passes['Denoising Albedo']
        b['normal'][:]=passes['Denoising Normal']
        self.execute(self.handle)
        self.validate()
        if not np.isfinite(b['output']).all():raise ValueError('Nonfinite OIDN output')
        return b['output'].copy()
    def close(self):
        if self.handle:self.drop(self.handle)
        self.free(self.device)
