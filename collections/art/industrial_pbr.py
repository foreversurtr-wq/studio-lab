"""Multi-scale Nyquist-safe procedural industrial PBR finishes and laser-etched nameplate maps.

Designed for native Cycles 5.2+ (Apple Silicon Metal / GPU / CPU, zero OSL).
Every procedural finish couples four band-limited spatial scales in Object metres:
1. Macro tonal & oil-handling mottling (8–25 mm)
2. Meso tooling / glass-bead blast / lathe / bandsaw kerf (0.4–2.0 mm)
3. Sparse directional hairline scratches (5–8% coverage, gated)
4. Cross-object contact crevices (`AmbientOcclusion.only_local = False`, `samples = 2`)
   plus organically broken chamfer burnishing (`Pointiness` strictly guarded on cylinders).

CPU inspection, Nyquist validation, and deterministic NumPy brushed/laser-etched
nameplate map synthesis run without Blender or Pillow.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import math
import numpy as np

MM = 0.001


@dataclass(frozen=True)
class IndustrialPreset:
    key: str
    label: str
    base_rgb: tuple[float, float, float]
    metallic: float
    roughness_range: tuple[float, float]
    macro_scale_m: float
    meso_scale_m: float
    bump_microns: float
    bump_strength: float
    ao_distance_mm: float
    ao_samples: int = 2
    ao_only_local: bool = False
    anisotropic: float = 0.0
    pointiness_lo: float | None = None
    pointiness_hi: float | None = None
    surface_kind: str = "anodized"


INDUSTRIAL_PRESETS: dict[str, IndustrialPreset] = {
    "anodized_graphite": IndustrialPreset(
        key="anodized_graphite",
        label="6061 • Type-III dark graphite anodize",
        base_rgb=(0.072, 0.078, 0.089),
        metallic=0.86,
        roughness_range=(0.26, 0.43),
        macro_scale_m=46.0,
        meso_scale_m=2250.0,
        bump_microns=92.0,
        bump_strength=0.20,
        ao_distance_mm=6.0,
        pointiness_lo=0.514,
        pointiness_hi=0.605,
        surface_kind="anodized",
    ),
    "anodized_titanium": IndustrialPreset(
        key="anodized_titanium",
        label="6061 • champagne titanium anodize",
        base_rgb=(0.42, 0.33, 0.232),
        metallic=0.88,
        roughness_range=(0.24, 0.41),
        macro_scale_m=46.0,
        meso_scale_m=2250.0,
        bump_microns=92.0,
        bump_strength=0.20,
        ao_distance_mm=6.0,
        pointiness_lo=0.514,
        pointiness_hi=0.605,
        surface_kind="anodized",
    ),
    "cutaway_billet": IndustrialPreset(
        key="cutaway_billet",
        label="Cutaway • bandsaw / CNC billet aluminum",
        base_rgb=(0.29, 0.31, 0.34),
        metallic=0.92,
        roughness_range=(0.23, 0.46),
        macro_scale_m=145.0,
        meso_scale_m=1280.0,
        bump_microns=138.0,
        bump_strength=0.34,
        ao_distance_mm=4.5,
        anisotropic=0.40,
        surface_kind="cutaway",
    ),
    "black_oxide_cam": IndustrialPreset(
        key="black_oxide_cam",
        label="O1 • oiled CNC face-milled black oxide",
        base_rgb=(0.028, 0.034, 0.045),
        metallic=0.90,
        roughness_range=(0.18, 0.41),
        macro_scale_m=58.0,
        meso_scale_m=1850.0,
        bump_microns=110.0,
        bump_strength=0.30,
        ao_distance_mm=4.5,
        anisotropic=0.40,
        pointiness_lo=0.538,
        pointiness_hi=0.640,
        surface_kind="cam_oxide",
    ),
    "brushed_stainless_304": IndustrialPreset(
        key="brushed_stainless_304",
        label="304 • straight brushed stainless",
        base_rgb=(0.67, 0.69, 0.72),
        metallic=1.0,
        roughness_range=(0.14, 0.34),
        macro_scale_m=52.0,
        meso_scale_m=1750.0,
        bump_microns=85.0,
        bump_strength=0.25,
        ao_distance_mm=4.2,
        anisotropic=0.70,
        surface_kind="brushed",
    ),
    "hard_chrome_ground": IndustrialPreset(
        key="hard_chrome_ground",
        label="4140 • centerless-ground hard chrome",
        base_rgb=(0.80, 0.83, 0.86),
        metallic=1.0,
        roughness_range=(0.10, 0.25),
        macro_scale_m=64.0,
        meso_scale_m=2350.0,
        bump_microns=72.0,
        bump_strength=0.23,
        ao_distance_mm=4.5,
        anisotropic=0.54,
        surface_kind="chrome_ground",
    ),
    "turned_bronze": IndustrialPreset(
        key="turned_bronze",
        label="C93200 • lathe-turned bearing bronze",
        base_rgb=(0.71, 0.46, 0.205),
        metallic=1.0,
        roughness_range=(0.14, 0.32),
        macro_scale_m=65.0,
        meso_scale_m=1900.0,
        bump_microns=95.0,
        bump_strength=0.28,
        ao_distance_mm=4.5,
        anisotropic=0.50,
        surface_kind="bronze",
    ),
    "matte_hardcoat": IndustrialPreset(
        key="matte_hardcoat",
        label="6061 • fine bead-blasted hardcoat",
        base_rgb=(0.025, 0.029, 0.036),
        metallic=0.82,
        roughness_range=(0.33, 0.50),
        macro_scale_m=58.0,
        meso_scale_m=2400.0,
        bump_microns=102.0,
        bump_strength=0.23,
        ao_distance_mm=5.0,
        pointiness_lo=0.528,
        pointiness_hi=0.620,
        surface_kind="hardcoat",
    ),
    "satin_crimson_anodize": IndustrialPreset(
        key="satin_crimson_anodize",
        label="6061 • Type-II satin crimson anodize",
        base_rgb=(0.50, 0.044, 0.032),
        metallic=0.86,
        roughness_range=(0.18, 0.34),
        macro_scale_m=68.0,
        meso_scale_m=1650.0,
        bump_microns=82.0,
        bump_strength=0.24,
        ao_distance_mm=4.2,
        anisotropic=0.42,
        pointiness_lo=0.525,
        pointiness_hi=0.620,
        surface_kind="crimson",
    ),
    "obsidian_slate_bench": IndustrialPreset(
        key="obsidian_slate_bench",
        label="Studio • dark obsidian brushed slate bench",
        base_rgb=(0.0055, 0.0072, 0.0110),
        metallic=0.06,
        roughness_range=(0.36, 0.54),
        macro_scale_m=4.2,
        meso_scale_m=680.0,
        bump_microns=72.0,
        bump_strength=0.13,
        ao_distance_mm=0.0,
        surface_kind="stage",
    ),
}


def surface_nyquist_check(
    preset: IndustrialPreset,
    *,
    hero_mm_per_px: float = 0.083,
    macro_mm_per_px: float = 0.026,
    min_hero_px: float = 3.0,
    min_effective_bump_um: float = 8.0,
) -> dict[str, float | bool]:
    """Check whether procedural meso feature size stays above Nyquist and OIDN erasure floor.

    A naive sub-pixel shader (e.g. scale=15500 m^-1, bump=40 um x 0.08 = 3.2 um)
    yields <1 px at hero framing and gets blurred smooth by OIDN.
    """
    wavelength_mm = 1000.0 / preset.meso_scale_m
    hero_px = wavelength_mm / hero_mm_per_px
    macro_px = wavelength_mm / macro_mm_per_px
    effective_bump_um = preset.bump_microns * preset.bump_strength
    rough_span = preset.roughness_range[1] - preset.roughness_range[0]
    ok = (
        hero_px >= min_hero_px
        and effective_bump_um >= min_effective_bump_um
        and rough_span >= 0.14
        and not preset.ao_only_local
        and preset.ao_samples <= 4
    )
    return {
        "wavelength_mm": round(wavelength_mm, 4),
        "hero_px": round(hero_px, 3),
        "macro_px": round(macro_px, 3),
        "effective_bump_um": round(effective_bump_um, 3),
        "roughness_span": round(rough_span, 3),
        "passed": bool(ok),
    }


def _box_blur_1d(arr: np.ndarray, radius: int, axis: int) -> np.ndarray:
    if radius <= 0:
        return arr
    k = 2 * radius + 1
    pad_spec = [(0, 0)] * arr.ndim
    pad_spec[axis] = (radius, radius)
    padded = np.pad(arr, pad_spec, mode="edge")
    cs = np.cumsum(padded, axis=axis, dtype=np.float64)
    sl_hi = [slice(None)] * arr.ndim
    sl_lo = [slice(None)] * arr.ndim
    sl_hi[axis] = slice(k, None)
    sl_lo[axis] = slice(0, -k)
    zeros_shape = list(padded.shape)
    zeros_shape[axis] = 1
    cs0 = np.concatenate([np.zeros(zeros_shape, dtype=np.float64), cs], axis=axis)
    return ((cs0[tuple(sl_hi)] - cs0[tuple(sl_lo)]) / float(k)).astype(np.float32)


def _bilinear_resize(src: np.ndarray, out_h: int, out_w: int) -> np.ndarray:
    in_h, in_w = src.shape
    ys = np.linspace(0.0, in_h - 1, out_h, dtype=np.float32)
    xs = np.linspace(0.0, in_w - 1, out_w, dtype=np.float32)
    y0 = np.floor(ys).astype(np.int32)
    x0 = np.floor(xs).astype(np.int32)
    y1 = np.minimum(y0 + 1, in_h - 1)
    x1 = np.minimum(x0 + 1, in_w - 1)
    wy = (ys - y0)[:, None]
    wx = (xs - x0)[None, :]
    top = src[y0[:, None], x0[None, :]] * (1.0 - wx) + src[y0[:, None], x1[None, :]] * wx
    bot = src[y1[:, None], x0[None, :]] * (1.0 - wx) + src[y1[:, None], x1[None, :]] * wx
    return (top * (1.0 - wy) + bot * wy).astype(np.float32)


def synthesize_brushed_laser_maps(
    mask: np.ndarray,
    *,
    seed: int = 260904,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Synthesize deterministic brushed-anodized + fiber-laser oxide PBR maps in pure NumPy.

    Parameters
    ----------
    mask : 2D float32/uint8 array (H, W)
        Laser-etched artwork mask in [0, 1] (or [0, 255] uint8).

    Returns
    -------
    albedo_rgb : uint8 (H, W, 3) sRGB
        Brushed dark-anodized substrate + frosted silver-oxide laser glyphs + thermal rim.
    metal_rough_rgb : uint8 (H, W, 3) Non-Color
        R = Metallic, G = Roughness, B = 0.
    height_l : uint8 (H, W) Non-Color
        Horizontal brushed micro-grooves + micro-beveled recessed laser etch + oxide grit.
    """
    m = np.asarray(mask, dtype=np.float32)
    if m.ndim != 2 or min(m.shape) < 16:
        raise ValueError("mask must be a 2D array with shape >= (16, 16)")
    if m.max() > 1.0:
        m = m / 255.0
    m = np.clip(m, 0.0, 1.0)
    h_px, w_px = m.shape
    rng = np.random.default_rng(seed)

    # Approximate Gaussian blur via two separable box passes for thermal halo & recess bevel.
    m_soft = _box_blur_1d(_box_blur_1d(m, 1, axis=0), 1, axis=1)
    m_soft = _box_blur_1d(_box_blur_1d(m_soft, 1, axis=0), 1, axis=1)
    heat_halo = np.clip(m_soft * 1.65 - m, 0.0, 1.0)

    def smooth_field(rows: int, cols: int) -> np.ndarray:
        raw = rng.standard_normal((max(2, rows), max(2, cols))).astype(np.float32)
        up = _bilinear_resize(raw, h_px, w_px)
        return (up - up.mean()) / (up.std() + 1e-6)

    brush_long = smooth_field(max(8, h_px // 2), max(4, w_px // 100))
    brush_fine = smooth_field(h_px, max(8, w_px // 22))
    brush = 0.55 * brush_long + 0.45 * brush_fine
    macro_bath = smooth_field(max(4, h_px // 36), max(8, w_px // 42))

    raw_grain = rng.standard_normal((h_px, w_px)).astype(np.float32)
    anodic_grain = _box_blur_1d(_box_blur_1d(raw_grain, 1, axis=0), 1, axis=1) * 0.22

    yy = np.arange(h_px, dtype=np.float32)[:, None]
    laser_raster = np.sin(yy * (2.0 * math.pi / 2.6)) * 0.5
    oxide_speckle = rng.standard_normal((h_px, w_px)).astype(np.float32)
    oxide_tex = 0.55 * oxide_speckle + 0.45 * laser_raster

    uu = np.linspace(-1.0, 1.0, w_px, dtype=np.float32)[None, :]
    vv = np.linspace(-1.0, 1.0, h_px, dtype=np.float32)[:, None]
    edge_band = np.clip((np.maximum(np.abs(uu) * 0.99, np.abs(vv) * 0.96) - 0.91) / 0.08, 0.0, 1.0)

    base_r = 35.0 + 4.8 * brush + 3.5 * macro_bath + 10.0 * anodic_grain + 16.0 * edge_band - 7.5 * heat_halo
    base_g = 39.5 + 5.2 * brush + 3.8 * macro_bath + 10.5 * anodic_grain + 17.0 * edge_band - 8.0 * heat_halo
    base_b = 46.0 + 5.8 * brush + 4.2 * macro_bath + 11.5 * anodic_grain + 18.0 * edge_band - 8.5 * heat_halo
    etch_r = 204.0 + 9.5 * oxide_tex + 4.0 * brush_long
    etch_g = 207.0 + 9.5 * oxide_tex + 4.0 * brush_long
    etch_b = 209.0 + 9.5 * oxide_tex + 4.0 * brush_long
    albedo = np.stack([
        base_r * (1.0 - m) + etch_r * m,
        base_g * (1.0 - m) + etch_g * m,
        base_b * (1.0 - m) + etch_b * m,
    ], axis=-1)
    albedo_rgb = np.clip(np.rint(albedo), 0, 255).astype(np.uint8)

    metal_sub = 0.83 + 0.045 * brush + 0.05 * edge_band
    metal_etch = 0.38 + 0.05 * oxide_tex
    metal = np.clip(metal_sub * (1.0 - m) + metal_etch * m, 0.0, 1.0)

    rough_sub = 0.32 + 0.055 * (-brush) + 0.032 * macro_bath + 0.065 * anodic_grain - 0.07 * edge_band
    rough_etch = 0.54 + 0.045 * oxide_tex
    rough = np.clip(rough_sub * (1.0 - m) + rough_etch * m, 0.08, 0.92)
    metal_rough_rgb = np.stack([
        np.clip(np.rint(metal * 255.0), 0, 255),
        np.clip(np.rint(rough * 255.0), 0, 255),
        np.zeros_like(metal),
    ], axis=-1).astype(np.uint8)

    m_bevel = 0.65 * m + 0.35 * m_soft
    height_sub = 0.78 + 0.048 * brush + 0.065 * anodic_grain
    height_etch = 0.34 + 0.042 * oxide_tex
    height_l = np.clip(np.rint(np.clip(height_sub * (1.0 - m_bevel) + height_etch * m_bevel, 0.0, 1.0) * 255.0),
                       0, 255).astype(np.uint8)
    return albedo_rgb, metal_rough_rgb, height_l


def _socket(node, name: str):
    port = node.inputs.get(name)
    if port is None and name == "Anisotropic":
        port = node.inputs.get("Anisotropic IOR Level")
    if port is None:
        raise KeyError(f"{node.bl_idname} has no input {name}")
    return port


class IndustrialSurface:
    """Native Cycles procedural builder with multi-scale roughness, scratches, Voronoi & chained bump."""

    def __init__(self, name: str, rgb: tuple[float, float, float], metal: float, rough: float,
                 *, aniso: float = 0.0, rotation: float = 0.0):
        import bpy
        m = self.mat = bpy.data.materials.new(name)
        m.use_nodes = True
        m.diffuse_color = (*rgb, 1.0)
        m.metallic, m.roughness = metal, rough
        self.tree = m.node_tree
        self.tree.nodes.clear()
        self.rgb = rgb
        self.co = None
        self._normal = None
        self.bs = self.principled(name, rgb, metal, rough)
        if aniso:
            self.set("Anisotropic", aniso)
            self.set("Anisotropic Rotation", rotation)

    def node(self, kind: str, label: str):
        n = self.tree.nodes.new("ShaderNode" + kind)
        n.name = n.label = label
        n.width = 185
        return n

    def plug(self, port, val):
        import bpy
        if isinstance(val, bpy.types.NodeSocket):
            self.tree.links.new(val, port)
        else:
            port.default_value = val

    def principled(self, label: str, rgb, metal: float, rough: float):
        bs = self.node("BsdfPrincipled", label)
        bs.width = 245
        for name, val in (("Base Color", (*rgb, 1.0)), ("Metallic", metal), ("Roughness", rough)):
            self.plug(_socket(bs, name), val)
        return bs

    def set(self, name: str, val):
        self.plug(_socket(self.bs, name), val)

    def math(self, op: str, a, b=None, label=None, clamp: bool = False):
        n = self.node("Math", label or op.title())
        n.operation, n.use_clamp = op, clamp
        self.plug(n.inputs[0], a)
        if b is not None:
            self.plug(n.inputs[1], b)
        return n.outputs[0]

    def remap(self, x, a: float, b: float, low: float, high: float, label: str):
        n = self.node("MapRange", label)
        n.clamp = True
        for i, v in enumerate((x, a, b, low, high)):
            self.plug(n.inputs[i], v)
        return n.outputs.get("Result")

    def mix(self, a, b, f, label: str, op: str = "MIX"):
        n = self.node("MixRGB", label)
        n.blend_type = op
        for i, v in enumerate((f, a, b)):
            self.plug(n.inputs[i], v)
        return n.outputs[0]

    def object_space(self):
        if self.co is None:
            self.co = self.node("TexCoord", "Local metres").outputs.get("Object")
        return self.co

    def noise(self, label: str, scale: float, *, stretch=None, detail: float = 6.0,
              roughness: float = 0.62, angle: float = 0.0):
        n = self.node("TexNoise", label)
        n.noise_dimensions = "3D"
        vec = self.object_space()
        if angle:
            rot = self.node("VectorRotate", f"{label} • angle")
            rot.rotation_type = "Z_AXIS"
            self.plug(_socket(rot, "Vector"), vec)
            self.plug(_socket(rot, "Angle"), math.radians(angle))
            vec = rot.outputs.get("Vector")
        if stretch:
            axis = self.node("VectorMath", f"{label} • stretch")
            axis.operation = "MULTIPLY"
            self.plug(axis.inputs[0], vec)
            self.plug(axis.inputs[1], stretch)
            vec = axis.outputs[0]
        self.plug(_socket(n, "Vector"), vec)
        self.plug(_socket(n, "Scale"), scale)
        self.plug(_socket(n, "Detail"), detail)
        self.plug(_socket(n, "Roughness"), roughness)
        return n.outputs.get("Fac")

    def voronoi(self, label: str, scale: float, *, randomness: float = 0.95):
        n = self.node("TexVoronoi", label)
        n.voronoi_dimensions = "3D"
        n.feature = "F1"
        self.plug(_socket(n, "Vector"), self.object_space())
        self.plug(_socket(n, "Scale"), scale)
        self.plug(_socket(n, "Randomness"), randomness)
        return n.outputs.get("Distance")

    def tangent(self, direction=None):
        if direction is None:
            n = self.node("Tangent", "Radial axis Z")
            n.direction_type, n.axis = "RADIAL", "Z"
        else:
            n = self.node("VectorTransform", "Local tangent")
            n.vector_type, n.convert_from, n.convert_to = "VECTOR", "OBJECT", "WORLD"
            self.plug(n.inputs[0], direction)
        self.set("Tangent", n.outputs[0])

    def chain_bump(self, height, microns: float, strength: float, label: str):
        n = self.node("Bump", label)
        self.plug(_socket(n, "Distance"), microns * 1e-6)
        self.plug(_socket(n, "Strength"), strength)
        self.plug(_socket(n, "Height"), height)
        if self._normal is not None:
            self.plug(_socket(n, "Normal"), self._normal)
        self._normal = n.outputs.get("Normal")
        self.set("Normal", self._normal)
        return self._normal

    def ao_mask(self, distance_mm: float, *, samples: int = 2, only_local: bool = False,
                label: str = "Contact AO"):
        ao = self.node("AmbientOcclusion", label)
        ao.samples = samples
        ao.only_local = only_local
        self.plug(_socket(ao, "Distance"), distance_mm * MM)
        return ao.outputs.get("AO")

    def micro_scratches(self, label: str = "Handling scratches", scale: float = 265.0,
                        angles: tuple[float, float] = (17.0, -58.0)):
        acc = None
        for idx, ang in enumerate(angles):
            streak = self.noise(f"{label} {idx + 1}", scale * (1.0 + 0.17 * idx),
                                stretch=(0.032, 1.0, 0.36), detail=6.5, roughness=0.72, angle=ang)
            mask = self.remap(streak, 0.78, 0.89, 0.0, 1.0, f"{label} mask {idx + 1}")
            acc = mask if acc is None else self.math("MAXIMUM", acc, mask, f"{label} union")
        gate = self.remap(self.noise(f"{label} gate", 72.0, detail=3.0, roughness=0.55),
                          0.34, 0.68, 0.12, 1.0, f"{label} fade")
        return self.math("MULTIPLY", acc, gate, f"{label} final")

    def tool_bands(self, pitch_mm: float, *, swirl: bool = False, chatter_scale: float = 1850.0):
        xy = self.node("SeparateXYZ", "Tool plane")
        self.plug(xy.inputs[0], self.object_space())
        x, y = xy.outputs.get("X"), xy.outputs.get("Y")
        radius = self.math("SQRT", self.math("ADD", self.math("MULTIPLY", x, x),
                                             self.math("MULTIPLY", y, y)), label="Tool radius")
        phase = self.math("MULTIPLY", radius, math.tau / (pitch_mm * MM), f"Feed {pitch_mm:g} mm")
        if swirl:
            phase = self.math("ADD", phase, self.math("ARCTAN2", y, x, "Fly-cutter spiral"))
        chatter = self.noise("Feed chatter", chatter_scale, detail=5.0, roughness=0.62)
        wave = self.math("SINE", self.math("ADD", phase, self.math("MULTIPLY", chatter, 1.2)))
        return self.remap(wave, -1.0, 1.0, 0.0, 1.0, "Machined bands")

    def finish(self, *, fade: bool = False):
        out = self.node("OutputMaterial", "Cycles surface")
        shader = self.bs.outputs.get("BSDF")
        if fade:
            clear = self.node("BsdfTransparent", "Clear sightline")
            mix = self.node("MixShader", "Section opacity")
            for i, value in enumerate((1.0, clear.outputs.get("BSDF"), shader)):
                self.plug(mix.inputs[i], value)
            shader = mix.outputs[0]
        self.plug(_socket(out, "Surface"), shader)
        depths = {}

        def visit(n, d):
            if depths.get(n, -1) >= d:
                return
            depths[n] = d
            for inp in n.inputs:
                for link in inp.links:
                    visit(link.from_node, d + 1)

        visit(out, 0)
        y = defaultdict(float)
        for n, d in depths.items():
            n.location = (500 - 300 * d, y[d])
            y[d] -= 340.0
        return self.mat


def build_industrial_material(preset_key: str, *, name: str | None = None,
                              chamfer_attr: str | None = None,
                              axis: str = "X", fade: bool = False):
    """Build any of the 10 calibrated multi-scale industrial PBR shaders in Blender Cycles."""
    p = INDUSTRIAL_PRESETS[preset_key]
    r_lo, r_hi = p.roughness_range
    r_mid = 0.5 * (r_lo + r_hi)
    s = IndustrialSurface(name or p.label, p.base_rgb, p.metallic, r_mid,
                          aniso=p.anisotropic, rotation=0.25 if p.anisotropic else 0.0)
    macro = s.mix(s.noise("Macro broad", p.macro_scale_m, detail=6.0, roughness=0.64),
                  s.noise("Macro mid", p.macro_scale_m * 2.8, detail=5.0, roughness=0.58), 0.42, "Macro mottling")
    opened = s.ao_mask(p.ao_distance_mm, samples=p.ao_samples, only_local=p.ao_only_local) if p.ao_distance_mm > 0 else None

    if p.surface_kind in ("anodized", "hardcoat"):
        pits = s.voronoi("Bead pits", p.meso_scale_m)
        grain = s.noise("Bead body", p.meso_scale_m * 0.70, detail=7.0, roughness=0.66)
        primary = s.mix(grain, pits, 0.45, "Bead blast")
        scratches = s.micro_scratches("Handling scratches") if p.surface_kind == "anodized" else None
        point = s.node("NewGeometry", "Convexity").outputs.get("Pointiness")
        edge = s.remap(point, p.pointiness_lo, p.pointiness_hi, 0.0, 1.0, "Convex edges")
        if chamfer_attr:
            attr = s.node("Attribute", "Manufactured chamfers")
            attr.attribute_name = chamfer_attr
            edge = s.math("MAXIMUM", edge, attr.outputs.get("Fac"), "Exposed edges")
        wear = s.math("MULTIPLY", edge, s.remap(s.noise("Wear breakup", 155.0, detail=5.0),
                                                0.28, 0.74, 0.35, 1.0, "Organic wear"))
        if opened is not None:
            wear = s.math("MULTIPLY", wear, opened, "Protect recesses")
        r_var = s.math("ADD", s.remap(macro, 0.22, 0.78, r_lo, r_hi, "Macro rough"),
                       s.remap(primary, 0.22, 0.78, -0.05, 0.055, "Blast rough"), clamp=True)
        if opened is not None:
            r_var = s.math("ADD", r_var, s.remap(opened, 0.0, 1.0, 0.14, 0.0, "Crevice rough"), clamp=True)
        if scratches is not None:
            r_var = s.math("SUBTRACT", r_var, s.math("MULTIPLY", scratches, 0.10), clamp=True)
        s.set("Roughness", s.mix(r_var, (0.18, 0.18, 0.18, 1.0), wear, "Edge burnish"))
        s.set("Metallic", s.remap(wear, 0.0, 1.0, p.metallic, min(0.96, p.metallic + 0.10), "Bare alloy edge"))
        tone = s.remap(macro, 0.24, 0.76, 0.86, 1.15, "Macro tone")
        if opened is not None:
            tone = s.math("MULTIPLY", tone, s.remap(opened, 0.0, 1.0, 0.42, 1.0, "Cavity AO"))
        tone = s.math("MULTIPLY", tone, s.remap(wear, 0.0, 1.0, 1.0, 1.38, "Edge lift"))
        s.set("Base Color", s.mix((*p.base_rgb, 1.0), tone, 1.0, "Anodic layer", "MULTIPLY"))
        s.chain_bump(primary, p.bump_microns, p.bump_strength, f"Bead blast • {p.bump_microns:g} µm")
        if scratches is not None:
            s.chain_bump(scratches, 48.0, 0.18, "Micro-scratches • 48 µm")
    elif p.surface_kind == "cutaway":
        s.tangent((1.0, 1.0, 0.0))
        kerf = s.mix(s.noise("Bandsaw kerf", p.meso_scale_m, stretch=(0.024, 1.0, 0.42), detail=6.5, angle=36.0),
                     s.noise("Return chatter", p.meso_scale_m * 1.68, stretch=(0.045, 1.0, 0.50), detail=5.5, angle=-42.0),
                     0.26, "Cross kerf")
        stepover = s.noise("Stepover bands", p.macro_scale_m, stretch=(0.14, 1.0, 0.24), detail=4.5, angle=36.0)
        tone = s.remap(stepover, 0.22, 0.78, 0.84, 1.12, "Billet tone")
        if opened is not None:
            tone = s.math("MULTIPLY", tone, s.remap(opened, 0.0, 1.0, 0.48, 1.0, "Section AO"))
        s.set("Base Color", s.mix((*p.base_rgb, 1.0), tone, 1.0, "Raw billet", "MULTIPLY"))
        s.set("Roughness", s.remap(kerf, 0.20, 0.80, r_lo, r_hi, "Saw kerf rough"))
        s.chain_bump(kerf, p.bump_microns, p.bump_strength, f"Bandsaw kerf • {p.bump_microns:g} µm")
        s.chain_bump(stepover, 58.0, 0.15, "Stepover wave • 58 µm")
    elif p.surface_kind in ("cam_oxide", "bronze", "crimson"):
        s.tangent()
        swirl = p.surface_kind == "cam_oxide"
        pitch = 0.54 if swirl else (0.32 if p.surface_kind == "bronze" else 0.35)
        bands = s.tool_bands(pitch, swirl=swirl, chatter_scale=p.meso_scale_m)
        grain = s.mix(bands, s.noise("Tool chatter", p.meso_scale_m, detail=6.0), 0.38, "Machined finish")
        s.set("Roughness", s.remap(grain, 0.16, 0.84, r_lo, r_hi, "Machined rough"))
        tone = s.remap(macro, 0.24, 0.76, 0.84, 1.18, "Bath/oil tone")
        if opened is not None:
            tone = s.math("MULTIPLY", tone, s.remap(opened, 0.0, 1.0, 0.45, 1.0, "Crevice AO"))
        if p.surface_kind == "cam_oxide":
            s.set("Coat Weight", s.remap(macro, 0.25, 0.75, 0.02, 0.09, "Oil film"))
            s.set("Coat Roughness", s.remap(macro, 0.25, 0.75, 0.26, 0.42, "Oil rough"))
            point = s.node("NewGeometry", "Slot rim").outputs.get("Pointiness")
            rim = s.remap(point, p.pointiness_lo, p.pointiness_hi, 0.0, 0.32, "Strict bare rim")
            base_col = s.mix((*p.base_rgb, 1.0), (0.20, 0.22, 0.26, 1.0), rim, "Worn steel rim")
            s.set("Base Color", s.mix(base_col, tone, 1.0, "Black oxide", "MULTIPLY"))
        else:
            s.set("Base Color", s.mix((*p.base_rgb, 1.0), tone, 1.0, "Machined alloy", "MULTIPLY"))
        s.chain_bump(grain, p.bump_microns, p.bump_strength, f"Machined • {p.bump_microns:g} µm")
    elif p.surface_kind in ("brushed", "chrome_ground"):
        along_x = axis.upper() == "X"
        s.tangent((1.0, 0.003, 0.0) if along_x else (0.003, 0.0, 1.0))
        stretch = (0.020, 1.0, 0.75) if along_x else (0.75, 1.0, 0.020)
        grooves = s.mix(s.noise("Linear grain", p.meso_scale_m, stretch=stretch, detail=6.5),
                        s.noise("Cross hone", p.meso_scale_m * 0.65, detail=5.0), 0.25, "Brushed/ground")
        s.set("Roughness", s.remap(grooves, 0.22, 0.78, r_lo, r_hi, "Directional sheen"))
        tone = s.remap(macro, 0.25, 0.75, 0.90, 1.06, "Alloy tone")
        if opened is not None:
            tone = s.math("MULTIPLY", tone, s.remap(opened, 0.0, 1.0, 0.55, 1.0, "Recess AO"))
        s.set("Base Color", s.mix((*p.base_rgb, 1.0), tone, 1.0, "Alloy albedo", "MULTIPLY"))
        s.chain_bump(grooves, p.bump_microns, p.bump_strength, f"Directional • {p.bump_microns:g} µm")
    else:
        # Architectural obsidian-slate workbench fading smoothly into matte cyclorama backdrop.
        xyz = s.node("SeparateXYZ", "Stage coordinates")
        s.plug(xyz.inputs[0], s.object_space())
        depth = xyz.outputs.get("Y")
        bench = s.noise("Bench brush", p.meso_scale_m, stretch=(0.14, 1.0, 0.50), detail=6.5)
        wall = s.noise("Wall brush", p.meso_scale_m * 1.06, stretch=(1.0, 0.10, 0.03), detail=5.5)
        is_wall = s.remap(depth, 0.10, 0.28, 0.0, 1.0, "Floor to wall")
        surf = s.mix(bench, wall, is_wall, "Stage grain")
        s.set("Base Color", s.mix((*p.base_rgb, 1.0), s.remap(macro, 0.22, 0.78, 0.80, 1.22, "Slate wash"),
                                  1.0, "Workbench slate", "MULTIPLY"))
        s.set("Metallic", s.remap(depth, 0.12, 0.28, p.metallic, 0.01, "Bench metallic"))
        s.set("Specular IOR Level", s.remap(depth, 0.12, 0.28, 0.13, 0.04, "Bench specular"))
        s.set("Roughness", s.mix(s.remap(surf, 0.22, 0.78, r_lo, r_hi, "Bench rough"),
                                 (0.64, 0.64, 0.64, 1.0), is_wall, "Matte backdrop"))
        s.chain_bump(surf, p.bump_microns, p.bump_strength, f"Workbench • {p.bump_microns:g} µm")

    return s.finish(fade=fade)


def apply_raking_studio_profile(scene, *, adaptive_threshold: float = 0.0095) -> dict[str, object]:
    """Configure OIDN normal-guided denoising and dark-anodize-safe adaptive sampling in Cycles."""
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = adaptive_threshold
    if hasattr(scene.cycles, "denoising_input_passes"):
        scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    if hasattr(scene.cycles, "denoising_prefilter"):
        scene.cycles.denoising_prefilter = "ACCURATE"
    return {
        "adaptive_threshold": scene.cycles.adaptive_threshold,
        "denoising_input_passes": getattr(scene.cycles, "denoising_input_passes", None),
        "denoising_prefilter": getattr(scene.cycles, "denoising_prefilter", None),
    }
