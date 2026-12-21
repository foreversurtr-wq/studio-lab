"""Renderer child of run.py. Launch with Blender 5.2, never on import."""
from pathlib import Path
import json
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2]/'collections/lighting')]


def render(root):
    import bpy
    import scene
    import lightkit
    import optics
    from optics_video import sha
    s, source, probe = scene.build()
    backend, hardware = lightkit.configure_device(s)
    c, r, layer = s.cycles, s.render, s.view_layers[0]
    c.samples = 16
    c.use_adaptive_sampling = False
    c.use_denoising = True
    c.denoiser = 'OPENIMAGEDENOISE'
    c.denoising_use_gpu = (backend != 'CPU')
    layer.use_pass_emit = True
    layer.update_render_passes()
    r.image_settings.media_type = 'MULTI_LAYER_IMAGE'
    r.image_settings.file_format = 'OPEN_EXR_MULTILAYER'
    r.image_settings.color_depth = '32'
    r.image_settings.exr_codec = 'ZIPS'
    r.filepath = '//exr/'
    r.use_compositing = False
    # Keep a native alternative in the .blend. Never run it on the EXRs fed
    # into the Python compositor. A version-specific UI error costs no frames.
    try:
        node = optics.install(s)
        tree = s.compositing_node_group
        src = next(n for n in tree.nodes if n.type == 'R_LAYERS')
        out = next(n for n in tree.nodes if n.type == 'GROUP_OUTPUT')
        src.layer = layer.name
        layer.update_render_passes()
        emit = next(p for p in src.outputs if p.enabled and p.name in ('Emission','Emit'))
        tree.links.new(src.outputs['Image'],node.inputs['Beauty'])
        tree.links.new(emit,node.inputs['Emission'])
        tree.links.new(node.outputs['Image'],out.inputs['Image'])
        native = dict(group=node.node_tree.name, emission_socket=emit.name, connected=True)
    except Exception as exc:
        native = dict(connected=False, error=repr(exc))
        print('NATIVE COMPOSITOR WARNING:',native,flush=True)
    rows = [dict(frame=f, **probe(f)) for f in range(48)]
    s.frame_set(3)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':
                area.spaces.active.region_3d.view_perspective='CAMERA'
    rig = root/'HALO.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(rig), compress=True, copy=True)
    meta = dict(version=bpy.app.version_string,build=bpy.app.build_hash.decode(),device=hardware,
        backend=backend,samples=c.samples,seed=c.seed,engine=r.engine,layer=layer.name,
        size=[r.resolution_x,r.resolution_y],fps=r.fps,source=source.name,native=native,
        exposure=s.view_settings.exposure,rig_sha256=sha(rig),poses=rows)
    folder = root/'exr'
    folder.mkdir()
    for row in rows:
        f = row['frame']
        s.frame_set(f)
        path = folder/f'{f:04d}.exr'
        r.filepath = str(path)
        start = time.monotonic()
        if 'FINISHED' not in bpy.ops.render.render(write_still=True):
            raise RuntimeError(f'No EXR at F{f}')
        row.update(seconds=time.monotonic()-start,sha256=sha(path))
        print(f"F{f:02}  visible {row['visible']:.3f}  {row['seconds']:.2f} s",flush=True)
    (root/'shot.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2,allow_nan=False), encoding="utf-8")


if __name__=='__main__':
    render(Path(sys.argv[sys.argv.index('--')+1]).resolve())
