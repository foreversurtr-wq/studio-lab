#!/usr/bin/env python3
"""V3 production design and acting controls. --test runs CPU + FFmpeg, --blender requires a Cycles GPU."""
import argparse
from dataclasses import replace
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from runtime import find_blender
from animation import expressive as ex, motion
import art


def require(condition, message):
    if not condition:
        raise ValueError(message)


def independent(boxes, axes=(0, 1, 2), clearance=0.):
    for a, b in combinations(boxes, 2):
        require(not a.overlaps(b, clearance, axes), f"Overlapping bounds {a} {b}")


def architecture():
    counts = {}
    for lod in ('hero', 'mid', 'bg'):
        spec = art.BuildingSpec(lod=lod)
        layout = art.generate_facade_layout(spec)
        require(layout == art.generate_facade_layout(spec), "Non-deterministic street")
        count = len(layout.instances)
        require(layout.unique_meshes < count, "No mesh sharing")
        require(len(layout.bay_bounds) == spec.bays and
                len(layout.window_bounds) == spec.bays*(spec.stories-1), "Missing aperture")
        independent(layout.bay_bounds + layout.window_bounds, (0, 2))
        for n in range(1, 6):
            street = art.generate_facade_layout(replace(spec, bays=n))
            panes = [p.bounds for p in street.instances if p.material in ('glass', 'night')]
            independent(panes, (0, 2))
            x, y, z = street.glass_plane.point
            hits = [(p.bounds.lo[1], p.material) for p in street.instances
                    if p.bounds.lo[0] < x < p.bounds.hi[0] and p.bounds.lo[2] < z < p.bounds.hi[2]]
            depth, material = min(hits)
            require(material == 'glass' and abs(y-depth) < 1e-9, "Obstructed glass target")
        offset = (6.1, -2.3, 4.25)
        moved = art.generate_facade_layout(replace(spec, origin=offset))
        for key, anchor in layout.landmarks.items():
            np.testing.assert_allclose(moved.landmarks[key], np.add(anchor, offset), atol=1e-12)
        pane = next(p for p in moved.instances if p.name == 'Storefront pane')
        door = next(p for p in moved.instances if p.name == 'Sliding door')
        np.testing.assert_allclose(pane.bounds.lo[1], moved.glass_plane.point[1], atol=1e-12)
        np.testing.assert_allclose(moved.doorway_center,
                                   (door.center[0], door.bounds.lo[1], door.center[2]), atol=1e-12)
        counts[lod] = dict(instances=count, meshes=layout.unique_meshes)
    a, b, c = (v['instances'] for v in counts.values())
    require(a > b > c, "LOD reduction failed")
    return counts


def placement():
    readings = {}
    for style in ('shelf', 'wall', 'drain', 'counter'):
        support = art.PropCluster(affinity=style)
        ratios = []
        for seed in range(12):
            stock = art.scatter_lived_in(support, seed=seed)
            require(len(stock) == support.count, "Missing stock")
            if seed == 0:
                require(stock == art.scatter_lived_in(support, seed=seed), "Non-deterministic placement")
            independent([p.bounds for p in stock], clearance=.008)
            ratios.append(art.clark_evans([p.center[:2] for p in stock], support.width*support.depth))
        readings[style] = dict(mean=float(np.mean(ratios)), maximum=max(ratios))
        require(max(ratios) < .85, f"Unclustered {style} {ratios}")
    controls = [art.clark_evans(np.random.default_rng(seed).uniform(
        (0, 0), (support.width, support.depth), (support.count, 2)), support.width*support.depth)
        for seed in range(12)]
    uniform = float(np.mean(controls))
    require(.9 < uniform < 1.2, f"Poisson control {uniform}")
    shelf = art.layout_konbini_shelves()
    require(all(abs(p.bounds.lo[2]-.02) < 1e-9 for p in shelf if p.name == 'Rack'),
            "Rack does not meet the shop floor")
    items = [p for p in shelf if p.shape != 'box']
    independent([p.bounds for p in shelf])
    require({p.shape for p in items} == {'bottle', 'can', 'bento'}, "No variation")
    require(len([p for p in items if p.center[1] < .62])*2 < len(items)
            and np.std([p.rotation[2] for p in items]) > .04, "No gaps or yaw")
    return dict(clustered_R=readings, uniform_R=uniform, props_checked=48*support.count,
                shelf_items=len(items), overlaps=0)


