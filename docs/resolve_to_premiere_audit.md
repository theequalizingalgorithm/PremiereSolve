# Resolve → Premiere conversion audit — 2026-12-20

## Current native read-back coverage

The editor confirmed Premiere playback and editability on earlier builds, including
GEORGE multicam switching and later Boomers markers, titles and adjustment keyframes.
The changes below have file-level regression coverage, not a new Premiere host test.

### Motion, markers and timing

- Resolve position, independent X/Y zoom and rotation are decoded separately.
  A bad axis produces a loss entry without discarding the other controls. Rich
  titles can carry their own motion block. Curved keys keep their sampled values
  and times, not their handles. Confirm interpolation in Premiere.
- Timeline markers can recover Premiere type, location, target and text cues from
  the Resolve custom field. Other Resolve custom text is carried as a named cue
  rather than appended to the editor's note. A Premiere save/reopen is needed to
  verify cue retention. Clip markers and arbitrary project metadata are separate.
- The reader accepts bounded `Sm2TimeMap` linear curves and holds with a known
  source clock, duration and zero map origin. It retains the points independently
  of clip trims. Two-point speeds use `PlaybackSpeed`; reverse trims add one
  source frame for Premiere's exclusive edge. Tests compare the actual source
  positions, not only the record duration. `37_retime.prproj` confirms the 50%
  control on a nested video placement, independent of normal-speed linked audio.
