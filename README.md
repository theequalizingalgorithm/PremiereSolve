# PremiereSolve

PremiereSolve is an offline desktop project translator for editors moving work
between Adobe Premiere Pro and DaVinci Resolve. The target formats are PRPROJ,
DRP, and DRT; the planned compatibility range is Premiere Pro 26/2027 and
DaVinci Resolve 20/21.

**This is an early development foundation, not a native bidirectional converter.**
It reads PRPROJ and Resolve projects and exports FCP7 XML, native PRPROJ,
and Resolve archives for import testing: one project with all editorial timelines
and separate timeline archives with their dependencies.
The PRPROJ output **may not open in Premiere** and can omit multicams, audio,
edits, timing and other features. It must not be used for production handoffs.
DRP and DRT imports have not been confirmed in Resolve. Native output will only be called
supported after validation in the destination application.

See the [Resolve → Premiere conversion audit](docs/resolve_to_premiere_audit.md)
for measured differences from the V7/V8 projects and a Premiere acceptance checklist.
The [Premiere → Resolve audit](docs/premiere_to_resolve_audit.md) records what
the reader recovered from MTG and what still needs testing in Resolve.

## Current development slice

- Detect Premiere gzip/XML projects and Resolve ZIP-based project/timeline
  archives. When Resolve project and timeline archive structures overlap, the
  `.drt` extension is used as a hint.
- Inspect object/tag counts and collect warnings without extracting archive
  members to disk.
- Define a typed project model for bins, sequences, nested clips, multicam
  angles, explicit audio routing, sync offsets, markers, effects, and keyframes.
- Validate model references before a writer is allowed to consume them.
- Keep original media out of the project; native projects retain relinkable
  references.
- Partially read PRPROJ bins, media references, sequence timing, basic clips,
  multicam master/angle-source structure, media audio channel labels/sample
  rates, sequence master-bus layouts, and sequence/source markers. Simple
  Premiere effect values, exact sequence zero points, and keyframe times/values
  are represented;
  interpolation/tangent data is retained in raw parameter records but is not
  normalized. The reader distinguishes direct recording selectors from sequence
  output selectors, reads clip gain, source clocks, stream lengths, attached proxies,
  track names, mute states and transition timing. Direct multicam output matrices
  with unambiguous static balance can be traced to a mono lane. Premiere linked track
  item groups are represented with relative timeline offsets; other sync
  mechanisms are unverified.
- Export a limited FCP7 XML interchange file from supported basic clips.
  Supported marker fields are emitted. Unsupported and lossy mappings are
  reported, and lossy output requires explicit opt-in. This is not a native
  Resolve project. Explicit sequence timecode labels are validated and converted
  to matching frame counts; Resolve timeline origins are not exported.
- Experimentally read Resolve project timeline track positions, frame rate,
  resolution, media references, media-pool folder membership and
  compound-to-sequence links. Multicam folder membership is not represented.
  A narrow
  compact 1x time-map cases have experimental source trims. Explicit timeline
  origins are interpreted experimentally where possible; otherwise positions
  remain unnormalized and may contain large leading gaps. Other source trims,
  timeline timecode labels, retiming, effects, audio routing and synchronization
  are not fully decoded. Ordinary compound clips are written as experimental
  nested XML sequences, but source trims and editor acceptance are unverified.
  Unknown content is reported and XML export requires explicit lossy opt-in. DRT files without
  readable sequence metadata are rejected.
- Experimentally identify Resolve multicam source sequences, preserve
  multicam cuts and read selected camera identifiers from observed metadata.
  Track `AngleId` values can associate an angle with one unambiguous media
  source; this mapping remains experimental. Audio routing and source trims
  are not validated. The experimental PRPROJ writer only attempts multicam video when
  an explicit angle-to-media mapping and source
  trims are known; otherwise it omits and reports the clip. Explicit single-lane
  multicam audio selections can become independent recording edits, not a live
  multicam mix. Missing coverage is reported. The current writer has not been
  verified in Premiere. Disabled track state is not preserved and is reported.
  Relink media with missing or relative paths before playback.
  PRPROJ export recreates source bins, including empty folders, and places
  exported media and sequences in their decoded bins. Unused media-pool items
  are omitted. The report identifies up to 20 clips with inferred source ranges.
