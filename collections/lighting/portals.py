"""G16 interior window portals & Apple Silicon Metal sampling presets + G14 fog-attenuated contact AO.

Grounded in Light-Atlas L038 (pbrt-v4 PortalImageInfiniteLight), L044 (shadow stability),
and L100 (AO vs fog attenuation). Pure Cycles 5.2 Metal native nodes and scene configuration.
"""
from __future__ import annotations

import math
from typing import Sequence

PRESETS = {
    "preview": dict(
        samples=16,
        use_adaptive_sampling=True,
        adaptive_threshold=0.05,
        adaptive_min_samples=4,
        max_bounces=4,
        diffuse_bounces=2,
        glossy_bounces=2,
        volume_bounces=0,
        volume_biased=False,
        use_light_tree=True,
        sample_clamp_indirect=8.0,
    ),
    "hero_surface": dict(
        samples=48,
        use_adaptive_sampling=True,
        adaptive_threshold=0.025,
        adaptive_min_samples=12,
        max_bounces=6,
        diffuse_bounces=3,
        glossy_bounces=3,
        volume_bounces=0,
        volume_biased=False,
        use_light_tree=True,
        sample_clamp_indirect=10.0,
    ),
    "hero_volume": dict(
        samples=32,
        use_adaptive_sampling=True,
        adaptive_threshold=0.035,
        adaptive_min_samples=8,
        max_bounces=4,
        diffuse_bounces=2,
        glossy_bounces=2,
        volume_bounces=0,  # Single-scatter Null Scattering avoids 9x variance spike on g>=0.5
        volume_biased=False,
        use_light_tree=True,
        sample_clamp_indirect=8.0,
    ),
    "interior_portal": dict(
        samples=64,
        use_adaptive_sampling=True,
        adaptive_threshold=0.02,
        adaptive_min_samples=16,
        max_bounces=8,
        diffuse_bounces=4,
        glossy_bounces=3,
        volume_bounces=0,
        volume_biased=False,
        use_light_tree=True,
        sample_clamp_indirect=10.0,
    ),
}


def apply_budget(scene, profile: str = "hero_surface", *, overrides: dict | None = None) -> dict:
    """Apply a reference Metal Cycles sampling preset without altering device selection."""
    if profile not in PRESETS:
        raise ValueError(f"Unknown preset {profile!r}; choose from {sorted(PRESETS)}")
    cfg = dict(PRESETS[profile])
    if overrides:
        cfg.update(overrides)
    c = scene.cycles
    for key, val in cfg.items():
        setattr(c, key, val)
    return cfg


def install_portal(
    collection,
    center: Sequence[float],
    size: tuple[float, float],
    inward_dir: Sequence[float],
    name: str = "Window Portal",
):
    """Create a Cycles Area Portal light guiding world sky sampling through a window opening.

    Warning (G16): once any Portal exists in a Cycles scene, Cycles concentrates world sampling
    through declared portals. Cover every significant sky opening. A missing portal can
    leave a noisy long tail of sky samples even when the mean energy still agrees.
    """
    import bpy
    from mathutils import Vector

    w, h = float(size[0]), float(size[1])
    if w <= 0.0 or h <= 0.0:
        raise ValueError("Portal width and height must be positive")
    direction = Vector(inward_dir)
    if direction.length < 1e-6:
        raise ValueError("inward_dir must be non-zero")
    direction.normalize()

    ld = bpy.data.lights.new(name, "AREA")
    ld.shape = "RECTANGLE"
    ld.size = w
    ld.size_y = h
    ld.cycles.is_portal = True
    obj = bpy.data.objects.new(name, ld)
    collection.objects.link(obj)
    obj.location = Vector(center)
    # Cycles Area lights emit along local -Z, so align -Z with inward_dir.
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    return obj


