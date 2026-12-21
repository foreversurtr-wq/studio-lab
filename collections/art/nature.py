"""Seekable wind, precipitation and weather cues. World units are metres, Z up."""
from dataclasses import dataclass, field, fields
from math import cos, expm1, isfinite, log10, pi, sin, sqrt
from numbers import Integral

import numpy as np


_MAX_RAIN_MM_HR = 1000.  # Supported range for the scene controls.


def _vector(name, values, size):
    v = np.asarray(values, float)
    if v.shape != (size,) or not np.isfinite(v).all():
        raise ValueError(f"{name} requires {size} finite components")
    return tuple(map(float, v))


def _positive(**values):
    for name, value in values.items():
        if not isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive")


def _bounded(name, value, low=0., high=float('inf')):
    if not isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} must be finite and in [{low}, {high}]")


def _integer(name, value, minimum=0):
    if isinstance(value, bool) or not isinstance(value, Integral) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")


def _seconds(frame, fps):
    _positive(fps=fps)
    if not isfinite(frame):
        raise ValueError("Non-finite frame")
    return frame / fps


@dataclass(frozen=True)
class WindField:
    """Velocity, peak gust and RMS turbulence in m/s.

    Gusts travel along the mean velocity at a minimum of 1 m/s (+X in calm air).
    """
    base_velocity: tuple = (2., .3, 0.)
    gust_amplitude: float = 1.2
    gust_period_s: float = 3.
    turbulence: float = .35
    seed: int = 41
    _modes: tuple = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        base = _vector('base_velocity', self.base_velocity, 3)
        object.__setattr__(self, 'base_velocity', base)
        _bounded('gust_amplitude', self.gust_amplitude)
        _positive(gust_period_s=self.gust_period_s)
        _bounded('turbulence', self.turbulence)
        _integer('seed', self.seed)
        rng = np.random.default_rng(self.seed)
        speed = np.linalg.norm(base)
        axis = np.array(base) / speed if speed else np.array([1., 0., 0.])
        omega = 2*pi*np.array([1/self.gust_period_s, .43, .83, 1.7, 3.1, 5.3])
        # Each turbulent plane wave is transverse (zero divergence). Smaller
        # eddies carry less energy. Normalize the sum of modal mean squares.
        k = rng.normal(size=(5, 3))
        k *= (omega[1:] / np.linalg.norm(k, axis=1))[:, None]
        transverse = np.cross(k, rng.normal(size=k.shape))
        weights = omega[1:]**(-1/3)
        weights *= sqrt(2) * self.turbulence / np.linalg.norm(weights)
        transverse *= (weights / np.linalg.norm(transverse, axis=1))[:, None]
        wave = np.vstack((axis * omega[0] / max(speed, 1.), k))
        amplitude = np.vstack((self.gust_amplitude * axis, transverse))
        phase = np.r_[0., rng.uniform(0, 2*pi, len(k))]
        object.__setattr__(self, '_modes', (omega, wave, amplitude, phase))

    def _harmonics(self, pos_xyz, t_s):
        if not isfinite(t_s):
            raise ValueError("Non-finite wind time")
        omega, wave, amplitude, phase = self._modes
        angles = omega*t_s - wave @ pos_xyz + phase
        return omega, amplitude * np.exp(1j*angles)[:, None]

    def sample(self, pos_xyz, t_s):
        """Instantaneous XYZ wind velocity in m/s."""
        _, modes = self._harmonics(_vector('pos_xyz', pos_xyz, 3), t_s)
        return self.base_velocity + modes.imag.sum(axis=0)


def sway_chain(base_xyz, frame, fps=24., segments=5, segment_len_m=.45,
               stiffness=1., damping=.25, wind=WindField()):
    """Return (segments, 3) world endpoints of a stem initially along +Z.

    The fixed anchor is excluded. Coherent lateral wind at the anchor drives a
    cascade of first-order bending responses, solved in steady state per mode.
    Stiffness is relative to the reference stem, damping is dimensionless.
    """
    base = _vector('base_xyz', base_xyz, 3)
    t = _seconds(frame, fps)
    _integer('segments', segments, 1)
    _positive(segment_len_m=segment_len_m, stiffness=stiffness)
    _bounded('damping', damping)
    omega, modes = wind._harmonics(base, t)
    j = np.arange(1., segments+1)
    tau = 2*damping*sqrt(segment_len_m / (9.81*stiffness))
    response = (1 + 1j*omega*tau)**(-j[:, None])
    lateral = wind.base_velocity[:2] + (response @ modes[:, :2]).imag
    # Uniform-load cantilever slope at link midpoints. Linearized drag gives
    # a reference tip slope of .08 per m/s on a 2.25 m stem of unit stiffness.
    s = (j-.5) / segments
    compliance = .08 * (segments*segment_len_m / 2.25)**3 / stiffness
    tilt = lateral * (compliance * (1 - (1-s)**3))[:, None]
    links = np.column_stack((tilt, np.ones(segments)))
    links *= (segment_len_m / np.linalg.norm(links, axis=1))[:, None]
    return base + np.cumsum(links, axis=0)