- Multi-segment video maps use the `TimeRemapping` → `TimeComponentParam`
  object graph from `25_time_remap.prproj`. Record ticks place each speed key;
  the values are absolute source seconds bounded by the child or media duration.
  The trim span follows record duration, not the difference in source positions.
  No extra cuts are introduced. See the [paired fixture checks](premiere_to_resolve_audit.md#paired-premiere-retime-references).
  Multi-segment audio, easing, host playback and frame interpolation equivalence
  remain unverified. Reverse, hold and quarter-speed tests use synthetic inputs.
  `TimeRemapping` follows the clip's `Source` reference. For forward ramps the
  writer adds 1× continuation to the source limit after the visible cut and a
  zero-origin key when the leading trim is identity. It does not extend a final
  reverse or hold segment this way. Constant reverse uses `PlayBackwards` plus
  an unsigned speed magnitude, not a negative `PlaybackSpeed` value.

- When a timeline declares 0 × 0, read its own versioned `SequenceSetup` timing
  geometry. Do not substitute another timeline's dimensions or source raster.
- `Timeline 2.drt` now reads at 1920 × 1080. Premiere read-back retains Dip to
  Black at frames 68–92 and Cross Dissolve at 151–175, with cuts at 80 and 163.
  Each transition references a filter and both neighboring clips reference the
  same transition. Only the default color profile maps to black. Custom curves,
  one-sided transitions and Fusion Camera Shake are not reconstructed.
- Unsplit two-sided 0 dB and +3 dB crossfades map to Constant Gain and Constant
  Power presets. Compare the mix and handles in Premiere; matching edit points
  do not prove equal loudness. Missing or ambiguous sides are reported, not rebound.
- Named and disabled tracks retain their names and mute state. Resolve rotation
  maps to Motion or adjustment Transform, with opposite sign and source-relative
  timing. Linearized keys still need a visual check.
- Complete reciprocal linked selections become Premiere links to timeline items,
  not master clips. Full-project read-back retains 826 groups for Boomers, nine
  for EVAN, four for GEORGE and two for Timeline 2. Offsets come from the edit,
  not media start time. Missing or conflicting members are reported rather than
  inferred from coincident cuts. Check linked trim and selection in Premiere.
- Multicam sources retain their media-pool folder. Timeline aliases are kept
  separate from master names and paths. A direct right-only selection from a
  stereo stream stays right-only after either DRP or DRT import and PRPROJ export.
- Fairlight filter 124, slot 95, linear source-frame volume keys become editable
  mono/stereo Premiere Level keys. The round-trip fixture compares all 13 levels
  and source positions, including silence and baked gain. Values between keys
  may interpolate differently. Stacked fades, unsupported key modes and levels
  outside the destination range are reported, not silently clamped.
- The standalone EVAN DRT now exports seven multicam video cuts and four verified
  boom edits. The other four audio selections refer to missing audio-info IDs.
  The WAVs have overlapping recording extents; neither duration nor filename
  proves the selected microphone. Six of eight linked groups survive in this
  standalone file; two incomplete groups are reported. This is not the EVAN DRP.

## Historical 0.2.3 investigation

**Status: Premiere rejected the installed desktop conversion of 92 Boomers**
with a damaged or outdated elements error. The exact Premiere build and whether
both package outputs fail are not yet known. The 0.2.3 candidate writes discrete
mono groups for multichannel recordings, per-cut channel references, track
faders, meters and stereo panners. It also carries forward source bins and
separates omissions from review notes. These differences from working projects
are not proof of what caused the rejection. Test both outputs in Premiere before
accepting this candidate. Measurements below describe the earlier build.

Historical open/playback reports apply to specific files, not to this writer. No
Adobe application or original recordings were available for this check. A successful
report means the file was written; it does not certify an edit or a playable mix.

## What runs now

1. [Detection](../src/premieresolve/detect.py) and [inspection](../src/premieresolve/readers/archive_inspector.py)
   identify the container. The [Resolve reader](../src/premieresolve/readers/resolve.py)
   joins media-pool records, sequence metadata and track XML by ID. The audio and
   marker readers handle separate binary fields; a readable archive alone does not
   establish that these decoded correctly.
2. The [model](../src/premieresolve/model.py) separates assets, sequences, tracks,
   instances, multicam sources and rational times. The [validator](../src/premieresolve/validation.py)
   checks model references. Inventory and relink operate on that model; filename
   matches are candidates, not proof of identity. No original media is embedded.
3. The [desktop worker](../src/premieresolve/desktop.py) writes the full DRP conversion,
   one file per editorial timeline, and a JSON report. [Selection](../src/premieresolve/converters/sequence_selection.py)
   follows nested and multicam dependencies. Compound and multicam sources are not
   standalone editorial exports. The [CLI](../src/premieresolve/cli.py) writes one
   requested output per invocation and requires explicit lossy opt-in.
4. The [native writer](../src/premieresolve/writers/premiere.py) creates a gzip XML
   object graph using class IDs, a version profile and bundled settings. The target
   is Premiere 26 (VideoStream 22, as in MTG), not the source Resolve version.
   Historical V7/V8 use VideoStream 23. No customer project template is loaded.
   [Premiere readback](../src/premieresolve/readers/premiere.py) is a partial parser,
   not Adobe's loader. FCP7 XML is a separate, limited writer, not a PRPROJ fallback.
5. Packaging scripts and the desktop workflow build platform-specific bundles.
   Existing packaged binaries predate these changes. Rebuild on the target OS;
   private projects and recovered historical snapshots are not runtime dependencies.

## Which examples matter

| Evidence | What succeeded or failed | What it does not prove |
|---|---|---|
| EVAN V7 and GEORGE V8 | Prior user reports of working native multicam, audio and relink. Full and individual projects are available. | General-purpose conversion, arbitrary channel layouts or current output opening. |
| Recovered V7/V8 scripts | Reused a V6 object graph, replaced media/editorial objects and pruned stale references. V8 handled fractional trims and per-clip dispatch. | V6 is missing. The scripts assume specific source rates, geometry, angle counts and two mono links. Their microphone sorting is not a selector decoder. |
| V45 Boomers | Premiere reported “PROJECT IS DAMAGED” despite 14,190 track items and structural checks. | No single root cause was isolated. The failed binary is absent; this comparison uses the preserved source and notes. |
| V46 repair | Tried changing initialization, media identity and overlapping lanes. | No confirmed open. Moving edits or copying another project's settings is not a verified repair. |
| Native MTG | 199 Premiere sequences provide independent class and track structure examples. | It is not a matching export of the Boomers edit. Its machine state, proxies and effects are not universal defaults. |
| Resolve XML | EVAN timing oracle and a separate interchange example alongside Boomers. | The nearby XML is not the Boomers edit. Importing Resolve's own XML does not validate this app's native or XML writer. |
| V27 editorial and later reverse snapshots | Useful evidence about source identity and channel selection in the opposite direction. | Not standalone DRP → PRPROJ writers. No reverse native writer is added here. |

## Changes and measurements

All 209 sequences across the two full checkpoints and MTG reference have video,
audio and data groups. The previous writer omitted data, sometimes omitted audio,
and reused the mixer's track ID for the first audio track. The writer now creates
all three groups, distinct track IDs, mixer connections, per-track panners,
transition containers, a persistent link container, master logging and node IDs,
mono/stereo master channel mappings, and a sequence zero point when known.
Empty containers do not recreate transitions or linked selections.

The reader now keeps an audio cut's own angle and group-zero lane selector separate
from the selected video angle. For a unique routed source lane and a 1× trim, the
writer intersects the cut with recording coverage, preserves sample offsets and
reports uncovered time. It leaves the source sequence and multicam video intact.
This produces editable recording clips, **not** a switchable multicam audio bus.
Unsupported selectors, ambiguous lanes and missing coverage are not filled using
the active camera or microphone names.

| Full project | Sequences | Used media | Video items | Audio before → now | Historical audio | Individual projects |
|---|---:|---:|---:|---:|---:|---:|
| GEORGE | 4 | 4 | 99 | 104 → 108 | 102 (V8) | 3 |
| EVAN | 6 | 12 | 152 | 150 → 159 | 160 (V7) | 5 |
| Boomers | 4 | 64 | 3,736 | 9,026 → 9,026 | 10,454 (failed V45) | 1 |

Counts include dependency sequences. All 12 outputs reopened in the local reader
with unique object identities and no dangling numeric or UUID references. On the
three full files, no same-track overlap or out-point beyond the writer's declared
source duration was found. Declared durations are not independent media probes.

- GEORGE: all 99 video ranges match V8 within one 48 kHz sample. In the Moment has
  two source tracks with two selectors each in opposite orders. Splitting both
  produces 12 rather than six audio placements. Check for doubled sound and pan.
- EVAN multicam edit: seven video placements and trims match the Resolve XML exactly.
  Eight audio edits now replace zero. Recording names and bounds match V7 within
  one 48 kHz sample **ignoring order**. The decoded order is LAV then BOOM, unlike
  V7's name sort. Check this in Resolve and Premiere. The PULL timeline specifies
  one lane, not the two manufactured by V7. Its selected source has about 276.57 s
  outside coverage; silence needs editorial review.
- Boomers: one editorial timeline and three compounds, not four editorial exports.
  The earlier full report flagged 56 omitted generators and one inferred source range.
  Multi-channel recordings, mixing, markers, title content, transitions, effects,
  disabled tracks, bins and unused media still need review. Do not treat V45's
  higher item count as a target independent of the actual routing.
- Standalone EVAN DRT: the earlier reader rejected its 0 × 0 resolution. See the
  current sequence-setup and microphone checks above.

## Boomers desktop regression — primary acceptance case

The editor confirmed visible markers, working titles and adjustment keyframes
in 0.3.5. Marker colors were close enough. All nine source timeline markers
have names but empty note fields. The writer now repeats the name in Comments
only when the Resolve note is empty. Test populated notes separately.
The returned 0.3.4 project retained a literal plus in both the filename and
path. Verify Premiere's Locate search with the new literal path and disk title;
the application's folder search is separate from Premiere's search.

The editor reported that the 0.3.4 export worked except for markers and titles.
Both returned projects contained nine sequence marker records despite none being
visible in Premiere. The revised writer follows the native reference: the
sequence owns the collection, nested video instances reference it, and the
sequence master clip does not. Check Marker 6 at frame 15,270 (01:10:36:06
with the one-hour start at 23.976 non-drop). Readback alone cannot verify visibility.

Both export paths now test 55 Resolve Rich titles, including one multiline
title, against the active text rather than the default template. Check the
graphics for editability, font substitution, size and placement in Premiere.
The Fusion CallOut has no usable active text and is not reconstructed.

The editor confirmed good framing in both EVAN and GEORGE with 0.3.3. Boomers
had occasional cropping, ineffective adjustment layers and an audible sync
discrepancy. The returned export matches all 9,014 audio record ranges and
9,013 source trims. The other trim, a retimed chime near 09:59.933, was zero
instead of approximately 2.628 seconds. Its source start is now mapped, not its
speed. This does not establish a global offset; do not shift dialogue by default.
The writer now uses Transform rather than intrinsic Motion for the 76 adjustment
clips. Check the composite in Premiere, plus 63 main-timeline gains (65 across
the project) and 148 clips with volume fades. Native playback and visual
comparison remain necessary.

The editor confirmed Premiere playback and general editability, and GEORGE
multicam switching. The tested export still lacked editable Motion controls,
displayed zoomed footage, showed no timeline markers, and contained adjustment
layers without their treatment. Media relinked successfully after searching.

The subsequent local writer maps source geometry, fit, and observed Resolve
position/zoom records. Tests check GEORGE's 50% scale and Boomers' 76 adjustment
transforms (63 animated), not Premiere rendering. Compare framing, vertical
position, adjustment-layer compositing and interpolation in Premiere. Check all
nine Boomers markers against the report's timeline-relative frame numbers;
one-frame markers are emitted as point markers. A successful internal readback
alone did not establish visibility in the previous release.

The editor confirmed the 0.3.1 full export opens in Premiere but reported incorrect
camera choices, partial relinking and missing layers. The returned full project
contained 64 media items and no muted edits. The DRP stores stacked camera edits,
not explicit multicam sources. Interpret item flag `0x02` as disabled (1,066 video
and 7,827 audio items); compare playback against Resolve before accepting this mapping.
The updated writer retains 78 media identities, including 13 video paths recovered
from the pool, and writes 76 adjustment layers.
Compound Clip 1 contains two audio edits. Compound Clip 2 contains only a Solid Color
generator and still exports empty; relinking footage cannot restore it.

The XML beside the DRP spans 18,835 frames at 24 fps and shares no file names
with the decoded media pool. Boomers' main timeline extends to frame 463,284 at
24000/1001 fps. Do not compare these as two exports of the same edit.

Run `PYTHONPATH=src python -m unittest discover -s tests -p test_native_references.py -k boomers -v`.
The test invokes the desktop export worker without a graphical display and reads
both outputs back. It compares sequence geometry, frame rate, zero point, track
order, supported clip kinds, title text, markers, media or nested sequence names, record ranges
and known source trims to the decoded DRP model at Premiere tick precision.
The full project contains four sequences; the standalone edit contains three,
including the two referenced compounds. The main edit has 30 decoded tracks.
This does not independently verify the Resolve decoder, audio playback or Adobe's loader.

## Reproduction and release gate

Run `PYTHONPATH=src python -m unittest discover -s tests -v` from the checkout.
[Reference tests](../tests/test_native_references.py) skip when the private files
are absent. Synthetic tests exercise ambiguous audio, gaps, exact sample trims,
master IDs, track groups and timecode. Keep fixture files and reports private.

1. On a copy, open the **full 92 Boomers project** in Premiere Pro 26 first. Record
   exact build, OS, error text and whether the failure precedes the relink prompt.
   Compare the standalone Timeline 1 output next. If both are rejected, compare
   a blank sequence, a single video clip, a mono WAV and a
   nested cut separately in that same build before changing more schema fields.
2. Relink originals. Compare first and last frames, cuts, sync and waveforms at
   audio-angle changes. Solo each microphone independently. Switch video without
   changing audio, and drag the multicam source into a new sequence.
3. Check all full and individual projects for expected bins, sequences, dependencies,
   track order, timecode, routing, missing media and omissions listed in the report.
   Save as a new file, close and reopen. Use EVAN as a known-opening control.
4. Do not promote the writer based on XML validity, item counts or local readback.
   Reconcile every material difference against the original edit and record native
   acceptance separately for each supported build and scenario.
