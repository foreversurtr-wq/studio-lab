# V3 · Rain at the night shop

A metre-scale storefront, stock placement, native Cycles weathering, shot palette checks and seekable motion. The CPU path needs NumPy. The video tracker also uses FFmpeg and ffprobe, preferring the Homebrew binaries on this machine.

## Stage a shot

From the repository root, add the **directory** `collections` to the import path. Python reserves the package name `collections` for its standard library.

```python
from pathlib import Path
import sys
sys.path.insert(0, str(Path("collections").resolve()))

import art
from animation import expressive as ex

street = art.generate_facade_layout(art.BuildingSpec(bays=2, stories=2, lod="hero"))
shelf = art.layout_konbini_shelves(street.landmarks["shelf"], seed=24)
target = street.doorway_center
focus = street.glass_plane.point
print(street.bounds, len(street.instances), street.unique_meshes)
```

In Blender 5.2, call `group = art.build_facade_blender(street, dressing=shelf)`. The builder returns a linked collection and leaves the camera, lighting, world and renderer to the shot. Pass `collection=` to choose the destination and `materials={"glass": my_material}` for shot overrides. The bench shows one complete lighting setup.

- The street faces −Y. +X runs along the shopfront and +Z is up. The origin is at grade, on the facade centreline. The 3.6 m shop counts as the first storey. Upper floors use `story_height`. The rightmost bay has the door.
- `bounds.lo` and `bounds.hi` are world-space extrema. The layout bounds include the street and pole. Each instance has its own bounds. Use XZ for the aperture footprints in `bay_bounds` and `window_bounds`. These cover the shop bays and upper panes respectively.
- `glass_plane` has a clear frontal target and outward normal. The door target lies on the front surface of the sliding glass. `landmarks` includes `doorway`, `glass`, `handle`, `eye`, `threshold`, `sign`, `pole`, `curb`, `puddle` and `shelf`. Pass these XYZ tuples to a camera or directing recipe. The shelf anchor is at the rear for a single bay.
- Hero includes tile joints, frame details, AC grilles and grate bars. Mid keeps the depression and coarser fixtures. Background uses a flat walk and simplified glazing. Mesh sharing is local to one build. Unit prototypes carry geometry and face indices. Transforms and material slots belong to each object. Editing shared vertices affects every instance of that prototype.

## Stock and weathering

`PropCluster(origin, width, depth, count, affinity, kinds)` describes a horizontal support from its front-left corner. Pass one or several supports to `scatter_lived_in`. Shelf and counter groups gather near the front, wall groups at the rear and drain groups near the right front. Place the support at the intended drain. The caller supplies the usable area and elevation. A saturated layout raises an error. Clearances apply to transformed world boxes across all supports in the call. Clark–Evans R uses the full planar support area and the unbounded Poisson reference. Compare equal areas and counts, one level at a time.

`layout_konbini_shelves` returns the rack and stock together. Its origin marks the first deck's front centre, 46 cm above the floor by default. Pass `floor_z` for a different mounting height. Each section has a missing front facing. The two-deep rows permit jitter while keeping the stock apart.

All three weathering builders return Blender materials. Their editable native shader groups expose the same roughness input used by the Principled surface.

| Material | Inputs and interpretation |
| --- | --- |
| `wet_asphalt_puddle(grade_z)` | World elevation sets the water line 7 mm below grade. The walk drops 14 mm. Wet pore darkening is an albedo approximation. A water coat supplies angle-dependent Fresnel reflection. |
| `steamed_rain_glass()` | Pane-relative steam, metre-scale Voronoi beads and elongated vertical trails. Use closed, thin glazing with sufficient transmission bounces. |
| `aged_stucco_grime(grade_z, story_height)` | Ledge height, distance-faded cavity AO, splash zone and flaking paint. Rebuild for a new grade or floor pitch. |

## Check a colour script

Create one `ColorScript` per shot with linear RGB `dominant`, `accent` and `shadow` colours. The default 6200 K / 2700 K values describe lighting intent. The check measures hue and luminance directly from scene-linear RGB. Supply `evaluate_color_script(plan, rgb, masks)` with disjoint H×W masks in that same order when the roles have known locations. For unlabelled frames the fallback estimates accent by hue and shadow by relative darkness. Ambiguous or missing roles can fail the check.

