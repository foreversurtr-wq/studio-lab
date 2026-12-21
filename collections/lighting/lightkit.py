"""Blender 5.2 · named Cycles light passes, reflected key placement and linear grading."""
from __future__ import annotations
import math
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime import cycles_hardware
import bpy
from mathutils import Vector, Matrix


def reflection(camera, point, normal):
    """Return the world direction to an ideal mirror source. Pass an evaluated camera."""
    camera_to_world = camera.matrix_world
    if camera.data.type == 'ORTHO':
        view = camera_to_world.to_quaternion() @ Vector((0, 0, 1))
    elif camera.data.type == 'PERSP':
        view = camera_to_world.translation - Vector(point)
    else:
        raise ValueError("Supply a perspective or orthographic camera")
    n = Vector(normal).normalized()
    view.normalize()
    d = n.dot(view)
    if d < 1e-5:
        raise ValueError("Point faces away from the camera or the normal is degenerate")
    return (2.0 * d * n - view).normalized()


def aim(object_, target, long_axis=None):
    """Aim local -Z. Optional reference for local X fixes the strip's roll."""
    z = (object_.matrix_world.translation if object_.parent else object_.location) - Vector(target)
    if z.length < 1e-6:
        raise ValueError("Source must not be at the target")
    z.normalize()
    if long_axis is None:
        q = (-z).to_track_quat('-Z', 'Y')
    else:
        x = Vector(long_axis)
        x -= z * x.dot(z)
        if x.length < 1e-5:
            raise ValueError("Choose a strip axis not parallel to the ray")
        x.normalize()
        q = Matrix((x, z.cross(x), z)).transposed().to_quaternion()
    if object_.parent:
        basis = object_.parent.matrix_world @ object_.matrix_parent_inverse
        q = basis.to_quaternion().inverted() @ q
    object_.rotation_mode = 'XYZ'
    object_.rotation_euler = q.to_euler('XYZ', object_.rotation_euler)


def place_strip(light, camera, point, normal, distance, long_axis=None):
    if light.parent or light.data.type != 'AREA' or distance <= 0:
        raise ValueError("Expected unparented area light and positive distance")
    light.location = Vector(point) + distance * reflection(camera, point, normal)
    aim(light, point, long_axis)
    return light


def groups(layer, names):
    """Preserve existing groups. No positional assumptions about their order."""
    names = tuple(names)
    if not names or len(set(names)) != len(names):
        raise ValueError("Need unique group names")
    for name in names:
        if not name or '.' in name or len(name.encode()) > 48:
            raise ValueError(f"Invalid EXR group name {name!r}")
        if layer.lightgroups.get(name) is None:
            new = layer.lightgroups.add(name=name)
            if new.name != name:
                raise ValueError("Could not bind " + name)
    layer.cycles.denoising_store_passes = True
    layer.update_render_passes()


def enabled(sockets, name, kind=None):
    return next(s for s in sockets if s.enabled and s.name == name and (kind is None or s.type == kind))


