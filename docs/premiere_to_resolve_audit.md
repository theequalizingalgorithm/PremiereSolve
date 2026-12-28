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

## Cross-stage audit — 2026-12-20

Motion + Transform stacks now account for both pivots, both rotation angles,
independent zoom and the source-to-sequence pixel ratio. Adjustment layers use
the sequence raster, not a guessed footage size. For animated combinations the
writer samples visible whole frames, up to 100,000 frames, and writes one native
transform. This preserves sampled geometry, not two separately editable effects.
The adjustment regression checks an off-center 50% zoom rotating through 90°
over 48 frames and reads all 49 rotation samples back in Premiere coordinates.
Inner rotation combined with nonuniform outer scaling can require shear and is
not approximated. Explicit skew, third-party effects, arbitrary node grades and
Bezier/hold interpolation are not solved by this transform mapping.

Timeline marker type, target and location travel as custom metadata, not Resolve
actions. Resolve timeline marker positions and durations are still whole frames.
Speed changes, reverse, holds and piecewise-linear ramps are checked against the
native time-map decoder. Animated effects on retimed clips, pitch preservation
and optical-flow equivalence are not covered by those checks.

The bidirectional regression fixture checks a six-frame audio offset at 24 fps,
a renamed right-channel edit and the original media identity through both DRP
and DRT. Duplicate or incomplete Premiere link groups are not reduced to smaller
linked selections. A dangling object reference remains an input error. Native
archive verification checks reciprocal peer IDs against the intended timeline
items. The clip-volume fixture also reads the exported Fairlight envelope back
through Premiere and compares sampled levels on the source clock. This tests
clip automation, not track faders, buses, plug-ins or the audible mix.

The five V8 full-project blockers are not a fidelity score. The measurements
below include source sequences and alternate versions, not just shots audible
or visible in the final cut. No new Resolve host import is established here.

### Reproduced discrepancies

1. **Timeline-only DRP loses dependency media.** V8 editorial timeline 6,
   `MTG_V4.1 old`, has 246 planned media IDs. The [planner](../src/premieresolve/converters/resolve_plan.py)
   inventories historical IDs but excludes 25 needed candidates from this
   dependency set. The [desktop fallback](../src/premieresolve/desktop.py)
   removes those assets before review, unlike DRT export. Replaying the same
   subset selection produced 38 trim failures. Including those 25 IDs in the
   asset and bin filters wrote a structurally validated timeline-only DRP.
   Fix the dependency closure before following associated audio references;
   regression-test both packages using a witness outside the selected timeline.
   Keep the original media ID and report the substitution. This does not prove
   the historical picture is correct or unblock the entire V8 DRP.
2. **Editorial pan is lost.** On the linked-edit writer fixture, setting the
   same audio track's static balance to 0, 0.5 and 1 produced byte-identical
   `FLStudioModelBA` records and no pan-specific issue. The [studio writer](../src/premieresolve/writers/resolve_mixer.py)
   receives widths only. The reader also treats non-centered or animated
   stereo-to-stereo panners as unknown. Distinguish unknown, centered, static
   and automated pans before writing. Verify with isolated left/right tones.
   All occupied editorial audio tracks in these inputs were centered (15 and
   275 respectively). Hard pans in source sequences can represent channel
   selection; do not apply that pan twice.
3. **Custom fades collapse to one preset.** Each project contains seven distinct
   `FadeShapeValue` settings. All 22 small-edit and 167 V8 Custom Fades request
   the same 0 dB preset. Four and 33 transition alignments respectively are
   neither endpoints nor exact midpoints in source time. Inspect rounding and
   actual cut positions: the writer uses the cut for ordering, but explicit
   read-back checks only span, preset, alignment class and position, not the
   exact cut against adjacent edits or the gain curve. Test asymmetric fades
   with different slopes and subframe audio boundaries, not just preset names.

### Fidelity and validation gaps

| Measured at source or review preflight | Smaller MTG edit | MTG V8 | What the count means |
| --- | ---: | ---: | --- |
| Clip marker entries / placements carrying markers | 615 / 352 | 4,181 / 3,573 | Inventory only; repeated source markers are not unique notes. |
| Sequence marker entries | 13 | 48 | Separate from clip markers. Read-back compares text, timing and custom data, not color. |
| Motion trim notices | 141 | 1,017 | Keys outside visible trims; verify values at edit boundaries, not confirmed framing errors. |
| Clip restoration / master limiter not applied | 333 / 1 | 3,306 / 10 | Review-mode omissions, distinct from the blocked reverb. |
| White balance not applied | 2 | 8 | A LUT node is not a complete grade. |
| Enabled GoPro Reframe effects | 4 | 0 | All four are on enabled source placements. Check angle framing, not just the main timeline. |

- **Selection provenance:** the [reader](../src/premieresolve/readers/premiere.py)
  replaces an unavailable explicit angle with `None`. The writer can then infer
  the sole populated lane. Keep invalid, absent, explicitly disabled and
  master-inherited states distinct. This is a separate risk from the two V8
  placements with no selection field. Never infer a camera solely from mute.
