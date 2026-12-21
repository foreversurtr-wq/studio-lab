"""Additional F48 control. Reuse the archived Early EXR settings and remove wood chroma."""
from pathlib import Path
import sys,json,hashlib,bpy,tempfile,os,time
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'collections/lighting'))
import lightkit as lk

root=Path(sys.argv[sys.argv.index('--')+1]).resolve()
directory=root/'exr/Early'
def sha(p):
    with p.open('rb') as h:return hashlib.file_digest(h,'sha256').hexdigest()
rig=root/'Early.blend'
prior=json.loads((directory/'0048.exr.json').read_text(encoding="utf-8"))['render']
assert sha(rig)==prior['rig_sha256'] and prior['frame']==48
bpy.ops.wm.open_mainfile(filepath=str(rig),load_ui=False,use_scripts=False)
s=bpy.context.scene
device=lk.device(s)
assert device==prior['device'] and lk.device_backend(s)==prior['backend']
s.frame_set(48)
layer=s.view_layers[0]
for key in ('diffuse_direct','diffuse_indirect','diffuse_color','glossy_direct',
            'glossy_indirect','glossy_color','object_index'):
    setattr(layer,'use_pass_'+key,True)
r=s.render.image_settings
r.media_type='MULTI_LAYER_IMAGE'
r.file_format='OPEN_EXR_MULTILAYER'
r.color_depth='32'
r.exr_codec='ZIP'
s.cycles.use_denoising=False
layer.cycles.denoising_store_passes=False
s.cycles.use_adaptive_sampling=False
s.cycles.samples=prior['samples']
assert s.cycles.seed==prior['seed']
neutral={}
affected=[]
for ob in bpy.data.collections['03 • Openwork'].objects:
    for slot in ob.material_slots:
        m=slot.material
        if not m or not m.name.startswith('Timber'):continue
        if m.name not in neutral:
            clone=neutral[m.name]=m.copy()
            nt=clone.node_tree
            pin=nt.nodes['Principled BSDF'].inputs['Base Color']
            convert=nt.nodes.new('ShaderNodeRGBToBW')
            nt.links.new(pin.links[0].from_socket,convert.inputs[0])
            nt.links.new(convert.outputs[0],pin)
        slot.material=neutral[m.name]
        affected.append(ob.name)
assert set(affected)==set(json.loads((directory/'0048-black.exr.json').read_text(encoding="utf-8"))['render']['black_screen'])
with tempfile.TemporaryDirectory(dir=directory) as tmp:
    p=Path(tmp)/'0048-neutral.exr'
    s.render.filepath=str(p)
    start=time.monotonic()
    assert 'FINISHED' in bpy.ops.render.render(write_still=True)
    result=dict(seconds=time.monotonic()-start,sha256=sha(p),
                render=dict(prior,script=sha(Path(__file__)),neutral_screen=affected))
    side=p.with_suffix('.exr.json')
    side.write_text(json.dumps(result,indent=2), encoding="utf-8")
    os.link(p,directory/p.name)
    try:os.link(side,directory/side.name)
    except BaseException:
        (directory/p.name).unlink()
        raise