- Convert supported Resolve Rich titles into Premiere text graphics on their
  original tracks. Text, line breaks, timing and enabled state are retained.
  Font substitution, size and placement need visual review. Fusion templates,
  animated styling and mixed text styles are not reproduced.
- Export decoded Resolve timeline markers as Premiere sequence comments,
  including names, notes, approximate colors and durations. If the Resolve note
  is empty, the Premiere comment repeats the marker name; the conversion report
  keeps the original note field unchanged. Marker positions are relative
  to the timeline start; alignment with clips must be verified even when a
  timeline origin has been interpreted. Marker custom data is retained in the model but is
  not exported; clip markers are not decoded.
  Decoding compressed timeline markers requires a locally available Zstandard
  library; missing libraries and unsupported blobs are reported.
- In the desktop app, use **Add folder** once for each local footage or audio folder.
  Subfolders are included. Click the media field to remove a folder. Existing
  accessible paths are preserved. Missing files are matched across all selected
  folders by exact filename, then by normalized Unicode and case if needed.
  A unique plus-sign or percent-encoding variant is a last resort. Check these
  matches in the report. The actual disk filename is used for Premiere media
  search, while clip labels keep the editor's naming.
  Duplicate filenames can be distinguished by a uniquely matching trailing
  folder path. Ambiguous matches are left unresolved; all matches are reported
  for manual verification. Relative media paths must be relinked before clips can
  be exported; they are not resolved against the application's working folder.
  Resolve audio media-pool paths are decoded experimentally when their native
  metadata is readable; other names are retained even when paths or timeline
  usage have not been decoded. Name-based matches are candidates, not proven
  identity or synchronization. Compressed path metadata requires a locally
  available Zstandard library. Some custom camera-audio references and native sample
  offsets are decoded and used for routed edits. Reusable source sync relationships
  and exact mix behavior are not reproduced.

## Framing and sound

For **Premiere → Resolve**, choose how local media is used:

- **Project only (default):** Leave **Auto media** off and **Media folders** empty.
  No footage scan or WAV access is required. Relink on the editing computer.
- **Auto media:** Check original paths, the project directory and optional media
  folders for additional metadata, including embedded WAV microphone names.
  Exported paths stay as Premiere recorded them, even when a local copy matches.
  Missing or ambiguous copies fall back to project metadata.
- **Local relink:** Add media folders with **Auto media** off to write matched
  local paths instead. Use this when those paths will work on the editing computer.

Open the DRP on its own first. The export summary lists the Media Pool bin paths
for timelines and multicams read back from the DRP. The separate DRTs are not
required to populate the project.

For **Resolve → Premiere**, add local media folders if available. The app checks
accessible MOV, MP4 and M4V display dimensions before fitting the source to the
timeline and applying editor zoom. Ambiguous or rotated tracks retain Resolve's
dimensions. Relinking later in Premiere cannot update the exported scale.

Adjustment clip position and zoom use Premiere's Transform effect. Supported
audio levels use clip gain; fades use editable Volume keyframes on mono and
stereo clips. Custom curves are approximated. A supported two-point audio
retime preserves its source start, not its playback speed. Check the report
for omissions; track processing and arbitrary plug-ins are not translated.

## Link LUTs and finished grades

Open a Resolve project and check **Review LUTs first** to review assignments
when you export, or use **Tools → Assign color LUTs** before exporting.
Leave it unchecked for automatic matching. The desktop app reads the active
local grade version of each supported video or adjustment clip. It searches for
3D `.cube` files beside the project, in its `LUTs` subfolder, in folders added
with **Add folder**, and in common Adobe and Resolve LUT locations. It does not
scan the whole computer. Check filename matches before exporting.