- **Source versus target verification:** reciprocal links can still describe
  the wrong group. Compare the intended member sets and offsets against the
  emitted links after intentional expansions. Include marker color after palette
  mapping and title/generator position and scale in semantic read-back.
- **Reporting:** the private plan evaluates clip levels without review sampling,
  while native review uses a timeline sample rate. The two can disagree on
  whether an envelope blocks export. Label strict versus review outcomes.
  The shareable summary omits `trimmed-motion` and `transition-preset` counts;
  the old reader warning that routing is not decoded is too broad. Surface
  skipped reader objects independently of XML status and retain private IDs.
- **Coverage:** both projects exercise only 24000/1001 and 30000/1001 sequence
  clocks. Neither validates all rates, surround, HDR grade equivalence or host
  stability. A stereo strip match cannot establish those behaviors. Keep the
  last known host failure as the release baseline until a fresh import, save,
  close and reopen succeeds on Resolve 20 and 21.

## Signal paths and media evidence

The private `audio_graph` describes the source, not a promise of Fairlight playback.
Nodes identify media streams, individual selections, gain, ordered inserts, tracks,
patches, buses, masters and sequence outputs. Edges retain channel selections and
the overlapping source intervals for nested outputs. Times are exact seconds;
indexes are zero-based. Muted and disabled contributors remain visible. An empty
track explicitly selected by the source matrix is informational, not a lost mic.
An unknown matrix or balance is not evidence of silence. An audible mix that
cannot be represented by one selector must not be reduced to one microphone.
In the desktop MTG edit, 92 disabled cuts now have 204 additional synchronized,
disabled contributors on six linked mono tracks. These are native placements,
not a reconstructed Fairlight summing bus. Check linked enable, trim, audio
follows video and perceived level in Resolve. Only direct, hard-panned and
centered stereo sides qualify, with a default parent fader and no active clip
effects or overlapping transitions. A centered mono mix needs a measured pan law.
The graph retains raw control values, automation clocks and output speaker order.
Six unnamed channels do not establish 5.1. An unverified speaker layout or
automated mixer fader is not silently converted to a stereo clip gain.

### Native stereo mixer profile

The [studio writer](../src/premieresolve/writers/resolve_mixer.py) constructs an
`FLStudioModelBA` for each editorial timeline with audio. It takes the final XML
track order **after** companion tracks are added. Mono occupies one cell, stereo
two; the right cell continues the preceding strip rather than owning a track.
The 491-row profile includes three fixed 48-cell banks. Four main-bus records
bind to the number of logical strips, not the number of physical channels.
Do not inject a separate editorial mixer into each multicam or compound source.

The [format defaults](../src/premieresolve/writers/resolve_mixer_defaults.py)
use local Resolve reference measurements, not a donor project at conversion time.
Client and bus data include opaque fields; workstation-specific output patching
is not reproduced. This is a neutral stereo main, not a translation of arbitrary
submixes, inserts, automation or surround. Before distribution, review the opaque
defaults and check import, bus meters, left/right isolation, mute, unity gain,
save and reopen on both Resolve 20 and 21. Use distinct tones on each input,
including a repeated cut selecting different channels from the same recording.

For Premiere relinking, compare available WAV sample metadata and MOV/MP4
geometry and sample counts before ranking spelling and folder matches. Prior
filenames in the project can supply candidates when the file was renamed;
these require matching sample-count evidence. A camera filename, dimensions,
recording length or Premiere file key alone does not prove content identity.
Unknown properties are not positive evidence. Variable-rate, edited and
fragmented containers can require manual confirmation.

## Color reference checks

With the desktop dependencies installed, run
`python -m premieresolve.color_reference premiere.png resolve.png` on the same
frame exported at the same dimensions in the same tagged 8-bit RGB output space.
Record the source profile, timeline and output transforms, levels, application
versions, and effect values. Compare a neutral baseline first, then one control
at a time across multiple values and held-out images. The tool reports per-channel
peak and RMS code differences, changed pixel counts and bounds. It does not
convert profiles, measure perceptual distance, certify HDR, or derive an editable
grade. Unverified grade parameters remain unapplied and must be reported.

Generate a tagged 512-patch chart with a neutral ramp using
`python -m premieresolve.color_reference --chart chart.png`. Use the chart for
training and a separate shot for validation. For each image, export ungraded
frames from both hosts, a Premiere frame with one source control changed, and
Resolve frames at multiple candidate settings. Use identical output settings
and preserve profile tags. Run `python -m premieresolve.color_reference --calibrate sweep.json`.
Example manifest (illustrative settings, **not** a mapping):

