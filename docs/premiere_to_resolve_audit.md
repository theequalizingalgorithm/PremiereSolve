# Premiere → Resolve: source inventory

See the [source and competitor comparison](competitive_architecture_audit.md) for evidence, license boundaries and release gates.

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

## MTG two-edit import and channel audit

**0.3.10 host result: DRP and both DRTs failed before timeline access.**
Resolve 20 and 21 were reported on Apple Silicon; exact builds and a native
crash trace are still unknown. The DRP failed without an error dialog. The
conversion JSON reports writing files, not a host import. It has 2,905 unique
placements across 17 sequences (14 at 23.976, three at 29.97), and 262 media
identities across 128 distinct paths. The reported media, multicam, nested,
bin-media and link-member references resolve. No machine crash trace is in
that report. Zero paths found is a relinking issue, not proof of a crash cause.

The 0.3.10 DRP writer left the gallery views, memory view and system data
empty. The native George, Evan and Boomers DRPs each have a gallery view,
one memory view with 26 distinct empty still slots, and a system data record
with an empty payload. The revised writer builds these records with fresh IDs,
emits the view creation time as a typed date, numbers bin directories per
parent, and writes child folders before their parent. These are observed
structural differences, not a confirmed crash fix. DRTs do not contain a
gallery member, so that change alone cannot explain both DRT failures.

### Differential against MTG V25 and the native Evan DRT

The supplied 0.3.10 archives passed CRC checks (30 DRP members, 19 main DRT,
three standalone nest DRT). Their project version headers match V25. The
standalone 47-frame edit has two video placements from one source, no audio
edits, no multicam, no transitions and no markers. Its source still has an
embedded audio descriptor. Both cuts have motion filters absent on the V25
compound; the compound is not an identical standalone host control. The
standalone editorial setup and render-cache bytes already matched the V25
editorial record before this change.

| Record | Native evidence | Writer correction |
| --- | --- | --- |
| Project dictionary | Both DRTs have `GalleryRef` without a gallery member, a null byte array `TextRenderItemVecBA`, and no `RenderCacheVersion`. | Generate a fresh reference, distinguish null from empty, reserve the cache version and gallery member for DRP. |
| Configuration | Both DRTs have two independent `SmPTZRPreset` records at fields 43/45 and field 235 equals the 196-byte output section of their editorial setup. | Generate both presets and the matching 24/23.976 output block; check on read-back. |
| Video locator | All 102 V25 video records repeat the basename, include a locator UUID and have `BtVideoTime.Timecode`. These were missing from 117/117 main DRT and DRP video records and the standalone record. | Generate distinct audio/video descriptors and a nominal non-drop label from the source origin. Keep numeric media timing separate. Drop-frame display is not inferred. |
| Mixed-rate multicams | All 14 V25 multicams use the editorial setup, including three with independent 29.97 clocks and HD geometry. Evan confirms the split. | In DRTs inherit the editorial setup, retaining actual child rate and resolution. Do not substitute a project profile for an unrelated compound. |

The desktop regression compares regenerated DRT records directly with V25
when both private fixtures exist. This does not run Resolve. Remaining
differences include opaque project settings (including field 226), codec and
radiometry data unavailable offline, motion filters, and audio group layouts.
No workstation paths, codec guesses, private blobs or reference IDs are used
as defaults. A matching macOS crash report or Resolve diagnostic log is needed
to identify the failing import stage rather than infer it from structure.

The smaller Premiere project has 17 sequence objects: two editorial sequences
and 15 multicam sources. The previously working DRT contains one editorial
timeline, the 47-frame nest as a compound and 14 multicams. The extra Premiere
source named `Multicam` is not in that DRT. Both failed 0.3.9 archives contain
only the two stacked video edits in the nest, not the main edit.

Across all containers the working DRT has 394 multicam video placements, but
its 2,320 audio placements reference 2,281 audio pool clips and 39 video pool
clips by placement count, not multicam outputs. It is not a control for
switchable multicam audio. George and Evan supply single-selector examples;
Boomers supplies two stereo compound cuts with selector words 0x4001/0x4002.
Check routing and individual microphones separately from camera switching.

The 23.976 and 24 fps sequence setup records are generated from dimensions
and rate, not copied from a private project. Both regenerated nested archives
match the working MTG timeline's 359-byte setup. The original failed exports
also lacked the pre-conform extent and thumbnail records found on all 563
video placements in the working DRT. These are structural differences, not a
confirmed explanation for Resolve exiting. Verify import in Resolve separately.

Premiere may represent a polyphonic WAV as several mono media objects. The
local selector is zero on each; `StreamNumber` identifies the recording
channel. Group only matching paths, file keys, sample rates and durations.
Keep the physical index on the pool audio group, pointing at its own
`BtAudioInfo`, and the local selector on the edit. Use unambiguous Premiere
subclip labels, then local WAV iXML `INTERLEAVE_INDEX` and `NAME` after relink.
Pool aliases and edit names do not rename the recording or guarantee custom
names in Resolve's embedded-channel dropdown. The private report includes
one-based channels and labels; shared feedback contains only counts.

Offline, 38 of 134 split-stream records have a Premiere label. The source
contains duplicate media objects; those records cover 102 distinct path/index
pairs. A paired inverted balance with no explicit controls is interpreted as
right only beside a hard-left track with the same direct matrix. This reduces
unresolved layout cases from 931 to 92. All 92 are disabled cuts with a
unique hard-panned mono lane plus stereo contributors. The desktop retains
the disabled cuts on the mono lane and reports that re-enabling them will
not restore the mix. The other 25 selections point at an explicitly patched
empty lane. Preserve its silence and include that output in the source width.

