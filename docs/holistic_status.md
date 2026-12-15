# PremiereSolve holistic status and direction

Historical snapshot. See the [December 15 conversion audit](resolve_to_premiere_audit.md)
for the recovered writer analysis, updated output counts and current acceptance status.

Date: 2026-12-14. Scope: every reader, writer, fixture and output we have, cross-referenced
against what has been opened or validated by a person in Premiere or Resolve.

## 1. What has worked, and how it was verified

| Source | Direction | Verification | What it proves |
|---|---|---|---|
| `GEORGE_V8_conversion/GEORGE_V8_FULL.prproj` (V8 writer) | DRP → PRPROJ | User validated in Premiere: multicam, audio, cuts, relink | The V8 method opens and plays in Premiere. It needed a V6 scaffold (`resolve_to_premiere_v8.py`), which is not in the repo |
| `EVAN_V7/EVAN_V7_FULL.prproj` (V7 writer) | DRP → PRPROJ | User reported working multicam and audio | Same method, second project |
| Resolve XML exports (`evan multicam edit test .xml`, `BIG TESTA/Timeline 1.xml`) | DRP → XML | Import into Premiere without reported damage | Premiere's own import accepts this structure. Best structural reference we have |
| GEORGE.drp, EVAN.drp, boomers DRP | Resolve source | Authored in Resolve | Inputs for all tests |
| Historical V45 `92_boomers_apply_for_jobs.prproj` | DRP → PRPROJ | Premiere: **PROJECT IS DAMAGED** | A generator that does not work |
| Our current PRPROJ writer | DRP → PRPROJ | Premiere: "may be damaged" (your report) | Does not open yet |

## 2. What the reader and writer do today

**Reader (Resolve)**, `src/premieresolve/readers/resolve.py`:

- Works: timeline tracks, clip placement, source in-points (plain, `whole|hex`, 1x time maps,
  including sub-frame offsets), compound clips and their trims, media paths, media timecode
  origin, audio pool paths and sample rates, custom camera-audio groups, and audio selector
  routing to recording channels (verified against GEORGE and EVAN native selectors).
- Partly: multicam structure (identified, not expanded for audio), markers (decoded, not written).
- Does not work: multicam-selected audio (the multicam's own group 0 references the multicam
  clip, so the real recording depends on the selected angle); title and transition content
  (the DRP stores only template headers); generator items beyond the report entry.

**Writer (Premiere)**, `src/premieresolve/writers/premiere.py`:

- Works (matches native placements in our checks): video placements, audio routing to
  recording channels with exact sample offsets, nested sequences with trims, media identity
  fields (`FilePath` in V8 form, `Start`, `FileKey`, `ConformedAudioRate`), relink-by-name
  metadata, unlocated media reported instead of failing, package export per Resolve project.
- Does not work yet: the file does not open in Premiere. Structural comparison with V8 shows
  missing project view state, `NextID`, sequence group containers, several stream and
  track fields, and a different set of object children for most classes. We added the
  project settings objects, removed unverified markers, and added track item fields.

## 3. What the cross-reference shows

1. **The only generator with a Premiere open verification is the V8/V7 method.** It builds
   the PRPROJ from a validated Premiere file (the scaffold), replacing editorial content
   and keeping the rest. Our writer builds everything from a model, which is why its
   structure diverges.
2. **Structural parity is measurable.** For every object class we emit, V8 has a child set.
   Our current output differs for most classes. The comparison was run ad hoc during
   development and is not yet in the repo.
3. **The XML is a structural oracle.** Premiere imports it cleanly, and its items
   (placements, in/out, links, audio sources) can be compared with our PRPROJ items.
4. **Several gaps are known and independent of the writer**: multicam angle-audio
   resolution, title text, transitions, and effects (defaults only in these projects).

## 4. Direction

1. **Template-by-class writer.** For each object class we emit, take the child set and
   default values from the validated V8 object of the same ClassID and version. Keep our
   values for the tags we set. Remap or drop object references. This closes the class-level
   parity gap without copying any editorial content. It needs your approval, because it
   uses a Premiere-authored file as a template. The template would be generic (no media,
   paths or editorial objects), and I would record which objects came from it.
2. **Parity test.** Add a test that fails when an emitted class lacks a child that the
   validated V8 object has. The check runs ad hoc today; it becomes a repository test.
3. **XML oracle test.** Compare PRPROJ items with the Resolve XML items for the same
   sequence: name, track, start, end, in, out, links and audio sources.
4. **Multicam audio** from the DRP selections, then video–audio links and sequence timecode
   origin (from `docs/xml_baseline_gap_analysis.md`).
5. **XML route in the product.** Keep a full-feature FCP7 XML export as the import route
   that is known to open, alongside the PRPROJ.