def mixer(scene, layer, names, gains=None, *, glow=0.1, replace=False):
    """Build a visible, editable compositing tree with a single denoise after the sum.

    Assign emitting objects, lights and world before calling. Prevent accidental loss
    of an existing compositor. Output assumes opaque frames.
    """
    if scene.compositing_node_group and not replace:
        raise ValueError("Existing compositor. Use a scene copy or explicitly replace it")
    if set(names) != {x.name for x in layer.lightgroups} or len(names) != len(set(names)):
        raise ValueError("Mixer names must cover every light group exactly once")
    gains = gains or {}
    if set(gains) - set(names):
        raise KeyError("Unbound exposure controls")
    tree = bpy.data.node_groups.new("Studio Lab • Light | Scene Linear", 'CompositorNodeTree')
    scene.compositing_node_group = tree
    scene.render.use_compositing = True
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    link = tree.links.new

    def add(t, title, x, y, width=175):
        n = tree.nodes.new(t)
        n.label = n.name = title
        n.location = x, y
        n.width = width
        return n

    src = add('CompositorNodeRLayers', '01  /  Cycles', -1100, 240, 230)
    src.layer = layer.name
    taps = []
    for i, name in enumerate(names):
        ev = add('CompositorNodeExposure', 'EV • ' + name, -780, 510 - i * 174, 192)
        ev.use_custom_color = True
        ev.color = (.12, .22, .32) if i < 2 else (.36, .19, .095)
        ev.inputs['Exposure'].default_value = float(gains.get(name, 0))
        link(enabled(src.outputs, 'Combined_' + name), ev.inputs['Image'])
        taps.append(ev.outputs['Image'])
    level = 0
    while len(taps) > 1:
        new = []
        for k in range(0, len(taps), 2):
            if k + 1 == len(taps):
                new.append(taps[k])
                continue
            n = add('ShaderNodeMix', f'Σ  {level + 1}.{k // 2 + 1}', -
                    505 + level * 220, 465 - 172 * k * 2**level, 148)
            n.data_type = 'RGBA'
            n.blend_type = 'ADD'
            n.clamp_result = False
            enabled(n.inputs, 'Factor', 'VALUE').default_value = 1.0
            for key, a in zip(('A', 'B'), taps[k:k + 2]):
                link(a, enabled(n.inputs, key, 'RGBA'))
            new.append(enabled(n.outputs, 'Result', 'RGBA'))
        taps = new
        level += 1
    x = -495 + level * 220
    dn = add('CompositorNodeDenoise', '02  /  HDR • OIDN', x, 340, 196)
    for plug, socket in [('Albedo', 'Denoising Albedo'), ('Normal', 'Denoising Normal')]:
        link(enabled(src.outputs, socket), dn.inputs[plug])
    link(taps[0], dn.inputs['Image'])
    dn.inputs['HDR'].default_value = True
    result = dn.outputs['Image']
    if glow:
        # Blender's FOG_GLOW is a fog-glow approximation on the denoised sum.
        # For chromatic red-orange film halation from emission, use optics.py's film().
        h = add('CompositorNodeGlare', '03  /  Fog Glow', x + 265, 340, 195)
        h.inputs['Type'].default_value = 'Fog Glow'
        h.inputs['Strength'].default_value = glow
        h.inputs['Size'].default_value = .82
        h.inputs['Threshold'].default_value = .97
        link(result, h.inputs['Image'])
        result = h.outputs['Image']
    out = add('NodeGroupOutput', '04  /  AgX display follows', x + 536, 340, 196)
    link(result, out.inputs['Image'])
    viewer = add('CompositorNodeViewer', 'Review', x + 536, 165, 196)
    link(result, viewer.inputs['Image'])
    for n in tree.nodes:
        n.select = False
    return tree


def configure_device(scene, use_metal=True, *, requested=None) -> tuple[str, str]:
    """Select a Cycles backend. The legacy use_metal=False forces CPU."""
    scene.render.engine = 'CYCLES'
    backend, names = 'CPU', ['CPU']
    if use_metal:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        backend, names = cycles_hardware(prefs, requested)
    scene.cycles.device = 'CPU' if backend == 'CPU' else 'GPU'
    scene["studio_lab_backend"] = backend
    return backend, ', '.join(names)


def device(scene, use_metal=True, *, requested=None) -> str:
    """Return the hardware label expected by existing callers."""
    return configure_device(scene, use_metal, requested=requested)[1]


def device_backend(scene) -> str:
    return scene.get("studio_lab_backend", "CPU")


def apply_gains(tree, gains):
    """Inject recipe gains in the running compositor. Restore disabled links by name.

    Zero is a real blackout. Muting a Blender exposure node would pass its input
    unchanged. This function only addresses the mixer's direct, named sockets.
    """
    lamps = {n.name[5:]: n for n in tree.nodes if n.name.startswith("EV • ")}
    if set(gains) - set(lamps):
        raise KeyError("Unknown lamp in recipe")
    source = tree.nodes['01  /  Cycles']
    for name, ev in lamps.items():
        fac = float(gains.get(name, 1))
        if fac < 0 or not math.isfinite(fac):
            raise ValueError("Invalid light multiplier")
        inp = ev.inputs['Image']
        if fac == 0:
            for wire in list(inp.links):
                tree.links.remove(wire)
            inp.default_value = (0, 0, 0, 1)
            ev.label = "OFF • " + name
        else:
            if not inp.is_linked:
                tree.links.new(enabled(source.outputs, "Combined_" + name), inp)
            ev.label = ev.name
            ev.inputs['Exposure'].default_value = math.log2(fac)