```json
{
  "control": "one isolated control", "source_value": 1, "peak_limit": 2,
  "training": {
    "premiere_neutral": "chart-p0.png", "resolve_neutral": "chart-r0.png",
    "premiere": "chart-p1.png", "candidates": {"0.9": "chart-r09.png", "1.1": "chart-r11.png"}
  },
  "validation": {
    "premiere_neutral": "shot-p0.png", "resolve_neutral": "shot-r0.png",
    "premiere": "shot-p1.png", "candidates": {"0.9": "shot-r09.png", "1.1": "shot-r11.png"}
  }
}
```

The neutral renders must match exactly. Training chooses the unique minimum RMS;
the held-out frame cannot influence selection. Both must pass the peak limit
in every channel. A result is one sampled point in this output configuration,
not a fitted curve. No paired host renders are in the current fixtures.

## MTG timeline, compound and channel audit

Premiere stores timelines, nests and multicam sources as sequence objects.
The old reader classified every non-multicam sequence as an editorial timeline.
The corrected default classifies ordinary sequence references as compound
dependencies, including those inside multicams. A top-level edit is not inferred
from the item's name, bin, track count or ability to open in Premiere. When a
source is used both as a switched camera group and a plain stack, the native
writer creates separate multicam and compound objects for those placements.
The two objects are not live-linked in Resolve. A referenced edit also intended
as an independent delivery cannot be identified from the nesting edge alone.

**0.3.11 host result: Resolve still exited on import.** The returned `(2)`
package contains a DRP and two DRTs. Its ZIP checks passed; that does not
establish that any of the three opens. No crash trace is available. The
positive MTG control is the previously opened V25A DRT, not an independently
generated DRP. The following changes are in the general writer, not repairs
to the returned files. No reference archive is required at runtime.

### Post-0.3.11 differential

1. **Project initialization.** Compare decoded setup records, not compressed
   sizes. Field 226 is a 9,681-byte display catalog, identical in V25A, the
   Evan DRT, and the George, Evan and Boomers DRPs. The writer serializes 13
   targets, six mastering displays and algorithm settings from typed values.
   This explains much of the size gap; it does not prove the catalog caused a
   crash. Field 36 contains workstation-specific data. Only portable settings
   are generated. The desktop path compresses setup using Zstandard.
2. **Source clocks.** The two 47-frame cuts in the standalone DRT used
   482.482 seconds, the exclusive duration of 14,460 frames at 30000/1001.
   V25A stores 482.4486333333 seconds, the time of frame 14,459. Source-backed
   placements now use the last-frame endpoint, retaining exclusive edit ends.
   Embedded audio uses the source video clock; standalone audio uses its
   sample duration and the edit clock. Multicam maps retain the five-value
   layout observed in George and Evan. V25A used shorter maps, so these are
   not identical representations. Read-back checks the map against its pool
   owner and checks the original trims, not just a file-wide clip count.
3. **Offline media.** Read Premiere FourCC and original profile independently
   of file availability. The standalone source now matches V25A's basename,
   codec, frame-size field, radiometry, frame count and timecode. Only observed
   ProRes, AVC and XAVC combinations have descriptor mappings. This is not a
   Lumetri grade or an inference of RAW decoding settings. V25A has custom
   synchronized microphone groups and audio codec metadata not demonstrated
   by the standalone Premiere stream. Do not copy those bindings or assume
   PCM bit depth from a filename.
4. **Timeline and effects.** All 119 audio tracks across both reference DRTs
   set `ExcludeTrackFromSequenceCaching`; native DRPs did not. Initialize the
   DRT flag even on empty tracks and use a typed editorial cache clock. Keep
   motion on both cuts. Check slot order, constant encoding, key lengths,
   frame order and finite values. Rich titles use the native type-48 header.
   V25A has no `FLStudioModelBA`; it does not establish mixer equivalence.
   Ten mixer records in Boomers, George, Evan and the Evan DRT validate the
   compressed length, client directory, processor and port name tables and
   per-channel row widths against the XML tracks. Boomers has 19 tracks but
   37 channels; its 494-row variant is a read-side control, not the authoring
   profile. The nine 491-row models pass strip ownership, stereo pairing and
   bus binding checks. Eight have byte-identical strip tables to regenerated
   defaults. The other has nondefault strip values, not a proven fader mapping.

### Second differential: Boomers DRP and V25A DRT

The comparison uses a fresh desktop export of the MTG Premiere project. Boomers
is a control for native structures, not a target cut list or project version.

