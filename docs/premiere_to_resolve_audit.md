# Premiere → Resolve: source inventory

The desktop app reads a Premiere project once and includes a `resolve_plan`
in its private export report. Alongside FCP7 XML it now attempts independent
DRP export for all editorial sequences together and a DRT for each eligible editorial timeline.
The export folder contains an editable `PremiereSolve Feedback.txt` with summary
counts and per-timeline outcomes. Raw diagnostics stay in the private JSON.
To inspect
the plan without exporting XML, run:

```sh
python -m premieresolve resolve-plan edit.prproj --output edit.plan.json
```

The plan is not a Resolve archive. It describes the source project and the
dependencies of each editorial timeline. The native writer should use the typed
project, not reconstruct edits from this diagnostic JSON or the XML export.
Keep reports private: they can include paths, marker notes and titles.

## MTG regression baseline

The private Premiere fixture produced the following counts. The native reference
test runs when the fixture is available; synthetic tests cover the dependency
rules without it.

| Category | Reader result |
| --- | ---: |
| Bins | 88 |
| Source media records | 1,072 |
| Distinct attached proxies | 149 |
| Editorial sequences | 41 |
| Multicam source sequences | 158 |
| Video placements | 5,709 |
| Audio placements | 18,464 |
| Transitions | 993 |
| Linked track-item groups | 2,629 |

The 1,240 raw media records also include 11 render previews and 8 numeric
synthetic records. Neither is an original file to relink. Counts describe
project references, not files verified on disk. A linked group does not prove
that its recordings are synchronized.

Of the audio placements, 11,993 select channels on media and 6,471 select
sequence outputs. The latter require tracing through the source sequence and
its routing before assigning physical channels. Never infer a microphone from
an output index or automatically resynchronize the editor's placements.

## Native archive writer

The first profile writes a Resolve 20 project document, media pool folders,
timeline handle, sequence container and tracks from the typed project. No
reference archive or prior manifest is required. A DRP adds a gallery and
includes unused assets. A DRT carries the selected timeline's media in Master.
Explicit Premiere links are encoded as reciprocal peer IDs; overlapping clips
alone are not evidence of a link. Native link behavior remains unconfirmed.

Use 24, 24000/1001 or 30000/1001 fps timelines, whole-frame video cuts, absolute paths and known
source dimensions and durations. A 1x cut keeps its media rate separately from
the timeline clock. Each DRT has one editorial root. Nested video and multicam
sources have their own sequence containers. A multicam audio output requires
an unambiguous direct matrix and static balance feeding a mono lane. The writer
does not guess missing panner values, source angles or physical channels.
Unresolved routes and unsupported retimes block native export. A failed DRP
does not prevent the desktop from checking each DRT independently. The writer
does not silently remove failed timelines to create a partial DRP.
If the full project is blocked, each successful DRT also gets an independent
`Timeline Only.drp` attempt in `Timelines/`. This project includes the selected
timeline and its dependencies, not the other edits or unused media. Import it
through Project Manager. The full DRP status remains blocked in both reports.
Empty editorial timelines retain their tracks and clock with a warning. Check
29.97 playback and timecode display in Resolve; the archive check verifies the
sequence clock, not the project's timecode display mode.

### Audio measurements and processing order

The private inventory separates clip inserts, track inserts and master effects
in stack order. Raw values and UI unit labels are distinct: a normalized plugin
slider labelled dB or ms is not necessarily a physical measurement. Internal
Volume and matching left/right Channel Volume use `20 log10(value / 0.177827939391)`
relative to unity. Add that result to `20 log10(source amplitude)` for clip gain.
Zero amplitude disables the clip rather than writing 0 dB. The report lists
relative dB in key order, with silence represented by null and its index.

Simple linear ramps from/to silence at the source trim become fade handles.
Audio edits retain fractional frame positions; read-back compares positions
at Premiere tick precision. Mixed mono/stereo placements retain selectors.
Constant Gain, Constant Power and Exponential Fade request 0, +3 and -3 dB
crossfade presets respectively. Custom Fade requests 0 dB. These are preset
approximations, not proof of matching curves. Listen across both sides of cuts.

Interior automation, unequal channel levels, active unmapped inserts and
non-unity mixer faders block native export. Limiter, reverb and restoration
controls are inventoried, not applied. Verify mappings against paired exports
with known settings at the same mixer stage before enabling a new processor.

Rich text preserves decoded text, not original typography and graphic design.
Black Video and Solid Color use Resolve's default color. Fade, dip, flash, wipe
and slide presets are requested with edit timing. Archive checks verify the
serialized records, not Resolve's recognition of each preset, direction, curve,
color or asymmetric cut. Custom parameters stay in the private inventory.

Position and scale are converted per placement. Premiere scale is divided by
the source-to-timeline fit percentage (including nested source dimensions).
Scale-to-frame policy 1 uses the fitted image as 100%. Uniform scale drives
both axes. Premiere source-clock keys are compared in clip-relative time on
read-back. Outside the visible edit, the nearest value is held or a linear
segment is sampled at the trim boundary. Original keys remain in the private
inventory. Visible keys must fall on whole frames and are written as linear; ease,
spatial handles, rotation, anchor, crop and opacity are not reproduced. A single
key reads back as a constant. A fixed Motion effect and a centered animated
Transform can share one editable position/zoom track. Unsupported stacks block.

The private inventory keeps effect order, enable state, parameter IDs, values,
key timing and raw wheel-vector values. A recognized static Lumetri input LUT
becomes a local Resolve correction on its original clip or adjustment clip,
never on the underlying footage. The node references a `.cube` **by filename**;
the LUT is not installed or embedded. Verify the LUT, color space and look in
Resolve. Animated grades, modified wheel or basic correction controls and
multiple active LUTs block native export rather than substituting a partial look.
No numerical color-wheel equivalence or general node-tree conversion is claimed.
Other unsupported effects, proxies and mixing are not transferred.
Timeline markers use whole frames (rounding is reported), a minimum duration
of one frame and blue for unknown colors. Marker encoding requires `zstandard`
(included in the desktop build) or Python's `compression.zstd`.
CLI export requires `--allow-lossy`. The desktop keeps
the XML and reports archive failures independently.

Before saving, the writer reopens a temporary archive and compares media IDs,
paths, timeline dimensions, rate, track placements and source trims. Tests
also inspect the binary link and selector fields, the container references,
an unused child-bin source, and a nonzero origin at 24000/1001 fps.

## Resolve import checklist

1. Import the DRP in Project Manager. Separately import the DRT into a new
   24 fps project. Record the Resolve build and any exact error for each.
2. Relink to the supplied Media folder. The generated chart test has two
   source files in the DRP but only the color chart in the DRT.
3. Expect a two-second edit (48 frames) from seconds 1–3 of a four-second
   source. Check that the audio uses the right channel (880 Hz, not 440 Hz).
4. With linked selection enabled, move and trim the pair, save, close and
   reopen. Repeat in Resolve 20 and 21. A successful internal read-back does
   not establish independent import support.

Only after this passes, expand to nested timelines and switchable multicams,
verify audio by listening to isolated channels, and compare markers, titles,
adjustments, transitions and keyframes against the Premiere edit.