def _surface_normal(ob, transform, index, p, fallback, graph):
    """Interpolate evaluated corner normals when face IDs can be matched safely.

    For instanced lights, modifiers that discard face indices, curves and
    displaced surfaces, keep the world-space geometric normal.
    """
    if ob.type != 'MESH' or index < 0:
        return fallback
    from mathutils.geometry import barycentric_transform, closest_point_on_tri
    geo = ob.evaluated_get(graph).data
    if index >= len(geo.polygons) or not geo.polygons[index].use_smooth:
        return fallback
    local = transform.inverted_safe() @ p
    for tri in geo.loop_triangles:
        if tri.polygon_index != index:
            continue
        corners = [geo.vertices[i].co for i in tri.vertices]
        closest = closest_point_on_tri(local, *corners)
        if (transform @ closest - p).length > 1.e-5:
            continue
        normals = [geo.corner_normals[i].vector for i in tri.loops]
        n = barycentric_transform(local, *corners, *normals)
        result = (transform.to_3x3().inverted_safe().transposed() @ n).normalized()
        return result if result.dot(fallback) > 0 else fallback
    return fallback


def pick(scene, graph, uv, smooth=True):
    """Pick an opaque geometric surface from the active camera. Origin: upper left.

    Normalized coordinates refer to the complete uncropped gate. Geometric ray
    queries do not account for shader bump, transparency, DOF or shutter blur.
    """
    u, v = uv
    if not (0 <= u <= 1 and 0 <= v <= 1):
        raise ValueError("Coordinates must lie in the camera gate")
    cam = scene.camera.evaluated_get(graph)
    if cam.data.type not in ('ORTHO', 'PERSP'):
        raise ValueError("Unsupported camera")
    corners = cam.data.view_frame(scene=scene)
    sx, sy, _ = zip(*corners)
    xy = Vector((min(sx) + u * (max(sx) - min(sx)), max(sy) - v * (max(sy) - min(sy)), corners[0].z))
    if cam.data.type == 'ORTHO':
        origin = Vector((xy.x, xy.y, 0))
        direction = Vector((0, 0, -1))
    else:
        origin = Vector((0, 0, 0))
        direction = xy.normalized()
    depth = -direction.z
    rot = cam.matrix_world.to_quaternion()
    eye = cam.matrix_world.translation + rot @ (origin + direction * (cam.data.clip_start / depth))
    distance = (cam.data.clip_end - cam.data.clip_start) / depth
    ok, p, n, index, ob, matrix = scene.ray_cast(graph, eye, rot @ direction, distance=distance)
    if not ok:
        raise ValueError("No visible geometry at this camera coordinate")
    if smooth:
        n = _surface_normal(ob, matrix, index, p, n, graph)
    return ob, p, n


def sightlines(scene, graph, point, light, bias=1.e-4):
    """First geometric blocker on the centre ray and four interior strip rays.

    A diagnostic for rectangular lights, not an area visibility integral.
    """
    if light.type != 'LIGHT' or light.data.type != 'AREA' or light.data.shape not in ('SQUARE', 'RECTANGLE'):
        raise ValueError("Use a square or rectangular area light")
    centre = light.matrix_world.translation
    x, y = light.matrix_world.to_3x3().col[:2]
    x = x * (light.data.size * .45)
    y = y * ((light.data.size_y if light.data.shape == 'RECTANGLE' else light.data.size) * .45)
    return _trace_strip(scene, graph, point, centre, x, y, bias)


def _trace_strip(scene, graph, point, centre, x, y, bias=1.e-4):
    rays = {}
    for name, offset in zip(('center', '-x', '+x', '-y', '+y'), (Vector(), -x, x, -y, y)):
        ray = centre + offset - Vector(point)
        length = ray.length
        if length <= 2 * bias:
            raise ValueError("Light is too close to the surface")
        ray.normalize()
        hit = scene.ray_cast(graph, Vector(point) + bias * ray, ray, distance=length - 2 * bias)
        rays[name] = hit[4].name if hit[0] else None
    return rays