| Record | Working controls | MTG writer correction |
| --- | --- | --- |
| Video proxy descriptor | All 46 Boomers and 102 V25A video records have integer `DataManagerID=50`. | Initialize this field on all 117 video descriptors. This does not create a proxy file. |
| Compound sizing | All three Boomers compounds and the V25A compound carry a custom ID 100 preset with an empty JSON object. | Serialize an independent preset on each compound, separate from project settings. |
| Physical stereo groups | All 68 Boomers and seven V25A stereo groups declare unsigned `Type=0`. Boomers declares non-default sample rates on the group. | Previously 0/86 stereo groups typed; now 86/86. Write non-48 kHz rates explicitly (eight MTG groups). |
| Audio selection | All 9,026 Boomers and 2,320 V25A audio placements agree with the first selector group. Boomers has 6,788 nonzero indices. | Previously six MTG cuts had a nonzero selector but `MediaTrackIdx=0`. Validate group, local channel and index against the actual pool record. A separately exposed microphone still uses local group zero. |
| Multicam tracks | V25A has 95 video/audio pairs in 14 sources with matching `Camera N` IDs; George and Evan also pair them. The audio subtype is adaptive (256 plus width), not conventional mono/stereo. | Map placement selections and tracks together. Use adaptive two-channel lanes for the writer's current mono/stereo selections. Preserve unmatched tracks with empty counterparts rather than deleting media, duplicating sound or deriving audio from the selected picture. |

Before alias reconciliation and adaptive recording grouping, DRP and DRT read-back each found 117 initialized video descriptors,
86 typed stereo groups, zero selector/index mismatches in 2,296 audio cuts
across all containers, and 395 video camera selections. The working DRT has
394 selections. The initial pairing created 225 pairs, including 152 empty
video lanes. The extra slots came mostly from Premiere's mixer layout, not
additional microphone recordings.

After resolving every placement, the writer excludes only trailing empty audio
slots beyond the last retained lane. It protects video tracks, selected silence,
placements, interior gaps, transitions, custom names, inserts, automation and
non-default routing. It reports excluded slots and mute counts per source.
Three 52-track sources each had 38 such slots, and a fourth had two. Removing
those 116 slots before pairing leaves 109 pairs, with all 73 occupied video and
38 occupied audio lanes. Of the 14 pairs above V25A's 95, 11 belong to the
additional `Multicam` source and three are original video lanes in `GAMEPLAY
SCENE 2` (14 versus 11). No source names or target counts drive the conversion.

Before/after DRP and DRT comparisons matched 3,029 timeline items per format
by sequence, track, source name and path, timing, selector, angle and flags.
These include 1,023 multicam audio selections. This is not a playback test.
The pairing is structural, not evidence of an editorial pairing. Check
independent audio, audio-follows-video and the 36 remaining empty video lanes
in the angle viewer. V25A instead grouped channels into
wider adaptive tracks and referenced recording clips directly on the timeline.
Do not infer its microphone names or reproduce that routing by dropping the
Premiere audio selections. The offline test recovers 38 of 134 WAV stream names;
the remaining labels need recording metadata or editor confirmation.

### Native dissolve differential

The editor confirmed the 0.3.14 MTG camera and dissolve fixes. The subsequent
change retains the same default filter bytes and maps static Premiere Start/End
percentages into normalized progress endpoints for two-sided Cross Dissolve
and Dip to Black. The private plan includes these endpoints. File round trips
cover partial and descending ranges, an off-center cut, and the original native
24-frame records. Animated or malformed endpoint controls are reported, not
treated as verified equivalents. Check partial ranges and preset easing in the
host before claiming visual parity. The [inverse audit](resolve_to_premiere_audit.md)
tracks the new Premiere-side checks separately.

Resolve's `Timeline 2.drt` has two centered 24-frame transitions at absolute
frames 86468 and 86551. Both have `AlignmentType=2` and `Position=2`, not
the writer's former video default `Position=1`. Both encode start frame in
field 21 of the base record and a compressed 44-byte settings record.
The filters distinguish the effects: Cross Dissolve uses type 18 and slot 4;
Dip To Color Dissolve uses type 22 and slot 3 (zero-based). Parameter 139
progresses from 0 at local frame zero to 1 at the transition duration.

The writer applies these profiles to adjacent two-sided dissolves only,
retaining the original cut and scaling the end key to the actual duration.
An explicit one-sided fade must not blend an adjacent clip. The MTG edit
has three dissolves (start/cut/duration: 30/35/18, 79/90/24, 128/143/30).
The first two are asymmetric; confirm them in Resolve along with the third
cut into a multicam. The reference does not establish an exact Premiere
Ease In/Out curve equivalent or which missing field caused the black dip.

### Third differential: match individual cuts, not archive totals

The 0.3.13 camera investigation matched 391 editorial switches to V25A by
track, start, multicam name and selected angle. Three further switches feed
the George, Evan and Nigel GoPro sources into `SCENE 3 ALL`. None of these
counts establishes that Resolve can decode or relink a given camera.

Of 102 video paths, 19 MXF video locators lacked the reference codec, frame
size and XAVC flags: nine `avl0` (C) and ten `xi41` S-Gamut3.Cine (D).
The writer now maps the observed UHD MXF profiles to `xavcRaw` and
`xavc_intraRaw` respectively, without inferring settings from filenames.
The test compares all 102 locator codecs, flags, frame sizes and scalar
radiometry fields. Camera-specific nested radiometry records are not copied.
The private archive report lists source placements per angle. A `camera-gap`
warning identifies a selected cut without continuous enabled coverage on its
lane or nested multicam. It does not fill gaps or switch cameras. The writer
rejects direct camera placements whose directory or filename disagrees with
the referenced pool locator, without needing the media online.

