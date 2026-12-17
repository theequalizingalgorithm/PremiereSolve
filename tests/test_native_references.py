from fractions import Fraction
from pathlib import Path
from queue import Queue
import tempfile
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from premieresolve.converters.sequence_selection import select_editorial_sequence
from premieresolve.converters.resolve_plan import plan_resolve
from premieresolve.desktop import PremiereSolveWindow
from premieresolve.model import ClipKind
from premieresolve.readers.premiere import TICKS_PER_SECOND, read_premiere_project
from premieresolve.readers.resolve import read_resolve_project
from premieresolve.readers.resolve_audio import read_keyed_dictionary
from premieresolve.readers.resolve_markers import _fields
from premieresolve.writers.premiere import write_premiere_project


REFERENCES = Path(__file__).resolve().parents[1] / "docs" / "refernce tests"
BOOMERS = REFERENCES / "BIG TESTA" / "92 boomers apply for jobs.drp"
MTG = REFERENCES / "BIG TESTA" / "MTG_V8_CS_0830.prproj"
MTG_EDIT = REFERENCES / 'MTGGoProWmarkers and Gameplay.prproj'
MTG_WORKING = REFERENCES / 'MTG_V25A_ALL_RECORDINGS.drt'
EVAN = REFERENCES / "EVAN_V7"
EDIT = "evan multicam edit test"


def _timing(clip):
    return tuple(time.seconds for time in (
        clip.record_start, clip.record_end, clip.source_in, clip.source_out,
    ))