def bind_surface(ob, graph, point, normal):
    """World-space pick -> rigid local surface anchor. No skin or displacement tracking."""
    transform = ob.evaluated_get(graph).matrix_world
    n = transform.to_3x3().transposed() @ Vector(normal)
    if n.length < 1e-8:
        raise ValueError("Degenerate surface normal")
    return dict(object=ob.name, position=list(transform.inverted() @ Vector(point)),
                normal=list(n.normalized()))


def surface_pose(scene, graph, binding):
    obj = scene.objects[binding['object']].evaluated_get(graph)
    m = obj.matrix_world
    n = m.to_3x3().inverted().transposed() @ Vector(binding['normal'])
    if n.length < 1e-8:
        raise ValueError("Degenerate bound normal")
    return m @ Vector(binding['position']), n.normalized()


def _frame(direction, axis, roll=0.):
    x = Vector(axis)
    x -= direction * direction.dot(x)
    if x.length < 1e-5:
        raise ValueError("Long axis is parallel to the ray. Choose another reference.")
    x.normalize()
    if roll:
        from mathutils import Quaternion
        x = Quaternion(direction, roll) @ x
    return x, direction.cross(x)


def strip_offset(camera, point, normal, lamp_position, axis=(0, 0, 1), roll=0.):
    """Angular offsets along the long and short strip axes, relative to ideal reflection."""
    d = reflection(camera, point, normal)
    x, y = _frame(d, axis, roll)
    ray = Vector(lamp_position) - Vector(point)
    if ray.dot(d) <= 0:
        raise ValueError("Reference source outside the reflection hemisphere")
    return tuple(math.atan2(ray.dot(a), ray.dot(d)) for a in (x, y))