The editor identified C and D as missing. Saved 0.3.10–0.3.12 DRTs also
lack those descriptor fields, so the discrepancy alone does not explain
why the cameras worked previously. The rebuilt offline DRP and DRT each
match all 26 V25A C/D placements (13 per camera) by multicam, angle, pool
path, track and clip flags, timing and rate. Three additional placements
belong to the retained inner `Multicam` and match `GAMEPLAY SCENE 2`.
The editor reports that Resolve can find C/D files but does not complete
the Media Pool relink. The old writer declared a single multichannel stream.
V25A instead has 116 indexed mono PCM tracks across 19 MXFs. For the two
observed UHD profiles with 48 kHz audio (four channels on `xavcRaw`, eight
on `xavc_intraRaw`), infer this layout and the reference PCM depth code 2.
Premiere supplies channel count and rate, not an independent depth check.
Keep one pool item per file and require identical embedded and video paths.
Compare source timecode, frame count, rate, stream index, width, format,
start at sample precision and duration in both exports. Exclude generated IDs
and file-specific MXF metadata present on only two reference recordings;
do not synthesize source Mob IDs. Host verification still needs direct pool
playback after relink, then the same shots inside the multicam angle viewer.

* V25A's 447 ordinary video placements match the generated DRT by track,
  start and duration. Premiere also supplies 43 adjustment clips and two titles.
  The 395th switched placement in 0.3.12 was inside `GAMEPLAY SCENE 2`: it
  pointed to `Multicam` on a single video lane even though the parent edit
  switches between ten lanes. Both pool objects remain. For an unprocessed,
  full-span wrapper with matching clocks, raster and explicit outer angle
  selections, expose the inner camera tracks on the outer source and retain
  its audio. The 394 editorial camera selections stay intact. All 27 camera
  clips match V25A by angle, filename, start and source in-point. One mixed-rate
  end differs by one frame; check it against the Premiere edit.
* The 117 Premiere video identities describe 102 distinct paths. Five pairs
  match except for identity; ten also have a proxy on just one identity.
  Share a descriptor only for the same absolute path, bin, name, interpretation
  and compatible proxies. Source inventory retains the aliases. Proxy media
  attachment is not implemented.
* Before adaptive grouping, the apparent 24-placement audio deficit was
  **25 more editorial placements and 49 fewer internal placements**. V25A
  has 2,194 editorial and 126 internal placements. The writer had 2,219 and
  77. All 2,194 editorial starts match by track. Three music tails end at
  fractional source boundaries instead of whole frames. The extra 25 are
  selected silent outputs, not 25 new audible cuts.
* Four complete linked WAV groups (43 mono placements) now use four native
  adaptive placements on 10- and 11-channel tracks. The 39-record reduction
  is internal only. Keep one pool entry per recording. Reject lane grouping
  for unmatched trims, non-default faders, custom lane names, offsets, different
  gain or processing, partial links or inconsistent recording identities.
  A parent cut selects an independent local channel; use its known microphone
  label only for an unambiguous recording span without a custom instance name.
* The desktop regression follows all 998 non-silent switched audio cuts to
  their WAV placements and compares source path (case-insensitive), source-in
  and physical channel to V25A's direct references. The post-dating WAV has
  different extension case. Keep Premiere's spelling. The other 25 cuts must
  point to empty lanes. The writer does not synthesize V25A's camera-specific
  synchronized WAV copies or infer missing microphone names.

This does not validate Fairlight playback, audio-follow-video behavior, or
Resolve's handling of a multicam nested inside another multicam. In particular,
test switching away from the first picture angle while monitoring an isolated
microphone, and check the previously disabled mix outputs before re-enabling.

**Host acceptance order:** Import the main DRT in a disposable project, then
the DRP as a separate project. Each should expose one editorial timeline.
At frame 19,607 relative to the start of MTG_V1, open the compound on V2.
Verify both 47-frame layers on V2 and V3, their independent transforms and
the shared media source. Check multicam switching separately. Save, close,
reopen and verify microphone routing, relink, sync and framing. Neither CRC
nor internal read-back counts as a Resolve 20 or 21 pass.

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
when both private fixtures exist. This does not run Resolve. See the
post-0.3.11 differential for follow-up work on setup, media and motion.

The smaller Premiere project has 17 sequence objects: one editorial timeline,
one compound source and 15 multicam sources. The previously working DRT contains one editorial
timeline, the 47-frame nest as a compound and 14 multicams. The extra Premiere
source named `Multicam` is not in that DRT. Both failed 0.3.9 archives contain
only the two stacked video edits in the nest, not the main edit.

