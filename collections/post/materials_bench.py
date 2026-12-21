#!/usr/bin/env python3
"""P05 §2 and D05 controls. Run --test with NumPy, or --blender for a Cycles GPU.

All measurements are linear, under fixed lights. The coupons isolate specular
wear and cut direction. The octahedron uses geometric optics at one IOR, with
no dispersion, bloom or tone curve. Thresholds apply to these fixtures only.
"""
import argparse
import itertools
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime import find_blender

PITCH = 48  # grid cells per embossed boss or recessed slot
AZIMUTHS = np.deg2rad(np.arange(0, 360, 5))
ALLOY = (.52, .225, .066)
LUMA = (.2126, .7152, .0722)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def ggx(nv, nl, nh, vh, roughness, f0):
    """Single-scatter GGX with Smith masking, Schlick Fresnel and cosine lighting."""
    a2 = roughness ** 4
    d = a2 / (np.pi * (1 + (a2 - 1) * nh**2)**2)

    def g1(c):
        return 2*c / (c + np.sqrt(a2 + (1-a2)*c*c))

    fresnel = f0 + (1-f0) * (1-vh)**5
    return fresnel * d * g1(nv) * g1(np.maximum(nl, 0)) / (4*nv)


def relief():
    """Alternating capsule bosses and milled grooves, in grid units."""
    axis = np.arange(4*PITCH+1)
    x, y = np.meshgrid(axis, axis)
    i, j = x//PITCH, y//PITCH
    u, v = x % PITCH - PITCH/2, y % PITCH - PITCH/2
    horizontal = (i//2 + j//2) % 2 == 0
    along, across = np.where(horizontal, u, v), np.where(horizontal, v, u)
    distance = np.hypot(np.maximum(abs(along)-6, 0), across)
    # A 1:3 straight chamfer with tangent quadratic fillets at both ends.
    t = np.clip(15-distance, 0, 10)
    bevel = np.where(t < 4, t*t/24, np.where(t > 6, 2-(10-t)**2/24, (t-2)/3))
    z = np.where((i+j) % 2, -bevel, bevel)
    return np.stack((x, y, z), axis=-1)


def sky_fraction(height):
    """Visible solid angle above horizontal from eight terrain horizons."""
    size = len(height)
    reach = PITCH//2
    padded = np.pad(height, reach)
    sky = np.zeros_like(height)
    for dy, dx in itertools.product((-1, 0, 1), repeat=2):
        if not (dy or dx):
            continue
        horizon = np.zeros_like(height)
        # Start outside the shader's local normal stencil. Each ray keeps
        # its steepest blocker. sin(elevation) is the hidden fraction.
        for step in range(4, reach+1):
            y, x = reach+dy*step, reach+dx*step
            rise = padded[y:y+size, x:x+size] - height
            horizon = np.maximum(horizon, rise / (step*math.hypot(dx, dy)))
        sky += (1 - horizon/np.sqrt(1+horizon**2)) / 8
    return sky


def patina_masks(curvature):
    """Oxide settles on concave fillets tighter than the wear threshold."""
    threshold = .06  # summed principal curvature in inverse grid cells
    oxide = curvature > threshold
    shuffled = np.random.default_rng(501).permutation(oxide.ravel()).reshape(oxide.shape)
    return dict(bare_alloy=np.zeros_like(oxide), contact_driven_patina=oxide,
                uniform_green_noise=shuffled, inverted_cavity_patina=curvature < -threshold)


def bronze_fixture():
    vertices = relief()
    z = vertices[:, :, 2]
    # Area normals of the same quads used by Cycles. The material sees
    # only signed local curvature (divergence of the downward unit normal).
    dx = np.diff((z[1:]+z[:-1])/2, axis=1)
    dy = np.diff((z[:, 1:]+z[:, :-1])/2, axis=0)
    nz = 1 / np.sqrt(1+dx*dx+dy*dy)
    nx, ny = -dx*nz, -dy*nz
    masks = patina_masks(-np.gradient(nx, axis=1) - np.gradient(ny, axis=0))
    require(masks["contact_driven_patina"].sum() == masks["uniform_green_noise"].sum()
            == masks["inverted_cavity_patina"].sum(), "Unequal oxide budgets")

    # Score exposed vs sheltered bevels independently. Restrict both to
    # the same slope band around the highlight. Never shade with this AO.
    sky = sky_fraction((z[1:, 1:]+z[1:, :-1]+z[:-1, 1:]+z[:-1, :-1])/4)
    slope = np.hypot(dx, dy)
    bevel = (.10 < slope) & (slope < .30)
    edge, cavity = bevel & (sky > .95), bevel & (sky < .90)
    require(min(edge.sum(), cavity.sum()) > 1000, "Insufficient bevel samples")
    return vertices, (nx, ny, nz), masks, edge, cavity


def check_contrast(readings):
    """Require fourfold contrast at every azimuth and check bare bevel balance."""
    ratios = {}
    for name, values in readings.items():
        edge, cavity = np.asarray(values).T[:2]
        contrast = edge/cavity
        if name == "contact_driven_patina":
            require(contrast.min() > 4, f"Weak patina contrast {contrast.min()}")
        else:
            require(contrast.max() < 4, f"False positive {name} at {contrast.max()}")
        ratios[name] = edge.mean()/cavity.mean()
    require(.95 < ratios["bare_alloy"] < 1.05 and .8 < ratios["uniform_green_noise"] < 1.25
            and ratios["inverted_cavity_patina"] < .5, f"Biased bronze controls {ratios}")
    return ratios


def bronze():
    _, (nx, ny, nz), masks, edge, cavity = bronze_fixture()
    # Sweep the key in object space, keeping a fixed orthographic +Z view.
    # Track one boss shoulder for the original tooth_temporal_cv diagnostic.
    shoulder = np.s_[:PITCH, PITCH//2:PITCH]
    tilt = np.deg2rad(26)
    alloy_y = np.dot(ALLOY, LUMA)
    readings = {name: [] for name in masks}
    for turn in AZIMUTHS:
        facing = nx*np.cos(turn) + ny*np.sin(turn)
        nl = nz*np.cos(tilt) + facing*np.sin(tilt)
        nh = nz*np.cos(tilt/2) + facing*np.sin(tilt/2)
        metal = ggx(nz, nl, nh, np.cos(tilt/2), .27, alloy_y)
        matte = ggx(nz, nl, nh, np.cos(tilt/2), .61, .04)
        for name, oxide in masks.items():
            spec = np.where(oxide, matte, metal)
            readings[name].append((spec[edge].mean(), spec[cavity].mean(),
                                   spec[shoulder][edge[shoulder]].mean()))

    ratios = check_contrast(readings)
    result = {}
    for name, values in readings.items():
        e, c, tracked = np.asarray(values).T
        result[name] = dict(edge_specular=e.mean(), cavity_specular=c.mean(),
                            edge_cavity_ratio=ratios[name], min_ratio=min(e/c),
                            max_ratio=max(e/c), tooth_temporal_cv=tracked.std()/tracked.mean())
    wear = result["contact_driven_patina"]
    require(wear["min_ratio"] > 4*result["uniform_green_noise"]["max_ratio"]
            and wear["tooth_temporal_cv"] > .15
            and wear["edge_specular"] >= .95*result["bare_alloy"]["edge_specular"],
            "Lost rotating metallic edge")
    return result


def wood_cut(x, y, z, end):
    """Two sections through the same solid. Millimetres, Z along the trunk."""
    radius = np.hypot(x + .85*np.sin(2*np.pi*z/90), y + .4*np.cos(2*np.pi*z/85))
    growth = (.5 + .5*np.sin(2*np.pi*radius/3.5))**3
    base = .21 - .15*growth
    rough = (.56 if end else .405) + .04*growth
    # Normal-incidence highlight. Switch only the top lobe, keeping the
    # cut geometry, diffuse rings and underlying rough specular lobe fixed.
    substrate = ggx(1., 1., 1., 1., rough, .04)
    coat = .08 * ggx(1., 1., 1., 1., .22, .04)
    return base/np.pi + substrate, substrate, substrate + coat


def frequencies(image, pitch):
    """RMS spatial frequencies along image X and Y, in cycles/mm."""
    window = np.hanning(len(image))
    spectrum = np.fft.fft2((image-image.mean()) * np.outer(window, window))
    power = np.abs(spectrum)**2
    if power.sum() < 1e-12:
        return np.zeros(2)
    f2 = np.fft.fftfreq(len(image), pitch)**2
    return np.sqrt([np.average(f2, weights=power.sum(axis=i)) for i in (0, 1)])


def wood_metrics(side, end):
    across, along = frequencies(side, .25)
    ex, ey = frequencies(end, .25)
    return dict(across=across, along=along, end_x=ex, end_y=ey,
                side_ratio=across/max(along, 1e-12), end_vs_long=ey/max(along, 1e-12),
                coat_off_rms=min(side.std(), end.std()))


def reads_as_timber(m):
    return (m["side_ratio"] > 4 and m["end_vs_long"] > 4 and
            .75*m["end_x"] < m["end_y"] < 1.33*m["end_x"] and m["coat_off_rms"] > .01)


def timber():
    grid = np.arange(-28, 28.01, .25)
    x, v = np.meshgrid(grid, grid)
    side, off, on = wood_cut(x, 28, v+28, False)
    end, end_off, _ = wood_cut(x, -v, 0, True)
    require(np.allclose(side[0]-off[0], end[0]-end_off[0]), "Growth discontinuity at saw line")
    m = wood_metrics(side, end)
    flat = np.full_like(side, side.mean())
    plastic = wood_metrics(flat, flat)
    wallpaper = wood_metrics(side, side)
    require(reads_as_timber(m) and not reads_as_timber(plastic) and not reads_as_timber(wallpaper),
            "Missed flat or wallpaper grain")

    # Normal-incidence GGX peak = F0 / (4 pi roughness^4) for unit light.
    # Bound the brightest substrate (.405) against the weakest acceptable
    # 8% coat (.22 nominal, allow +.02 roughness). Both have IOR 1.5.
    f0 = ((1.5-1)/(1.5+1))**2
    base_max = f0 / (4*np.pi*.405**4)
    coat_min = .08*f0 / (4*np.pi*.24**4)
    max_off_fraction = base_max / (base_max + coat_min)

    def coated(before, after):
        return 0 < before < max_off_fraction*after and after-before >= coat_min

    before, after = off.mean(), on.mean()
    require(coated(before, after) and not coated(0., 0.) and not coated(before, before),
            "Coat switch did not isolate a dielectric highlight")
    m.update(coat_on_specular=after, coat_off_specular=before,
             coat_off_limit=max_off_fraction*after, coat_delta_min=coat_min,
             flat_brown_rms=plastic["coat_off_rms"], wallpaper_end_vs_long=wallpaper["end_vs_long"])
    return m


# The solid |x| + |y| + |z| <= 1 has eight planar triangular facets.
SIGNS = np.array(list(itertools.product((-1., 1.), repeat=3)))
IOR = 2.417
SIZE = 64
ANGLES = np.deg2rad(np.arange(0, 91, 3))
# Distant white softboxes specified as spherical caps, with black flags between.
CARDS = np.array([[1., -.5, 1.], [-1., .6, .25], [.15, 1., -.7]])
CARDS /= np.linalg.norm(CARDS, axis=1)[:, None]
LIMIT = np.cos(np.deg2rad(29))


def environment(direction):
    return np.where(np.einsum("ik,jk->ij", direction, CARDS).max(axis=1) > LIMIT, 1., .015)


def rotation(angle):
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def pose(orbit):
    # Camera local X/right, Y/up, Z/toward eye, expressed in world axes.
    elev = math.radians(32)
    c, s = math.cos(elev), math.sin(elev)
    return rotation(math.radians(13)+orbit) @ np.array([[0, -s, c], [1, 0, 0], [0, c, s]])


def interface(d, normal, eta):
    """Normal points toward incident medium. Snell and unpolarized Fresnel."""
    ci = -np.sum(d*normal, axis=1, keepdims=True)
    ct = np.sqrt(np.maximum(0, 1 - eta**2 * (1-ci**2)))
    rs = (eta*ci-ct)/(eta*ci+ct)
    rp = (ci-eta*ct)/(ci+eta*ct)
    reflected = d + 2*ci*normal
    transmitted = eta*d + (eta*ci-ct)*normal
    # For total internal reflection ct=0 and transmission has zero weight.
    return reflected, transmitted, ((rs*rs + rp*rp)/2).ravel()


def trace(orbit, spin):
    """Orthographic primary rays and exact plane hits, including internal bounces."""
    normals = SIGNS @ rotation(spin).T / np.sqrt(3)
    right, up, view = pose(orbit).T
    axis = (np.arange(SIZE)+.5)*2/SIZE - 1
    x, y = np.meshgrid(axis, axis)
    origins = x.reshape(-1, 1)*right + y.reshape(-1, 1)*up + 3*view
    d = -view
    denom = normals @ d
    times = (1/np.sqrt(3) - np.einsum("ik,jk->ij", origins, normals))/denom
    near = np.where(denom < 0, times, -np.inf)
    far = np.where(denom > 0, times, np.inf)
    hit = near.max(axis=1) < far.min(axis=1)
    faces = np.full(len(hit), -1, dtype=int)
    faces[hit] = near[hit].argmax(axis=1)
    point = origins[hit] + near[hit].max(axis=1, keepdims=True)*d
    outer, d, fresnel = interface(d, normals[faces[hit]], 1/IOR)
    light = np.zeros(len(hit))
    light[hit] = fresnel*environment(outer)
    weight = 1 - fresnel
    active = np.flatnonzero(hit)
    # Follow every internal reflection and accumulate each exit. Entry and
    # exit eta^2 factors cancel. Bound truncation by unreturned white energy.
    for _ in range(160):
        denom = np.einsum("ik,jk->ij", d, normals)
        times = np.divide(1/np.sqrt(3) - np.einsum("ik,jk->ij", point, normals), denom,
                          out=np.full_like(denom, np.inf), where=denom > 1e-10)
        face = times.argmin(axis=1)
        point += times.min(axis=1, keepdims=True)*d
        d, outgoing, fresnel = interface(d, -normals[face], IOR)
        light[active] += weight*(1-fresnel)*environment(outgoing)
        weight *= fresnel
        keep = weight > 1.e-5
        if not keep.any():
            break
        point, d, weight, active = (a[keep] for a in (point, d, weight, active))
    return light, faces, weight.sum()/hit.sum() + 1.e-5


def scintillation(frames, faces):
    # Count visible face/frame pairs, excluding slivers <1% of the frame.
    # A virtual facet splits ONE flat triangle into dark and bright regions.
    visible = faces >= 0
    bright = frames > .45
    dark = frames < .18
    means, split = [], []
    for i in range(8):
        region = faces == i
        count = region.sum(axis=1)
        valid = count >= .01*faces.shape[1]
        means.extend((frames*region).sum(axis=1)[valid]/count[valid])
        split.extend(((region & bright).sum(axis=1)[valid] > .05*count[valid])
                     & ((region & dark).sum(axis=1)[valid] > .05*count[valid]))
    # Compare at fixed screen coordinates visible on BOTH frames. Neither a
    # rotating silhouette nor the black background can earn a passing score.
    common = visible[:-1] & visible[1:]
    changes = (bright[1:] ^ bright[:-1])[common]
    # A blinking screen overlay can change brightness without travelling.
    # Track its position only inside the intersection of ALL silhouettes.
    support = bright & visible.all(axis=0)
    support = support[support.sum(axis=1) > 10]
    grid = np.indices((SIZE, SIZE)).reshape(2, -1)
    centres = (support @ grid.T) / support.sum(axis=1, keepdims=True)
    motion = np.sqrt(centres.var(axis=0).sum()) if len(centres) else 0.
    return dict(dark_face_fraction=np.mean(np.array(means) < .18),
                bright_area=bright[visible].mean(), split_face_fraction=np.mean(split),
                bright_turnover=changes.mean(), centroid_rms_px=motion)


def brilliant(m):
    return (m["dark_face_fraction"] > .25 and m["bright_area"] > .025
            and m["split_face_fraction"] > .05 and m["bright_turnover"] > .015
            and m["centroid_rms_px"] > 2)


def turntable():
    images, masks, losses = [], [], []
    # Inverse rotations give identical relative views and silhouettes.
    # The softboxes stay fixed in world space, breaking that symmetry.
    for angle in ANGLES:
        a, faces, loss_a = trace(angle, 0)
        b, other, loss_b = trace(0, -angle)
        require(np.array_equal(faces, other), "Camera and stone poses disagree")
        masks.append(faces)
        images.append([a, b])
        losses.extend((loss_a, loss_b))
    camera, stone = np.asarray(images).transpose(1, 0, 2)
    faces = np.asarray(masks)
    # Pulse a high-contrast pattern in fixed screen coordinates. It has
    # both bright and dark regions, and its boundary moves with the stone.
    x, y = np.meshgrid(np.arange(SIZE), np.arange(SIZE))
    spots = ((x % 16 - 8)**2 + (y % 16 - 8)**2 < 14).ravel()
    fake = np.where(spots, .55 + .4*np.sin(9*ANGLES[:, None]), .015)
    result = dict(static_stone_moving_camera=scintillation(camera, faces),
                  moving_stone_static_camera=scintillation(stone, faces),
                  screen_locked_fake_sparkle=scintillation(fake, faces),
                  all_white_plastic=scintillation(np.ones_like(camera), faces))
    moving, turning, locked, white = result.values()
    delta = np.abs(camera-stone)[faces >= 0].mean()
    require(np.allclose(camera[0], stone[0]) and delta > .06, "Light moved with the viewpoint")
    require(max(losses) < .001, "Internal paths truncated too early")
    require(brilliant(moving) and brilliant(turning), f"Missing facet contrast or motion {result}")
    require(not brilliant(locked) and locked["bright_turnover"] > .015
            and locked["centroid_rms_px"] < 1e-8 and not brilliant(white)
            and white["dark_face_fraction"] == 0, "False sparkle passed")
    result.update(view_pair_mae=delta, max_mean_residual_bound=max(losses))
    return result


def metal_coupons(scene, render):
    """Rasterize the relief with native Principled lobes and the Lab timber graph."""
    import bpy
    import microsurface

    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0
    scene.cycles.max_bounces = 0
    scene.cycles.samples = 8
    scene.camera.location = (0, 0, 4)
    sun = bpy.data.objects.new("Key", bpy.data.lights.new("Key", 'SUN'))
    scene.collection.objects.link(sun)
    sun.rotation_euler.y = math.radians(26)
    sun.data.angle = 0

    # Zero the diffuse albedo of the dielectric for a specular-only reading.
    materials = []
    for color, metallic, roughness in [(ALLOY, 1., .27), ((0., 0., 0.), 0., .61)]:
        mat = bpy.data.materials.new("Bevel")
        inputs = mat.node_tree.nodes["Principled BSDF"].inputs
        inputs["Base Color"].default_value = (*color, 1.)
        inputs["Metallic"].default_value = metallic
        inputs["Roughness"].default_value = roughness
        materials.append(mat)
    # One pixel per quad. Sweep the sun so panel pixels stay registered
    # to object-space horizon labels even at oblique lighting azimuths.
    vertices, _, masks, edge, cavity = bronze_fixture()
    size = len(edge)
    scene.camera.data.ortho_scale = 2*len(masks)
    vertices = vertices * (2/size) - (1, 1, 0)
    stride = size+1
    quads = [(j, j+1, j+stride+1, j+stride) for j in range(size*stride) if j % stride != size]
    panels = []
    for i, (name, mask) in enumerate(masks.items()):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(vertices.reshape(-1, 3), [], quads)
        for mat in materials:
            mesh.materials.append(mat)
        mesh.polygons.foreach_set("material_index", mask.ravel().astype(np.int32))
        panel = bpy.data.objects.new(name, mesh)
        panel.location.x = 2*i+1-len(masks)
        scene.collection.objects.link(panel)
        panels.append(panel)
    readings = {name: [] for name in masks}
    for turn in AZIMUTHS:
        sun.rotation_euler.z = turn
        images = np.split(render(len(masks)*size, size), len(masks), axis=1)
        for name, image in zip(masks, images):
            readings[name].append((image[edge].mean(), image[cavity].mean()))
    ratios = check_contrast(readings)
    reference = bronze()
    for name, ratio in ratios.items():
        target = reference[name]["edge_cavity_ratio"]
        require(abs(ratio/target-1) < .15, f"{name} GPU {ratio} vs CPU {target}")

    for panel in panels:
        panel.hide_render = True
    sun.rotation_euler.z = 0
    sun.rotation_euler.y = 0
    scene.camera.data.ortho_scale = .128
    wood = microsurface.timber()
    controls = wood.node_tree.nodes["Controls"].inputs
    # Isolate growth rings on a longitudinal and a transverse cut, .25 mm/px.
    for name in ("Pores", "Saw marks", "Height", "Wander", "Wax"):
        controls[name].default_value = 0
    controls["Pith"].default_value = (0, 0, 0)
    for x, angle in [(-.032, np.pi/2), (.032, 0)]:
        bpy.ops.mesh.primitive_cube_add(size=.056, location=(x, 0, 0), rotation=(angle, 0, 0))
        bpy.context.object.data.materials.append(wood)
    uncoated = render(512, 256)
    side, end = [p[20:-20, 20:-20] for p in np.split(uncoated, 2, axis=1)]
    grain = wood_metrics(side, end)
    controls["Wax"].default_value = .08
    delta = render(512, 256) - uncoated
    grain.update(side_coat_delta=delta[20:-20, 20:236].mean(), end_coat_delta=delta[20:-20, 276:-20].mean())
    require(reads_as_timber(grain) and grain["side_coat_delta"] > .005
            and abs(grain["end_coat_delta"]) < .001, f"GPU grain/coat diagnostic {grain}")
    for obj in scene.objects:
        if obj != scene.camera:
            obj.hide_render = True
    return dict(bronze_edge_cavity=ratios, timber=grain)


def metal_glass(scene, render):
    """Independent native Glass BSDF check against the two CPU turntables."""
    import bpy
    from mathutils import Matrix

    # Match the CPU's three world-space spherical caps.
    tree = scene.world.node_tree
    direction = tree.nodes.new("ShaderNodeTexCoord").outputs["Generated"]
    caps = []
    for card in CARDS:
        dot = tree.nodes.new("ShaderNodeVectorMath")
        dot.operation = 'DOT_PRODUCT'
        tree.links.new(direction, dot.inputs[0])
        dot.inputs[1].default_value = card
        caps.append(dot.outputs["Value"])
    peak = caps.pop()
    for cap in caps:
        maximum = tree.nodes.new("ShaderNodeMath")
        maximum.operation = 'MAXIMUM'
        tree.links.new(peak, maximum.inputs[0])
        tree.links.new(cap, maximum.inputs[1])
        peak = maximum.outputs[0]
    threshold = tree.nodes.new("ShaderNodeMath")
    threshold.operation = 'GREATER_THAN'
    tree.links.new(peak, threshold.inputs[0])
    threshold.inputs[1].default_value = LIMIT
    ramp = tree.nodes.new("ShaderNodeMapRange")
    tree.links.new(threshold.outputs[0], ramp.inputs["Value"])
    ramp.inputs["To Min"].default_value = .015
    tree.links.new(ramp.outputs[0], tree.nodes["Background"].inputs["Color"])
    tree.nodes["Background"].inputs["Strength"].default_value = 1

    mesh = bpy.data.meshes.new("Octahedron")
    triangles = []
    for signs in SIGNS:
        indices = [2*i + int(s > 0) for i, s in enumerate(signs)]
        triangles.append(indices if signs.prod() > 0 else indices[::-1])
    mesh.from_pydata([axis*s for axis in np.eye(3) for s in (-1, 1)], [], triangles)
    stone = bpy.data.objects.new("Stone", mesh)
    scene.collection.objects.link(stone)
    glass = bpy.data.materials.new("Monochrome")
    tree = glass.node_tree
    bsdf = tree.nodes.new("ShaderNodeBsdfGlass")
    bsdf.inputs["Roughness"].default_value = 0
    bsdf.inputs["IOR"].default_value = IOR
    tree.links.new(bsdf.outputs[0], tree.nodes["Material Output"].inputs["Surface"])
    mesh.materials.append(glass)
    scene.cycles.max_bounces = scene.cycles.glossy_bounces = scene.cycles.transmission_bounces = 64
    scene.cycles.min_light_bounces = 24
    scene.cycles.samples = 64
    scene.camera.data.ortho_scale = 2.
    errors = []
    for orbit, spin in [(0, 0)] + [p for a in ANGLES[6::6] for p in ((a, 0), (0, -a))]:
        scene.camera.location = 3*pose(orbit)[:, 2]
        scene.camera.rotation_euler = Matrix(pose(orbit)).to_euler()
        stone.rotation_euler.z = spin
        reference, faces, _ = trace(orbit, spin)
        measured = render(SIZE, SIZE).ravel()
        errors.append(np.abs(reference-measured)[faces >= 0].mean())
    require(max(errors) < .08, f"CPU vs GPU glass MAE {errors}")
    return dict(views=len(errors), mean_mae=np.mean(errors), max_mae=max(errors))


def metal(folder):
    import bpy
    import OpenImageIO as oi
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lighting"))
    import lightkit

    require(bpy.app.background, "Run in a disposable background Blender process")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    device = lightkit.device(scene)
    require(scene.cycles.device == "GPU", "No Cycles GPU device")
    scene.world = bpy.data.worlds.new("Studio")
    scene.camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Orthographic"))
    scene.collection.objects.link(scene.camera)
    scene.camera.data.type = 'ORTHO'
    scene.cycles.use_denoising = scene.cycles.use_adaptive_sampling = False
    scene.cycles.seed = 501
    settings = scene.render
    settings.use_persistent_data = True
    settings.use_compositing = False
    settings.filter_size = .01
    settings.resolution_percentage = 100
    settings.image_settings.file_format = 'OPEN_EXR'
    settings.image_settings.color_depth = '32'
    settings.filepath = str(Path(folder) / "linear.exr")

    def render(w, h):
        settings.resolution_x, settings.resolution_y = w, h
        require("FINISHED" in bpy.ops.render.render(write_still=True), "Render cancelled")
        image = oi.ImageInput.open(settings.filepath)
        try:
            rgb = image.read_image()[::-1, :, :3]
        finally:
            image.close()
        return np.einsum("ijk,k->ij", rgb, LUMA)

    coupons = metal_coupons(scene, render)
    return dict(device=device, backend=lightkit.device_backend(scene), **coupons, glass=metal_glass(scene, render))


def main():
    in_blender = "bpy" in sys.modules
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true", help="run the CPU controls")
    parser.add_argument("--blender", action="store_true", help="also render with Cycles on GPU")
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:] if in_blender else None)
    if not (args.test or args.blender):
        parser.error("select --test or --blender")
    if not in_blender or args.test:
        print(json.dumps(dict(bronze=bronze(), timber=timber(), diamond=turntable()),
                         indent=2, allow_nan=False), flush=True)
        print("PASS P05/D05 CPU", flush=True)
    if args.blender:
        with tempfile.TemporaryDirectory(prefix="materials-") as folder:
            if in_blender:
                print("PASS GPU", json.dumps(metal(folder), allow_nan=False))
            else:
                subprocess.run([find_blender() or "blender", "-b",
                                "--factory-startup", "--python-exit-code", "1", "-P",
                                str(Path(__file__).resolve()), "--", "--blender"],
                               cwd=folder, check=True)


if __name__ == "__main__":
    main()
