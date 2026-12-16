# Premiere → Resolve: source inventory

The desktop app reads a Premiere project once and includes a `resolve_plan`
in its private export report. The timeline export is still FCP7 XML. To inspect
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

## Next acceptance test

Write a full DRP and a standalone DRT from one linked video/audio edit without
requiring an existing Resolve project, timeline or manifest. Check archive
references and read back exact source and record times. Then import both into
clean Resolve 20 and 21 projects, relink, play, trim, save and reopen. Verify
the DRP also retains an unused bin source. Historical reference-assisted exports
and a successful internal read-back do not establish independent import support.

Only after this passes, expand to nested timelines and switchable multicams,
verify audio by listening to isolated channels, and compare markers, titles,
adjustments, transitions and keyframes against the Premiere edit.
