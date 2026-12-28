from collections import Counter
from fractions import Fraction
from pathlib import Path
from queue import Queue
import struct
import tempfile
import unittest
import zlib
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from premieresolve.converters.sequence_selection import select_editorial_sequence
from premieresolve.audio_graph import trace_output
from premieresolve.converters.resolve_audio import recording_labels
from premieresolve.converters.resolve_plan import plan_resolve
from premieresolve.desktop import PremiereSolveWindow
from premieresolve.model import ClipKind
from premieresolve.readers.premiere import TICKS_PER_SECOND, read_premiere_project
from premieresolve.readers.resolve import _parse_frame_position, read_resolve_project
from premieresolve.readers.resolve_audio import _audio_payload, _field_bytes, read_audio_selector_words, read_keyed_dictionary
from premieresolve.readers.resolve_markers import _decompress, _fields
from premieresolve.writers.resolve_codec import fields, mixer_sections
from premieresolve.writers.resolve import ResolveBlockers, _transition, write_resolve_project
from premieresolve.writers.resolve_transitions import TransitionPlacement
from premieresolve.writers.resolve_mixer import studio_model, verify_studio_model
from premieresolve.writers.resolve_mixer_defaults import STUDIO_CLIENTS, STEREO_BUS
from premieresolve.writers.resolve_defaults import display_catalog
from premieresolve.writers.premiere import write_premiere_project


REFERENCES = Path(__file__).resolve().parents[1] / "docs" / "refernce tests"
BOOMERS = REFERENCES / "BIG TESTA" / "92 boomers apply for jobs.drp"
MTG = REFERENCES / "BIG TESTA" / "MTG_V8_CS_0830.prproj"
MTG_EDIT = REFERENCES / 'MTGGoProWmarkers and Gameplay.prproj'
MTG_WORKING = REFERENCES / 'MTG_V25A_ALL_RECORDINGS.drt'
DISSOLVES = REFERENCES / 'Timeline 2.drt'
EVAN = REFERENCES / "EVAN_V7"
EDIT = "evan multicam edit test"


def _timing(clip):
    return tuple(time.seconds for time in (
        clip.record_start, clip.record_end, clip.source_in, clip.source_out,
    ))