@dataclass(frozen=True)
class RainField:
    """Rain (0–1000 mm/h) over an XY-centred rectangle, from height_m to Z=0."""
    intensity_mm_hr: float = 12.
    wind_xy: tuple = (2., .3)
    drop_speed_mps: float = 6.5
    area_xy: tuple = (4., 4.)
    height_m: float = 5.
    seed: int = 73

    def __post_init__(self):
        _bounded('intensity_mm_hr', self.intensity_mm_hr, 0., _MAX_RAIN_MM_HR)
        for name in ('wind_xy', 'area_xy'):
            object.__setattr__(self, name, _vector(name, getattr(self, name), 2))
        _positive(drop_speed_mps=self.drop_speed_mps, height_m=self.height_m,
                  width=self.area_xy[0], depth=self.area_xy[1])
        _integer('seed', self.seed)

    def sample_streaks(self, frame, fps=24., shutter_s=1/48, count=None):
        """Return (N, 2, 3) shutter-open/close points. Clip at first impact.

        Default N is volume flux times residence time for representative 2 mm
        spherical drops. Explicit count sets a sampling budget for nonzero rain.
        """
        t = _seconds(frame, fps)
        _positive(shutter_s=shutter_s)
        lifetime = self.height_m / self.drop_speed_mps
        if count is None:
            flux = self.intensity_mm_hr * self.area_xy[0]*self.area_xy[1] / 3.6e6
            count = round(flux * lifetime / (pi * .002**3 / 6))
        _integer('count', count)
        if not self.intensity_mm_hr or not count:
            return np.empty((0, 2, 3))
        phase = np.random.default_rng(self.seed).random(count)
        elapsed = phase * lifetime + t
        cycle = np.floor(elapsed / lifetime).astype(np.int64)
        age = elapsed - cycle * lifetime
        # Re-hash drop XY per (seed, index, cycle) so rain stays 100% seek-safe
        # while never repeating across consecutive fall cycles on held shots.
        idx = np.arange(count, dtype=np.uint64)
        cyc = cycle.astype(np.uint64)
        seed_u = np.uint64(self.seed)

        def _u01(salt):
            with np.errstate(over='ignore'):
                z = (seed_u * np.uint64(0x9E3779B97F4A7C15)
                     ^ (idx * np.uint64(0xBF58476D1CE4E5B9))
                     ^ (cyc * np.uint64(0x94D049BB133111EB))
                     ^ np.uint64(salt))
                z = (z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
                z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
                z = z ^ (z >> np.uint64(31))
            return (z >> np.uint64(11)).astype(np.float64) * (1.0 / (1 << 53))

        spawn_xy = np.column_stack((_u01(0x13579BDF2468ACE0), _u01(0xFEDCBA9876543210)))
        area = np.asarray(self.area_xy)
        xy = (spawn_xy * area + age[:, None] * self.wind_xy) % area - .5 * area
        start = np.column_stack((xy, (lifetime - age) * self.drop_speed_mps))
        # Wrap only between exposures, never draw a streak back to the emitter.
        exposure = np.minimum(shutter_s, lifetime - age)
        end = start + exposure[:, None] * (*self.wind_xy, -self.drop_speed_mps)
        return np.stack((start, end), axis=1)


def puddle_ripples(xy_grid, t_s, impacts, wave_speed_mps=.35, wavelength_m=.06,
                   decay_s=.45, spatial_decay_m=.35):
    """Sum outgoing narrow-band packets on an (..., 2) XY grid.

    Impacts are (x, y, time_s[, amplitude_m]). Return height in metres and
    unit-normal perturbation (add +Z to recover the normal). Speed and
    wavelength specify the carrier in this non-dispersive approximation.
    """
    _positive(wave_speed_mps=wave_speed_mps, wavelength_m=wavelength_m,
              decay_s=decay_s, spatial_decay_m=spatial_decay_m)
    grid = np.asarray(xy_grid, float)
    if grid.shape[-1:] != (2,) or not np.isfinite(grid).all() or not isfinite(t_s):
        raise ValueError("Expected finite (..., 2) XY grid and time")
    height = np.zeros(grid.shape[:-1])
    slope = np.zeros_like(grid)
    k, sigma = 2*pi/wavelength_m, .5*wavelength_m
    for impact in impacts:
        if len(impact) == 3:
            impact = (*impact, .00018)
        x, y, t0, amplitude = _vector('impact', impact, 4)
        dt = t_s - t0
        if dt < 0:
            continue
        offset = grid - (x, y)
        r = np.linalg.norm(offset, axis=-1)
        d = r - wave_speed_mps*dt
        envelope = amplitude * np.exp(-dt/decay_s - r/spatial_decay_m - .5*(d/sigma)**2)
        h = envelope * np.cos(k*d)
        height += h
        dh_dr = -h*(1/spatial_decay_m + d/sigma**2) - k*envelope*np.sin(k*d)
        # The centre has no preferred radial direction.
        slope += offset * np.divide(dh_dr, r, out=np.zeros_like(r), where=r != 0)[..., None]
    normal = np.concatenate((-slope, np.ones(height.shape+(1,))), axis=-1)
    normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
    normal[..., 2] -= 1.
    return height, normal


@dataclass(frozen=True)
class WeatherState:
    """One scene cue. Fog density is extinction per metre, roughness is a multiplier."""
    fog_density_ground: float
    fog_scale_height_m: float
    fog_anisotropy: float
    rain_intensity_mm_hr: float
    wind_speed_mps: float
    surface_wetness: float
    roughness_scale: float
    coat_weight: float
    skylight_kelvin: float
    audio_rain_gain_db: float
    audio_hpf_hz: float

    def __post_init__(self):
        _bounded('fog_density_ground', self.fog_density_ground)
        _positive(fog_scale_height_m=self.fog_scale_height_m, skylight_kelvin=self.skylight_kelvin,
                  audio_hpf_hz=self.audio_hpf_hz)
        if not -1 < self.fog_anisotropy < 1:
            raise ValueError("Fog anisotropy must lie inside (-1, 1)")
        _bounded('rain_intensity_mm_hr', self.rain_intensity_mm_hr, 0., _MAX_RAIN_MM_HR)
        _bounded('wind_speed_mps', self.wind_speed_mps)
        for name in ('surface_wetness', 'roughness_scale', 'coat_weight'):
            _bounded(name, getattr(self, name), 0., 1.)
        if not isfinite(self.audio_rain_gain_db):
            raise ValueError("Non-finite rain gain")


def _preset(density, height, g, rain, wind, wet, kelvin, hpf):
    # dressing.wet_asphalt_puddle mixes .62 dry to .04 flooded, coat = wet.
    roughness = (.62*(1-wet) + .04*wet) / .62
    # Independent impacts add power. Anchor steady rain at -12 dB.
    gain = -12 + 10*log10(rain/12) if rain else -80.
    return WeatherState(density, height, g, rain, wind, wet, roughness, wet, kelvin, gain, hpf)


WEATHER_PRESETS = {
    'clear_night': _preset(.0004, 55., .35, 0., .6, 0., 7600., 180.),
    'light_mist':  _preset(.006, 5.5, .55, .1, 1.2, .16, 6800., 140.),
    'steady_rain': _preset(.014, 14., .65, 12., 2., .72, 6200., 95.),
    'heavy_storm': _preset(.035, 24., .72, 60., 9., 1., 7100., 55.),
}


def _state(value):
    if isinstance(value, WeatherState):
        return value
    if isinstance(value, str) and value in WEATHER_PRESETS:
        return WEATHER_PRESETS[value]
    raise ValueError(f"Unknown weather preset: {value!r}")


def interpolate_weather(a, b, u):
    """Blend two states or preset names in cue units (including dB), u in [0, 1]."""
    a, b = _state(a), _state(b)
    _bounded('u', u, 0., 1.)
    return WeatherState(*((1-u)*getattr(a, f.name) + u*getattr(b, f.name)
                          for f in fields(WeatherState)))


def fog_density_at(state, z_m):
    """Extinction coefficient at non-negative height(s) above the ground."""
    state = _state(state)
    z = np.asarray(z_m, float)
    if not np.isfinite(z).all() or (z < 0).any():
        raise ValueError("Expected finite non-negative fog heights")
    return state.fog_density_ground * np.exp(-z/state.fog_scale_height_m)


def fog_optical_depth(state, z0, z1, dist_m):
    """Exact integral along the ray of length dist_m. Transmittance = exp(-tau)."""
    state = _state(state)
    _bounded('z0', z0)
    _bounded('z1', z1)
    _bounded('dist_m', dist_m, abs(z1-z0))
    # Integrate from the denser endpoint to avoid overflow on descending rays.
    q = abs(z1-z0) / state.fog_scale_height_m
    mean = fog_density_at(state, min(z0, z1)) * (-expm1(-q)/q if q else 1.)
    return float(mean * dist_m)


def wind_from_weather(state, *, direction_deg=15., seed=71):
    """Build a calibrated WindField directly from a WeatherState or preset name."""
    s = _state(state)
    rad = direction_deg * pi / 180.
    base = (s.wind_speed_mps * cos(rad), s.wind_speed_mps * sin(rad), 0.)
    return WindField(base_velocity=base, gust_amplitude=.38 * s.wind_speed_mps,
                     turbulence=.22 * s.wind_speed_mps, seed=seed)


def rain_from_weather(state, *, area_xy=(4., 4.), height_m=5., direction_deg=15., seed=73):
    """Build a calibrated RainField directly from a WeatherState or preset name."""
    s = _state(state)
    rad = direction_deg * pi / 180.
    wind_xy = (s.wind_speed_mps * cos(rad), s.wind_speed_mps * sin(rad))
    drop_speed = 5.5 + min(3.5, .09 * s.rain_intensity_mm_hr)
    return RainField(intensity_mm_hr=s.rain_intensity_mm_hr, wind_xy=wind_xy,
                     drop_speed_mps=drop_speed, area_xy=area_xy, height_m=height_m, seed=seed)


def apply_weather_world(scene, state):
    """Assign a dedicated Cycles world, reusing its graph for subsequent cues."""
    import bpy

    state = _state(state)
    world = scene.world
    if world is None or world.users > 1 or not world.get('sl_nature'):
        world = bpy.data.worlds.new('SL / Weather')
        world.use_nodes = True
        tree = world.node_tree
        tree.nodes.clear()

        def node(kind, name, x, y):
            n = tree.nodes.new('ShaderNode' + kind)
            n.name, n.location = name, (x, y)
            return n

        link = tree.links.new
        output = node('OutputWorld', 'Weather', 600, 0)
        sky = node('TexSky', 'Dusk sky', -400, 600)
        sky.sun_elevation = -pi/30
        tint = node('Blackbody', 'Skylight', -400, 150)
        mix = node('MixRGB', 'Sky tint', -120, 300)
        mix.blend_type = 'MULTIPLY'
        mix.inputs[0].default_value = 1.
        link(sky.outputs[0], mix.inputs[1])
        link(tint.outputs[0], mix.inputs[2])
        background = node('Background', 'Sky', 300, 300)
        link(mix.outputs[0], background.inputs['Color'])
        link(background.outputs[0], output.inputs['Surface'])

        geometry = node('NewGeometry', 'World position', -1240, -150)
        xyz = node('SeparateXYZ', 'Height', -1040, -150)
        link(geometry.outputs['Position'], xyz.inputs[0])
        value = xyz.outputs['Z']
        for i, (name, op) in enumerate((('Ground', 'MAXIMUM'), ('Falloff', 'MULTIPLY'),
                                        ('Profile', 'EXPONENT'), ('Extinction', 'MULTIPLY'))):
            math = node('Math', name, -820 + 220*i, -150)
            math.operation = op
            math.inputs[1].default_value = 0.
            link(value, math.inputs[0])
            value = math.outputs[0]
        scatter = node('VolumeScatter', 'Fog', 300, -150)
        scatter.inputs['Color'].default_value = (1., 1., 1., 1.)
        link(value, scatter.inputs['Density'])
        link(scatter.outputs[0], output.inputs['Volume'])
        world['sl_nature'] = True
        scene.world = world

    nodes = world.node_tree.nodes
    nodes['Skylight'].inputs['Temperature'].default_value = state.skylight_kelvin
    nodes['Falloff'].inputs[1].default_value = -1/state.fog_scale_height_m
    nodes['Extinction'].inputs[1].default_value = state.fog_density_ground
    nodes['Fog'].inputs['Anisotropy'].default_value = state.fog_anisotropy
    return world