The desktop regression now writes XML, a full DRP and two independent DRTs.
Read-back checks both editorial timelines, all 15 multicams and 262 assets
in the DRP. The main timeline has 492 video and 2,219 audio placements,
10 markers and 124 transition records. The 47-frame edit has two video
placements. In the DRP it is both an editable timeline and a compound source;
these are separate representations, not a third editorial timeline.

The desktop uses explicit review mode. The strict writer default remains
unchanged for unsupported inserts and grades. The UI and shareable feedback
count exceptions per archive; do not add DRP and DRT counts together.
The private report keeps affected IDs and original controls. In this project:

- 333 static restoration inserts and one master limiter are not applied.
- Two adjustment clips retain their LUT but not temperature/tint. Three centered
  rotations are written; check direction in Resolve. Fourteen motion stacks become position/zoom tracks.
- Four recording tails overrun the audio by less than one timeline frame;
  trim to the final available sample. Two mixed-rate out points differ by one
  timeline frame; extend the source if possible, otherwise shorten the edit
  at source EOF. Neither correction moves the start of the cut.

These checks run offline. Native import, relinking, audible routing, effects,
save/reopen and the cause of the previous Resolve exit are not verified.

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

The larger fixture is a **different** project from the two-edit desktop test.
The archive audit improved from 22 to 31 of 41 individual timelines after
correcting mixed-rate tails and recording origins, then to 32 after mapping clip volume.
Its full DRP remains blocked. Review 38 overlong source trims, two-output multicam
routing, two missing camera selections, 48 ambiguous or unassigned audio outputs,
two Shape graphics and a clip reverb. Four explicit nested outputs pass preflight.

For negative GoPro trims, require a matching media and sequence rate,
contiguous video spans covering exactly the recording duration, and a
frame-aligned sum of the media start and earliest trim. Rebase matching
video and audio trims together without moving record positions. Do not
clamp each negative trim to zero: the first frame of a split recording
and the remainder require different in points. Animated negative trims
still block export until the keyframe origin is established.

## Native archive writer

The first profile writes a Resolve 20 project document, media pool folders,
timeline handle, sequence container and tracks from the typed project. No
reference archive or prior manifest is required. A DRP adds a gallery and
includes unused assets. A DRT carries the selected timeline's media in Master.
Explicit Premiere links are encoded as reciprocal peer IDs; overlapping clips
alone are not evidence of a link. Native link behavior remains unconfirmed.
Before serialization the writer checks record IDs, timeline handles, sequence
parents, container ownership, track owners and placement media references.
The staged archive must also pass read-back before the destination is created.

Use 24, 24000/1001 or 30000/1001 fps timelines, whole-frame video cuts, absolute paths and known
source dimensions and durations. A 1x cut keeps its media rate separately from
the timeline clock. Each DRT has one editorial root. Nested video and multicam
sources have their own sequence containers. A multicam audio output requires
an unambiguous direct matrix and static balance feeding a mono lane or one
side of a centered stereo lane. Audible ambiguous mixes still block export.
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
For trimmed envelopes, evaluate linear segments at the visible boundaries
and exclude keys outside the cut. Keep the original keys in the inventory.
Audio edits retain fractional frame positions; read-back compares positions
at Premiere tick precision. Mixed mono/stereo placements retain selectors.
Constant Gain, Constant Power and Exponential Fade request 0, +3 and -3 dB
crossfade presets respectively. Custom Fade requests 0 dB. These are preset
approximations, not proof of matching curves. Listen across both sides of cuts.

Desktop review mode samples one linear mono/stereo clip Level envelope in source
frames. Gain is folded into the dB keys, not applied twice. Keys round to the
nearest frame; actual keys take precedence over calculated trim endpoints. Silence
uses −150 dB and ramps are sampled at frame intervals. Check subframe timing and
interpolation by ear. Strict mode still rejects interior automation. Both modes
reject conflicting authored keys on one frame and unsupported interpolation.
Unequal channel levels, active unmapped inserts and
non-unity mixer faders block native export except for the two explicitly
reported static insert cases above. Limiter, reverb and restoration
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
spatial handles, animated or off-center rotation, anchor, crop and opacity are not reproduced.
Centered static Motion rotation uses the opposite angle sign in slot 5. A single
key reads back as a constant. Motion and a centered animated Transform can
share one editable position/zoom track. When both animate, sample the combined
position and zoom on each visible frame. Unsupported stacks block.

The private inventory keeps effect order, enable state, parameter IDs, values,
key timing and raw wheel-vector values. A recognized static Lumetri input LUT
becomes a local Resolve correction on its original clip or adjustment clip,
never on the underlying footage. The node references a `.cube` **by filename**;
the LUT is not installed or embedded. Verify the LUT, color space and look in
Resolve. Animated grades, modified wheels, other basic correction controls and
multiple active LUTs block native export. The desktop exception for static
white balance is disclosed on each affected archive.
No numerical color-wheel equivalence or general node-tree conversion is claimed.
Other unsupported effects, proxies and mixing are not transferred.
Timeline markers use whole frames (rounding is reported), a minimum duration
of one frame and blue for unknown colors. Marker encoding requires `zstandard`
(included in the desktop build) or Python's `compression.zstd`.
CLI export requires `--allow-lossy`. The desktop keeps
the XML and reports archive failures independently.

Before saving, the writer reparses the staged XML and checks folder ownership,
reciprocal selection groups, active grade versions, marker owners, channel
bindings, and multicam selections against the referenced source tracks. It compares media IDs,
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
