# Premiere → Resolve: source inventory

The desktop app reads a Premiere project once and includes a `resolve_plan`
in its private export report. Alongside FCP7 XML it now attempts independent
DRP export for a single sequence and a DRT for each eligible editorial timeline.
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

## Single-timeline archive writer

The first profile writes a Resolve 20 project document, media pool folders,
timeline handle, sequence container and tracks from the typed project. No
reference archive or prior manifest is required. A DRP adds a gallery and
includes unused assets. A DRT carries the selected timeline's media in Master.
Explicit Premiere links are encoded as reciprocal peer IDs; overlapping clips
alone are not evidence of a link. Native link behavior remains unconfirmed.

Use 24 or 24000/1001 fps, same-rate video, whole-frame cuts, absolute paths,
known source dimensions and durations, and explicit mono/stereo selections.
Unsupported track states, nested or multicam sequences, missing source metadata
and retimes block this profile. Effects, transitions, markers, proxies and
mixing are omitted. CLI export requires `--allow-lossy`. The desktop keeps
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
