"""Project real dust and the post from the saved, evaluated rig without rendering."""
import bpy,sys,numpy as np
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from evidence import sha,write
w=Path(sys.argv[sys.argv.index('--')+1]).resolve()
bpy.ops.wm.open_mainfile(filepath=str(w/'SHAFT.blend'),load_ui=False,use_scripts=False)
s=bpy.context.scene
dust=[o for o in s.objects if o.parent and o.parent.name=='Drifting dust']
post=next(o for o in s.objects if o.pass_index==31)
pts=np.array([[*o.location,1] for o in dust],float)
edge=np.array([[*(post.matrix_world@v.co),1.] for v in list(post.data.vertices)[:64]])
edge[:,2]=1.55
uv=[]
boundary=[]
pose=[]
for f in range(96):
    s.frame_set(f)
    dg=bpy.context.evaluated_depsgraph_get()
    cam=s.camera.evaluated_get(dg)
    mat=np.array(cam.calc_matrix_camera(dg,x=1600,y=800)@cam.matrix_world.inverted())
    def pixels(p):
        q=p@mat.T
        return (q[:,:2]/q[:,3:]+(1.,-1.))*(800.,-400.)
    cloud=dust[0].parent.evaluated_get(dg)
    uv.append(pixels(pts@np.array(cloud.matrix_world).T))
    x=pixels(edge)[:,0]
    boundary.append([x.min(),x.max()])
    pose.append(list(cloud.matrix_world.translation))
np.savez_compressed(w/'tracks.npz',uv=np.array(uv,dtype='float32'),edge=np.array(boundary),
        labels=np.array([o.name for o in dust]),scale=np.array([o.scale.x for o in dust]),
        drift=np.array(pose),rig=sha(w/'SHAFT.blend'),script=sha(__file__))
print('Projected',len(dust),boundary[40],pose[-1])
