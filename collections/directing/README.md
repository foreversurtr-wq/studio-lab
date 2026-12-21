# Directing · 导演案例与排演检查

Four case cards, continuity checks and six runnable staging recipes. The filmmaker chooses the staging, interprets motives and decides which cut to keep.

## v0.2 · Camera and staging

```sh
PYTHONPATH=collections python3 -B - <<'PY'
from directing.techniques import query_techniques, instantiate_technique
card = query_techniques("让观众逐渐意识到建筑的巨大")[0]
shot = instantiate_technique(card.tech_id, variant="foreground_pole_pass", frames=144)
print(shot.timeline, shot.failures, shot.move(72.5))
print(shot.metrics["angular_height_deg"][-1], shot.metrics["vertical_coverage"][-1])
PY
python3 -B collections/directing/v02_directing_bench.py --test
python3 -B collections/directing/v02_directing_bench.py --blender
```

- [camera.moves](../camera/moves.py) returns `(eye_m, aim_m, lens_mm, roll_rad)` at any frame. `ArcLengthPath(points)(u, speed_fn)` uses cumulative distance fraction. Supply pure callbacks and pre-roll for `follow_track`. Sphere reveals report all blocked integer spans `[entry, exit)`. Fractional contacts refine a single crossing between opposite samples.
- [directing.techniques](techniques.py) includes architecture, foreground wipe, J-cut (−36 to −24 frames), rack shift, graphic match and two/three-person blocking. Inspect `shot.staging`, top-left pixel `framing`, `metrics` and `failures` after changing parameters. Pass `shot.keys` to `cine.camera` for focus keys or use `moves.bake_camera_move` on a fresh camera with an inclusive end frame. The Blender bench saves and reopens a temporary scene.
- `low_pullback_tilt`, `foreground_pole_pass` and `window_bay_ascend` start in a courtyard below a 64 m facade on a 15 m podium. This elevation lets the full angle grow during retreat. The default tilt and lens fit the facade to 88.5% of frame height, subject to width limits. Coverage measures the clipped centreline, starting at zero. The final gate checks all four corners.
- [directing.attention](attention.py) combines normalized luminance, chroma, motion, optical sharpness and audio. Its thresholds test staged cues without predicting gaze. Match action at the same splice instant in px and px/s. Graphic motifs use `centroid` and `radius` in pixels and `hue_deg`.

## Original case checks

From the Studio Lab root, run either command. The in-repo continuity check imports Key's CPU scene model, which loads NumPy. An isolated borrowed copy needs only the standard library. Missing local QC pairs are reported as skips.

```sh
python3 -B collections/directing/directing_bench.py --test
```

## Find a choice and its counterexample

```sh
PYTHONPATH=collections python3 -B - <<'PY'
from directing import query_cases, ActionTimelineFactChecker
for card in query_cases("听者", topic="reaction"):
    print(card.staging_choice, card.counterfactual.staging_choice)
    print(card.counterfactual.observable_difference, card.counterfactual.failure_mode)
    print(card.provenance, card.verified_scope)
print(ActionTimelineFactChecker("take_first").state_at(104))
PY
```

Search requires every whitespace-separated substring, case-insensitive, across the problem, ID and topic. Topics are `reveal`, `continuity`, `reaction` and `relight`. No match returns an empty list. The frozen records reject extra style and score fields.

## Verified examples

Frame intervals are zero-based and half-open. ASL is average shot length in frames. Steps are successive differences in shot length. Deltas are B minus A by ordinal position, with `None` for an unmatched step.

| Local QC at 24 fps | Shot lengths A → B | ASL | Mean absolute step | Changed V1 selection |
|---|---|---|---|---|
| [First Light](../../samples/firstlight/README.md) · Mechanism → MorningLight | 54, 66 → 34, 28, 58 | 60 → 40 | 12 → 18 | [0,34), [54,62) |
| [Key](../../samples/key/README.md) · Linger → Business, dry-run proxies | 18, 82, 30, 56, 30 → 18, 106, 6, 56, 30 | 43.2 → 43.2 | 42 → 66 | [100,124) |

Both Key edits use `linger`. The reaction shrinks from 30 to 6 frames. The separate R06 §43 test reads [scene.Action(order)](../../samples/key/source/scene.py) directly. Pickup moves from F166 to F104, with release F96 and thread cut F128 fixed. An isolated borrowed copy uses these snapshot values. Import failures in the repo surface as errors.