6. **Each step is tested by you in Premiere.** Our checks confirm structure and references;
   they cannot confirm that Premiere opens the file.

## 5. Decisions needed

- Approve the generic template from the validated V8 file for step 1.
- Confirm that the XML route should be a shipped output alongside the PRPROJ.

## 6. Step 1 in detail: structure from templates, values from each project

Projects do not share sources or metadata, so a template may only supply structure.

**What the template supplies (per Premiere object class):** the child elements, their order,
and the class/version pairing, copied from a validated V8/V7 object of the same class.

**What the template never supplies:** any value that describes media or editorial content.

**Per-media values come from the source project:**

| Value | Premiere field | Where the DRP stores it |
|---|---|---|
| Frame rate | `VideoStream/FrameRate` | `BtVideoInfo/Time/FrameRate` (double) |
| Frame width | `VideoStream/FrameRect` | `BtVideoInfo/Geometry/Resolution` (width at bytes 4–8, big-endian) |
| Frame height | `VideoStream/FrameRect` | `BtVideoInfo/Geometry/FrameSize`, which equals width × height × 4 + 16384 |
| Duration | `VideoStream/Duration`, `Media` | `BtVideoInfo/Time/NumFrames` |
| Timecode origin | `Media/Start` | Clip `MediaStartTime` (already written) and `Time/Timecode` where present |
| Audio sample rate | `AudioStream/FrameRate`, `ConformedAudioRate` | `BtAudioInfo/TracksBA` `SampleRate` (already read) |
| Channel count and layout | `AudioStream/AudioChannelLayout`, `NumAdaptiveChannels` | `BtAudioInfo/TracksBA` `NumChannels` |

**Evidence that templates must not be shared between projects**

| Project | Video | Audio sample rates |
|---|---|---|
| GEORGE and EVAN (V8 and V7 templates) | 3840 wide, 29.97 fps | 48 kHz |
| Boomers (our output) | 1920 wide, 23.976 fps (height 720 implied by FrameSize) | 44.1 kHz, 48 kHz, 96 kHz |

A template built from GEORGE would give boomers 4K frames at 29.97 fps and 48 kHz audio.
Every one of those values would be wrong.

**Profile rule:** a template is selected by profile (video and/or audio, channel count, sample
rate class, frame size class). When a profile has no validated example, the writer uses the
nearest one and reports `unvalidated-media-profile` with the profile name, so the report
states exactly what was not checked in Premiere.

**Missing metadata:** if a value cannot be decoded, the writer uses the Premiere default for
that profile and reports `media-metadata-defaulted` with the field name. It never presents
a default as a decoded value.

**Next code steps:** decode `Geometry` and `Time` in the reader; add `MediaProfile` to the
model; write `FrameRect`, `FrameRate` and `Duration` from the decoded values; select
templates by profile; report defaults and unvalidated profiles. Also check each sequence's
own frame size against the media it contains.

## 7. Step 1 result (implemented 2026-12-14)

The reader now decodes each media asset's own metadata, and the writer uses it:

- Video: frame width and height from `BtVideoInfo/Geometry` (height = (FrameSize − 16384) ÷ (4 × width)),
  frame rate and frame count from `BtVideoInfo/Time`.
- Audio: sample rate, channel count and sample count from `BtAudioInfo` track records, for both
  WAV recordings and a camera's embedded audio.
- Writer: `FrameRate`, `FrameRect`, `Duration` (full media length), `AudioChannelLayout`
  (mono and stereo, as V8 writes them).

GEORGE output compared with the V8 reference, field by field:

| Media | Video stream | Audio stream |
|---|---|---|
| M012C013 (camera) | Matches | Matches except SampleType |
| G003C010 (camera) | Matches | Matches except SampleType |
| BOOM_007.wav | Matches | Matches except SampleType |
| LAV 1 (TALENT)_007.wav | Matches | Matches except SampleType |

**Not yet matched:** `SampleType` (V8 uses 11 for the camera and 6 for the WAVs). The DRP
stores a bit-depth code of 1 for the camera and 3 for the WAVs. Two data points are not
enough to build a mapping, so the writer leaves the value unset. Premiere's default applies
until the mapping is verified against more native projects.

## 8. Cross-check against the native Premiere reference (`BIG TESTA/MTG_V8_CS_0830.prproj`)

This file is a large Premiere project with real sequences, media and mixers. It is a better
reference than the V8 project for generic structure, because it is not one of our conversions.

**Checked and matching**

- Every object class we emit exists in the reference (38 for GEORGE, 37 for boomers).
- Class versions match after the `VideoStream` fix (version 22 in the reference).
- Stream values match V8 for the GEORGE media (frame rate, frame rectangle, duration, channel layout).
- No dangling references; the 30-track boomers sequence has its mixer and inlet.

**Gaps, grouped by how they should be handled**