Treat source type, placement mode and selected angle separately. In this Premiere
file 391 video placements have both source and clip multicam flags. One more
(`Multicam`, selected track index 9) has only the clip flag. Three Scene 3 GoPro
placements have only the source flag, no explicit selection, and matching
multicam pool entries in V25A. Treat those selections as inferred, not authored.
An explicit false clip flag overrides an enabled master even with a stored index.
The remaining sequence-backed video placement has neither flag nor an angle;
V25A stores it as `Sm2MpCompoundClip`. These are observed serialization rules,
not a guarantee that every nested edit is intended solely as a compound.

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
The writer binds indexed streams by path, sample rate, sample count, start
and channel count independently of whether the lanes can be combined. Each
recording keeps its physical filename, one `BtAudioInfo` and all channels.
Each placement selects its physical channel or adaptive bank. Project-only
conversion uses unambiguous Premiere labels on explicit mono selections,
including individual selections within a single multichannel stream. If the
editor enables Auto media or supplies media folders, local WAV iXML `INTERLEAVE_INDEX`
and `NAME` can supplement or correct those labels. Preserve custom instance
names separately. Clip labels do not guarantee custom
names in Resolve's embedded-channel dropdown. The private report includes
one-based channels and labels; shared feedback contains only counts.

Offline, 38 of 134 split-stream records have a Premiere label. The source
contains duplicate media objects; those records cover 102 distinct path/index
pairs. A paired inverted balance with no explicit controls is interpreted as
right only beside a hard-left track with the same direct matrix. This reduces
unresolved layout cases from 931 to 92. All 92 are disabled cuts with a
unique hard-panned mono lane plus stereo contributors. The desktop now retains
those additional sides as linked placements. The other 25 selections point at an explicitly patched
empty lane. Preserve its silence and include that output in the source width.

The desktop regression now writes XML, a full DRP and one DRT.
Read-back checks the editorial timeline, compound, all 15 multicams and 128 native assets
from 262 source records in the DRP. The main timeline has 492 video and 2,423 audio placements
(2,219 originals plus 204 companions),
10 markers and 124 transition records. The 47-frame edit has two video
placements. It appears only as a compound source in both native outputs.

The 0.3.12 host test opened the standalone timeline but reported no visible
timeline in the project. The DRP contained a timeline handle and a timeline
in `Root Bin/CUTS`, but no parent folder listed its children. Native Boomers
and EVAN store an ordered dictionary of child folder `DbId` values in field 2
of the parent `FieldsBlob`. The writer now emits that index and checks both
directions, including direct pool registration of timelines and multicams.
The DRP requests expanded ancestor bins for sequence items. Read-back walks
the validated folder graph from Master and compares timeline and multicam names
and multiplicities with the source. The desktop summary and private JSON show
the actual bin paths; shared feedback includes counts only.
Verify visibility, switching and save/reopen in Resolve, without first importing
a DRT. The 0.3.12 report found 0/262 source records locally. This is expected
for a transfer between machines, not an export failure. A name stored only in
the WAV cannot be recovered from the Premiere file. Do not substitute another
recording's microphone name based on channel number, scene or track position.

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
| Editorial timelines | 33 |
| Compound sources | 8 |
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

The larger fixture is a **different** project from the desktop test. Four
ordinary nests and four stringouts used by multicams previously counted as
independent exports. Under that older classification, the archive audit
improved from 22 to 31 of 41 individual sequences after
correcting mixed-rate tails and recording origins, then to 32 after mapping clip volume.
The 6,471 sequence placements select 6,482 outputs: 6,129 routed, 313 explicit
empty-track selections and 40 declared but unpatched. Of the previous 50 unknowns,
40 are outputs 11–20 on two 20-output mixes with no matrix feeds, two select an
empty stereo source, and eight have an explicit centered stereo path. Preserve
the silence rather than substituting a microphone. Seven two-output selections
now resolve to the left and right sides of one lane.

Review-mode export wrote and structurally checked **30 of 33 editorial DRTs**.
Two graphics on V4 at frame 12,752 and a reverb on A14 at frame 2,144 block
three timelines. The full DRP also includes two unreferenced multicam sources
with muted V2 placements at frame zero. Both have 11 populated video lanes
but no selected angle. Do not pick Camera 1, convert to a compound, remove the
sources or drop the reverb/graphics to manufacture a successful export.

The 38 overruns each have a unique historical source candidate. Review mode
requires a matching absolute history path and edit label, a second shared full
path, an independent placement in another sequence with identical in/out times,
and sufficient duration. Linked and retimed cuts are excluded. Original IDs stay
in the inventory; substitutions are reported and require picture review. The
eight simultaneous mono mixes are on muted tracks. Review mode preserves their
contributors on linked muted tracks and flags level verification before unmuting.
Audible centered mono mixes still require a measured pan law.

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