| `query()` | linger | take_first |
|---|---|---|
| `at_release_keeper_holds_key` · 松手时老褚已拿钥匙 | False | False |
| `after_release_keeper_not_yet_taken` · 松手后至咬线前老褚还没拿 | True | False |
| `after_release_before_cut_keeper_holds_key` · held at any point in F97–127 | False | True |
| `keeper_knows_train_time` · 老褚知道车几点吗 | unknown | unknown |

The two middle queries are logical complements across the entire open interval. For an individual frame use `state_at(104)`. Helping with the thread and prolonging a goodbye remain competing interpretations.

[Lotus](../lighting/README.md) at F128 measured −1.50218 EV on left water and −0.00001 EV on the porcelain shade. The shade is a proxy for keeping the wick visible. The bench reads no EXR.

## Input conventions and limits

- `compare_cut_rhythm(a, b)` takes QC paths or dicts with `frames` and `cuts`, optionally under `decoded`. For `*.qc.json` it looks for the matching `*.json` beside it or in `timelines/`. Dicts can carry `timeline`. With both V1s aligned, `interval_basis="source_frame"` compares literal source IDs and in-point offsets. Otherwise `"shot_index"` compares only ordinal shot numbers. Use a common origin, source namespace and constant frame rate. No retiming, pixel comparison or fresh decode.
- `sightline_visibility(eye, target, occluders)` uses XYZ points, Z up, azimuth +X toward +Y, elevation above XY. A vertical gaze has undefined azimuth. Use `dict(type="aabb", min=lo, max=hi)` or `dict(type="sphere", center=c, radius=r)`, with optional `id`. Tangency and endpoints block. A clear line gives no evidence of attention.
- `listener_hold_metrics(shots, voices, total_frames)` takes `(start, end, person)` triples. Shots tile the film. Use `None` for inserts. During speech, the pictured person counts as speaker if active, otherwise listener. For a silent reaction use `dict(start=100, end=130, subject="keeper", reaction=True)`. Shares use the whole film. Holds stop at cuts. Continuous intervals per voice merge. A crossing incoming voice gives J (onset − cut), an outgoing voice L (end − cut). These offsets depend on the supplied identities.
- `fcpxml_beat_rounding_audit()` reproduces the Storyboarder 8b81a25 formula. At 96 BPM and 24 fps each board is 156.25 ms or 3.75 frames. Rounding 16 boards separately yields 64 instead of 60 frames (+166.67 ms). Cumulative positions round half up. No editor round trip was performed.
- `fountain_cjk_audit(text)` checks the full cue line against the [Fountain.js 0.1.10 dialogue rule](https://github.com/mattdaly/Fountain.js/blob/fcfa86abca2a3d57337f901c7727a2fd9b1946b1/fountain.js#L15) on blank-separated dialogue blocks. `阿禾`, `@阿禾` and `Ahe` yield action. `AHE`, `_AHE`, `*AHE` and `AHE (V.O.)` yield character. This is a narrow reproduction. `strip_private_notes(text)` removes `[[notes]]`, `/* boneyards */`, section and synopsis lines, and rejects unbalanced blocks. Review the resulting plain text before sharing. Unmarked secrets, file metadata and revision history fall outside this filter.

## Commercial mechanical product film (T62)

`collections/directing/product_film.py` packages reusable directing, motion-blur cut-safety, reflection-sweep, action-match splice audit, and modal mechanical foley primitives validated on multi-camera CAD showcase films:

```sh
python3 -B collections/directing/product_film_bench.py --test
```

- `overlapped_stage_schedule` / `verify_stage_overlap`: exact fractional stage overlap (`0.25`) across disassembly and reassembly stages without losing straight-axis ordering.
- `shot_handles`: 1-frame pre/post-roll bake spans for each camera under Cycles centered motion blur (`CENTER`), paired with per-frame `sc.camera` pinning in the render worker to eliminate cross-cut smear.
- `solve_reflection_sweep`: exact specular reflection geometry for targeted highlight strips.
- `evaluate_action_match_splice`: screen-space position gap, trajectory angle, speed ratio, and same-side 180° axis verification across hard cuts.
- `synthesize_modal_impact` / `synthesize_spring_recoil` / `write_pcm24_wav`: deterministic 48 kHz 24-bit stereo mechanical sound primitives.