def color_controls():
    plan = art.ColorScript()
    roles = np.zeros((48, 80), int)
    roles[12:36, 30:60] = 1
    roles[-10:] = 2
    frame = plan.palette[roles]
    y = frame @ np.array([.2126, .7152, .0722])
    gray = np.repeat(y[..., None], 3, axis=2)
    verdicts = {}
    for name, image in [('planned', frame), ('equal_luma_gray', gray),
                        ('desaturated', .95*gray+.05*frame),
                        ('inverted', plan.palette[[1, 0, 2]][roles]),
                        ('shadow_swap', plan.palette[[0, 1, 1]][roles])]:
        result = art.evaluate_color_script(plan, image)
        verdicts[name] = result['passed']
        require(result['passed'] == (name == 'planned'), f"Palette {name}: {result}")
    return dict(accepted=verdicts, separation_deg=plan.hue_separation, key_ratios=plan.key_ratios)


def acting():
    move = ex.expressive_move(0, 1, 72)
    path = np.array([s.position for s in move])
    require(path[:15].min() < -.10 and path.max() > 1.07 and abs(path[-1]-1.) < .001
            and path[52:].min() < 1 and move[-1].velocity == move[-1].acceleration == 0,
            "Missing anticipation, rebound or settle")
    require(ex.expressive_move(0, 1, 72, weight=.9)(26).position
            < ex.expressive_move(0, 1, 72, weight=.1)(26).position, "Weight has no effect")
    start, end = np.array([2., 0., 1.]), np.array([-1., 1., 1.])
    xyz = ex.expressive_move(start, end, 72)
    start[:] = end[:] = 0.
    require(all(xyz(f) == xyz[f] for f in range(len(xyz))), "Mutable endpoints changed a seek")
    eps = 1e-4
    error = []
    for t in np.arange(1.3, 70., .47):
        left, center, right = xyz(t-eps), xyz(t), xyz(t+eps)
        for attr, derivative in [('position', 'velocity'), ('velocity', 'acceleration')]:
            diff = np.subtract(getattr(right, attr), getattr(left, attr))/(2*eps)
            error.append(float(np.max(abs(diff-getattr(center, derivative)))))
    require(max(error) < 1e-7, f"Incorrect derivatives {max(error)}")
    chain = ex.overlap_chain(move, 5, 3, .15, 90)
    peaks = np.argmax(chain, axis=1)
    require((np.diff(peaks) == 3).all() and (np.diff(np.max(chain, axis=1)) < 0).all(),
            "Unstaggered links")
    oscillator = ex.secondary_response(lambda f: move(f).acceleration, 1.7, .15, frames=180)
    times = np.arange(0., 179., .375)
    drift = motion.seek_error(lambda f: tuple(vars(oscillator(f)).values()), times)
    response = np.array([v.position for v in oscillator])
    decay = float(abs(response[-12:]).max()/abs(response[71:91]).max())
    require(drift == 0. and decay < .01 and np.min(response[71:91]) < 0 < np.max(response[71:91]),
            "Secondary motion has drift or no ring-down")
    # Analytic forced step response, including fractional seeks and damping at criticality.
    for zeta in (0., 1.):
        test = ex.secondary_response(lambda f: 1., 2., zeta)
        w = 2*np.pi*2/24
        for t in (0., .25, 8., 17.5, 102.75):
            ref = (np.cos(w*t) if not zeta else (1+w*t)*np.exp(-w*t))
            np.testing.assert_allclose(test(t).position, (ref-1)/w**2, atol=1e-10, rtol=0.)
    blend = ex.hybrid_blend(lambda t: .23*t, lambda t: 4+np.sin(.25*t), lambda t: (t-8)/12)
    jumps = []
    for t in (8., 20.):
        v1 = (blend(t)-blend(t-eps))/eps
        v2 = (blend(t+eps)-blend(t))/eps
        jumps.append(float(abs(v2-v1)))
    require(max(jumps) < 1e-5 and blend(4) == .23*4 and blend(25) == 4+np.sin(.25*25),
            "Velocity discontinuity or incorrect source")
    return dict(minimum=float(path.min()), peak=float(path.max()), settled=float(path[-1]),
                derivative_error=max(error), peak_frames=peaks.tolist(), seek_drift=drift,
                decay_ratio=decay, join_velocity_gap=max(jumps))