Use whole-frame video cuts, absolute paths and known source dimensions and durations.
The rate registry in `writers/resolve.py` covers 29 integer/fractional timeline clocks;
only 24 and 24000/1001 have explicit output setup presets. Other rates carry a
project label and sequence clock without a fabricated output preset. A cut keeps its media rate separately from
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
playback and timecode display in Resolve; the archive check verifies the
sequence clock, not the project's timecode display mode. At 29.97 and 59.94,
explicit DF metadata drives source labels and the XML timeline timecode. The
native timeline DF display switch is not established.

### Timing and editorial metadata checks

The Premiere reader distinguishes `Clip/PlaybackSpeed` from the separate
`TimeRemapping` → `TimeComponentParam` graph. The latter's ordinates are
source positions in seconds, not speed percentages. The private inventory stores
record/source point pairs as rational seconds. An unreadable curve blocks its
native export rather than silently becoming a 1× cut. Direct-media and compound video linear maps
use `Sm2TimeMap` with a separate source limit. A constant hold uses two equal
source positions and an empty In. A descending speed range starts one source
frame before its exclusive high endpoint. The writer re-parses the serialized
curve and compares the placement and points. Read-back also checks that the
reader decoded the same retimed placements, including compound sources.
Check actual playback, endpoint cadence, pitch and interpolation in both hosts.
Eased curves, nested audio retimes, animated effects combined with speed changes and
Premiere hold modes other than a zero speed or flat curve remain unverified.

### Paired Premiere retime references

Both `37_retime.prproj` and `25_time_remap.prproj` place Seq A in Seq B at
30000/1001 fps. The child uses a still with a synthetic duration not divisible
by the frame period. Only a stream marked `IsStill` may use the whole frames
of this duration. The nested audio remains at 1× for all 178 frames.

- `37_retime`: 178 record frames consume 89 source frames. `PlaybackSpeed`
  is 0.5; `TimeInterpolationType` is a separate video property, not a speed key.
- `25_time_remap`: native record → source pairs in frames are 0 → 0, 51 → 51,
  87.5 → 124 and 141.5 → 178. These slopes are 1×, 2×, 1×. The cut ends at
  frame 142. Resolve's last valid source frame is 177, not the exclusive 178.
  The exported curve clamps there, preserving the half-frame speed change.

Regression checks sample each visible video frame in both DRP and DRT, then
compare the returned PRPROJ keys and independent audio timing. Separate synthetic
tests cover constant 2×, reverse, hold, normal and 1× → 0.25× → 1×. Neither
reference establishes eased handles or optical flow; unsupported interpolation
blocks native export. These are structural checks, not host playback tests.

### Gradual speed changes and interpreted footage

`Swimmer.prproj` has a 390-frame normal edit and a 658-frame final edit at
60000/1001. Its three paired 7/8 transitions have zero handles. The neighboring
source slopes are 1× → 0.5× → 0.1× → 1×. For each transition, the source span
agrees with elapsed time times the mean of its two neighboring speeds. The
reader checks this condition before integrating a linear speed change, sampling
source positions at visible frame times and retaining subframe boundaries.
This is a reconstruction, not a render comparison or editable handle transfer.

The Live Class car sequence records 16 native 50 fps video streams with an
explicit 25 fps interpretation (`IsFrameRateOverridden`, `OveriddenFrameRate`).
Use the ratio of native to interpreted tick periods to convert source positions
to physical seconds, without changing file metadata, timeline rate or linked
audio. Four of its 13 time-remapped cuts trim away all nonzero handles. Nine
intersect at least one such transition. Their handles cannot be calibrated from
endpoints alone; a matched source-frame readout or render would distinguish
curves with identical integrated duration. Do not silently substitute a linear
speed change. Other export blockers in this project include fractional edits,
three graphics, animated processing on a retimed placement, Mirror/Replicate
adjustments and Lumetri controls.

Three of the four cuts outside the eased intervals also have `PlayBackwards`
on the clip alongside `TimeRemapping`. Do not interpret these as forward cuts:
the reverse clock relative to a trimmed remap needs separate verification.
Plain reverse is independent of speed magnitude. The reader accepts a negative
legacy speed or the direction flag; the Premiere writer emits the direction flag
and a positive magnitude when it differs from 1×.

### Testing handle interpretations without a render

See the [patent-based calibration study](retime_calibration.md) for additional
curve families, ranked host probe positions and the independent measurement protocol.

Run `PYTHONPATH=src python scripts/compare_speed_handles.py path/to/project.prproj`.
This diagnostic compares two hypothetical symmetric velocity envelopes for each
paired 7/8 interval with equal positive handle widths. It does not claim that
the stored fields are CSS coordinates. For a width `w`, the diagnostic tests
horizontal arms of `w/100` and `w/200`, setting both endpoint tangents horizontal
in both alternatives. It does not fit the remaining handle fields. The unit
cubic maps parameter `u` to elapsed fraction `x(u)` and velocity fraction `y(u)`.
Invert `x` first, then integrate `y(u) x'(u)` to recover source displacement.
This differs from evaluating a position curve directly.