class NativeReferenceTests(unittest.TestCase):
    def _compare_mtg_profile(self, path):
        def folder(source):
            with ZipFile(source) as archive:
                return ET.fromstring(archive.read('MediaPool/Master/MpFolder.xml').replace(b'::', b'__'))

        reference = folder(MTG_WORKING)
        sequence = reference.find('.//Sm2MpTimelineClip//Sm2Sequence')
        expected = read_keyed_dictionary(bytes.fromhex(sequence.findtext('FieldsBlob')))['SequenceSetup']
        generated = folder(path)
        for tag in ('Sm2MpTimelineClip', 'Sm2MpMulticamClip'):
            for item in generated.iter(tag):
                sequence = item.find('.//Sm2Sequence')
                self.assertEqual(read_keyed_dictionary(bytes.fromhex(sequence.findtext('FieldsBlob')))['SequenceSetup'],
                                 expected)
        if len(list(generated.iter('BtVideoInfo'))) == 1:
            for source in (reference, generated):
                video = source.find('.//BtVideoInfo')
                locator = {key: value for key, wire, value in _fields(bytes.fromhex(video.findtext('Clip'))[9:])}
                self.assertEqual(locator[2], locator[6])
                self.assertEqual(len(locator[7]), 36)
                self.assertEqual((locator[15], locator[16], locator[18]), (12, 100, 16384))
                timing = read_keyed_dictionary(bytes.fromhex(video.findtext('Time')))
                self.assertEqual((timing['NumFrames'], timing['Timecode']), (14460, '00:00:00:00'))

    @unittest.skipUnless(MTG_EDIT.is_file(), 'Private two-edit MTG project unavailable')
    def test_desktop_exports_complete_mtg_project_and_both_timelines(self):
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = Queue()
        with tempfile.TemporaryDirectory() as directory:
            window._export_worker(MTG_EDIT, Path(directory), '')
            kind, summary = window.result_queue.get_nowait()
            self.assertEqual(kind, 'export', summary if kind == 'error' else '')
            self.assertTrue(summary['project']['succeeded'])
            archive = summary['resolve_archives']['drp']
            self.assertTrue(archive['succeeded'], archive.get('error'))
            project = read_resolve_project(archive['output_path']).project
            self.assertEqual(len(project.multicam_sources), 15)
            self.assertEqual(len(project.assets), 262)
            self.assertEqual(sum(item.is_editorial for item in project.sequences), 2)
            self.assertEqual(len(summary['timelines']), 2)
            for entry, counts in zip(summary['timelines'], [(492, 2219, 10), (2, 0, 0)], strict=True):
                self.assertTrue(entry['report']['succeeded'], entry['report'].get('error'))
                if MTG_WORKING.is_file():
                    self._compare_mtg_profile(entry['path'])
                restored = read_resolve_project(entry['path']).project
                edit, = [item for item in restored.sequences if item.is_editorial]
                self.assertEqual(edit.name, entry['sequence_name'])
                self.assertEqual((*[sum(len(track.clips) for track in edit.tracks if track.kind == kind)
                                    for kind in ('video', 'audio')], len(edit.markers)), counts)
            feedback = Path(summary['feedback_path']).read_text()
            self.assertIn('Check centered rotation: 3', feedback)
            self.assertNotIn('Rotation not applied', feedback)
            for text in ('Clip restoration not applied: 333', 'Disabled cuts missing mix on re-enable: 92',
                         'Silent multicam outputs: 25', 'Lumetri white balance not applied: 2',
                         'Audio ends trimmed to source: 4', 'Mixed-rate out points adjusted: 2'):
                self.assertIn(text, feedback)
            self.assertNotIn('MTG_V1', feedback)

    @unittest.skipUnless(MTG.is_file(), "Private native MTG Premiere project unavailable")
    def test_mtg_resolve_plan_keeps_sequence_outputs_distinct_from_recordings(self):
        project = read_premiere_project(MTG).project
        plan = plan_resolve(project)
        self.assertEqual((len(project.bins), len(project.assets), len(project.sync_groups)), (88, 1072, 2629))
        self.assertEqual(len({proxy.id for asset in project.assets for proxy in asset.proxies}), 149)
        self.assertEqual((len(plan.sequence_order), len(plan.timelines), len(project.multicam_sources)), (199, 41, 158))
        tracks = [track for sequence in project.sequences for track in sequence.tracks]
        self.assertEqual(sum(len(track.clips) for track in tracks), 24173)
        self.assertEqual(sum(len(track.transitions) for track in tracks), 993)
        audio = [clip for track in tracks if track.kind == "audio" for clip in track.clips]
        self.assertEqual(sum(bool(clip.selected_audio_channels) for clip in audio), 11993)
        self.assertEqual(sum(bool(clip.sequence_output_channels) for clip in audio), 6471)
        self.assertFalse(any(clip.selected_audio_channels and clip.sequence_output_channels for clip in audio))
        self.assertTrue(all(item.sequence_ids[-1] == item.editorial_id for item in plan.timelines))

    @unittest.skipUnless(BOOMERS.is_file(), "Private Boomers DRP unavailable")
    def test_boomers_desktop_package_against_drp(self):
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = Queue()
        with tempfile.TemporaryDirectory() as directory:
            window._export_worker(BOOMERS, Path(directory), "")
            kind, summary = window.result_queue.get_nowait()
            self.assertEqual(kind, "export", summary)
            self.assertEqual([item["sequence_name"] for item in summary["timelines"]], ["Timeline 1"])
            source = read_resolve_project(BOOMERS).project
            self.assertEqual(sum(bool(asset.path) for asset in source.assets), 78)
            edit = next(sequence for sequence in source.sequences if sequence.is_editorial)
            self.assertEqual((edit.frame_rate, len(edit.tracks)), (Fraction(24000, 1001), 30))
            kinds = [clip.kind for track in edit.tracks for clip in track.clips]
            self.assertEqual(kinds.count(ClipKind.ADJUSTMENT), 76)
            self.assertEqual(len(edit.markers), 9)
            self.assertEqual(len(summary["timeline_markers"]), 9)
            self.assertEqual(sorted(entry["clips"] for entry in summary["luts"]), [617, 2178])
            layers = [clip for track in edit.tracks for clip in track.clips if clip.kind == ClipKind.ADJUSTMENT]
            self.assertEqual(sum(bool(clip.transform) for clip in layers), 76)
            self.assertEqual(sum(bool(clip.transform.scale[0].keyframes) for clip in layers), 63)
            audio = [clip for track in edit.tracks if track.kind == "audio" for clip in track.clips]
            self.assertEqual(sum(bool(clip.audio_gain_db) for clip in audio), 63)
            self.assertEqual(sum(bool(clip.fade_in or clip.fade_out) for clip in audio), 148)
            self.assertTrue(all(clip.source_in is not None for clip in audio))
            chime = next(clip for clip in audio if clip.record_start.frames == 14384 and clip.source_in.seconds > 2)
            self.assertAlmostEqual(float(chime.source_in.seconds), 2.627625, places=5)
            self.assertIn((3840, 2160), {(asset.width, asset.height) for asset in source.assets})
            self.assertEqual(sum(not clip.enabled for track in edit.tracks if track.kind == "video"
                                 for clip in track.clips), 1066)
            self.assertEqual(kinds.count(ClipKind.TITLE), 56)
            titles = [clip for track in edit.tracks for clip in track.clips if clip.title_text]
            self.assertEqual(len(titles), 55)
            self.assertEqual(sum("\r" in clip.title_text for clip in titles), 1)
            self.assertEqual(sum(bool(clip.selected_audio_channels) for sequence in source.sequences
                                 for track in sequence.tracks for clip in track.clips), 7594)
            selected = select_editorial_sequence(source, edit.id)
            for expected, report in ((source, summary["project"]),
                                     (selected, summary["timelines"][0]["report"])):
                self.assertTrue(report["succeeded"])
                self.assertTrue(report["has_losses"])
                levels = next(issue["message"] for issue in report["issues"] if issue["code"] == "audio-levels")
                gain_count = sum(bool(clip.audio_gain_db) for sequence in expected.sequences
                                 for track in sequence.tracks if track.kind == "audio" for clip in track.clips)
                self.assertIn(f"gain on {gain_count} clips and linear volume fades on 148", levels)
                self.assertIn("Skipped fades on 0", levels)
                self.assertIn("clip-kind-not-exported", {issue["code"] for issue in report["issues"]})
                self.assertIn("compound-content-not-written", {issue["code"] for issue in report["issues"]})
                actual = read_premiere_project(report["output_path"]).project
                self.assertCountEqual([asset.name for asset in expected.assets],
                                      [asset.name for asset in actual.assets])
                self.assertCountEqual([folder.name for folder in expected.bins],
                                      [folder.name for folder in actual.bins if folder.parent_id])
                def sequence_bins(project):
                    names = {sequence.id: sequence.name for sequence in project.sequences}
                    return [(folder.name, names[identifier]) for folder in project.bins
                            for identifier in folder.sequence_ids]
                self.assertCountEqual(sequence_bins(expected), sequence_bins(actual))
                self.assertTrue(any(issue["code"] == "source-omission" and "transition" in issue["message"]
                                    for issue in report["issues"]))
                self._compare_boomers_sequences(expected, actual)

    def _compare_boomers_sequences(self, expected, actual):
        def names(project):
            return {item.id: item.name for item in (*project.assets, *project.sequences)}

        original, exported = names(expected), names(actual)
        def markers(sequence, source=False):
            return [(item.name, item.time.seconds, item.duration.in_rate(sequence.frame_rate) if item.duration else 1,
                     (item.comment or item.name or None) if source else item.comment, item.color) for item in sequence.markers]

        for before, after in zip(expected.sequences, actual.sequences, strict=True):
            self.assertCountEqual(markers(before, source=True), markers(after))
            self.assertEqual((before.name, before.frame_rate, before.width, before.height),
                             (after.name, after.frame_rate, after.width, after.height))
            self.assertEqual(before.record_origin.seconds, after.zero_point.seconds)
            for track, written in zip(before.tracks, after.tracks, strict=True):
                self.assertEqual((track.kind, track.index), (written.kind, written.index))
                clips = (clip for clip in track.clips if clip.kind != ClipKind.GENERATOR
                         and (clip.kind != ClipKind.TITLE or clip.title_text))
                for cut, item in zip(clips, written.clips, strict=True):
                    self.assertEqual(cut.kind, item.kind)
                    self.assertEqual(cut.enabled, item.enabled)
                    if cut.transform:
                        self.assertIsNotNone(item.transform)
                    if cut.kind == ClipKind.ADJUSTMENT and cut.transform:
                        self.assertEqual(item.effects[0].native_identifier, "AE.ADBE Geometry2")
                        zoom = cut.transform.scale[1]
                        scale = item.transform.scale[0]
                        self.assertAlmostEqual(scale.value, zoom.value * 100)
                        self.assertEqual([(key.time.seconds, key.value) for key in scale.keyframes],
                                         [(key.time.seconds, key.value * 100) for key in zoom.keyframes])
                    if cut.selected_audio_channels:
                        self.assertEqual(cut.selected_audio_channels, item.selected_audio_channels)
                    if cut.kind is ClipKind.TITLE:
                        self.assertEqual(item.title_text, cut.title_text)
                    elif cut.kind is not ClipKind.ADJUSTMENT:
                        self.assertEqual(original[cut.media_id or cut.nested_sequence_id],
                                         exported[item.media_id or item.nested_sequence_id])
                    for field in ("record_start", "record_end", "source_in", "source_out"):
                        value = getattr(cut, field)
                        if value is not None:
                            self.assertEqual(round(value.seconds * TICKS_PER_SECOND),
                                             getattr(item, field).seconds * TICKS_PER_SECOND)

    @unittest.skipUnless((REFERENCES / "GEORGE.drp").exists() and
                         (REFERENCES / "GEORGE_V8_conversion/GEORGE_V8_FULL.prproj").exists(),
                         "Private V8 references unavailable")
    def test_full_project_video_placements_against_v8(self):
        source = read_resolve_project(REFERENCES / "GEORGE.drp").project
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "full.prproj"
            report = write_premiere_project(source, path, allow_lossy=True)
            self.assertTrue(report.succeeded, report.issues)
            actual = read_premiere_project(path).project
        reference = read_premiere_project(REFERENCES / "GEORGE_V8_conversion/GEORGE_V8_FULL.prproj").project
        angles = [clip for sequence in actual.sequences if sequence.is_multicam
                  for track in sequence.tracks if track.kind == "video" for clip in track.clips if clip.media_id]
        self.assertTrue(angles)
        for clip in angles:
            self.assertEqual(clip.transform.scale[0].value, 50)

        def placements(project):
            return {sequence.name.strip(): [[_timing(clip) for clip in track.clips]
                                            for track in sequence.tracks if track.kind == "video"]
                    for sequence in project.sequences}

        observed, baseline = placements(actual), placements(reference)
        self.assertEqual(observed.keys(), baseline.keys())
        for name in observed:
            for track, expected_track in zip(observed[name], baseline[name], strict=True):
                for times, expected_times in zip(track, expected_track, strict=True):
                    for value, expected_value in zip(times, expected_times, strict=True):
                        self.assertLessEqual(abs(value - expected_value), Fraction(1, 48000))

    @unittest.skipUnless(all(path.exists() for path in (
        EVAN / "EVAN.drp", EVAN / "Individual Sequences" / f"{EDIT}.prproj", REFERENCES / f"{EDIT} .xml",
    )), "Private V7 references unavailable")
    def test_individual_multicam_edit_against_resolve_xml_and_v7_recordings(self):
        source = read_resolve_project(EVAN / "EVAN.drp").project
        edit = next(sequence for sequence in source.sequences if sequence.name.strip() == EDIT)
        selected = select_editorial_sequence(source, edit.id)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "edit.prproj"
            report = write_premiere_project(selected, path, allow_lossy=True)
            self.assertTrue(report.succeeded, report.issues)
            actual = read_premiere_project(path).project
        self.assertEqual(len(actual.sequences), 2)
        timeline = next(sequence for sequence in actual.sequences if sequence.is_editorial)
        oracle = ET.parse(REFERENCES / f"{EDIT} .xml")
        video = oracle.findall("sequence/media/video/track/clipitem")
        expected = [tuple(Fraction(item.findtext(field)) for field in ("start", "end", "in", "out"))
                    for item in video]
        self.assertEqual([tuple(value * 24 for value in _timing(clip))
                          for clip in timeline.tracks[0].clips], expected)
        reference = read_premiere_project(EVAN / "Individual Sequences" / f"{EDIT}.prproj").project

        def recordings(project):
            names = {asset.id: asset.name for asset in project.assets}
            return sorted((names[clip.media_id], _timing(clip))
                          for sequence in project.sequences if sequence.is_editorial
                          for track in sequence.tracks if track.kind == "audio" for clip in track.clips)

        actual_audio = recordings(actual)
        expected_audio = recordings(reference)
        self.assertEqual(len(actual_audio), 8)
        assets = {asset.id: asset.name for asset in actual.assets}
        audio_tracks = [track for track in timeline.tracks if track.kind == "audio"]
        self.assertEqual([len(track.clips) for track in audio_tracks], [4, 4])
        self.assertTrue(all(assets[clip.media_id].startswith("LAV") for clip in audio_tracks[0].clips))
        self.assertTrue(all(assets[clip.media_id].startswith("BOOM") for clip in audio_tracks[1].clips))
        for (name, times), (expected_name, expected_times) in zip(actual_audio, expected_audio, strict=True):
            self.assertEqual(name, expected_name)
            for value, expected_value in zip(times, expected_times, strict=True):
                self.assertLessEqual(abs(value - expected_value), Fraction(1, 48000))