def video_control(folder):
    target = Path(folder)/'disc.mp4'
    move = ex.expressive_move(0., 1., 24)
    s = np.array([m.position for m in move])
    truth = (65., 96.) + s[:, None]*np.array([218., -47.])
    yy, xx = np.ogrid[:144, :352]
    frames = np.array([np.clip(10.5-np.hypot(xx-x, yy-y), 0, 1)*235 for x, y in truth], np.uint8)
    frames[:, :16, :16] = 255  # excluded by the off-centre tracking window
    subprocess.run([ex._fftool('ffmpeg'), '-v', 'error', '-f', 'rawvideo', '-pixel_format', 'gray',
                    '-video_size', '352x144', '-framerate', '24', '-i', '-', '-c:v', 'libx264',
                    '-crf', '18', '-pix_fmt', 'yuv420p', str(target)], input=frames.tobytes(), check=True)
    result = ex.extract_motion_from_video(target, roi=(20, 23, 318, 104))
    require(result.centroids.shape == truth.shape, "Lost MP4 frames")
    mae = float(np.linalg.norm(result.centroids-truth, axis=1).mean())
    recovered = np.array([result.profile(f/23) for f in range(24)])
    np.testing.assert_allclose(recovered, result.progress, atol=1e-12)
    require(mae < 1.5 and recovered[s.argmin()] < 0 and recovered[s.argmax()] > 1
            and result.peak_velocity_frame == np.gradient(s).argmax(), "Incorrect extracted motion")
    return dict(frames=len(recovered), mae_px=mae, minimum=float(recovered.min()),
                peak=float(recovered.max()), peak_velocity_frame=result.peak_velocity_frame,
                asymmetry=result.ease_asymmetry)


def cpu():
    with tempfile.TemporaryDirectory(prefix='sl-v3-video-') as folder:
        return dict(python=sys.version.split()[0], layout=architecture(), scatter=placement(),
                    color=color_controls(), acting=acting(), video=video_control(folder))


def _instrument(scene, objects):
    """Measure first-hit roles by material, independently of the rendered colours."""
    layer = scene.view_layers[0]
    for name in ('Wall', 'Shop', 'Shadow', 'Walk', 'Height', 'Finish'):
        aov = layer.aovs.add()
        aov.type, aov.name = 'VALUE', name
    layer.update_render_passes()

    def output(tree, key, source=None):
        node = tree.nodes.new('ShaderNodeOutputAOV')
        node.aov_name = key
        if source is None:
            node.inputs['Value'].default_value = 1.
        else:
            tree.links.new(source, node.inputs['Value'])

    roles = {'Aged stucco': 'Wall', 'concrete': 'Wall', 'Rain glass': 'Shop',
             'night': 'Shadow', 'road': 'Shadow'}
    mats = {slot.material for obj in objects for slot in obj.material_slots}
    for mat in mats:
        name = mat.name.removeprefix('SL / ')
        tree = mat.node_tree
        if name in roles:
            output(tree, roles[name])
        if name == 'Wet asphalt':
            group = tree.nodes['Controls']
            graph = group.node_tree
            bs = next(n for n in graph.nodes if n.type == 'BSDF_PRINCIPLED')
            out = next(n for n in graph.nodes if n.type == 'GROUP_OUTPUT')
            require(out.inputs['Roughness'].links[0].from_socket == bs.inputs['Roughness'].links[0].from_socket,
                    "Reading an unrelated roughness")
            position = tree.nodes.new('ShaderNodeNewGeometry').outputs['Position']
            split = tree.nodes.new('ShaderNodeSeparateXYZ')
            tree.links.new(position, split.inputs[0])
            output(tree, 'Height', split.outputs['Z'])
            output(tree, 'Finish', group.outputs['Roughness'])
            output(tree, 'Walk')


