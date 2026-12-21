"""Editable Blender 5.2 compositor approximation for opaque, scene-linear plates.

Blur's Size is a pixel radius (~3 sigma, Blender e13b728c6880). The compositor
and CPU kernels may differ near image borders. Ghost is an optional linear
contribution, supplied with visibility, timing and gain already evaluated.
"""
from math import isfinite

NAME = 'SL • Film optics'


def build_group(width=1280):
    """Make a fresh group. Existing copies, including edited ones, stay intact."""
    if not isfinite(width) or width <= 0:
        raise ValueError('Expected a positive output width')
    import bpy
    group = bpy.data.node_groups.new(NAME, 'CompositorNodeTree')
    try:
        _fill(group, width / 1280.)
    except Exception:
        bpy.data.node_groups.remove(group)
        raise
    return group


def _fill(tree, scale):
    socket = tree.interface.new_socket
    for name in ('Image', 'Clean'):
        socket(name=name, in_out='OUTPUT', socket_type='NodeSocketColor')
    for name in ('Beauty', 'Emission', 'Ghost'):
        pin = socket(name=name, in_out='INPUT', socket_type='NodeSocketColor')
        pin.default_value = (0., 0., 0., 1.)
    for name, default in (('Diffusion', .135), ('Halation', .085), ('Ghost gain', 1.)):
        pin = socket(name=name, in_out='INPUT', socket_type='NodeSocketFloat')
        pin.min_value, pin.max_value = 0., (8. if name == 'Ghost gain' else 1.)
        pin.default_value = default
    tint = socket(name='Halation RGB', in_out='INPUT', socket_type='NodeSocketColor')
    tint.default_value = (1., .26, .055, 1.)
    link = tree.links.new

    def add(kind, label, x, y):
        node = tree.nodes.new(kind)
        node.location, node.width, node.label = (x * 236, y), 190, label
        return node

    def active(pins, name, kind):
        return next(p for p in pins if p.enabled and p.name == name and p.type == kind)

    def mix(mode, a, b, fac, text, x, y):
        node = add('ShaderNodeMix', text, x, y)
        node.data_type = 'RGBA'
        node.blend_type = mode
        node.clamp_factor = node.clamp_result = False
        factor = active(node.inputs, 'Factor', 'VALUE')
        if isinstance(fac, float):
            factor.default_value = fac
        else:
            link(fac, factor)
        link(a, active(node.inputs, 'A', 'RGBA'))
        link(b, active(node.inputs, 'B', 'RGBA'))
        return active(node.outputs, 'Result', 'RGBA')

    inputs = add('NodeGroupInput', 'Isolated emission only', 0, 280).outputs
    emit = inputs['Emission']

    def blur(sigma, y):
        node = add('CompositorNodeBlur', f'Gaussian  /  σ {sigma * scale:.2f} px', 1, y)
        # 5.2.3 defaults to Gaussian, separable, unextended image bounds.
        size = node.inputs['Size']
        radius = 3. * sigma * scale
        if size.type == 'VECTOR':
            size.default_value = (radius,) * len(size.default_value)
        else:
            size.default_value = radius
        link(emit, node.inputs['Image'])
        return node.outputs['Image']

    # Subtract the source exactly once per normalized blur. Preserve signed
    # differences through the entire graph and leave the display transform out.
    near = mix('SUBTRACT', blur(2, 490), emit, 1., 'Diffusion − source', 2, 490)
    plate = mix('ADD', inputs['Beauty'], near, inputs['Diffusion'], 'Emulsion', 3, 490)
    inner = mix('MIX', blur(5, 115), blur(14, -255), .34 / .84, '50 : 34', 2, 70)
    tail = mix('MIX', inner, blur(34, -625), .16, '84 : 16', 3, -100)
    delta = mix('SUBTRACT', tail, emit, 1., 'Tail − source', 4, -100)
    red = mix('MULTIPLY', delta, inputs['Halation RGB'], 1., 'Backscatter', 5, -100)
    film = mix('ADD', plate, red, inputs['Halation'], 'Halation', 6, 410)
    image = mix('ADD', film, inputs['Ghost'], inputs['Ghost gain'], 'Lens reflection', 7, 410)
    out = add('NodeGroupOutput', 'Before the display transform', 8, 410)
    link(image, out.inputs['Image'])
    link(inputs['Beauty'], out.inputs['Clean'])


def install(scene, beauty=None, emission=None, *, width=1280):
    """Place a group instance without rerouting existing output or enabling effects.

    Pass optional RGBA output sockets belonging to the scene's root compositor.
    Connect the returned Image socket downstream once the emission is isolated.
    """
    import bpy
    tree = scene.compositing_node_group
    sources = (('Beauty', beauty), ('Emission', emission))
    for key, pin in sources:
        if pin is not None and (pin.id_data != tree or not pin.is_output
                                or not pin.enabled or pin.type != 'RGBA'):
            raise ValueError(f'{key} needs an active RGBA output in the scene compositor')
    if emission is not None and (emission == beauty or emission.name in ('Combined', 'Noisy Image')
                                 or (emission.node.type in ('R_LAYERS', 'IMAGE') and emission.name == 'Image')):
        raise ValueError('Supply an isolated Emit pass or emission group')
    group = build_group(width)
    fresh, instance = tree is None, None
    try:
        if fresh:
            tree = bpy.data.node_groups.new('SL • Compositor', 'CompositorNodeTree')
            tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
            scene.compositing_node_group = tree
            src = tree.nodes.new('CompositorNodeRLayers')
            out = tree.nodes.new('NodeGroupOutput')
            src.location, out.location = (-460, 0), (290, 0)
            tree.links.new(src.outputs['Image'], out.inputs['Image'])
        instance = tree.nodes.new('CompositorNodeGroup')
        instance.node_tree = group
        instance.width = 220
        instance.location = ((-85, -190) if fresh else
                             (max((n.location.x + n.width for n in tree.nodes if n != instance),
                                  default=0.) + 80., 0.))
        for key, pin in sources:
            if pin is not None:
                tree.links.new(pin, instance.inputs[key])
        return instance
    except Exception:
        if fresh and tree is not None:
            bpy.data.node_groups.remove(tree)
        elif instance is not None:
            tree.nodes.remove(instance)
        bpy.data.node_groups.remove(group)
        raise
