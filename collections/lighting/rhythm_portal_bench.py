"""Fast Cycles GPU empirical verification for G12 (rhythm/Kelvin), G14 (fog-safe AO), & G16 (window portals).

Run with --test for a NumPy direct-light control, or via Blender 5.2 for GPU checks:
  blender -b --factory-startup --disable-autoexec -noaudio \
    --python-exit-code 1 -P collections/lighting/rhythm_portal_bench.py
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import portals
import rhythm


def render_exr(scene, path: Path) -> tuple[np.ndarray, float]:
    import bpy
    import OpenImageIO as oi

    scene.render.filepath = str(path)
    t0 = time.monotonic()
    res = bpy.ops.render.render(write_still=True)
    dt = time.monotonic() - t0
    if "FINISHED" not in res:
        raise RuntimeError(f"Render failed for {path}")
    inp = oi.ImageInput.open(str(path))
    arr = inp.read_image(oi.FLOAT)[:, :, :3].copy()
    inp.close()
    assert np.isfinite(arr).all()
    return arr, dt


def pair_metrics(a, b):
    """Seed-pair variance on a common interior region, before any tone mapping."""
    assert a.shape == b.shape and a.ndim == 3 and a.shape[2] == 3
    mean = float(0.5 * (a.mean() + b.mean()))
    rms = float(np.sqrt(np.mean((a - b) ** 2) / 2.0))
    # Use paired differences to exclude stable bright features from the firefly count.
    y = np.asarray(rhythm.LUMA)
    luma_mean = float(((a + b) @ y).mean() / 2)
    delta = np.abs((a - b) @ y)
    assert mean > 0 and luma_mean > 0 and rms > 0, (mean, luma_mean, rms)
    return dict(mean=mean, rms=rms, rel_rms=rms / mean, luma_mean=luma_mean,
                luma_variance=float(np.mean(delta**2) / 2)), delta


def check_two_windows(missing, covered):
    """Same geometry and SPP, only the second portal differs."""
    one, delta_one = missing
    both, delta_both = covered
    assert delta_one.shape == delta_both.shape and both["luma_variance"] > 0
    # Shared linear threshold, fixed by the fully guided reference. At 32 spp
    # one rare, unassisted sky hit can exceed three times the mean wall signal.
    threshold = 3.0 * both["luma_mean"]
    one = dict(one, firefly_pixels=int(np.count_nonzero(delta_one > threshold)))
    both = dict(both, firefly_pixels=int(np.count_nonzero(delta_both > threshold)))
    variance_ratio = one["luma_variance"] / both["luma_variance"]
    mean_error = abs(one["luma_mean"] / both["luma_mean"] - 1)
    assert mean_error < 0.10, ("Window energy changed", one, both)
    assert variance_ratio > 1.25 and one["rel_rms"] > both["rel_rms"], (one, both)
    assert one["firefly_pixels"] > both["firefly_pixels"], (one, both)
    return dict(missing_second_portal=one, both_portals=both, firefly_delta_threshold=threshold,
                compared_pixels=delta_one.size, missing_variance_multiplier=variance_ratio,
                variance_reduction_pct=100 * (1 - 1 / variance_ratio), mean_error_pct=100 * mean_error)


def bench_g16_portal(out: Path) -> dict:
    """Compare zero/one portal on one slit, then incomplete/complete coverage on two slits."""
    import bpy
    import lightkit as lk

    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    dev = lk.device(s)
    assert s.cycles.device == "GPU", dev
    s.render.resolution_x, s.render.resolution_y = 320, 240
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = "OPEN_EXR"
    s.render.image_settings.color_depth = "32"
    s.render.image_settings.color_mode = "RGB"
    s.render.use_compositing = False
    s.render.use_persistent_data = False
    s.cycles.use_adaptive_sampling = False
    s.cycles.use_denoising = False
    s.cycles.samples = 32
    s.cycles.max_bounces = 4
    s.cycles.diffuse_bounces = 3
    s.cycles.glossy_bounces = 1
    s.cycles.sample_clamp_indirect = 0.0

    # Bright blue sky world outside.
    s.world = bpy.data.worlds.new("Sky")
    nt = s.world.node_tree
    bg = nt.nodes["Background"]
    bg.inputs["Color"].default_value = (0.35, 0.58, 1.0, 1.0)
    bg.inputs["Strength"].default_value = 6.0

    # Enclosed dark chamber (6x6x3 m) with ONE narrow 0.45 x 1.2 m window on the +X wall (x=3).
    mat = bpy.data.materials.new("Plaster")
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.45, 0.43, 0.40, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.85

    def slab(name, loc, scale):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
        o = bpy.context.object
        o.name = name
        o.scale = scale
        o.data.materials.append(mat)
        return o

    slab("Floor", (0, 0, -0.1), (6.4, 6.4, 0.2))
    slab("Ceiling", (0, 0, 3.1), (6.4, 6.4, 0.2))
    slab("WallBack", (0, 3.1, 1.5), (6.4, 0.2, 3.2))
    slab("WallFront", (0, -3.1, 1.5), (6.4, 0.2, 3.2))
    left = slab("WallLeft", (-3.1, 0, 1.5), (0.2, 6.4, 3.2))

    def window_wall(name, x):
        # Aperture y in [-0.225, 0.225], z in [0.9, 2.1].
        slab(name + "_S", (x, -1.6125, 1.5), (0.2, 2.775, 3.2))
        slab(name + "_N", (x, 1.6125, 1.5), (0.2, 2.775, 3.2))
        slab(name + "_B", (x, 0.0, 0.45), (0.2, 0.45, 0.9))
        slab(name + "_T", (x, 0.0, 2.55), (0.2, 0.45, 0.9))

    window_wall("WallRight", 3.1)

    cam_d = bpy.data.cameras.new("Cam")
    cam_d.lens = 28
    cam = bpy.data.objects.new("Cam", cam_d)
    s.collection.objects.link(cam)
    cam.location = (0.0, -2.6, 1.4)
    lk.aim(cam, (-1.0, 2.5, 1.3))
    s.camera = cam

    def pair(label):
        images, elapsed = [], []
        for seed in (101, 202):
            s.cycles.seed = seed
            img, dt = render_exr(s, out / f"g16_{label}_{seed}.exr")
            images.append(img[40:200, 40:280])  # Interior walls, no direct view of either opening.
            elapsed.append(dt)
        stats, delta = pair_metrics(*images)
        stats["wall_s"] = sum(elapsed) / len(elapsed)
        return stats, delta

    no, _ = pair("noportal")
    portals.install_portal(s.collection, (2.98, 0, 1.5), (0.45, 1.2), (-1, 0, 0), "Right")
    guided, _ = pair("portal")
    noise_drop_pct = (1 - guided["rel_rms"] / no["rel_rms"]) * 100
    mean_error_pct = abs(guided["mean"] - no["mean"]) / guided["mean"] * 100
    assert noise_drop_pct > 30 and mean_error_pct < 10, (no, guided)

    # Center the camera for equal contributions from both sides. Freeze that view
    # and the two physical openings for both halves of the missing-portal test.
    left.hide_render = True
    window_wall("WallLeft", -3.1)
    lk.aim(cam, (0, 2.5, 1.3))
    missing = pair("two_windows_right_only")
    portals.install_portal(s.collection, (-2.98, 0, 1.5), (0.45, 1.2), (1, 0, 0), "Left")
    covered = pair("two_windows_both")
    return dict(
        device=dev, backend=lk.device_backend(s),
        spp=32,
        no_portal=no,
        with_portal=guided,
        relative_noise_reduction_pct=noise_drop_pct,
        mean_agreement_pct=mean_error_pct,
        two_windows=check_two_windows(missing, covered),
    )


def check_keyframes(scene):
    """Verify actual Blender energy curves after reversing both one-shot inputs."""
    import bpy

    ids = ["Lamp_01", "Lamp_02", "Lamp_03"]
    frames = [1, 7, 13, 19]
    baseline = rhythm.evaluate_array(ids, frames, fps=scene.render.fps, fps_base=scene.render.fps_base)
    fixtures = []
    for lid in ids:
        obj = bpy.data.objects.new(lid, bpy.data.lights.new(lid, "POINT"))
        fixtures.append((lid, obj, None))  # Unlinked probes cannot light the render.
    applied = rhythm.apply_array_keyframes(scene, reversed(fixtures), reversed(frames))
    digest = rhythm.schedule_hash(baseline)
    assert rhythm.schedule_hash(applied) == digest
    for lid, obj, _ in fixtures:
        ad = obj.data.animation_data
        curves = ad.action.layers[0].strips[0].channelbag(ad.action_slot).fcurves
        energy = next(fc for fc in curves if fc.data_path == "energy")
        assert len(energy.keyframe_points) == len(frames)
        for row in baseline[lid]:
            assert math.isclose(energy.evaluate(row["frame"]), row["watts"], rel_tol=1e-6)
    applied[ids[0]][0]["frame"] += 1
    changed = rhythm.schedule_hash(applied)
    assert changed != digest
    return dict(energy_keys=len(ids) * len(frames), schedule_hash=digest, retimed_hash=changed)


def check_fog_patch(image, sigma, distance, start):
    """Compare three simultaneous measurements over the same narrow seam."""
    transmission, naive, safe = map(float, image[61:67, 32:96].mean((0, 1), dtype=np.float64))
    reference = portals.beer_lambert(distance, sigma, start)
    assert math.isclose(transmission, reference, rel_tol=0.05), (transmission, reference)
    naive_factor, safe_factor = naive / transmission, safe / transmission
    # Relative cavity contrast should fade by another factor T. In particular
    # a bright, unoccluded control (AO=1 everywhere) cannot pass this test.
    assert 0.55 < naive_factor < 0.72, naive_factor
    expected = 1 - (1 - naive_factor) * reference
    assert abs(safe_factor - expected) < 0.015, (safe_factor, expected)
    return dict(extinction=sigma, reference_T=reference, measured_T=transmission,
                naive_wall=naive, safe_wall=safe, naive_factor=naive_factor, safe_factor=safe_factor)


def cpu_control():
    """Independent direct-only Lambertian point probe. Does not model Cycles MIS or bounces."""
    # At (0,3,1.5), each window spans the same rectangle in the plane |x|=3.
    # Intersect the near aperture with the projected far aperture through the 20 cm reveal.
    lo, hi, h = 3 - .225, (3 + .225) * 3/3.2, .6 * 3/3.2
    def primitive(y):
        r = math.hypot(3, y)
        return math.atan(h/r) / r
    # Integrate 3*y / (pi*r^4) over both apertures for unit sky and albedo.
    reference = 6/math.pi * (primitive(lo) - primitive(hi))

    def trial(seed):
        rng = np.random.default_rng(seed)
        shape = (160, 240, 16)  # Independent trials, 16 samples per side.
        def guided():
            y = rng.uniform(lo, hi, shape)
            z = rng.uniform(-h, h, shape)
            return (6*h*(hi-lo)/math.pi * y/(9+y*y+z*z)**2).mean(-1)
        right, left = guided(), guided()
        # Without guidance, trace cosine-weighted hemisphere directions to the left slit.
        radius = np.sqrt(rng.random(shape))
        angle = rng.uniform(0, 2*math.pi, shape)
        x = radius*np.cos(angle)
        t = -3 / x
        y = t*np.sqrt(1-radius**2)
        z = t*radius*np.sin(angle)
        unguided = ((x<0) & (lo<=y) & (y<=hi) & (abs(z)<=h)).mean(-1)
        return [np.repeat(a[...,None], 3, axis=-1) for a in (right+unguided, right+left)]

    missing, covered = [pair_metrics(*pair) for pair in zip(trial(101), trial(202))]
    assert math.isclose(covered[0]["mean"], reference, rel_tol=.001)
    assert math.isclose(missing[0]["mean"], reference, rel_tol=.05)
    windows = check_two_windows(missing, covered)
    with np.testing.assert_raises(AssertionError):
        check_two_windows(covered, covered)

    # Exercise the same RGB measurement used on the rendered contact seam.
    t = math.exp(-.12*20)
    safe = portals.fog_ao_analytic(.5, 22, strength=.8, extinction=.12)
    patch = np.broadcast_to([t, .6*t, safe*t], (128,128,3))
    fog = check_fog_patch(patch, .12, 22, 2)
    with np.testing.assert_raises(AssertionError):
        check_fog_patch(patch[:,:,[0,1,1]], .12, 22, 2)
    return dict(direct_reference=reference, two_windows=windows, fog_patch=fog)


def bench_g12_and_g14(out: Path) -> dict:
    """Verify G12 iso-luminant Kelvin in Cycles GPU and G14 fog-attenuated AO shader node."""
    import bpy
    import lightkit as lk
    from mathutils import Vector

    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    dev = lk.device(s)
    assert s.cycles.device == "GPU", dev
    s.render.resolution_x, s.render.resolution_y = 128, 128
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = "OPEN_EXR"
    s.render.image_settings.color_depth = "32"
    s.render.image_settings.color_mode = "RGB"
    s.render.use_compositing = False
    s.cycles.samples = 16
    s.cycles.use_denoising = False
    s.cycles.use_adaptive_sampling = False
    s.cycles.max_bounces = 1
    s.world = bpy.data.worlds.new("Black")
    s.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.0

    # Neutral gray diffuser card facing camera
    bpy.ops.mesh.primitive_plane_add(size=2.0, location=(0, 0, 0))
    card = bpy.context.object
    mat = bpy.data.materials.new("Card")
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.5, 0.5, 0.5, 1.0)
    mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 1.0
    card.data.materials.append(mat)

    cam_d = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cam_d)
    s.collection.objects.link(cam)
    cam.location = (0, 0, 2.0)
    lk.aim(cam, (0, 0, 0))
    s.camera = cam

    ld = bpy.data.lights.new("Fixture", "AREA")
    ld.size = 0.5
    ld.energy = 100.0
    lamp = bpy.data.objects.new("Fixture", ld)
    s.collection.objects.link(lamp)
    lamp.location = (0, 0, 1.5)
    lk.aim(lamp, (0, 0, 0))

    # G12: Render 2200 K vs 6500 K using rhythm.kelvin_to_linear_rgb and verify rendered luminance matches!
    luma_w = np.array(rhythm.LUMA, dtype=np.float64)
    g12_lumas = {}
    for k in (2200, 6500):
        ld.color = rhythm.kelvin_to_linear_rgb(k)
        arr, _ = render_exr(s, out / f"g12_{k}k.exr")
        patch = arr[44:84, 44:84]
        y = float((patch @ luma_w).mean())
        g12_lumas[str(k)] = dict(mean_rgb=patch.mean((0, 1)).tolist(), y=y)
    g12_drift_pct = abs(g12_lumas["2200"]["y"] - g12_lumas["6500"]["y"]) / g12_lumas["6500"]["y"] * 100.0
    assert g12_drift_pct < 0.25, f"Iso-luminant Kelvin drifted {g12_drift_pct}%"

    # G14: Build native SL • Fog-safe AO node group and verify near vs far corner darkening via Emission output!
    ao_group = portals.build_fog_attenuated_ao_group()
    ao_mat = bpy.data.materials.new("AOProbe")
    nt = ao_mat.node_tree
    nt.nodes.clear()
    gnode = nt.nodes.new("ShaderNodeGroup")
    gnode.node_tree = ao_group
    gnode.inputs["AO Distance"].default_value = 0.6
    gnode.inputs["Strength"].default_value = 0.8
    gnode.inputs["Fog Extinction"].default_value = 0.12
    gnode.inputs["Fog Start"].default_value = 2.0
    em = nt.nodes.new("ShaderNodeEmission")
    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(gnode.outputs["Factor"], em.inputs["Color"])
    nt.links.new(em.outputs[0], out_n.inputs["Surface"])

    # Create a 90-degree crease (card + perpendicular wall) to produce real geometric AO at the seam
    bpy.ops.mesh.primitive_plane_add(size=2.0, location=(0, 0.5, 0.5), rotation=(math.pi / 2, 0, 0))
    wall = bpy.context.object
    card.data.materials[0] = ao_mat
    wall.data.materials.append(ao_mat)
    lamp.hide_render = True

    g14_vals = {}
    for label, dist in (("near_1.5m", 1.5), ("far_22m", 22.0)):
        cam.location = (0, -dist * 0.5, dist * 0.866)
        lk.aim(cam, (0, 0.45, 0.05))
        cam_d.lens = 35 * (dist / 1.5)  # Match screen size across distances
        arr, _ = render_exr(s, out / f"g14_{label}.exr")
        g14_vals[label] = float(arr[48:80, 48:80, 0].min())
    assert g14_vals["near_1.5m"] < 0.65 and g14_vals["far_22m"] > 0.90, g14_vals

    # Independent extinction control. RGB carry a unit reference, naive AO and
    # fog-safe AO through the SAME neutral medium. Absorption only isolates the
    # transmitted wall signal from in-scattered light.
    naive = nt.nodes.new("ShaderNodeGroup")
    naive.node_tree = ao_group
    for key in ("AO Distance", "Strength", "Fog Start"):
        naive.inputs[key].default_value = gnode.inputs[key].default_value
    naive.inputs["Fog Extinction"].default_value = 0.0
    rgb = nt.nodes.new("ShaderNodeCombineColor")
    rgb.mode = "RGB"
    rgb.inputs[0].default_value = 1.0
    nt.links.new(naive.outputs["Factor"], rgb.inputs[1])
    nt.links.new(gnode.outputs["Factor"], rgb.inputs[2])
    nt.links.new(rgb.outputs[0], em.inputs["Color"])

    start, distance = 2.0, 22.0
    seam = Vector((0, 0.5, 0))
    ray = Vector((0, 0.5, -math.sqrt(0.75)))
    cam.location = seam - distance * ray
    lk.aim(cam, seam)
    # A camera-normal front face starts the medium at 2 m. Its far face
    # extends beyond both cards so it cannot cut into the contact AO probe.
    bpy.ops.mesh.primitive_cube_add(size=1, location=cam.location + (start + 12) * ray)
    domain = bpy.context.object
    domain.scale = (4, 4, 24)
    domain.rotation_euler = cam.rotation_euler
    medium = bpy.data.materials.new("Beer-Lambert extinction")
    domain.data.materials.append(medium)
    tree = medium.node_tree
    tree.nodes.clear()
    co = tree.nodes.new("ShaderNodeVolumeCoefficients")
    co.inputs["Scatter Coefficients"].default_value = (0, 0, 0)
    tree.links.new(co.outputs[0], tree.nodes.new("ShaderNodeOutputMaterial").inputs["Volume"])
    s.cycles.volume_bounces = 0
    s.cycles.volume_biased = False
    s.cycles.samples = 128
    fog = []
    for sigma in (0.0, 0.04, 0.12):
        co.inputs["Absorption Coefficients"].default_value = (sigma,) * 3
        gnode.inputs["Fog Extinction"].default_value = sigma
        arr, _ = render_exr(s, out / f"g14_extinction_{sigma:.2f}.exr")
        fog.append(check_fog_patch(arr, sigma, distance, start))
    assert fog[0]["safe_factor"] < fog[1]["safe_factor"] < 0.95 < fog[2]["safe_factor"] < 1.0, fog
    assert max(abs(row["naive_factor"] - fog[0]["naive_factor"]) for row in fog) < 0.025, fog
    return dict(g12_kelvin=g12_lumas, g12_luma_drift_pct=g12_drift_pct, g12_keyframes=check_keyframes(s),
                g14_ao_min_factor=g14_vals, g14_extinction=fog)


def main():
    if not __debug__:
        raise RuntimeError("Run the benchmarks with assertions enabled")
    if "--test" in sys.argv:
        print("G14/G16 CPU controls", json.dumps(cpu_control(), indent=2, allow_nan=False))
        return
    out = ROOT / ".work/g12-16"
    out.mkdir(parents=True, exist_ok=True)
    cpu_g12 = rhythm.self_test()
    cpu_g14_16 = portals.self_test()
    metal_g16 = bench_g16_portal(out)
    metal_g12_14 = bench_g12_and_g14(out)
    report = dict(cpu_g12=cpu_g12, cpu_g14_16=cpu_g14_16, metal_g16=metal_g16, metal_g12_14=metal_g12_14)
    (out / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("G12/G14/G16 BENCH OK:")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