def _corner(layout):
    """Close the ends of the set and stage a stocked counter behind the door."""
    set_pieces = list(art.layout_konbini_shelves(layout.landmarks['shelf']))
    for side in (-1, 1):
        set_pieces.extend((
            art.Instance('Neighbour', (side*4.65, .52, 3.5), (4., .62, 7.), 'frame'),
            art.Instance('Paving return', (side*5.65, -1.7, -.08), (3., 3.4, .16), 'road'),
        ))
        for i in range(14):
            set_pieces.append(art.Instance('Shutter', (side*4.65, .19, .12+.21*i),
                                           (3.63, .035, .204), 'frame'))
    set_pieces.extend((
        art.Instance('Counter', (.73, 2.62, .47), (2.45, .62, .9), 'stripe'),
        art.Instance('Laminate', (.73, 2.62, .95), (2.53, .67, .06), 'tile'),
        art.Instance('Ceiling strip', (0., 2.55, 2.91), (4.5, .21, .048), 'lightbox'),
        art.Instance('Menu board', (.55, 3.45, 1.94), (2.4, .08, .58), 'frame'),
    ))
    facing = art.PropCluster((-.46, 2.31, .98), 2.38, .58, 14, 'counter', ('can', 'bottle'))
    return tuple(set_pieces)+art.scatter_lived_in(facing)


