# Eased retime calibration — research only

The converter does not import these scripts. No curve is selected, no media is
rendered by the converter, and the block on visible nonzero 7/8 handles remains.
The numbers below compare hypotheses, not Premiere playback. No independent
Premiere capture was available. Do not put private reports or frames in Git.

## What Adobe describes

See [US8233772B1](https://patents.google.com/patent/US8233772B1/en), especially
figures 6–7. The construction uses the rates on either side, then controls the
interior transition. Handle 730 in region 760 can control rotationally symmetric
power curves 740 and 750 by exponential weighting. The text also allows Bézier
controls and other shapes. Preserving area is desirable, not a specification
of a particular saved field or playback kernel. Nothing here identifies the
current PRPROJ format, the exponent or the sampling rule.

For commercial review, read the whole independent claims and their dependencies:
US8233772B1 claims 1, 6–7, 8, 13–14, 15, 20–21; [US8170396B2](https://patents.google.com/patent/US8170396B2/en)
claims 1, 4, 8–9 (graphical editing, split keyframes and symmetry); and the
[published application](https://patents.google.com/patent/US20130163962A1/en)
versus [US8837911B2](https://patents.google.com/patent/US8837911B2/en), claims
1, 7–8 and corresponding product/system claims. The application and grant are
not independent evidence. The Justia mirror was unavailable; the grant was
read on Google Patents. A UI receiving input and remapping playback is distinct
from offline analysis of already saved keys, but that observation is not legal
clearance. Before product use, have counsel check each applicable claim, family,
jurisdiction, term, maintenance/reinstatement records and licensing needs.
Check SDK distribution terms separately. No external source, SDK binaries or
models were bundled. No conclusion about enforceability is drawn here.

## Closed-form candidate

With duration D > 0, normalized elapsed time u in [0,1], exponent p > 0 and
`r = min(u, 1-u)`, the proposed velocity weight is `(2r)^p / 2` on the left
and `1 - (2r)^p / 2` on the right. Its integral is

```
F(u) = max(0,u-1/2) + (2r)^(p+1) / (4(p+1))
S(u) = S0 + D [V0 u + (V1-V0) F(u)]
```

Both branches give `F(1/2)=1/[4(p+1)]`. `F(0)=0`, `F(1)=1/2`, and the
chain rule cancels D, giving `dS/dt = V0 + (V1-V0) E(u)`. Thus the source
endpoints are `S0` and `S0+D(V0+V1)/2`, with endpoint velocities V0 and V1.
For finite positive p, velocity is continuous, bounded by the two rates and
symmetric about their mean. Acceleration is `(V1-V0) p (2r)^(p-1) / D` in the
interior. For different rates it tends to zero at the edges for p > 1, is
constant for p = 1, and diverges there for 0 < p < 1. As p grows without bound
the limit has a midpoint velocity jump, not a smooth acceleration. Signed rates
work algebraically; this does not establish Premiere's reverse trim clock.

[Models](../scripts/retime_models.py) include p = 1, 2, 4, raw width and its
reciprocal, the hard limit, analytic cubic/quintic speed integrals, the prior
two speed Béziers and a source-position Bézier with horizontal arm lengths
`w/200` and endpoint slopes V0,V1. Béziers invert the time axis first. The
separate source-clock test interpolates **reciprocal speed** over normalized
source distance with p = 2 and inverts elapsed time. It requires nonzero rates
of the same sign. Its mean rate is harmonic, not arithmetic; the diagnostic
does not rescale it to hide that discrepancy. This tests one specific inverse
model, not all conceivable source-domain functions. No frame accumulation.

## Reproduce and interpret the inventory

From the repository root, with `PYTHONPATH=src`:

```
mkdir -p results/retime-research
python scripts/calibrate_retime.py docs/refernce\ tests/Live\ Class*prproj > results/retime-research/live.json
python scripts/calibrate_retime.py docs/refernce\ tests/{25_time_remap,37_retime,Swimmer}.prproj > results/retime-research/controls.json
```

The [planner](../scripts/calibrate_retime.py) follows placed direct video to
the source clip and time parameter. It retains four adjacent raw keys, version,
current value, IDs, rate overrides, trim, origins and direction. This is not a
scan of unplaced parameters, nests or audio. Sequence frame 0 means record
time zero, not displayed timecode. The forward hypothesis places a key at
`record_start + key_time - trim_in`. Predicted zero-based file-frame positions
are interpreted seconds × interpreted fps: the 50 fps files were interpreted
at 25 fps, so multiplying those seconds by 50 would double the answer.
Use actual physical fps for *physical* file seconds. Do not add source timecode.

Live Class has 20 saved pairs across 13 clips. All use equal repeated fields
at zero-based columns 4 and 6, values 42.5–77. Columns 5 and 7 include zero
and 0.0001. The same `63,0.0001,63,0` occurs on both increasing and decreasing
intervals. These fields do not uniquely identify direction. `CurrentValue` has
no verified evaluation time. The range rules out a literal unit-interval
strength, not a scaled one. Exponent and reciprocal are sensitivity checks;
the latter implies singular edge acceleration. There is no independent angle,
tangent, axis scaling or weight measurement to identify a normalized or
nonlinear transfer. Do not invent an angle-to-exponent conversion. Record
controlled UI rotations, save each state and inspect all fields together.

- All 11 area-preserving candidates have maximum endpoint residual below
  1.1e-9 source frames. The reciprocal-speed model misses by 8.34–102.64
  frames. This falsifies that construction on these spans, not its alternatives.
- 79 integer grid samples across the saved intervals under the forward clock;
  51 eligible interior frame probes across 14 intervals. Four intervals have
  reverse flags and are hypothetical only. Of the 16 forward intervals, one
  was trimmed out and another (945, key 1) has no integer interior sample.
  All 100 landmarks at 10/25/50/75/90% are predicted; 75 are probe-eligible.
  An eligible layer may still be covered by another track. Isolate it first.
- `pairwise_peaks` lists each pair's largest saved and eligible disagreement
  when a grid sample exists. `probes` orders whole frames by the range across
  candidates whose endpoint residual is below 1e-5 frames, not by model quality.
  The diagnostic grid of 128 secants reports edge velocity residuals, midpoint
  jump estimate, acceleration range, speed overshoot and symmetry residual.
  It cannot prove continuity or bound singularities. Midpoint and frame-grid
  discrepancies are different measurements.

| Sequence frame | Parameter / key | Original Bézier disagreement (source frames) |
|---:|---:|---:|
| 65 | 924 / 1 | 7.7514 |
| 83 | 926 / 1 | 4.3144 |
| 5 | 919 / 1 | 4.0092 |
| 36 | 922 / 1 | 3.5464 |
| 41 | 922 / 3 | 2.9921 |
| 10 | 919 / 3 | 2.5460 |

At frame 65 (660441600000 ticks), the two Béziers give 191.168 and 183.416,
power-2 gives 184.617, power-4 191.816, and raw p=77 gives 200.311. Raw p and
the hard limit differ by only 0.013 frames there, even less at 64 and 66.
Instead probe the exact midpoint (658482593684 ticks), where they differ by
0.704 frames. The earlier 7.93-frame Bézier difference was at this continuous
midpoint, not a whole frame.

## Adobe host probes (not a shipping plugin)

1. Use a disposable project copy with linked zero-based numbered footage of
   identical rate, interpretation, length and origin. Confirm visible numbers
   at 1×, fractional constant speed and a known trim. Disable blending, proxies,
   transitions, other layers and spatial obstructions in this control copy.
   Preserve the original timeline clock. Check project, sequence, track and
   layer parameter independently; a PF layer index is not a timeline lane ID.
2. In an Adobe SDK test effect with a valid effect reference, include
   [the C++ adapter](../scripts/premiere_time_probe.hpp) after the Adobe types.
   Call `premiere_probe::capture(suite, effectRef, layer, sequenceTicks, stream)`
   at each planned tick with the acquired [PF Utility Suite](https://ppro-plugins.docsforadobe.dev/exporters/suites/#getsourcetrackcurrentmediatimeinfo).
   Use a private per-run stream. It emits headerless CSV (kind, layer, ticks,
   sound-origin, transform, add-offset, status, value, ticks-per-frame).
   `GetSourceTrackCurrentMediaTimeInfo` returns ticks and period, not proof of
   continuous source time. [GetSourceTrackMediaTimecode2](https://ppro-plugins.docsforadobe.dev/exporters/suites/#getsourcetrackmediatimecode2)
   returns an integer frame. Capture both sound origins and all four transform/
   start-offset combinations. Repeat with nonzero source and sequence timecode,
   a different trim and a spatial transform, changing only one variable per run.
3. In a Premiere 25.6+ UXP diagnostic panel with export permission, call
   `await capture(require('premierepro'), sequence, parameter, interval, folder, width, height, build)`
   from [the JS adapter](../scripts/premiere_probe.js) for one verified interval
   object from the report and a fresh empty folder. Save the returned array.
   `parameter` may be null. Adobe's [ComponentParam](https://github.com/AdobeDocs/uxp-premiere-pro/blob/main/src/pages/ppro-reference/classes/componentparam.md)
   returns a parameter value; neither the time origin nor a source-time meaning
   is assumed. [Exporter](https://github.com/AdobeDocs/uxp-premiere-pro/blob/main/src/pages/ppro-reference/classes/exporter.md)
   exports PNGs at whole frames only in this adapter. Subframe landmarks are
   probed as ticks rounded to the nearest tick, not rendered ground truth.
4. Transcribe visible numbers into a JSON object like `{"660441600000": 191}`
   (example only). Run `python scripts/inspect_premiere_probe.py capture.csv numbers.json --origin 0`.
   [Inspection](../scripts/inspect_premiere_probe.py) separates flag combinations,
   failed calls, fractional phases, offset residuals and floor/nearest mismatch
   counts. Changing phase rules out a single fixed whole-frame lattice, not
   finer quantization. Repeat at neighboring ticks and subframe steps. Do not
   silently choose the better rounding rule or fit away an offset. Validate on
   controls before accepting a continuous position. These adapters were tested
   with mocks only, not compiled against Adobe headers or run in Premiere.

## Global scoring protocol

Pass an array to `--observations observations.json` alongside all input projects.
Each row uses the exact report `id` and string `ticks`, `premiere_version`, and
`split` (`calibration` or `held-out`). Include independently calibrated absolute
`source_frame` and/or integer `displayed_frame` with independently established
`sampling` (`floor` or `nearest`, half up). Do not enter predictions or raw
parameter values as observations. The scorer rejects duplicate, off-plan,
ineligible and same-project cross-split samples. Keep related copies together
manually: hashes distinguish files, not editorial lineage. Missing observations
produce no scores, not zeros. Continuous maximum, mean, RMS, midpoint mean
and displayed mismatches are pooled per model and split, never per-clip fits.

Pre-register a single global handle rule on calibration projects. Freeze it
before measuring held-out projects; check residuals by version, rate pair,
direction, rotation, duration, trim and repeated raw value. Include acceleration,
deceleration and control exports. Reverse and combined-speed clips require a
separate verified clock composition before scoring: the planner deliberately
excludes them. Require independent interior agreement and displayed-frame
checks, not just matching endpoints, before changing either native writer.
