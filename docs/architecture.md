# Architecture and research status

## Current status

This is a local development foundation. Format identification and structural
archive inspection are implemented, as are a typed editorial model and
reference validator. A partial PRPROJ reader populates basic media, bin,
sequence, and clip data. It identifies multicam master clips and their hidden
angle sequences, and experimentally reads selected video tracks; audio routing
is not decoded.
It reads basic audio stream channel labels/sample rates and sequence master-bus
layouts, sequence/source markers, exact sequence zero points, and simple effect
parameter values/keyframe time/value pairs. Per-track channel patches and
output assignments remain unmapped. Premiere
interpolation and temporal handles remain in raw parameter records but are not
normalized. An experimental Resolve reader extracts basic timeline/track
positions and compound-to-sequence links from supported project XML. A narrow
compact 1x time-map cases have experimental source trims. Timeline origins
are interpreted experimentally when the native metadata passes strict checks;
other source trims, timeline timecode writing, retiming, effects, routing and sync remain
unimplemented and are reported. Ordinary nested sequences are serialized in
experimental, loss-gated FCP7 XML, without destination-editor acceptance.
Premiere linked track-item groups are represented with relative
timeline offsets, but other sync mechanisms are unverified. A loss-gated FCP7
XML writer exports a limited subset, including supported markers, for
interchange. The desktop alpha exposes this partial XML path with error reports.
Resolve multicam source links, cut positions and selected camera labels are
retained experimentally. Source-track `AngleId` values can associate a camera
with media when the track is unique and contains a single distinct asset;
this mapping and source trims remain unverified. The native writer attempts selected multicam video only when
explicit source trims and angle-to-media mapping are present; source-track gaps
are reported, and other multicam clips are omitted and reported.
The attempted output has not been validated in Premiere.
Custom camera-audio metadata can expose native media references and sample
offsets. Matching audio-info IDs are associated with media-pool assets; unknown
IDs are retained unresolved. Offsets and channel routing are not interpreted,
and both writers report that these references are not exported.
Audio-pool records can also contain experimental absolute source paths,
including for unused microphone assets. Compressed records require a local
Zstandard library; conflicting or unreadable paths are reported rather than guessed.
The PRPROJ structural writer draft is exposed only as an explicitly lossy
experimental option and has not been verified in Premiere. There are no supported
native PRPROJ/DRP/DRT writers; FCP7 XML is not native project output.
The draft emits experimental sequence-marker objects with names, notes, times
and durations, but Premiere acceptance is unverified. Marker color, project
markers and clip markers are reported as unmapped.