| Group | Elements | Handling |
|---|---|---|
| Generic structure to add | `MasterClip` (LoggingInfo, Node, TimeDisplay, component chains, channel groups, DefMappingID, IsAdjustmentLayer, MasterClipChangeVersion); `AudioComponentChain` (ChannelType, FrameRate, AudioChannelLayout, volume component IDs); `AudioClipTrack.AudioTrack`; `AudioClip.SecondaryIndex`; `AudioClip.SecondaryContents` on unrouted audio clips; `Project.NextID` | Add with generic values, taking the sample rate and layout from the sequence or the clip |
| Per-media values to read from the source | `AudioStream.SampleType` (the reference uses 7 and 11 for stereo, so channel count alone is not enough; the DRP's bit depth must be mapped against more examples) | Read the source's bit depth; leave unset until the mapping is confirmed |
| Per-machine or session state, not written | `AudioStream.PeakFilePath`, `ConformedAudioPath`; `Media.MediaFileHistory*`, `CCFileModTime`, `ContentAndMetadataState`, `OfflineReason`, `ModificationState`, `AlternateTapeName` | Never written; these belong to the machine that created the project |
| Written as defaults, reported | `Media.IsProxy`, `Infinite`, `IgnoreAudio`, `UseAlternateStart`, `TimeDisplay` | Written with defaults; the report lists them as `media-metadata-defaulted` |

**Direction:** add the generic-structure group next, starting with `MasterClip` and
`AudioComponentChain`, then `SecondaryContents` on every audio clip. Each addition is checked
against this reference's class children, so the parity comparison becomes a regression test.

## 9. Examples define scenarios, not a standard

The Premiere files we have are examples of different scenarios. Matching one example
exactly risks copying that file's choices into every output. Evidence from the three
Premiere-written files (V8 GEORGE, V7 EVAN, native MTG):

| Element | Evidence | Consequence |
|---|---|---|
| `VideoStream` version | V8 and V7 use 23; native MTG uses 22 | Depends on the Premiere build; keep 23, which the files validated in Premiere use |
| `Media.IsProxy` | `true` on 149 native media records; absent in V8 and V7 | Scenario-dependent (proxy workflows); not written |
| `Media.Infinite`, `IgnoreAudio` | `true` on some native media only | Per-media; not written |
| `MasterClip.TimeDisplay`, `Media.TimeDisplay` | 110 and 103 in native MTG | Per-project display setting; not written |
| `AudioStream.SampleType` | 6 and 11 in V8, 6 and 11 in V7, 7 and 11 in native MTG | Per-media; not written until the bit-depth mapping is confirmed |
| `AudioClip.Gain` | 1 in V8 and V7; varies per clip in native MTG | Default 1 for unrouted clips; per-clip gain not decoded yet |
| Keyframe and effect parameter elements (`ArbVideoComponentParam`, `AudioComponentParam.Keyframes`) | Only in native MTG | Scenario-dependent; written only when the source has keyframes |

**Rule for the writer:** an element is written when the source project has the data for it,
or when every validated example writes it. Values come from the source project. An element
present in only some examples is treated as scenario-dependent, and each writer path that
uses it should be checked against an example from that scenario.

**Corrections made in this pass:** the `VideoStream` version was changed to 22 and then
reverted to 23; the media flag defaults (`IsProxy`, `Infinite`, `IgnoreAudio`,
`UseAlternateStart`, `TimeDisplay`) were added and then removed. Neither was supported by
the examples as a standard.

## 10. Version-aware reading and writing

The reader records what it can detect about the source, and the writer is chosen from a profile
that matches the target version. One output file never mixes class versions from two builds.

**Detected on read**

| Source | Signal | Evidence |
|---|---|---|
| Resolve DRP | `project.xml` comment `DbAppVer` and `DbPrjVer` | GEORGE `20.3.2.0009` / `15`; boomers `21.2.1.0007` / `17` |
| Resolve DRP, feature set | Which multicam audio modes exist | Source Audio Channels (19.1), Reference Audio (20), All Angles (21) |
| Premiere PRPROJ | Class versions per object type, since the root has no version string | `VideoStream` 23 in V8 and V7; 22 in the native MTG file (2026 install path present) |
| Premiere PRPROJ, when present | Embedded XMP and install path | Native MTG only |

**Writer profiles**

- A profile maps a target application version to the class versions, the structure and the
  settings we write. The user chooses the target; the default is the newest profile with a
  validated example.
- Reading a source does not select the output version. The source's version tells the writer
  which features exist (for example, whether a multicam mode can be expressed in the target).
- A version with no profile is reported as `unvalidated-writer-profile` and falls back to the
  nearest validated profile, so the report states what was not checked.

**Open:** the class-version fingerprint is based on three examples. Each Premiere build needs
its own validated example before its profile is trusted.