def build_fog_attenuated_ao_group(name: str = "SL • Fog-safe AO"):
    """Build a Cycles native ShaderNodeGroup that fades contact AO with atmospheric optical depth.

    Prevents distant fogged geometry from keeping harsh dark contact AO rings when atmospheric
    haze has already flattened local contrast (G14). Output factor is 1.0 (unoccluded) .. (1 - Strength).
    """
    import bpy

    tree = bpy.data.node_groups.new(name, "ShaderNodeTree")
    def add_in(label: str, default: float, lo: float = 0.0, hi: float = 1e4):
        s = tree.interface.new_socket(name=label, in_out="INPUT", socket_type="NodeSocketFloat")
        s.default_value = default
        s.min_value = lo
        s.max_value = hi

    add_in("AO Distance", 0.35, 0.001, 50.0)
    add_in("Strength", 0.55, 0.0, 1.0)
    add_in("Fog Extinction", 0.04, 0.0, 5.0)
    add_in("Fog Start", 2.0, 0.0, 1000.0)
    tree.interface.new_socket(name="Factor", in_out="OUTPUT", socket_type="NodeSocketFloat")

    n_in = tree.nodes.new("NodeGroupInput")
    n_in.location = (-720, 0)
    n_out = tree.nodes.new("NodeGroupOutput")
    n_out.location = (640, 0)

    ao = tree.nodes.new("ShaderNodeAmbientOcclusion")
    ao.samples = 8
    ao.only_local = False
    ao.location = (-440, 180)
    tree.links.new(n_in.outputs["AO Distance"], ao.inputs["Distance"])

    cam = tree.nodes.new("ShaderNodeCameraData")
    cam.location = (-440, -140)

    sub = tree.nodes.new("ShaderNodeMath")
    sub.operation = "SUBTRACT"
    sub.location = (-220, -140)
    tree.links.new(cam.outputs["View Distance"], sub.inputs[0])
    tree.links.new(n_in.outputs["Fog Start"], sub.inputs[1])

    pos_d = tree.nodes.new("ShaderNodeMath")
    pos_d.operation = "MAXIMUM"
    pos_d.inputs[1].default_value = 0.0
    pos_d.location = (-20, -140)
    tree.links.new(sub.outputs[0], pos_d.inputs[0])

    tau = tree.nodes.new("ShaderNodeMath")
    tau.operation = "MULTIPLY"
    tau.location = (160, -140)
    tree.links.new(pos_d.outputs[0], tau.inputs[0])
    tree.links.new(n_in.outputs["Fog Extinction"], tau.inputs[1])

    neg_tau = tree.nodes.new("ShaderNodeMath")
    neg_tau.operation = "MULTIPLY"
    neg_tau.inputs[1].default_value = -1.0
    neg_tau.location = (310, -140)
    tree.links.new(tau.outputs[0], neg_tau.inputs[0])

    trans = tree.nodes.new("ShaderNodeMath")
    trans.operation = "EXPONENT"
    trans.location = (450, -140)
    tree.links.new(neg_tau.outputs[0], trans.inputs[0])

    # Effective AO strength = Strength * transmittance(d)
    eff_str = tree.nodes.new("ShaderNodeMath")
    eff_str.operation = "MULTIPLY"
    eff_str.location = (220, 100)
    tree.links.new(n_in.outputs["Strength"], eff_str.inputs[0])
    tree.links.new(trans.outputs[0], eff_str.inputs[1])

    # Factor = 1 - eff_str * (1 - AO)
    inv_ao = tree.nodes.new("ShaderNodeMath")
    inv_ao.operation = "SUBTRACT"
    inv_ao.inputs[0].default_value = 1.0
    inv_ao.location = (-160, 180)
    tree.links.new(ao.outputs["AO"], inv_ao.inputs[1])

    darken = tree.nodes.new("ShaderNodeMath")
    darken.operation = "MULTIPLY"
    darken.location = (400, 140)
    tree.links.new(inv_ao.outputs[0], darken.inputs[0])
    tree.links.new(eff_str.outputs[0], darken.inputs[1])

    factor = tree.nodes.new("ShaderNodeMath")
    factor.operation = "SUBTRACT"
    factor.inputs[0].default_value = 1.0
    factor.location = (520, 140)
    tree.links.new(darken.outputs[0], factor.inputs[1])

    tree.links.new(factor.outputs[0], n_out.inputs["Factor"])
    return tree


def beer_lambert(distance: float, extinction: float, fog_start: float = 0.0) -> float:
    """Unscattered radiance fraction through a uniform medium (metres, inverse metres)."""
    if extinction < 0.0:
        raise ValueError("Extinction must be nonnegative")
    return math.exp(-extinction * max(0.0, distance - fog_start))


def fog_ao_analytic(ao: float, distance: float, *, strength: float = 0.55, extinction: float = 0.04, fog_start: float = 2.0) -> float:
    """Analytic twin of SL • Fog-safe AO for unit testing and parameter tuning."""
    trans = beer_lambert(distance, extinction, fog_start)
    return 1.0 - strength * trans * (1.0 - ao)


def self_test() -> dict:
    """Fast CPU unit check for G14 fog-safe AO attenuation and G16 preset integrity."""
    if not __debug__:
        raise RuntimeError("Run the portal checks with assertions enabled")
    near = fog_ao_analytic(0.2, 1.5, strength=0.6, extinction=0.08, fog_start=2.0)
    mid = fog_ao_analytic(0.2, 12.0, strength=0.6, extinction=0.08, fog_start=2.0)
    far = fog_ao_analytic(0.2, 42.0, strength=0.6, extinction=0.08, fog_start=2.0)
    # Near keeps full contact darkening (1 - 0.6*0.8 = 0.52); far relaxes smoothly toward 1.0.
    assert abs(near - 0.52) < 1e-12
    assert near < mid < far < 1.0 and far > 0.97
    # Unit-radiance wall, no in-scattering. Naive AO keeps eating 48% of the
    # attenuated signal. With the shader fade, relative loss is 0.48 * T.
    transmission = beer_lambert(42.0, 0.08, 2.0)
    assert math.isclose(transmission, math.exp(-3.2), rel_tol=1e-12)
    assert math.isclose(mid, 1 - 0.48 * math.exp(-0.8), rel_tol=1e-12)
    naive_wall = transmission * near
    safe_wall = transmission * far
    assert naive_wall < 0.53 * transmission < 0.98 * transmission < safe_wall < transmission
    assert math.isclose(transmission - safe_wall, 0.48 * transmission**2, rel_tol=1e-12)
    assert fog_ao_analytic(0.2, 202.0, strength=0.6, extinction=0.08) > 0.9999999
    assert all(p["use_light_tree"] and not p["volume_biased"] for p in PRESETS.values())
    return dict(near_ao_factor=near, mid_ao_factor=mid, far_ao_factor=far, presets=len(PRESETS),
                far_transmission=transmission, naive_wall=naive_wall, safe_wall=safe_wall)


if __name__ == "__main__":
    print("G14/G16 portals self_test OK:", self_test())