- **Source LUTs**: select a name and choose a cube to replace all its uses, even
  if the file was renamed. Duplicate matches, malformed files and missing files
  are not applied automatically. The project still exports without them.
- **Finished grades**: generate a 3D cube from a finished grade in Resolve, then
  filter by timeline, frame or filename and select the desired clips. Assigning
  a finished cube replaces the detected input LUT for those cuts only. Include
  the input transform in the finished cube if the grade depends on it.
- **Clear override** restores automatic matching. Assignments last until another
  project is opened. Export again after changing a link.

The writer references the selected files in clip-level Lumetri Color effects.
Keep those files accessible. The JSON report lists matches and unresolved names.
Verify Input LUT and playback in Premiere. This does not run Resolve's node graph,
transfer masks or tracking, or guarantee the same input and working color spaces.

## Run the inspector

Requires Python 3.11 or newer. The first slice uses only the Python standard
library.

```sh
python -m premieresolve inspect path/to/project.prproj
```

The current partial interchange path is:

```sh
python -m premieresolve convert path/to/project.prproj --to fcp7-xml \
  --output path/to/project.xml --allow-lossy
```

For an explicitly lossy native-opening experiment from Resolve, run:

```sh
python -m premieresolve convert project.drp --to prproj --output draft.prproj --allow-lossy --report report.json
```

All readable timelines are included as sequences, along with readable source
sequences. Use `python -m premieresolve list-sequences project.drp` to find
editorial sequence IDs, then pass `--sequence-id ID` to export one editorial
sequence and its known nested/multicam source dependencies. Unmapped multicam
clips and other features are still omitted; sequence inclusion does not
mean they are faithfully converted. Repeat for each desired individual project.
Read the report and retain the original project and media.

For missing media, add `--media-folder /path/to/media` and review the reported
filename matches; a matching name alone does not prove media identity.

For Premiere projects at 24, 24000/1001 or 30000/1001 fps (CLI DRT requires one editorial root):

```sh
python -m premieresolve convert edit.prproj --to drp --allow-lossy
python -m premieresolve convert edit.prproj --to drt --allow-lossy
```

The DRP includes unused media; the DRT includes only timeline dependencies.
The desktop checks each numbered timeline independently. Clip gain, static
volume, mute and simple edge fades map to Resolve audio controls. Active
inserts without verified Fairlight mappings block the affected native export;
the private report lists clip, track and master controls separately.
For limitations and verification see the [Resolve import checklist](docs/premiere_to_resolve_audit.md).
For Premiere → Resolve planning without exporting, run
`python -m premieresolve resolve-plan edit.prproj --output edit.plan.json`.
This reads the source without writing an interchange file. The desktop Premiere
export also includes `resolve_plan` in its private report alongside the existing
FCP7 XML export. The plan lists full-project sources separately from each
editorial timeline's dependencies. Premiere sequence roles follow placement references,
not sequence names or bin labels. An ordinary nested source becomes a compound
clip, not an extra timeline export. Multicam placements retain camera selection;
an independent edit receives its own timeline. Nested sequences appear before their consumers;
unselected angles and associated recordings remain available. Frame and second
values are exact rational strings, and channel indices are zero-based. An audio
edit marked `needs_signal_trace` must not be assigned a microphone from its
sequence output number. The plan is not a DRP or DRT. It contains private names,
paths, title text and marker comments. Keep it outside source control.

For a private handoff inventory of source names, original paths, and timeline
usage, run `python -m premieresolve media-inventory project.drp --output media.json`.
The inventory includes decoded folder hierarchy and media membership.
The inventory contains private project names and paths; share it only with
trusted collaborators.

`--allow-lossy` only permits the explicitly reported omissions; it does not
make unsupported structures faithful or bypass archive eligibility checks.

