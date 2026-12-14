# XML baseline: what the Resolve XML export carries that our PRPROJ does not

Status: analysis, 2026-12-14. Baselines: `docs/refernce tests/evan multicam edit test .xml`
(EVAN, 24 fps, 52246 frames) and `docs/refernce tests/BIG TESTA/Timeline 1.xml`
(a second Resolve project, 01:00:00:00 start, 18835 frames).

Why the XML matters: Premiere imports Resolve's XML into a project without reported
damage, so its structure is the best evidence we have of what Premiere accepts. The XML
is not complete; the DRP carries more. The goal is a PRPROJ at least as complete as the
XML, plus the DRP-only data.

## Gaps against the XML (EVAN baseline, compared with our output for the same timeline)

| Item | XML carries | Our PRPROJ | Status |
|---|---|---|---|
| Clip placement, source in/out | 15 clip items, matched frame for frame | Video 7/7 and 13/13 placements match | Matches |
| Multicam audio | 8 audio items on two tracks, `sourcetrack` 1 | 0 audio items for this timeline | **Missing** |
| Video/audio links | 8 `link` entries (`linkclipref`) | None written | **Missing** |
| Sequence timecode origin | `timecode` 00:00:00:00 and 01:00:00:00 | Not written (reported as a loss) | **Missing** |
| Effects (Basic Motion, Crop, Opacity, Audio Levels, Audio Pan) | Every clip, all defaults here | Not written | Latent: no loss on these values, but any non-default value would be lost |
| Titles (`generatoritem`, "Scrolling Text") | Font `.AppleSystemUIFont`, style, scale, position; text value absent | Omitted (reported) | Missing; the XML itself has no text |
| Markers | None in either baseline | Not written (reported) | Missing |
| Transitions | None in the BIG TESTA XML | Not written (reported) | The XML export drops them too; the DRP is the only source |
| Compound clips | Flattened to a clip named "Compound Clip 1" | Nested sequences with trims | Ours is richer |
| Media paths and names | File entries with names and paths | Paths written as V8-style `///` paths, `FileKey`, `Start` | Matches or better |

## What the DRP carries that the XML does not

- Multicam structure: the multicam's `AudioSource` mode and `VirtualAudioTracksBA`
  selections. The XML flattens these into a clip named after the multicam.
- Audio channel selectors and sample offsets for each routed recording. The XML gives
  `sourcetrack` only.
- Media timecode origin (`MediaStartTime`), now written as PRPROJ `Start`.
- Time maps (retiming) and the compact 1x maps used for source trims.
- Compound clip contents and source trims (now decoded).
- Title and transition data as Fusion compositions (only template headers were readable).
- Timeline marker blobs.

## Recommendations

1. **Use the XML as an oracle.** Add a test that exports the same timeline to PRPROJ and
   to XML and compares clip items by name, track, start, end, in and out. The XML is
   the reference for what Premiere accepts structurally.
2. **Write audio items for multicam placements.** Use the multicam audio selections from
   the DRP (group 0 of the multicam clip) and the clip's `sourcetrack` mapping. This closes
   the largest gap in the EVAN baseline.
3. **Write video/audio links** between each video item and its audio items, matching the
   XML `link` pairs.
4. **Write the sequence timecode origin** from the DRP timeline start, so the sequence
   matches the XML's start.
5. **Keep effects in a model field** and write them even when they are default values, so
   non-default edits are not lost later.
6. **Fallback route.** The same model can also produce a full-featured FCP7 XML. If the
   PRPROJ still won't open, that XML is a proven import route for the editorial content.