def sweep_strip(scene, graph, light, binding, frames, *, distance, width,
                speed=0.5, roll=0., axis=(0, 0, 1), offsets=None,
                length=None, easing='LINEAR', max_step=math.radians(3)):
    """Key a fresh rectangular strip; energy stays independent. All angles in radians.

    frames = (entry, hit, exit). width is the short side's angular extent at the
    target. length=None preserves physical length, otherwise sets its full
    angular extent. speed is the signed mean rad/s over the whole sweep.
    LINEAR or SMOOTH controls angular time, sampled at least once per frame.
    Authored offsets override speed/easing and retain editable Bezier keys.
    Roll rotates both the sweep frame and the strip. Power is never adjusted.
    """
    from bpy_extras.object_utils import world_to_camera_view
    start, hit, end = frames
    if not start < hit < end or any(type(f) is not int for f in frames):
        raise ValueError("Expected three increasing integer frame numbers")
    if (light.type != 'LIGHT' or light.data.type != 'AREA' or light.data.shape != 'RECTANGLE'
            or light.parent or light.constraints or light.animation_data or light.data.users != 1
            or any(abs(s - 1) > 1e-5 for s in light.scale)):
        raise ValueError("Use an unscaled, unparented, unanimated strip with its own light data")
    if not (0 < width < math.pi and distance > 0 and all(map(math.isfinite, (distance, speed, roll)))):
        raise ValueError("Invalid distance, sweep, roll or angular extent")
    if length is not None and not 0 < length < math.pi:
        raise ValueError("Angular length must be between 0 and pi")
    sx = light.data.size if length is None else 2 * distance * math.tan(length / 2)
    sy = 2 * distance * math.tan(width / 2)
    if not (0 < sx < math.inf and 0 < sy < math.inf):
        raise ValueError("Invalid strip dimensions")
    automatic = offsets is None
    if automatic:
        if easing not in ('LINEAR', 'SMOOTH') or not 0 < max_step < math.pi / 2:
            raise ValueError("Choose LINEAR or SMOOTH and a positive angular step below 90 degrees")
        per_frame = speed * scene.render.fps_base / scene.render.fps
        duration = end - start

        def angle(f):
            t = (f - start) / duration
            phase = t if easing == 'LINEAR' else t*t*(3 - 2*t)
            return duration * per_frame * phase

        # The eased curve has a maximum derivative of 1.5. Include integer
        # frames exactly, plus subframes when the requested angular speed is high.
        peak = abs(per_frame) * (1 if easing == 'LINEAR' else 1.5)
        steps = max(1, math.ceil(peak / max_step))
        if steps > 1024 or duration*steps > 100000:
            raise ValueError("Sweep would require too many keys")
        times = (start + i/steps for i in range(duration*steps + 1))
        offsets = {f: (0., angle(f) - angle(hit)) for f in times}
    if (not set(frames).issubset(offsets) or tuple(offsets[hit]) != (0., 0.)
            or any((not automatic and type(f) is not int) or not start <= f <= end or len(pair) != 2
                   or any(not abs(v) < math.pi / 2 for v in pair) for f, pair in offsets.items())):
        raise ValueError("Need entry, zero-offset hit and exit, with offsets strictly within ±90 degrees")
    old = scene.frame_current, scene.frame_subframe
    report = []
    # Key an unlinked copy. A late invalid pose, occlusion query or failed
    # key insertion cannot leave a half-keyed lamp in the user's scene.
    draft = light.copy()
    try:
        for f, (u, v) in sorted(offsets.items()):
            base = math.floor(f)
            scene.frame_set(base, subframe=f-base)
            p, n = surface_pose(scene, graph, binding)
            cam = scene.camera.evaluated_get(graph)
            gate = world_to_camera_view(scene, cam, p)
            if not (0 <= gate.x <= 1 and 0 <= gate.y <= 1 and cam.data.clip_start < gate.z < cam.data.clip_end):
                raise ValueError(f"F{f} target outside camera gate or clipping range")
            d = reflection(cam, p, n)
            x, y = _frame(d, axis, roll)
            ray = (d + math.tan(u)*x + math.tan(v)*y).normalized()
            if ray.dot(n) <= 0:
                raise ValueError(f"F{f} source below the tangent plane")
            eye = (cam.matrix_world.translation - p if cam.data.type == 'PERSP'
                   else cam.matrix_world.to_quaternion() @ Vector((0, 0, gate.z)))
            direction = eye.normalized()
            block = scene.ray_cast(graph, p + 1e-4*direction, direction, distance=eye.length - 2e-4)
            draft.location = p + distance * ray
            # Retain the original world-up convention for unrolled authored keys.
            aim(draft, p, x if automatic or roll else axis)
            for prop in ('location', 'rotation_euler'):
                if not draft.keyframe_insert(data_path=prop, frame=f):
                    raise RuntimeError(f"Could not key {prop} at {f}")
            a, b = draft.rotation_euler.to_matrix().col[:2]
            rays = _trace_strip(scene, graph, p, draft.location, a*(.45*sx), b*(.45*sy))
            report.append(dict(frame=f, point=list(p), camera_blocker=block[4].name if block[0] else None,
                               position=list(draft.location), blocked=rays))
        animation = draft.animation_data
        if automatic:
            bag = animation.action.layers[0].strips[0].channelbag(animation.action_slot)
            for curve in bag.fcurves:
                for key in curve.keyframe_points:
                    key.interpolation = 'LINEAR'
                curve.update()
        properties = dict(anchor_frame=hit, aim_at=next(r['point'] for r in report if r['frame']==hit),
                          surface_object=binding['object'], angular_width=width,
                          angular_length=2*math.atan(sx/(2*distance)))
        previous = {key: light[key] for key in properties if key in light}
        original = light.rotation_mode, light.data.size, light.data.size_y
        try:
            target = light.animation_data_create()
            target.action = animation.action
            target.action_slot = animation.action_slot
            light.rotation_mode = 'XYZ'
            light.data.size, light.data.size_y = sx, sy
            for key, value in properties.items():
                light[key] = value
        except BaseException:
            light.animation_data_clear()
            light.rotation_mode, light.data.size, light.data.size_y = original
            for key in properties:
                if key in previous:
                    light[key] = previous[key]
                elif key in light:
                    del light[key]
            raise
        return report
    finally:
        action = draft.animation_data.action if draft.animation_data else None
        bpy.data.objects.remove(draft)
        if action and not action.users:
            bpy.data.actions.remove(action)
        scene.frame_set(old[0], subframe=old[1])