From a source checkout, install the package in editable mode or set
`PYTHONPATH=src`. Run tests with:

```sh
python -m unittest discover -s tests -v
```

## Desktop alpha

The Tk desktop alpha accepts dropped `.prproj`, `.drp`, and `.drt` files and
automatically selects FCP7 XML for Premiere input or PRPROJ for Resolve input.
Premiere exports go into a new folder named after the input. The app attempts
a DRP for the whole project and checks each editorial sequence for
individual DRT export under `Timelines/`, even in larger projects. XML remains
available when native archive checks fail. Fill in `PremiereSolve Feedback.txt`
after testing in Resolve. It contains counts and outcome categories, not paths,
names, marker text or raw errors. Review your own notes before sharing. Keep
the full `.report.json` and project files private. Nothing uploads automatically.
“Written” confirms file creation, not playback in Premiere. The desktop separates
missing or changed content from review notes. The JSON report retains individual
clip diagnostics and tick rounding. For DRP input the desktop exports all readable sequences together and
also creates a separate project for each editorial timeline and reports
each output separately. Existing files are never overwritten. Individual
sequence selection is also available through the CLI. Conversion reports can be
saved locally and may contain filenames and media paths. **Include media list**
adds source identities, paths, names and timeline usage to the private JSON
report. **Tools → Inspect source media** displays the list without exporting;
its report contains private project data. Install on a
Python-enabled Mac from a source checkout with:

```sh
python3 -m pip install '.[desktop]'
premieresolve-desktop
```

Platform-native app bundles must be built on their target OS. Maintainers can
install `.[desktop,build]` and run `python scripts/build_desktop.py` on macOS or
Windows. The `Package desktop alpha` workflow produces macOS Apple-silicon,
macOS Intel, and Windows x64 archives; these are unsigned development builds,
not notarized releases.

### Installing the macOS alpha

1. Run the `Package desktop alpha` workflow from the Actions tab (or push a tag
   matching `alpha-*`) and download `PremiereSolve-macos-arm64.zip` (Apple
   silicon) or `PremiereSolve-macos-x64.zip` (Intel) from the run's artifacts.
2. Unzip it and move `PremiereSolve.app` to `/Applications`.
3. The app is unsigned, so macOS blocks the first launch. Either right-click
   the app, choose **Open**, and confirm, or run:

   ```sh
   xattr -dr com.apple.quarantine /Applications/PremiereSolve.app
   ```

The app bundles its own Zstandard library for compressed Resolve markers and
audio paths. Conversions are still experimental; check each report before
opening the output in Premiere Pro.

## Planned conversions

- PRPROJ → DRP and a DRT per editorial timeline.
- DRP → a PRPROJ containing all timelines and a self-contained PRPROJ per
  editorial timeline.
- DRT → PRPROJ with the timeline's dependencies.

Native conversion is designed to work without either editor installed. The
official application APIs and interchange formats are references and optional
validation/interchange paths, not conversion-time requirements.

## Fidelity and validation

Multicam structure, synchronized audio, independent channel routing, timing,
effects, and keyframes are not interchangeable merely because two files
serialize successfully. Unsupported or ambiguous mappings must be reported,
not silently guessed, flattened, or described as equivalent. Conversion
support will be versioned and gated by regression fixtures and destination-app
acceptance.

The supplied historical handoff includes confidential production projects and
media paths. Do not publish those files or original media. Keep private test
fixtures separate from distributable source.

## Branding

The supplied PremiereSolve artwork appears while the desktop starts. The
verified-play icon is used for application bundles and the desktop window.
With the desktop dependencies installed, run `python scripts/generate_app_icons.py` to regenerate the native icons and splash from the transparent 1024 × 1024 `assets/premieresolve-icon.png`.

## Research notes

See [`docs/architecture.md`](docs/architecture.md) for the initial architecture,
known evidence gaps, and implementation boundaries.