Resolve timeline markers in the observed compressed `Sm2SequenceLockableBlob`
format are read by sequence owner, including frame, name, note, duration and
known color. Decoding requires a local Zstandard library and is experimental.
Marker positions are timeline-relative; clip origins may be unknown or
experimentally interpreted, so alignment is not guaranteed. Custom marker data is retained in
the model but not exported. Clip markers and unsupported blobs are explicitly
reported rather than silently discarded.
The [public format research](https://github.com/samuelgursky/davinci-resolve-mcp/blob/main/resolve-advanced/vendor/drp-format/timeline-markers-blob.js)
describes the marker fields and color values; the native sample uses a distinct
signed-position wrapper, which is decoded separately.

The model explicitly represents nested-sequence and multicam clip references,
per-clip source/output audio channel maps, sync offsets, bins, markers,
transitions, effect/plugin identifiers, transform parameters, and rational
keyframe timing. Only the documented subset above is currently read from
PRPROJ; other fields are a data contract, not evidence that they are fully
recoverable from PRPROJ, DRP, or DRT.

## Target versions and product boundary

The initial compatibility target is Premiere Pro 26 and 2027, plus DaVinci
Resolve 20 and 21. The product is intended to inspect and convert local files
without requiring either application to be installed at conversion time.
Output acceptance still requires opening the generated native project in the
destination editor on a validation machine.

## Proposed layers

1. **Container detection and safe archive readers** identify file formats,
   versions, object graphs, and dependency closure. They preserve original
   unknown records and avoid extracting untrusted archive paths to disk.
2. **Shared typed project model** keeps source media identity, source
   interpretations, sync relationships, editorial clip instances, track
   routing, nested sequences, multicam angles, effects, and animation distinct.
   All time is rational; conversions between frame and sample clocks are
   explicit.
3. **Versioned native writers** produce the target project formats directly.
   Writers must validate object reference closure and include format-version
   feature gates. The implementation must reject ambiguity and emit a loss
   report rather than silently dropping unsupported data.
4. **Desktop application** provides drag/drop, automatic format/direction
   selection, output options, progress, and a per-instance fidelity report.

OpenTimelineIO and FCPXML can support optional interchange and diagnostics, but
must not replace native conversion. They do not model all application-specific
project bins, media identity, multicam, audio channel routing, effect state, or
editability.

## Documentation and implementation references reviewed

- [Adobe Premiere Pro UXP documentation](https://developer.adobe.com/premiere-pro/uxp/)
  and [API reference](https://developer.adobe.com/premiere-pro/uxp/ppro_reference/):
  host APIs cover project/sequence operations, effects, keyframes, and
  sequence interchange. `ProjectConverter` exports AAF, FCPXML, and OTIO from
  Premiere; this is not an offline native PRPROJ writer.
- [Adobe UXP documentation source](https://github.com/AdobeDocs/uxp-premiere-pro)
  and [official samples](https://github.com/AdobeDocs/uxp-premiere-pro-samples):
  reference implementation examples for documented host APIs.
- [Premiere Pro legacy scripting guide](https://ppro-scripting.docsforadobe.dev/print_page/)
  and [AudioChannelMapping](https://ppro-scripting.docsforadobe.dev/other/audiochannelmapping/):
  useful source audio channel semantics.
- [DaVinci Resolve support](https://www.blackmagicdesign.com/support/) and
  [Reference Manual](https://documents.blackmagicdesign.com/UserManuals/DaVinciResolveReferenceManual.pdf):
  vendor documentation and UI behavior to verify.
- [DaVinci Resolve API documentation snapshot](https://github.com/WheheoHu/bmd_doc):
  versioned Resolve API references. Resolve 20 documents `ImportTimelineFromFile`,
  audio channel mappings, and audio synchronization methods; these are runtime
  APIs and not a conversion-time dependency.
- [DaVinci Resolve community scripting documentation](https://wiki.dvresolve.com/developer-docs/scripting-api)
  and [API docs repository](https://github.com/deric/DaVinciResolve-API-Docs):
  secondary references; confirm every behavior against Blackmagic's current
  documentation and installed version.
- [py-premiere](https://github.com/Pouf/py-premiere): preservation-oriented
  PRPROJ parsing/writing reference, including exact timeline times, effects,
  keyframes, transitions, and unsupported-feature boundaries.
- [re-prproj](https://github.com/geekshootjack/re-prproj),
  [drpEditor](https://github.com/theRealAi/drpEditor),
  [pr2resolve](https://github.com/Ersiter/pr2resolve),
  [PRPROJ-READER](https://github.com/sergeiventurinov/PRPROJ-READER), and
  [PyPremiere localization tools](https://github.com/ArnoXiang/PyPremiere_L10n_Tools):
  schema and round-trip research references, not production guarantees.
- [OpenTimelineIO](https://github.com/AcademySoftwareFoundation/OpenTimelineIO)
  and its [documentation](https://opentimelineio.readthedocs.io/): editorial
  interchange, not a complete native project representation.
- [Zstandard](https://github.com/facebook/zstd): reference implementation for
  decoding Resolve archive payloads if required by validated fixtures.
- [Apple Final Cut Pro XML reference](https://developer.apple.com/library/archive/documentation/AppleApplications/Reference/FinalCutPro_XML/):
  auxiliary timing/interchange reference only.

## Evidence boundary

In this environment, direct fetching of Adobe, Blackmagic Design, Apple, and
community websites failed due to DNS resolution. The Adobe GitHub
documentation/samples, the Premiere scripting guide repository, OTIO,
py-premiere, drpEditor, pr2resolve, and the Resolve 20 API documentation snapshot
were reviewed through GitHub. Recheck vendor-published documents and current
version APIs when implementation begins.

The handoff text documents a reported V8 Resolve-to-Premiere success, a
rejected Boomers PRPROJ, and multiple structural-only iterations. The actual
DRP/DRT/PRPROJ regression files are absent from this workspace. They must be
obtained from the owner, hashed, kept private, and tested before writer work can
claim compatibility.

## Feature gates and acceptance

Each feature/version pair needs evidence at three levels: (1) documented
mapping, (2) structural/unit-tested conversion, and (3) native application
acceptance (open, relink, inspect, play). A structural pass alone does not grant
the feature "supported" label.

Source identity and relinking are part of the conversion, not optional
post-processing. Preserve native media identities, media-pool names and original
paths separately from timeline clip instances. When editor machines have
different mount points, retain enough information for the destination editor
to relink to the same camera and audio files. A matching filename or folder
suffix is only a candidate, not proof; ambiguous matches must not be chosen
automatically. Source metadata and timing, including retimes, must be mapped
independently rather than inferred from the destination filename.

First acceptance cases should include all project sequences including those
outside CUTS, nested dependencies, real multicam angle switches, separately
selectable camera and microphone/audio channels, existing sync preservation,
sample/frame accurate trims, gaps/overlaps, and a basic transform with
interpolation-aware keyframes. Effects and plugins need their own mapping and
compatibility entries.

## Explicit non-goals for the current partial slice

- Do not write, repair, or mutate native project files.
- Do not describe FCP7 XML interchange as native DRP/DRT conversion.
- Do not infer audio channel names from indexes or link source recordings by
  filename alone.
- Do not run automatic timecode/waveform sync or alter pre-existing sync.
- Do not flatten nested sequences or substitute compound clips for native
  multicams.
- Do not report a project valid merely because the archive/XML parses.

## Resolve time-map evidence

Resolve stores fractional timeline frame positions as an integer and a
little-endian double fractional frame. The experimental reader preserves these
as rational values. The `In` field is not simply a source frame number: it
interacts with `MediaTimemapBA`. Public format research distinguishes a compact
identity form from keyed retime curves, including reversed and eased variants.
The experimental reader interprets only the compact 1x form with a known zero
media-start offset and a valid source extent. All other source trims remain
undecoded; even the 1x interpretation requires destination-editor validation. See the
[Resolve media-time-map research](https://github.com/samuelgursky/davinci-resolve-mcp/blob/main/resolve-advanced/vendor/drp-format/media-timemap.js).