The report gives median RGB, hue error in degrees, warm–cool separation, accent/dominant and dominant/shadow Rec.709 luminance ratios, and errors in stops. The default tolerances are 34° and two stops. Each role needs at least 1% coverage, the dominant field must exceed the accent, and each median needs relative chroma above 0.18. The Metal fixture identifies walls, shop glazing and shadow surfaces by first-hit material AOVs, independently of hue.

## Drive a move

```python
lift = ex.expressive_move(0., .85, 72, weight=.7)
wings = ex.overlap_chain(lift, 4, lag_frames=3, damping_per_link=.12, frames=96)
swing = ex.secondary_response(lambda f: lift(f).acceleration, 1.7, .15, frames=120)
free = lambda f: lift(f).position + swing(f).position
handoff = ex.hybrid_blend(lift, free, lambda f: (f-34)/12)
print(lift[20], lift(20.5), wings[2][36], handoff(41.25))
```

Frames run from zero through `frames-1`. Scalar and XYZ moves return samples with position, velocity per frame and acceleration per frame squared. The move holds outside its range. Anticipation and overshoot scale signed travel. Very short clips can miss extrema between integer samples. The bench uses 24 and 72 frames.

`overlap_chain` returns one row per link, with the driver first. Each link loses the specified fraction of displacement around the initial rest position. Allow extra tail frames for the last link. The oscillator integrates from rest with piecewise-linear parent acceleration, using Hz and fps for frequency conversion. It returns **relative** motion over the simulated interval. A blend returns a position function and applies a quintic ease to the supplied mix ramp. Use C1 sources and a continuous ramp smooth inside the transition.

`extract_motion_from_video(path, roi=(left, top, width, height), fps=24)` tracks one bright or dark high-contrast subject against a mostly uniform background. Choose a crop containing its full travel. Pixel coordinates start at the encoded top-left. Frames remain in decode order. Supply the playback rate for progress per second. The signed projection onto the start-to-end axis preserves counter-motion and overshoot. Loops with coincident endpoints and multiple competing subjects need a different tracker.

The returned `VideoMotion` contains `centroids`, `progress`, `velocity`, `peak_velocity_frame`, `ease_asymmetry` and a reusable cubic Hermite `profile`. Positive asymmetry means more time before peak velocity than after it on the main stroke. Retarget by evaluating `start + (end-start)*result.profile(f/(frames-1))`.

## Reproduce the checks

```sh
python3 -B collections/art/v02_art_anim_bench.py --test
python3 -B collections/art/v02_art_anim_bench.py --blender
```

The CPU run checks aperture sightlines and footprints, 48 seeded placements against equal-count uniform controls, shelf clearance, palette negatives, analytic derivatives, oscillator step responses, seek order, blend joins and a 24-frame H.264 4:2:0 disc round trip. The video error is mean Euclidean centroid distance in pixels.

The Metal run starts a disposable background Blender process. It checks shared datablocks and transformed vertices, saves a temporary scene, then renders one 480×320, 24-sample linear multilayer EXR. Elevation and pavement coverage select the wet and high regions independently of the measured roughness. Swapping red and blue in the rendered RGB must fail the same shot check. The run requires a Metal GPU. Temporary MP4, blend and EXR files are removed after measurement.

## Industrial metal PBR & laser nameplate (T61)

`collections/art/industrial_pbr.py` provides 10 Nyquist-safe native Cycles 5.2 industrial material presets (`anodized_graphite`, `anodized_titanium`, `cutaway_billet`, `black_oxide_cam`, `brushed_stainless_304`, `hard_chrome_ground`, `turned_bronze`, `matte_hardcoat`, `satin_crimson_anodize`, `obsidian_slate_bench`) plus deterministic pure-NumPy brushed-anodize and fiber-laser etched nameplate map synthesis (`synthesize_brushed_laser_maps`).

```sh
python3 -B collections/art/industrial_pbr_bench.py --test
python3 -B collections/art/industrial_pbr_bench.py --blender
```

Key physical guardrails: keep meso scales in `680–2,400 m⁻¹` (`>= 3 px` at hero distance, `>= 10 px` at macro) so OIDN `RGB_ALBEDO_NORMAL` preserves relief without flicker; keep `AmbientOcclusion(samples=2, only_local=False)` for real inter-part seating shadows at ~2× render speed vs `samples=8`; guard cylindrical/disc `Pointiness` at `>= 0.538` so black-oxide steel never turns silver; keep `adaptive_threshold <= 0.0095` so dark anodized metal is not early-stopped and blurred.