def metal(folder):
    import bpy
    sys.path.insert(0, str(ROOT/'lighting'))
    import lightkit
    import volume_io

    require(bpy.app.background, "Use an isolated background Blender process")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    device = lightkit.device(scene)
    require(scene.cycles.device == 'GPU' and device != 'CPU', "No Cycles GPU device")
    scene.world = bpy.data.worlds.new('Rain')
    sky = scene.world.node_tree.nodes['Background'].inputs
    sky['Color'].default_value = (.13, .46, .81, 1.)
    sky['Strength'].default_value = .38
    scene.cycles.samples = 24
    scene.cycles.caustics_refractive = scene.cycles.caustics_reflective = False
    scene.cycles.sample_clamp_indirect = 4.
    scene.cycles.use_denoising = scene.cycles.use_adaptive_sampling = False
    scene.cycles.max_bounces = 6
    scene.cycles.transmission_bounces = 4
    scene.cycles.seed = 303
    scene.cycles.shading_system = False
    cfg = scene.render
    cfg.resolution_x, cfg.resolution_y, cfg.resolution_percentage = 480, 320, 100
    cfg.use_compositing = False
    cfg.image_settings.media_type = 'MULTI_LAYER_IMAGE'
    cfg.image_settings.file_format = 'OPEN_EXR_MULTILAYER'
    cfg.image_settings.color_depth = '32'
    cfg.filepath = str(Path(folder)/'street.exr')
    layout = art.generate_facade_layout(art.BuildingSpec(bays=2, stories=2))
    props = _corner(layout)
    group = art.build_facade_blender(layout, dressing=props)
    bpy.context.view_layer.update()
    objects = list(group.objects)
    pieces = layout.instances+props
    meshes = {o.data.as_pointer() for o in objects}
    require(len(objects) == len(pieces) and len(meshes) == len({p.shape for p in pieces}),
            "Prototype count mismatch")
    prototypes = {}
    worst = 0.
    for obj, piece in zip(objects, pieces):
        require(prototypes.setdefault(piece.shape, obj.data) == obj.data, "Unlinked copy")
        v = np.array([tuple(obj.matrix_world @ p.co) for p in obj.data.vertices])
        actual = np.stack([v.min(0), v.max(0)])
        bounds = piece.bounds
        worst = max(worst, float(abs(actual-[bounds.lo, bounds.hi]).max()))
    require(worst < 2e-6, f"CPU/Blender bounds diverged by {worst} m")
    _instrument(scene, objects)

    def place(data, eye, target):
        obj = bpy.data.objects.new(data.name, data)
        scene.collection.objects.link(obj)
        obj.location = eye
        lightkit.aim(obj, target)
        return obj

    scene.camera = place(bpy.data.cameras.new('Corner'), (3.75, -9., 3.45), (0., -.58, 1.98))
    scene.camera.data.lens = 36
    for name, eye, target, size, color, watts in (
        ('Rain', (-3., -4., 6.5), (0., 0., 1.5), 5., (.18, .56, 1.), 620),
        ('Shop', (0., 1.35, 2.82), (0., 1.9, .65), 2.4, (1., .46, .12), 485),
        ('Counter', (-1.25, .34, 2.51), (-1.3, .72, .85), 1.2, (1., .54, .17), 72)):
        lamp = place(bpy.data.lights.new(name, 'AREA'), eye, target).data
        lamp.size, lamp.color, lamp.energy = size, color, watts
    trees = [m.node_tree for m in bpy.data.materials if m.node_tree] + list(bpy.data.node_groups)
    osl = sum(n.bl_idname == 'ShaderNodeScript' for tree in trees for n in tree.nodes)
    require(not scene.cycles.shading_system and osl == 0, "OSL prohibited")
    path = Path(folder)/'street.blend'
    require('FINISHED' in bpy.ops.wm.save_as_mainfile(filepath=str(path), copy=True)
            and path.is_file(), "Could not save temporary scene")
    require('FINISHED' in bpy.ops.render.render(write_still=True), "Render failed")
    layers = volume_io.layers(cfg.filepath)
    rgb = layers['Combined']
    walk = layers['Walk'] > .99
    pool = walk & (layers['Height'] < -.013)
    high = walk & (layers['Height'] > -.001)
    require(min(pool.sum(), high.sum()) >= 250, "Insufficient puddle or high pavement")
    wet, dry = [float(np.median(layers['Finish'][m])) for m in (pool, high)]
    require(abs(wet-.04) < .01 and abs(dry-.62) < .01, f"Roughness error {wet} {dry}")
    masks = [layers[k] > .95 for k in ('Wall', 'Shop', 'Shadow')]
    colors = art.evaluate_color_script(art.ColorScript(), rgb, masks)
    require(colors['passed'], f"Street missed shot palette {colors}")
    require(not art.evaluate_color_script(art.ColorScript(), rgb[..., ::-1], masks)['passed'],
            "Reversed temperatures passed")
    return dict(blender=bpy.app.version_string, device=device, backend=lightkit.device_backend(scene), osl=osl, mesh_count=len(meshes),
                instances=len(objects), bounds_max_error_m=worst, wet_roughness=wet, dry_roughness=dry,
                wet_pixels=int(pool.sum()), dry_pixels=int(high.sum()), color=colors)


def main():
    inside = 'bpy' in sys.modules
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test', action='store_true')
    parser.add_argument('--blender', action='store_true')
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:] if inside else None)
    if not (args.test or args.blender):
        parser.error("Select --test and/or --blender")
    if args.test:
        print("PASS V3 CPU", json.dumps(cpu(), allow_nan=False), flush=True)
    if args.blender:
        if inside:
            with tempfile.TemporaryDirectory(prefix='sl-v3-street-') as folder:
                report = metal(folder)
            print("PASS V3 GPU", json.dumps(report, allow_nan=False), flush=True)
        else:
            with tempfile.TemporaryDirectory(prefix='sl-v3-run-') as folder:
                subprocess.run([find_blender() or 'blender', '-b',
                                '--factory-startup', '--disable-autoexec', '--python-exit-code', '1',
                                '-P', str(Path(__file__).resolve()), '--', '--blender'],
                               check=True, cwd=folder)


if __name__ == '__main__':
    main()