On all 20 saved Live Class intervals both candidate totals agree with the
stored source spans to within 4.4e-11 seconds. Yet 15 midpoint differences exceed
one interpreted frame at 25 fps; the largest is 0.31723 seconds (7.93 frames).
These are full saved intervals, not necessarily visible edits or observed host
errors. Symmetry alone yields the same area for different curve shapes. Neither
candidate drives conversion. A matched source-position trace or numbered-frame
render is needed to distinguish them. The comparison uses original math code,
not copied external implementations or new dependencies.

External checks used the public py-premiere minimal fixtures 20, 21, 23, 25,
32, 37 and 48, and the davinci-resolve-mcp vendor format's half-speed and
dynamic time-map hex fixtures. These were read for comparison only, not bundled.
The half-speed map's last coordinate extends a fraction of a frame past the
last valid frame; allow that only at the endpoint, not at internal speed keys.

### Retime validation and frame interpolation

Before publishing a DRP or DRT, compare both the serialized points and the
timeline reader's recovered record/source coordinates with the normalized map
(absolute tolerance one nanosecond for decoded seconds). This includes constant
holds, reversed exclusive trims and final-frame clipping. A synthetic 24 fps
100% → 25% → 100% test checks all 48 visible frame positions against accumulated
mid-frame velocities through both archives and back to Premiere. This validates
the converter's math, not a render or a save/reopen inside either application.

[CrossFlow's retiming notes](https://nablast.com/crossflow/docs/keyframes-and-time-remapping/)
distinguish a transition extending beyond an edit from the visible retime.
PremiereSolve reports the number of timeline frames outside each affected map
at a two-sided transition: post-cut for outgoing, pre-cut for incoming. This is
a check for unverified extrapolation, not proof the source lacks handles. It
does not change the cut, invent keys or extend source trims.

[Premiere interpolation](https://helpx.adobe.com/premiere/desktop/edit-projects/change-clip-speed/apply-time-interpolation-methods-to-adjust-clip-speed.html)
and [Resolve speed processing](https://docs.imaster.org/davinci-resolve-21-manual/part-7-editing-effects-and-transitions/ch.-58-speed-effects)
describe how to render a fractional source position, not how to derive it.
Frame Sampling / Nearest, Frame Blending / Frame Blend and Optical Flow are
functional comparisons, not proven enum pairs or identical pixel algorithms.
Explicit Premiere `TimeInterpolationType` values remain in the private inventory
and are reported as unapplied, even without a speed change. No numeric mode
is inferred from a label. Neither [RIFE](https://github.com/hzwer/ECCV2022-RIFE)
nor [Super SloMo](https://jianghz.me/projects/superslomo/) supplies native
project parameter mappings; no model, rendered substitute or Fusion effect is
added. The [drpkit](https://github.com/higuchiki/drpkit) source and format notes
reviewed did not establish the missing parameter mapping either.

`BE.Sequence.IsMergedClip` marks a source, not a standalone editorial timeline.
It uses a compound sequence with its own placements; explicit Premiere links
remain the evidence for sync. This is not a Resolve Auto Sync Audio attachment.
Timeline marker extras use Resolve custom data, not a substitute for visible notes.
Clip markers, search definitions, track lock/target/sync flags and multi-source
master membership are inventoried. This does not activate a Resolve Smart Bin,
lock a track or recreate a mixer. XML element counts are a coverage aid, not
a count of translated properties.

Linear rotation uses motion slot 5, parameter 47. A single off-center transform
is compensated in position using the source raster, scale, rotation and timeline
size. Animated pivot compensation samples at timeline frames; the pivot itself
does not become an editable Resolve anchor. Simple supported text runs recover
scale and estimated centering, not complete graphic styling. Unsupported enabled
video effects appear in the feedback counts, including the four GoPro Reframe
instances in the MTG edit.

With Auto media off and no selected roots the Premiere desktop export uses project metadata only
for footage and audio. It does not search beside the project, test media
availability, or open WAVs. The private report records `mode: project-only`
and `found: null`, not zero missing or zero found. Transfer the DRP to the
editing computer and relink there. With explicit media folders, local relinking
is optional. MOV/MP4 dimensions and readable PCM WAV headers can reject
contradictory filename matches. Two distinct missing paths cannot claim one local
file. This is not content fingerprinting and does not search every mounted disk.

Auto media checks original paths, selected folders and the project directory
(excluding automatic recursive scans of home, mount roots and shallow roots).
Relocated copies require matching sample or frame counts and no known property
conflicts. Equal matches cannot win by directory suffix alone. Only missing
technical properties and recording labels are supplemented. All PRPROJ paths
remain unchanged, including when folders are selected. Auto reports distinct
source paths, not one match per mono stream. Unmatched sources remain offline.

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
Equal left/right envelopes share one curve. Independent left/right processing
is supported on centered stereo multicam media lanes selected exclusively as
individual outputs, with default faders, no transitions and no nested reuse.
The writer links separate source channels and preserves original selector order.
Other unequal channel levels, active unmapped inserts and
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