class NativeReferenceTests(unittest.TestCase):
    @unittest.skipUnless((REFERENCES / 'Swimmer.prproj').is_file(), 'Swimmer speed reference unavailable')
    def test_swimmer_speed_changes(self):
        def final(project):
            sequence, = [item for item in project.sequences if item.name == 'Swimmer - Final']
            clip, = [item for track in sequence.tracks for item in track.clips]
            self.assertEqual(clip.record_end.in_rate(sequence.frame_rate), 658)
            self.assertIsNone(clip.time_map_error)
            return sequence, clip.time_map

        project = read_premiere_project(REFERENCES / 'Swimmer.prproj').project
        sequence, original = final(project)
        self.assertEqual(len(original), 270)
        for extension in ('drp', 'drt'):
            with self.subTest(extension=extension), tempfile.TemporaryDirectory() as folder:
                archive = Path(folder) / f'swimmer.{extension}'
                selected = project if extension == 'drp' else select_editorial_sequence(project, sequence.id)
                write_resolve_project(selected, archive, review=True, allow_lossy=True)
                restored = read_resolve_project(archive).project
                destination = archive.with_suffix('.prproj')
                write_premiere_project(restored, destination, allow_lossy=True)
                _, recovered = final(read_premiere_project(destination).project)
                for time, position in original[:-1]:
                    self.assertAlmostEqual(dict(recovered)[time], position, places=9)

    @unittest.skipUnless(any(REFERENCES.glob('Live Class Trending 02-2--*.prproj')), 'Car ramp reference unavailable')
    def test_interpreted_car_footage_and_trimmed_speed_handles(self):
        project = read_premiere_project(next(REFERENCES.glob('Live Class Trending 02-2--*.prproj'))).project
        assets = {asset.id: asset for asset in project.assets}
        clips = [clip for sequence in project.sequences for track in sequence.tracks for clip in track.clips]
        self.assertEqual(sum('unsupported eased' in (clip.time_map_error or '') for clip in clips), 9)
        self.assertEqual(sum('reverse playback combined' in (clip.time_map_error or '') for clip in clips), 3)
        mapped = [clip for clip in clips if clip.time_map]
        self.assertEqual(len(mapped), 17)
        for clip in mapped:
            asset = assets[clip.media_id]
            self.assertEqual(asset.video_frame_rate, 50)
            self.assertTrue(all(0 <= position * 50 <= asset.frame_count for _, position in clip.time_map))

    @unittest.skipUnless(all((REFERENCES / name).is_file() for name in ('25_time_remap.prproj', '37_retime.prproj')),
                         'Premiere retime references unavailable')
    def test_nested_speed_references_across_both_archives(self):
        def cuts(project):
            timeline, = [sequence for sequence in project.sequences if sequence.name == 'Seq B']
            child, = [sequence for sequence in project.sequences if sequence.name == 'Seq A']
            self.assertEqual(timeline.frame_rate, Fraction(30000, 1001))
            video, = [clip for track in timeline.tracks if track.kind == 'video' for clip in track.clips]
            audio, = [clip for track in timeline.tracks if track.kind == 'audio' for clip in track.clips]
            self.assertEqual((video.nested_sequence_id, audio.nested_sequence_id), (child.id, child.id))
            self.assertFalse(audio.time_map)
            self.assertEqual(tuple(value * timeline.frame_rate for value in _timing(audio)), (0, 178, 0, 178))
            self.assertIsNone(video.time_map_error)
            self.assertEqual(video.record_end.in_rate(timeline.frame_rate), length)
            return tuple((record * timeline.frame_rate, source * timeline.frame_rate) for record, source in video.time_map)

        for name, length in [('37_retime', 178), ('25_time_remap', 142)]:
            project = read_premiere_project(REFERENCES / f'{name}.prproj').project
            original = cuts(project)
            if length == 178:
                self.assertEqual(original, ((0, 0), (178, 89)))
            else:
                self.assertEqual(original, ((0, 0), (51, 51), (Fraction(175, 2), 124),
                                            (Fraction(283, 2), 178), (142, 178)))
            for extension in ('drp', 'drt'):
                with self.subTest(name=name, extension=extension), tempfile.TemporaryDirectory() as directory:
                    archive = Path(directory) / f'edit.{extension}'
                    write_resolve_project(project, archive, allow_lossy=True, review=True)
                    resolved = read_resolve_project(archive).project
                    points = cuts(resolved)
                    for frame in range(length):
                        expected = (Fraction(frame, 2) if length == 178 else
                                    min(177, frame + min(73, max(0, 2 * (frame - 51))) / Fraction(2)))
                        actual = next(first + (last - first) * (frame - left) / (right - left)
                                      for (left, first), (right, last) in zip(points, points[1:]) if left <= frame < right)
                        self.assertEqual(actual, expected)
                    output = archive.with_suffix('.prproj')
                    write_premiere_project(resolved, output, allow_lossy=True)
                    self.assertEqual(cuts(read_premiere_project(output).project), points)

    @unittest.skipUnless((REFERENCES / 'evan multicam edit test .drt').is_file(), 'Private EVAN DRT unavailable')
    def test_standalone_evan_keeps_verified_audio_and_video(self):
        source = read_resolve_project(REFERENCES / 'evan multicam edit test .drt')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'evan.prproj'
            report = write_premiere_project(source.project, path, source_warnings=source.warnings, allow_lossy=True)
            restored = read_premiere_project(path).project
        edit, = [sequence for sequence in restored.sequences if not sequence.is_multicam]
        self.assertEqual((len(source.project.sync_groups), len(restored.sync_groups)), (8, 6))
        self.assertEqual(sum(issue.code == 'linked-selection-omitted' for issue in report.issues), 2)
        self.assertEqual((edit.width, edit.height), (1920, 1080))
        video, = [lane for lane in edit.tracks if lane.kind == 'video']
        self.assertEqual([clip.kind for clip in video.clips], [ClipKind.MULTICAM] * 7)
        first, second = [lane for lane in edit.tracks if lane.kind == 'audio']
        names = {asset.id: asset.name for asset in restored.assets}
        self.assertFalse(first.clips)
        self.assertEqual([names[clip.media_id] for clip in second.clips],
                         ['BOOM_004.wav', 'BOOM_004.wav', 'BOOM_006.wav', 'BOOM_005.wav'])
        self.assertTrue(any('unresolved lanes omitted' in issue.message for issue in report.issues))

    @unittest.skipUnless(DISSOLVES.is_file(), 'Private Resolve dissolve reference unavailable')
    def test_native_dissolve_records(self):
        source = read_resolve_project(DISSOLVES)
        timeline, = [sequence for sequence in source.project.sequences if sequence.name == 'Timeline 2']
        self.assertEqual((timeline.width, timeline.height), (1920, 1080))
        self.assertTrue(any('Fusion Transition' in warning for warning in source.warnings))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'dissolves.prproj'
            write_premiere_project(source.project, path, allow_lossy=True)
            restored = read_premiere_project(path).project
            self.assertEqual((len(source.project.sync_groups), len(restored.sync_groups)), (2, 2))
            self.assertEqual([(transition.name, transition.record_start.in_rate(24),
                               transition.record_end.in_rate(24), transition.alignment.in_rate(24))
                              for sequence in restored.sequences for track in sequence.tracks
                              for transition in track.transitions],
                             [('Dip to Black', 68, 92, 12), ('Cross Dissolve', 151, 175, 12)])
        with ZipFile(DISSOLVES) as archive:
            records = {item.findtext('PrettyType'): item for member in archive.namelist()
                       if member.startswith('SeqContainer/') and member.endswith('.xml')
                       for item in ET.fromstring(archive.read(member).replace(b'::', b'__')).iter('Sm2TiTransition')}
        for preset, start, effect in (('Cross Dissolve', 151, (18, 4)), ('Dip To Color Dissolve', 68, (22, 3))):
            expected = records[preset]
            actual = _transition(TransitionPlacement(preset, start, 24, start + 12, 2, 2, effect), 86400)
            self.assertEqual([(field.tag, field.text) for field in actual],
                             [(field.tag, field.text) for field in expected])

    @unittest.skipUnless(BOOMERS.is_file() and MTG_WORKING.is_file(), 'Private native references unavailable')
    def test_native_mixer_client_tables_and_mtg_without_studio_model(self):
        for path in (BOOMERS, MTG_WORKING, REFERENCES / 'GEORGE.drp', EVAN / 'EVAN.drp',
                     REFERENCES / 'evan multicam edit test .drt'):
            if not path.is_file():
                continue
            models = []
            with ZipFile(path) as archive:
                for name in archive.namelist():
                    if not name.endswith('MpFolder.xml'):
                        continue
                    root = ET.fromstring(archive.read(name).replace(b'::', b'__'))
                    for sequence in root.iter('Sm2Sequence'):
                        metadata = read_keyed_dictionary(bytes.fromhex(sequence.findtext('FieldsBlob')))
                        if 'FLStudioModelBA' in metadata:
                            container = ET.fromstring(archive.read(f"SeqContainer/{metadata['SeqRef']}.xml").replace(b'::', b'__'))
                            layouts = [track.findtext('SubType') for track in container.findall('AudioTrackVec/Element/Sm2TiTrack')]
                            models.append((metadata['FLStudioModelBA'], tuple({'0': 2, '1': 1}[kind] for kind in layouts)))
            self.assertEqual(bool(models), path != MTG_WORKING)
            for model, widths in models:
                channels = sum(widths)
                if path != BOOMERS:
                    verify_studio_model(model, widths)
                    if widths != (1, 1):
                        strips = slice(len(STUDIO_CLIENTS), -len(STEREO_BUS))
                        self.assertEqual(zlib.decompress(model[4:])[strips], zlib.decompress(studio_model(widths)[4:])[strips])
                self.assertTrue({'EditProject', 'Mixes', 'EffectContext'} <= set(mixer_sections(model, expected_channels=channels)))
                with self.assertRaisesRegex(ValueError, 'channel width'):
                    mixer_sections(model, expected_channels=channels + 1)
                for invalid in (model[:-1], model + b'junk', bytes(4) + model[4:]):
                    with self.assertRaises(ValueError):
                        mixer_sections(invalid)

    def _mtg_camera_links(self, path):
        with ZipFile(path) as archive:
            def document(member):
                return ET.fromstring(archive.read(member).replace(b'::', b'__'))

            items = [item for member in archive.namelist() if member.endswith('MpFolder.xml')
                     for item in document(member).findall('MediaVec/Element/*')]
            videos = {}
            descriptors = {}
            for item in items:
                if item.tag != 'Sm2MpVideoClip':
                    continue
                location = _audio_payload(item.findtext('Video/BtVideoInfo/Clip'))
                name = _field_bytes(location, 2).upper()
                if name.startswith((b'C', b'D')) and name.endswith(b'.MXF'):
                    videos[item.get('DbId')] = (_field_bytes(location, 1) + b'/' + name).decode().casefold()
                    audio = item.find('EmbeddedAudioVec/Element/BtAudioInfo')
                    audio_location = _audio_payload(audio.findtext('Clip'))
                    self.assertEqual(_field_bytes(audio_location, 1), _field_bytes(location, 1))
                    self.assertEqual(_field_bytes(audio_location, 2).upper(), name)
                    self.assertEqual(_field_bytes(audio_location, 5), b'Linear PCM')
                    tracks = read_keyed_dictionary(bytes.fromhex(audio.findtext('TracksBA')))
                    self.assertEqual(len(tracks), 4 if name.startswith(b'C') else 8)
                    timing = read_keyed_dictionary(bytes.fromhex(item.findtext('Video/BtVideoInfo/Time')))
                    timing.pop('UniqueId')
                    streams = [read_keyed_dictionary(tracks[str(index)]) for index in range(len(tracks))]
                    for stream in streams:
                        stream.pop('UniqueId')
                        stream.pop('MXFMetadata', None)
                        stream['StartTime'] = round(stream['StartTime'] * stream['SampleRate'])
                    descriptors[name] = timing, streams
            self.assertEqual(len(set(videos.values())), 19)
            links = Counter()
            for item in items:
                if item.tag != 'Sm2MpMulticamClip':
                    continue
                metadata = read_keyed_dictionary(bytes.fromhex(item.findtext('Sequence/Sm2Sequence/FieldsBlob')))
                container = document(f"SeqContainer/{metadata['SeqRef']}.xml")
                for track in container.findall('VideoTrackVec/Element/Sm2TiTrack'):
                    angle = read_keyed_dictionary(bytes.fromhex(track.findtext('FieldsBlob')))['AngleId']
                    for clip in track.iter('Sm2TiVideoClip'):
                        source = videos.get(clip.findtext('MediaRef'))
                        if source is None:
                            continue
                        self.assertEqual(clip.findtext('MediaFilePath').casefold(), source)
                        links[item.findtext('Name'), angle, source, track.findtext('Flags'), clip.findtext('Flags'),
                              clip.findtext('Start'), clip.findtext('Duration'), clip.findtext('In') or '0',
                              clip.findtext('MediaFrameRate'), float(clip.findtext('MediaStartTime'))] += 1
            return links, descriptors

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
        for source in (reference, generated):
            self.assertEqual(len(list(source.iter('Sm2MpTimelineClip'))), 1)
            self.assertEqual(len(list(source.iter('Sm2MpCompoundClip'))), 1)
            self.assertEqual(source.findtext('.//Sm2MpCompoundClip/PTZRPreset/SmPTZRPreset/Presets'), '7b7d')
            for video in source.iter('BtVideoInfo'):
                self.assertEqual(read_keyed_dictionary(bytes.fromhex(video.findtext('Proxy')))['DataManagerID'], 50)
        for pool, archive_path in ((reference, MTG_WORKING), (generated, path)):
            with ZipFile(archive_path) as archive:
                for multicam in pool.iter('Sm2MpMulticamClip'):
                    blob = multicam.findtext('Sequence/Sm2Sequence/FieldsBlob')
                    identity = read_keyed_dictionary(bytes.fromhex(blob))['SeqRef']
                    container = ET.fromstring(archive.read(f'SeqContainer/{identity}.xml').replace(b'::', b'__'))
                    angles = {'0': [], '1': []}
                    for track in container.iter('Sm2TiTrack'):
                        kind = track.findtext('Type')
                        settings = read_keyed_dictionary(bytes.fromhex(track.findtext('FieldsBlob')))
                        angles[kind].append(settings['AngleId'])
                        if kind == '1':
                            self.assertGreaterEqual(int(track.findtext('SubType')), 258)
                    self.assertTrue(angles['0'])
                    self.assertEqual(angles['0'], angles['1'])
        self._compare_compound_media(reference, generated, path)
        self._compare_mtg_routes(reference, generated, path)

    def _compare_mtg_routes(self, reference, generated, path):
        def container(archive, item):
            blob = item.findtext('.//Sm2Sequence/FieldsBlob')
            identity = read_keyed_dictionary(bytes.fromhex(blob))['SeqRef']
            return ET.fromstring(archive.read(f'SeqContainer/{identity}.xml').replace(b'::', b'__'))

        def cuts(archive, pool):
            edit = container(archive, pool.find('.//Sm2MpTimelineClip'))
            video = [(index, clip.findtext('Start'), clip.findtext('Duration'))
                     for index, track in enumerate(edit.iter('Sm2TiTrack'))
                     for clip in track.iter('Sm2TiVideoClip') if not clip.findtext('PrettyType')]
            audio = {(index, clip.findtext('Start')): clip
                    for index, track in enumerate(edit.iter('Sm2TiTrack'))
                    for clip in track.iter('Sm2TiAudioClip')}
            return video, audio

        def switches(archive, pool):
            sources = {item.get('DbId'): item.findtext('Name') for item in pool.iter('Sm2MpMulticamClip')}
            edit = container(archive, pool.find('.//Sm2MpTimelineClip'))
            return [(index, clip.findtext('Start'), sources[clip.findtext('MediaRef')],
                     _field_bytes(_field_bytes(_audio_payload(clip.findtext('FieldsBlob')), 1), 3))
                    for index, track in enumerate(edit.findall('VideoTrackVec/Element/Sm2TiTrack'))
                    for clip in track.iter('Sm2TiVideoClip') if clip.findtext('MediaRef') in sources]

        def cameras(archive, pool):
            source, = [item for item in pool.iter('Sm2MpMulticamClip') if item.findtext('Name') == 'GAMEPLAY SCENE 2']
            tracks = container(archive, source).findall('VideoTrackVec/Element/Sm2TiTrack')
            return [(index, Path(clip.findtext('MediaFilePath')).name, clip.findtext('Start'),
                     clip.findtext('In') or '0', int(clip.findtext('Duration')))
                    for index, track in enumerate(tracks) for clip in track.iter('Sm2TiVideoClip')]

        def descriptors(pool):
            result = {}
            for video in pool.iter('BtVideoInfo'):
                locator = {key: value for key, wire, value in _fields(_audio_payload(video.findtext('Clip')))}
                geometry = read_keyed_dictionary(bytes.fromhex(video.findtext('Geometry')))
                raw = bytes.fromhex(video.findtext('Radiometry'))
                payload = _decompress(raw[1:]) if raw[0] == 129 else raw[1:]
                color = {key: value for key, wire, value in _fields(payload) if wire == 0}
                result[locator[1], locator[2].lower()] = locator[5], locator[18], geometry['FrameSize'], color
            return result

        expected_descriptors = descriptors(reference)
        self.assertEqual(len(expected_descriptors), 102)
        self.assertEqual(descriptors(generated), expected_descriptors)
        with ZipFile(MTG_WORKING) as archive:
            old_video, previous = cuts(archive, reference)
            expected_cameras = cameras(archive, reference)
            expected_switches = switches(archive, reference)
            self.assertEqual(len(expected_switches), 391)
        with ZipFile(path) as archive:
            self.assertEqual(switches(archive, generated), expected_switches)
            new_video, current = cuts(archive, generated)
            actual_cameras = cameras(archive, generated)
            self.assertEqual(len(actual_cameras), 27)
            for expected, actual in zip(expected_cameras, actual_cameras, strict=True):
                self.assertEqual(expected[:-1], actual[:-1])
                self.assertEqual(abs(expected[-1] - actual[-1]), int(actual[1] == 'JN Cam 3 Games Begin .mov'))
            edit = container(archive, generated.find('.//Sm2MpTimelineClip'))
            companion_tracks = {index for index, track in enumerate(edit.iter('Sm2TiTrack'))
                                if ' · Mix ' in (track.findtext('UserDefinedName') or '')}
            self.assertEqual(len(companion_tracks), 6)
            companions = [current.pop(key) for key in list(current) if key[0] in companion_tracks]
            self.assertEqual(len(companions), 204)
            originals = {item.get('DbId'): item for item in current.values()}
            for peer in companions:
                self.assertEqual(peer.findtext('Flags'), '2')
                base = _field_bytes(_audio_payload(peer.findtext('FieldsBlob')), 1)
                self.assertIn(_field_bytes(base, 3), (b'Camera 12', b'Camera 13', b'Camera 14'))
                links = read_keyed_dictionary(_field_bytes(_field_bytes(base, 1), 1))
                self.assertTrue(any(key in originals and all(peer.findtext(field) == originals[key].findtext(field)
                    for field in ('MediaRef', 'In', 'Start', 'Duration', 'Flags')) for key in links.values()))
            sources = {item.get('DbId'): container(archive, item) for item in generated.iter('Sm2MpMulticamClip')}
        self.assertEqual(len(old_video), 447)
        self.assertCountEqual(old_video, new_video)
        self.assertEqual((len(previous), len(current)), (2194, 2219))
        self.assertLessEqual(previous.keys(), current.keys())
        self.assertEqual(sum(previous[key].findtext('Duration') != current[key].findtext('Duration')
                             for key in previous), 3)
        recordings = {item.get('DbId'): item for item in reference.iter('Sm2MpAudioClip')}
        verified = 0
        for key, clip in current.items():
            source = sources.get(clip.findtext('MediaRef'))
            if source is None:
                self.assertIn(key, previous)
                continue
            angle = _field_bytes(_field_bytes(_audio_payload(clip.findtext('FieldsBlob')), 1), 3).decode()
            lane, = [track for track in source.findall('AudioTrackVec/Element/Sm2TiTrack')
                     if read_keyed_dictionary(bytes.fromhex(track.findtext('FieldsBlob')))['AngleId'] == angle]
            if key not in previous:
                self.assertEqual(list(lane.iter('Sm2TiAudioClip')), [])
                continue
            trim = _parse_frame_position(clip.findtext('In'))
            placement, = [item for item in lane.iter('Sm2TiAudioClip')
                          if 0 <= trim - _parse_frame_position(item.findtext('Start')) <
                          _parse_frame_position(item.findtext('Duration'))]
            prior = previous[key]
            self.assertEqual(placement.findtext('MediaFilePath').casefold(), prior.findtext('MediaFilePath').casefold())
            offset = trim - _parse_frame_position(placement.findtext('Start')) + _parse_frame_position(placement.findtext('In'))
            self.assertAlmostEqual(float(offset), float(_parse_frame_position(prior.findtext('In'))), places=6)
            audio = recordings[prior.findtext('MediaRef')]
            base = _field_bytes(_audio_payload(audio.findtext('FieldsBlob')), 1)
            group = read_keyed_dictionary(read_keyed_dictionary(_field_bytes(base, 5))['0'])
            channel = read_keyed_dictionary(read_keyed_dictionary(group['ChannelVecBA'])['0']).get('ChannelIdx', 0)
            local, = read_audio_selector_words(clip.findtext('VirtualAudioTrackBA'))
            words = read_audio_selector_words(placement.findtext('VirtualAudioTrackBA'))
            self.assertEqual(int(lane.findtext('SubType')), 256 + len(words))
            self.assertEqual(words[local - 0x4001], 0x4001 + channel)
            verified += 1
        self.assertEqual(verified, 998)

    def _compare_compound_media(self, reference, generated, path):
        with self.subTest(source='compound'):
            descriptions = []
            for source, archive_path in ((reference, MTG_WORKING), (generated, path)):
                sequence = source.find('.//Sm2MpCompoundClip/Sequence/Sm2Sequence')
                reference_id = read_keyed_dictionary(bytes.fromhex(sequence.findtext('FieldsBlob')))['SeqRef']
                with ZipFile(archive_path) as archive:
                    container = ET.fromstring(archive.read(f'SeqContainer/{reference_id}.xml').replace(b'::', b'__'))
                    project = ET.fromstring(archive.read('project.xml').replace(b'::', b'__'))
                cuts = list(container.iter('Sm2TiVideoClip'))
                self.assertEqual(len(cuts), 2)
                media_id, = {clip.findtext('MediaRef') for clip in cuts}
                video = source.find(f'.//Sm2MpVideoClip[@DbId="{media_id}"]/Video/BtVideoInfo')
                locator = {key: value for key, wire, value in _fields(bytes.fromhex(video.findtext('Clip'))[9:])}
                self.assertEqual(locator[2], locator[6])
                self.assertEqual(len(locator[7]), 36)
                self.assertEqual((locator[15], locator[16], locator[18]), (12, 100, 16384))
                timing = read_keyed_dictionary(bytes.fromhex(video.findtext('Time')))
                self.assertEqual((timing['NumFrames'], timing['Timecode']), (14460, '00:00:00:00'))
                geometry = read_keyed_dictionary(bytes.fromhex(video.findtext('Geometry')))
                descriptions.append((locator[2], locator[5], geometry['FrameSize'], video.findtext('Radiometry')))
                setup = read_keyed_dictionary(bytes.fromhex(project.findtext('.//SM_Config/FieldsBlob')))['SetupBA']
                self.assertEqual(setup[8], 129)
                self.assertIn(fields({226: display_catalog()}), _decompress(setup[9:]))
                for clip in cuts:
                    self.assertEqual(clip.findtext('Duration'), '47')
                    self.assertTrue(clip.findtext('MediaFilePath').endswith('/' + locator[2].decode()))
                    self.assertAlmostEqual(struct.unpack('>Bd', bytes.fromhex(clip.findtext('MediaTimemapBA')))[1],
                                           14459 * 1001 / 30000, places=10)
            self.assertEqual(descriptions[0], descriptions[1])

    @unittest.skipUnless(MTG_EDIT.is_file(), 'Private MTG project unavailable')
    def test_mtg_multicam_source_and_placement_flags_are_distinct(self):
        project = read_premiere_project(MTG_EDIT).project
        sources = {source.id: source.name for source in project.multicam_sources}
        cuts = [clip for sequence in project.sequences for track in sequence.tracks
                if track.kind == 'video' for clip in track.clips if clip.multicam_source_id]
        self.assertEqual(len(cuts), 395)
        self.assertCountEqual([sources[clip.multicam_source_id] for clip in cuts if not clip.selected_video_angle],
                              ['Scene 3_Nigel GoPro', 'Scene 3_Evan Gopro', 'Scene 3_George GoPro'])
        enabled, = [clip for clip in cuts if sources[clip.multicam_source_id] == 'Multicam']
        self.assertEqual(enabled.selected_video_angle, f'{enabled.multicam_source_id}:angle:9')

    @unittest.skipUnless(MTG_EDIT.is_file(), 'Private MTG project unavailable')
    def test_desktop_exports_mtg_with_one_timeline_and_one_compound(self):
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = Queue()
        with tempfile.TemporaryDirectory() as directory:
            window._export_worker(MTG_EDIT, Path(directory), '')
            kind, summary = window.result_queue.get_nowait()
            self.assertEqual(kind, 'export', summary if kind == 'error' else '')
            self.assertTrue(summary['project']['succeeded'])
            self.assertEqual(summary['media_availability'], {'mode': 'project-only', 'total': 262,
                                                             'found': None, 'unavailable': []})
            self.assertEqual(sum(bool(entry['name']) for entry in summary['recording_channels']), 38)
            graph = summary['resolve_plan']['audio_graph']
            nodes = {tuple(node['id']) for node in graph['nodes']}
            self.assertEqual(len(nodes), len(graph['nodes']))
            self.assertTrue(all(tuple(edge[key]) in nodes for edge in graph['edges'] for key in ('source', 'target')))
            routes = [route for edge in graph['edges'] for route in edge.get('routes', ())]
            self.assertEqual(len(routes), 1023)
            self.assertFalse(any(route['unresolved'] for route in routes))
            modes = [{item['mode'] for item in route['contributors'] if not item['inactive']} for route in routes]
            self.assertEqual(modes.count({'empty'}), 25)
            self.assertEqual(modes.count({'hard-pan', 'stereo'}), 92)
            self.assertEqual(modes.count({'hard-pan'}), 906)
            archive = summary['resolve_archives']['drp']
            self.assertTrue(archive['succeeded'], archive.get('error'))
            self.assertEqual([item['name'] for item in archive['media_pool'] if item['kind'] == 'timeline'], ['MTG_V1'])
            self.assertEqual(sum(item['kind'] == 'multicam' for item in archive['media_pool']), 15)
            self.assertTrue(all(item['bins'][0] == 'Master' for item in archive['media_pool']))
            self.assertFalse(any(issue['code'] == 'camera-gap' for issue in archive['issues']))
            shots = [shot for item in archive['media_pool'] for angle in item.get('angles', [])
                     for shot in angle['placements']]
            self.assertEqual(len(shots), 141)
            self.assertEqual([shot['selected_angle'] for shot in shots if 'selected_angle' in shot], ['Camera 1'] * 3)
            project = read_resolve_project(archive['output_path']).project
            self.assertEqual(len(project.multicam_sources), 15)
            self.assertEqual(len(project.assets), 128)
            recordings = [asset for asset in project.assets if asset.name.upper().endswith('.WAV')
                          and (asset.audio_channel_count or 0) > 2]
            self.assertEqual(len(recordings), 15)
            self.assertEqual(len({asset.path for asset in recordings}), 15)
            self.assertEqual(len(project.sequences), 17)
            entry, = summary['timelines']
            self.assertEqual(entry['sequence_name'], 'MTG_V1')
            self.assertTrue(entry['report']['succeeded'], entry['report'].get('error'))
            if MTG_WORKING.is_file():
                expected, descriptors = self._mtg_camera_links(MTG_WORKING)
                self.assertEqual(sum(expected.values()), 26)
                shared = Counter(('Multicam', *link[1:]) for link in expected.elements() if link[0] == 'GAMEPLAY SCENE 2')
                self.assertEqual(sum(shared.values()), 3)
                for output in (archive['output_path'], entry['path']):
                    with ZipFile(output) as exported:
                        fades = [item for member in exported.namelist() if member.startswith('SeqContainer/')
                                 and member.endswith('.xml') for item in ET.fromstring(
                                     exported.read(member).replace(b'::', b'__')).iter('Sm2TiTransition')
                                 if item.findtext('PrettyType') == 'Cross Dissolve']
                    self.assertEqual([(item.findtext('Start'), item.findtext('Duration'), item.findtext('Position'))
                                      for item in fades], [('30', '18', '2'), ('79', '24', '2'), ('128', '30', '2')])
                    actual, generated = self._mtg_camera_links(output)
                    self.assertEqual(actual, expected + shared)
                    for name in descriptors:
                        self.assertEqual(generated[name], descriptors[name], name)
                self._compare_mtg_profile(entry['path'])
            for restored in (project, read_resolve_project(entry['path']).project):
                widths = Counter(asset.audio_channel_count for asset in restored.assets
                                 if asset.name.upper().endswith('.MXF') and asset.name.startswith(('C', 'D')))
                self.assertEqual(widths, {4: 9, 8: 10})
                multicams = [item for item in restored.sequences if item.is_multicam]
                lanes = [track for item in multicams for track in item.tracks]
                gameplay, = [item for item in multicams if item.name == 'GAMEPLAY SCENE 2']
                camera_tracks = [track for track in gameplay.tracks if track.kind == 'video']
                self.assertEqual([len(track.clips) for track in camera_tracks], [1, 1, 2, 1, 1, 2, 2, 3, 5, 6, 3, 0, 0, 0])
                self.assertTrue(all(clip.media_id for track in camera_tracks for clip in track.clips))
                for kind, occupied in (('video', 83), ('audio', 9)):
                    tracks = [track for track in lanes if track.kind == kind]
                    self.assertEqual((len(tracks), sum(bool(track.clips) for track in tracks)), (109, occupied))
                cuts = [clip for item in restored.sequences for track in item.tracks for clip in track.clips]
                self.assertEqual(sum(bool(clip.selected_audio_lane) for clip in cuts), 1023 + 204)
                self.assertEqual(sum(bool(clip.selected_video_angle) for clip in cuts), 394)
                edit, = [item for item in restored.sequences if item.is_editorial]
                compound, = [item for item in restored.sequences if item.is_compound]
                self.assertEqual(compound.name, 'Nested Sequence 01')
                self.assertEqual([len(track.clips) for track in compound.tracks if track.kind == 'video'], [0, 1, 1])
                placements = [(track.index, clip.record_start.in_rate(edit.frame_rate), clip.nested_sequence_id)
                              for track in edit.tracks for clip in track.clips if clip.kind == ClipKind.NESTED_SEQUENCE]
                self.assertEqual(placements, [(1, 19607, compound.id)])
                self.assertEqual(edit.name, entry['sequence_name'])
                self.assertEqual((*[sum(len(track.clips) for track in edit.tracks if track.kind == kind)
                                    for kind in ('video', 'audio')], len(edit.markers)), (492, 2219 + 204, 10))
            feedback = Path(summary['feedback_path']).read_text()
            self.assertIn('Project-only conversion: 262 media references', feedback)
            self.assertNotIn('Media found:', feedback)
            self.assertIn('Linked WAV groups on adaptive tracks: 4', feedback)
            self.assertIn('Same-bin video aliases sharing media: 15', feedback)
            self.assertIn('Editorial timelines: 1 | Compound sources: 1', feedback)
            self.assertIn('Check centered rotation: 3', feedback)
            self.assertNotIn('Rotation not applied', feedback)
            self.assertNotIn('Disabled cuts missing mix', feedback)
            for text in ('Clip restoration not applied: 333', 'Cuts with additional linked mix tracks: 92',
                         'Custom fade curves not reproduced: 22', 'Clip marker entries in inventory only: 615',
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
        self.assertEqual((len(plan.sequence_order), len(plan.timelines), len(project.multicam_sources)), (199, 33, 158))
        self.assertEqual(sum(item.is_compound for item in project.sequences), 8)
        tracks = [track for sequence in project.sequences for track in sequence.tracks]
        self.assertEqual(sum(len(track.clips) for track in tracks), 24173)
        self.assertEqual(sum(len(track.transitions) for track in tracks), 993)
        self.assertEqual(sum(bool(clip.historical_media_id) for track in tracks for clip in track.clips), 38)
        historical = {clip.historical_media_id for track in tracks for clip in track.clips if clip.historical_media_id}
        self.assertEqual(len(plan.timelines[5].media_ids), 271)
        self.assertTrue(historical.issubset(plan.timelines[5].media_ids))
        audio = [clip for track in tracks if track.kind == "audio" for clip in track.clips]
        self.assertEqual(sum(bool(clip.selected_audio_channels) for clip in audio), 11993)
        self.assertEqual(sum(bool(clip.sequence_output_channels) for clip in audio), 6471)
        sequences = {item.id: item for item in project.sequences}
        children = {source.id: sequences[source.sequence_id] for source in project.multicam_sources}
        routes = [trace_output(children.get(clip.multicam_source_id) or sequences[clip.nested_sequence_id], clip, output)
                  for clip in audio for output in clip.sequence_output_channels]
        self.assertEqual(len(routes), 6482)
        self.assertEqual(sum(route.status == 'routed' for route in routes), 6129)
        self.assertEqual(sum(route.status == 'explicit-empty-track' for route in routes), 313)
        self.assertEqual(sum(route.status == 'declared-unpatched' for route in routes), 40)
        self.assertFalse(any(clip.selected_audio_channels and clip.sequence_output_channels for clip in audio))
        self.assertTrue(all(item.sequence_ids[-1] == item.editorial_id for item in plan.timelines))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'all.drp'
            with self.assertRaises(ResolveBlockers) as blocked:
                write_resolve_project(project, output, allow_lossy=True, review=True)
            self.assertFalse(output.exists())
            timeline = plan.timelines[5]
            labeled = recording_labels(project)
            for suffix in ('drp', 'drt'):
                selected = timeline.select(labeled, standalone_name='single' if suffix == 'drp' else None)
                path = Path(directory) / f'single.{suffix}'
                report = write_resolve_project(selected, path, allow_lossy=True, review=True)
                self.assertTrue(report.succeeded)
                self.assertEqual(sum(issue.code == 'historical-source' for issue in report.issues), 38)
        self.assertEqual(blocked.exception.counts, {'Unsupported generator clip': 2,
                         'Reverb not mapped (clip)': 1, 'Missing multicam video angle': 2})
        for detail in blocked.exception.details:
            if detail['reason'] == 'Missing multicam video angle':
                self.assertTrue(detail['track_muted'])
                self.assertFalse(detail['editorial'])
                self.assertEqual(len(detail['populated_video_lanes']), 11)
            elif detail['reason'] == 'Unsupported generator clip':
                self.assertEqual(detail['effects'], ['AE.ADBE Shape'])
            else:
                self.assertEqual(len(detail['inserts']), 1)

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
            self.assertEqual(len(source.sync_groups), 826)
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
                self.assertEqual(len(actual.sync_groups), len(expected.sync_groups))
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
        placements = {}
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
                    placements[cut.id] = item.id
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
        self.assertCountEqual([frozenset(placements[member] for member in group.member_ids)
                               for group in expected.sync_groups],
                              [frozenset(group.member_ids) for group in actual.sync_groups])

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
        self.assertEqual((len(source.sync_groups), len(actual.sync_groups)), (4, 4))
        for project in (source, actual):
            pool = {identity for folder in project.bins for identity in folder.sequence_ids}
            self.assertTrue(all(sequence.id in pool for sequence in project.sequences if sequence.is_multicam))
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
        self.assertEqual(len(source.sync_groups), 9)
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
