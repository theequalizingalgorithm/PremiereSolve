from contextlib import redirect_stdout
from dataclasses import replace
from fractions import Fraction
import gzip
import hashlib
import io
import struct
import zlib
from pathlib import Path
from queue import Queue
import tempfile
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from premieresolve.cli import main
from premieresolve.converters.resolve_audio import level_measurements, map_clip_levels, recording_labels
from premieresolve.converters.resolve_feedback import _status, review_summary
from premieresolve.converters.report import ConversionReport, SourceOmission
from premieresolve.converters.resolve_plan import plan_resolve
from premieresolve.desktop import PremiereSolveWindow
from premieresolve.model import (AudioBus, Clip, ClipKind, Effect, EffectParameter, Keyframe, Marker, MulticamAngle,
                                 MulticamSource, ProjectBin, Time, Transform, Transition)
from premieresolve.readers.premiere import _direct_patch, _video_description, read_premiere_project, TICKS_PER_SECOND
from premieresolve.readers.resolve import _decode_resolution, _effect_blocks, _with_motion, read_resolve_project
from premieresolve.readers.resolve_audio import read_audio_selector_words, read_keyed_dictionary
from premieresolve.readers.resolve_markers import _fields
from premieresolve.writers.fcp7 import write_fcp7_xml
from premieresolve.writers.resolve import _audio_lane, _pair_multicam_tracks, _recording_origins, _review_timing, _verify_graph, write_resolve_project
from premieresolve.writers.resolve_codec import dictionary, envelope, fields, sequence_setup
from premieresolve.writers.resolve_defaults import display_catalog
from premieresolve.writers.resolve_mixer import studio_model, verify_studio_model
from premieresolve.writers.resolve_mixer_defaults import STEREO_BUS, STUDIO_CLIENTS
from premieresolve.readers.premiere import _historical_sources
from premieresolve.writers.resolve_effects import compensate_anchor, filters
from premieresolve.timecode import frame_label
from premieresolve.writers.fcp7 import _timecode_frame
from premieresolve.writers.resolve import _RATE_LABELS
from premieresolve.writers.resolve_retime import read_curve
from premieresolve.readers.premiere import _title_geometry
from premieresolve.writers.resolve import ResolveBlockers, _read_rotation, _read_volume_keys
from premieresolve.writers.resolve import _bind_recordings, _recording_bank, _video_aliases
from premieresolve.writers.resolve import _check_camera_coverage, _expose_camera_banks, _video_descriptor
from premieresolve.writers.resolve import _media, _verify_media_descriptors, _verify_audio_groups
from premieresolve.writers.resolve_codec import locator
from premieresolve.writers.resolve_transitions import placement
from premieresolve.writers.lumetri import add_lumetri
from premieresolve.writers.premiere import _Builder, write_premiere_project
from test_premiere_reader import _audio_bus_project_xml


def _linked_edit():
    second = TICKS_PER_SECOND
    xml = _audio_bus_project_xml().decode().replace('8475667200', str(second // 24))
    xml = xml.replace(str(8475667200 * 150), str(second * 2))
    xml = xml.replace('<InPoint>0</InPoint>', f'<InPoint>{second}</InPoint>')
    xml = xml.replace(f'<OutPoint>{second * 2}', f'<OutPoint>{second * 3}')
    xml = xml.replace('Camera A.mov', 'Café + A.mov')
    xml = xml.replace('</VideoStream>', f'<FrameRect>0,0,3840,2160</FrameRect><Duration>{second*4}</Duration></VideoStream>')
    xml = xml.replace('</AudioStream>', f'<Duration>{second*4}</Duration></AudioStream>')
    xml = xml.replace('<TrackItems/>', '<TrackItems><TrackItem ObjectRef="sound"/></TrackItems>')
    xml = xml.replace('</Sequence>', '''<PersistentGroupContainer><LinkContainer><Links>
        <Link ObjectRef="pair"/></Links></LinkContainer></PersistentGroupContainer></Sequence>''')
    return xml.replace('</PremiereData>', f'''
        <Link ObjectID="pair"><TrackItemGroup><TrackItems><TrackItem ObjectRef="timeline-item"/>
        <TrackItem ObjectRef="sound"/></TrackItems></TrackItemGroup></Link>
        <AudioClipTrackItem ObjectID="sound"><ClipTrackItem><TrackItem><Start>0</Start><End>{second*2}</End>
        </TrackItem><SubClip ObjectRef="sub"/></ClipTrackItem></AudioClipTrackItem>
        <SubClip ObjectID="sub"><Clip ObjectRef="cut"/></SubClip>
        <AudioClip ObjectID="cut"><Clip><Source ObjectRef="mic"/><InPoint>{second}</InPoint>
        <OutPoint>{second*3}</OutPoint></Clip><SecondaryContents><SecondaryContentItem ObjectRef="selection"/>
        </SecondaryContents></AudioClip>
        <AudioMediaSource ObjectID="mic"><MediaSource><Media ObjectURef="media-uid"/></MediaSource></AudioMediaSource>
        <SecondaryContent ObjectID="selection"><Content ObjectRef="mic"/><ChannelIndex>1</ChannelIndex></SecondaryContent>
        </PremiereData>''').encode()


class ResolveWriterTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.source = self.folder / 'Cut.prproj'
        self.source.write_bytes(gzip.compress(_linked_edit()))
        self.project = read_premiere_project(self.source).project

    def test_offset_link_and_instance_name_across_both_native_formats(self):
        sequence, = self.project.sequences
        video, audio = sequence.tracks
        sound = replace(audio.clips[0], record_start=Time.at_rate(6, 24),
                        record_end=Time.at_rate(54, 24), instance_name='Mic + dialogue')
        edit = replace(sequence, tracks=(video, replace(audio, clips=(sound,))))
        project = replace(self.project, sequences=(edit,))
        for extension in ('drp', 'drt'):
            path = self.folder / f'offset.{extension}'
            write_resolve_project(project, path, allow_lossy=True)
            resolved = read_resolve_project(path).project
            destination = self.folder / 'offset.prproj'
            write_premiere_project(resolved, destination, allow_lossy=True)
            for restored in (resolved, read_premiere_project(destination).project):
                group, = restored.sync_groups
                clips = [clip for track in restored.sequences[0].tracks for clip in track.clips]
                self.assertCountEqual(group.member_ids, [clip.id for clip in clips])
                self.assertEqual(dict(group.offsets)[clips[1].id], Fraction(1, 4))
                self.assertEqual(clips[1].instance_name, 'Mic + dialogue')
                self.assertEqual(clips[1].selected_audio_channels, (1,))
                self.assertNotEqual(restored.assets[0].name, 'Mic + dialogue')

    def test_one_sided_resolve_link_does_not_bind_coincident_edits(self):
        path = self.folder / 'linked.drt'
        write_resolve_project(self.project, path, allow_lossy=True)
        damaged = self.folder / 'one-sided.drt'
        with ZipFile(path) as source, ZipFile(damaged, 'w') as output:
            for member in source.namelist():
                data = source.read(member)
                if member.startswith('SeqContainer/') and member.endswith('.xml'):
                    root = ET.fromstring(data.replace(b'ListMgt::', b'ListMgt__'))
                    blob = root.findtext('.//Sm2TiAudioClip/FieldsBlob')
                    data = data.replace(blob.encode(), envelope(fields({1: fields({4: 1})})).hex().encode())
                output.writestr(member, data)
        result = read_resolve_project(damaged)
        self.assertFalse(result.project.sync_groups)
        self.assertTrue(any('1 incomplete or unreadable linked-selection' in note for note in result.warnings))
        self.assertEqual(sum(len(track.clips) for track in result.project.sequences[0].tracks), 2)

    def test_mxf_camera_descriptors_require_matching_profile_and_raster(self):
        for codec, profile, native, size in (
                ('avl0', '1012,1001,1,Narrow,YCC,8-bit,Scene-Referred', 'xavcRaw', 16605184),
                ('xi41', 'Sony S-Log3/S-Gamut3.Cine', 'xavc_intraRaw', 22134784)):
            asset = replace(self.project.assets[0], path='/other/interview.mXf', video_codec=codec,
                            video_color_profile=profile, width=3840, height=2160)
            self.assertEqual(_video_descriptor(asset)[:2], (native, size))
            for changes in ({'width': 2048}, {'video_color_profile': None}, {'path': '/other/interview.mov'}):
                self.assertEqual(_video_descriptor(replace(asset, **changes)), (None, None, None))

    def test_embedded_mxf_track_layout_and_locator(self):
        asset = replace(self.project.assets[0], path=r'E:\Card A\Clip.MXF', video_codec='xi41',
                        video_color_profile='Sony S-Log3/S-Gamut3.Cine', width=3840, height=2160,
                        audio_channel_count=8, audio_frame_count=48000, audio_sample_rate=48000)
        for rate, count, expected in ((48000, 8, 8), (44100, 8, 1), (48000, 2, 1)):
            item = _media(replace(asset, audio_sample_rate=rate, audio_channel_count=count), 'clip', 'bin', 24)
            _verify_media_descriptors(item)
            self.assertEqual(_verify_audio_groups(item), (1,) * count if count > 2 else (2,))
            audio, = item.iter('BtAudioInfo')
            tracks = read_keyed_dictionary(bytes.fromhex(audio.findtext('TracksBA')))
            self.assertEqual(len(tracks), expected)
            audio.find('Clip').text = locator(r'E:\Card B\Clip.MXF', embedded=True)
            with self.assertRaisesRegex(ValueError, 'embedded audio path disagrees'):
                _verify_media_descriptors(item)

    def test_single_selected_outer_camera_and_nested_gap(self):
        edit, = self.project.sequences
        video = edit.tracks[0]
        shot = replace(video.clips[0], record_end=Time(3), source_out=Time(4))
        inner = replace(edit, id='inner', is_multicam=True, tracks=(replace(video, clips=(shot,)),
                        replace(video, id='second', index=1, clips=(replace(shot, id='second-shot'),))))
        wrapper = replace(shot, id='wrapper', media_id=None, kind=ClipKind.MULTICAM, source_in=Time(0),
                          source_out=Time(3), multicam_source_id='inner', selected_video_angle='Camera 2')
        outer = replace(edit, id='outer', is_multicam=True, tracks=(replace(video, clips=(wrapper,)),
                        replace(video, id='empty', index=1, clips=())))
        cut = replace(wrapper, id='cut', multicam_source_id='outer')
        root = replace(edit, tracks=(replace(video, clips=(cut,)),))
        children = {'outer': outer, 'inner': inner}
        report = ConversionReport('prproj', 'drp')
        _expose_camera_banks(children, [root], (), report)
        self.assertEqual(children['outer'].tracks[1].clips[0].id, 'second-shot')
        _check_camera_coverage([root], children, report)
        self.assertEqual([issue.code for issue in report.issues], ['camera-bank'])
        children['outer'] = outer
        children['inner'] = replace(inner, tracks=(inner.tracks[0], replace(inner.tracks[1], clips=(
            replace(shot, record_start=Time(1)),))))
        root = replace(root, tracks=(replace(video, clips=(replace(cut, selected_video_angle='Camera 1'),)),))
        _check_camera_coverage([root], children, report)
        self.assertEqual(report.issues[-1].code, 'camera-gap')
        self.assertIs(children['outer'], outer)

    def test_media_aliases_require_same_bin_path_and_interpretation(self):
        asset, = self.project.assets
        asset = replace(asset, path='/one/camera.mov')
        alias = replace(asset, id='alias')
        assets = {asset.id: asset, alias.id: alias}
        shared = replace(self.project, bins=(ProjectBin('first', 'First', asset_ids=tuple(assets)),))
        self.assertEqual(_video_aliases(shared, assets), {'alias': asset.id})
        for change in ({'path': '/two/camera.mov'}, {'width': 640}, {'start_time': 99}, {'name': 'Custom'}):
            self.assertFalse(_video_aliases(shared, {**assets, 'alias': replace(alias, **change)}))
        separate = replace(self.project, bins=(ProjectBin('second', 'Second', asset_ids=('alias',)),))
        self.assertFalse(_video_aliases(separate, assets))

    def test_recording_bank_requires_linked_matching_physical_streams(self):
        edit, = self.project.sequences
        audio = edit.tracks[1]
        asset = replace(self.project.assets[0], video_frame_rate=None, path='/one/mics.wav', audio_channel_count=3)
        assets = {str(index): replace(asset, id=str(index), recording_channel_index=index) for index in range(3)}
        lanes = tuple(replace(audio, id=str(index), index=index, name=None, static_balance=index % 2,
                              audio_effects=(), direct_audio_matrix=((index % 2, (index,)),),
                              clips=(replace(audio.clips[0], id=str(index), media_id=str(index),
                                             selected_audio_channels=(0,)),)) for index in range(3))
        child = replace(edit, tracks=lanes)
        links = {key: frozenset(assets) for key in assets}
        self.assertEqual(_recording_bank(child, assets, links), list(lanes))
        self.assertIsNone(_recording_bank(child, assets, {}))
        for change in ({'muted': True}, {'name': 'Other'}, {'static_balance': 1},
                       {'clips': (replace(lanes[2].clips[0], audio_gain_db=-3),)},
                       {'clips': (replace(lanes[2].clips[0], source_in=Time(2)),)}):
            changed = replace(child, tracks=(*lanes[:2], replace(lanes[2], **change)))
            self.assertIsNone(_recording_bank(changed, assets, links))
        wrong = {**assets, '2': replace(assets['2'], recording_channel_index=1)}
        self.assertIsNone(_recording_bank(child, wrong, links))

    def test_sparse_recordings_keep_independent_channel_choices_and_distinct_paths(self):
        edit, = self.project.sequences
        audio = edit.tracks[1]
        base = replace(self.project.assets[0], video_frame_rate=None, audio_channel_count=4,
                       audio_channel_names=('Mix', '', 'Host', 'Guest'), name='Renamed')
        assets = {key: replace(base, id=key, path=path, recording_channel_index=index)
                  for key, path, index in [('guest', '/one/take.wav', 3), ('host', '/one/take.wav', 2),
                                           ('other', '/two/take.wav', 3)]}
        track = replace(audio, clips=tuple(replace(audio.clips[0], id=key, media_id=key, selected_audio_channels=(0,))
                                           for key in assets))
        roots, _, _, _ = _bind_recordings(assets, [replace(edit, tracks=(track,))], {}, set())
        self.assertEqual(len(assets), 2)
        self.assertEqual({asset.name for asset in assets.values()}, {'take.wav'})
        clips = roots[0].tracks[0].clips
        self.assertEqual([clip.selected_audio_channels for clip in clips], [(3,), (2,), (3,)])
        self.assertEqual(clips[0].media_id, clips[1].media_id)
        self.assertNotEqual(clips[0].media_id, clips[2].media_id)

    def test_native_display_catalog(self):
        self.assertEqual(hashlib.sha256(display_catalog()).hexdigest(),
                         '16f15bd43254bb1620cd21a633c3f8e6159f658b10ba8d0357ab68ca44246c5a')

    def test_offline_codec_and_profile(self):
        stream = ET.Element('VideoStream')
        code = ET.SubElement(stream, 'CodecType')
        profile = ET.SubElement(stream, 'OriginalColorSpace')
        profile.text = '{"baseColorProfile":{"colorProfileName":"BT.709 RGB Full"}}'
        code.text = str(int.from_bytes(b'apcn', 'big'))
        self.assertEqual(_video_description(stream), ('apcn', 'BT.709 RGB Full'))
        for invalid in ('-1', '4294967296', '1', str(int.from_bytes(b'UNKN', 'big'))):
            code.text = invalid
            profile.text = '{"baseColorProfile":null}'
            self.assertEqual(_video_description(stream), (None, None))

    def test_native_sequence_setup_geometry_and_clock(self):
        for width, height, rate, timing, preset in ((3840, 2160, Fraction(24000, 1001), 1, 44),
                                                   (1920, 1080, Fraction(24), 0, 43)):
            raw = sequence_setup(width, height, rate)
            self.assertEqual(len(raw), 359)
            self.assertEqual(struct.unpack_from('>4Q', raw), (3, 0, 0, 100))
            self.assertEqual(struct.unpack_from('>2Q', raw, 40), (width, height))
            self.assertEqual(struct.unpack_from('>4q', raw, 76), (int(rate), 0, -1, timing))
            self.assertEqual(struct.unpack_from('>3Q', raw, 132), (196, 5, preset))
            self.assertEqual(struct.unpack_from('>2Q', raw, 228), (width, height))
            self.assertEqual(struct.unpack_from('>Q', raw, 336), (15,))

    def test_single_stream_polywav_uses_explicit_offline_channel_selection_for_labels(self):
        root = ET.fromstring(_linked_edit())
        media = root.find('Media[@ObjectUID="media-uid"]')
        media.find('FilePath').text = '/remote/take.wav'
        media.remove(media.find('VideoStream'))
        ET.SubElement(root.find('SubClip[@ObjectID="sub"]'), 'Name').text = 'Guest'
        self.source.write_bytes(gzip.compress(ET.tostring(root)))
        asset, = read_premiere_project(self.source).project.assets
        self.assertEqual(asset.audio_channel_names, ('', 'Guest'))
        self.assertIsNone(asset.recording_channel_index)

    def test_polywav_stream_name_and_physical_channel_are_independent(self):
        recording = self.folder / 'Take.wav'
        payload = b'''<BWFXML><TRACK_LIST>
          <TRACK><INTERLEAVE_INDEX>2</INTERLEAVE_INDEX><NAME>Recorder B</NAME></TRACK>
          <TRACK><INTERLEAVE_INDEX>1</INTERLEAVE_INDEX><NAME>Recorder A</NAME></TRACK>
          </TRACK_LIST></BWFXML>'''
        body = b'WAVEJUNK' + struct.pack('<I', 1) + b'x\0iXML' + struct.pack('<I', len(payload)) + payload
        recording.write_bytes(b'RIFF' + struct.pack('<I', len(body)) + body)
        root = ET.fromstring(_linked_edit())
        root.find('AudioMediaSource/MediaSource/Media').set('ObjectURef', 'channel-1')
        root.find('SecondaryContent/ChannelIndex').text = '0'
        ET.SubElement(root.find('SubClip[@ObjectID="sub"]'), 'Name').text = 'Guest B'
        for index in (1, 0):
            root.extend(ET.fromstring(f'''<Records>
              <Media ObjectUID="channel-{index}"><FilePath>{recording}</FilePath><Title>Take.wav</Title>
              <AudioStream ObjectRef="stream-{index}"/><FileKey>recording</FileKey><StreamNumber>{index}</StreamNumber></Media>
              <AudioStream ObjectID="stream-{index}"><FrameRate>5292000</FrameRate><Duration>{4*TICKS_PER_SECOND}</Duration>
              <AudioChannelLayout>[{{"channellabel":0}}]</AudioChannelLayout></AudioStream>
              <AudioMediaSource ObjectID="source-{index}"><MediaSource><Media ObjectURef="channel-{index}"/></MediaSource></AudioMediaSource>
              </Records>'''))
        self.source.write_bytes(gzip.compress(ET.tostring(root)))
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = Queue()
        with patch('premieresolve.converters.relink.relink_missing_media', side_effect=AssertionError), \
                patch('premieresolve.converters.relink.media_availability', side_effect=AssertionError), \
                patch('premieresolve.converters.resolve_audio._wav_labels', side_effect=AssertionError):
            window._export_worker(self.source, self.folder, '')
        kind, summary = window.result_queue.get_nowait()
        self.assertEqual(kind, 'export', summary)
        self.assertEqual(summary['media_availability']['mode'], 'project-only')
        self.assertEqual({entry['channel']: entry['name'] for entry in summary['recording_channels']},
                         {1: '', 2: 'Guest B'})
        for suffix in ('drp', 'drt'):
            report = summary['resolve_archives'][suffix]
            self.assertTrue(report['succeeded'], report)
            restored = read_resolve_project(report['output_path']).project
            take, = [item for item in restored.assets if item.name == 'Take.wav']
            self.assertEqual((take.path, take.audio_channel_count), (str(recording), 2))
        project = recording_labels(read_premiere_project(self.source).project)
        asset = next(item for item in project.assets if item.id == 'channel-1')
        self.assertEqual(asset.audio_channel_names, ('Recorder A', 'Recorder B'))
        self.assertEqual(asset.recording_channel_index, 1)
        remote = '/Volumes/Edit/Audio/Take.wav'
        self.source.write_bytes(gzip.compress(ET.tostring(root).replace(str(recording).encode(), remote.encode())))
        audio = bytes(4 * 48000 * 4)
        body = (b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 1, 2, 48000, 192000, 4, 16)
                + b'data' + struct.pack('<I', len(audio)) + audio + body[4:])
        recording.write_bytes(b'RIFF' + struct.pack('<I', len(body)) + body)
        for present in (True, False):
            if not present:
                recording.unlink()
            window._export_worker(self.source, self.folder, '', auto_media=True)
            kind, summary = window.result_queue.get_nowait()
            self.assertEqual(kind, 'export', summary)
            self.assertEqual(summary['media_availability']['mode'], 'auto')
            self.assertEqual(summary['media_availability']['found'], int(present))
            self.assertEqual({entry['channel']: entry['name'] for entry in summary['recording_channels']},
                             {1: 'Recorder A', 2: 'Recorder B'} if present else {1: '', 2: 'Guest B'})
            for suffix in ('drp', 'drt'):
                report = summary['resolve_archives'][suffix]
                self.assertTrue(report['succeeded'], report)
                restored = read_resolve_project(report['output_path']).project
                take, = [item for item in restored.assets if item.name == 'Take.wav']
                self.assertEqual((take.path, take.audio_channel_count), (remote, 2))
        path = self.folder / 'take.drt'
        write_resolve_project(project, path, allow_lossy=True)
        with ZipFile(path) as archive:
            folder = ET.fromstring(archive.read('MediaPool/Master/MpFolder.xml').replace(b'ListMgt::', b'ListMgt__'))
            item = folder.find('.//Sm2MpAudioClip')
            self.assertEqual(item.findtext('Name'), 'Take.wav')
            info = item.find('.//BtAudioInfo')
            tracks = read_keyed_dictionary(bytes.fromhex(info.findtext('TracksBA')))
            self.assertEqual(read_keyed_dictionary(tracks['0'])['NumChannels'], 2)
            base = _fields(bytes.fromhex(item.findtext('FieldsBlob'))[9:])[0][2]
            groups = read_keyed_dictionary(dict((key, value) for key, wire, value in _fields(base))[5])
            slots = read_keyed_dictionary(read_keyed_dictionary(groups['0'])['ChannelVecBA'])
            self.assertEqual(read_keyed_dictionary(slots['0']), {'MediaRef': info.get('DbId')})
            self.assertEqual(read_keyed_dictionary(slots['1']), {'MediaRef': info.get('DbId'), 'ChannelIdx': 1})
            container = ET.fromstring(archive.read(next(name for name in archive.namelist() if name.startswith('SeqContainer/'))))
            clip = container.find('.//Sm2TiAudioClip')
            self.assertEqual(clip.findtext('Name'), 'Guest B')
            self.assertEqual(clip.findtext('MediaRef'), item.get('DbId'))
            self.assertEqual(read_audio_selector_words(clip.findtext('VirtualAudioTrackBA')), (0x4002,))

    def test_premiere_audio_chain_to_resolve_gain_and_trimmed_fades(self):
        keys = ''.join(f'{TICKS_PER_SECOND * quarter // 4},{value},0;'
                       for quarter, value in ((4, 0), (5, .0889139696955), (10, .0889139696955), (12, 0)))
        root = ET.fromstring(_linked_edit())
        owner = ET.SubElement(root.find('AudioClipTrackItem/ClipTrackItem'), 'ComponentOwner')
        ET.SubElement(owner, 'Components', ObjectRef='levels')
        ET.SubElement(root.find('AudioClip'), 'Gain').text = '0.5'
        root.extend(ET.fromstring(f'''<Records>
            <AudioComponentChain ObjectID="levels"><ComponentChain><Components><Component ObjectRef="filter"/>
            </Components></ComponentChain></AudioComponentChain>
            <AudioFilterComponent ObjectID="filter"><AudioComponent><Component><Params><Param ObjectRef="level"/>
            </Params></Component></AudioComponent><FilterMatchName>Internal Volume Mono</FilterMatchName></AudioFilterComponent>
            <AudioComponentParam ObjectID="level"><UnitsString>dB</UnitsString><Name>Level</Name>
            <CurrentValue>0</CurrentValue><Keyframes>{keys}</Keyframes></AudioComponentParam></Records>'''))
        self.source.write_bytes(gzip.compress(ET.tostring(root)))
        project = read_premiere_project(self.source).project
        control = project.sequences[0].tracks[1].clips[0].effects[0].parameters[0]
        self.assertEqual((control.units, control.current_value, len(control.keyframes)), ('dB', 0, 4))
        measurements = level_measurements(project.sequences[0].tracks[1].clips[0].effects[0], control)
        self.assertEqual(measurements['zero_amplitude_indices'], [0, 3])
        self.assertAlmostEqual(measurements['relative_db'][1], -6.02059991328)
        path = self.folder / 'levels.drt'
        write_resolve_project(project, path, allow_lossy=True)
        result = read_resolve_project(path).project.sequences[0].tracks[1].clips[0]
        self.assertAlmostEqual(result.audio_gain_db, -12.04119982656)
        self.assertEqual((result.fade_in.in_rate(24), result.fade_out.in_rate(24)), (6, 12))

    def test_review_volume_keys_are_source_clock_db_with_gain(self):
        sequence = self.project.sequences[0]
        video, audio = sequence.tracks
        keys = tuple(Keyframe(Time.at_rate(frame, 24), value) for frame, value in (
            (Fraction(113, 4), 0), (32, .177827939391), (40, .0889139696955)))
        effect = Effect('volume', 'Internal Volume Stereo', parameters=(EffectParameter('Level', keyframes=keys),))
        clip = replace(audio.clips[0], effects=(effect,), audio_gain_db=-3)
        edit = replace(sequence, tracks=(video, replace(audio, clips=(clip,))))
        path = self.folder / 'automation.drt'
        report = write_resolve_project(replace(self.project, sequences=(edit,)), path, allow_lossy=True, review=True)
        self.assertIn('sampled-volume', [issue.code for issue in report.issues])
        with ZipFile(path) as archive:
            member = next(name for name in archive.namelist() if name.startswith('SeqContainer/'))
            root = ET.fromstring(archive.read(member).replace(b'ListMgt::', b'ListMgt__'))
            text = root.findtext('.//Sm2TiAudioClip/EffectFiltersBA')
        points = _read_volume_keys(text)
        self.assertEqual([point[0] for point in points], list(range(28, 41)))
        self.assertEqual(points[0], (28, 0xc0000, -150))
        self.assertEqual(points[4], (32, 0xc0000, -3))
        self.assertAlmostEqual(points[2][2], -9.02059991328)
        self.assertAlmostEqual(points[-1][2], -9.02059991328)
        resolved = read_resolve_project(path).project
        recovered = resolved.sequences[0].tracks[1].clips[0]
        self.assertEqual([(key.time.in_rate(24), key.value) for key in recovered.audio_level_keys],
                         [(frame, level) for frame, _, level in points])
        destination = self.folder / 'automated.prproj'
        report = write_premiere_project(resolved, destination, allow_lossy=True)
        self.assertIn('audio-automation', [issue.code for issue in report.issues])
        restored = read_premiere_project(destination).project.sequences[0].tracks[1].clips[0]
        remapped = map_clip_levels(restored, automation_rate=24)
        self.assertEqual(len(remapped.audio_level_keys), len(points))
        for key, (frame, _, level) in zip(remapped.audio_level_keys, points, strict=True):
            self.assertEqual(key.time.in_rate(24), frame)
            self.assertAlmostEqual(key.value, level)
        collision = replace(keys[1], time=Time.at_rate(28, 24))
        control = EffectParameter('Level', keyframes=(collision, keys[0]))
        with self.assertRaisesRegex(ValueError, 'automation'):
            map_clip_levels(replace(clip, effects=(replace(effect, parameters=(control,)),)), automation_rate=24)
        trimmed = replace(clip, source_in=Time.at_rate(28, 24), source_out=Time.at_rate(38, 24))
        control = EffectParameter('Level', keyframes=(Keyframe(Time.at_rate(26, 24), .1), *keys))
        result = map_clip_levels(replace(trimmed, effects=(replace(effect, parameters=(control,)),)), automation_rate=24)
        self.assertEqual(result.audio_level_keys[0], Keyframe(Time.at_rate(28, 24), -150))
        self.assertEqual(result.audio_level_keys[-1].time.in_rate(24), 38)

    def test_mixer_pairs_and_bus_ownership_are_not_just_channel_counts(self):
        widths = (1, 2, 1, 2)
        raw = studio_model(widths)
        verify_studio_model(raw, widths)
        altered = bytearray(zlib.decompress(raw[4:]))
        altered[len(STUDIO_CLIENTS) + 12] ^= 1
        with self.assertRaisesRegex(ValueError, 'strip control'):
            verify_studio_model(raw[:4] + zlib.compress(altered), widths, neutral=True)
        for other in ((2, 1, 2, 1), (2, 2, 2), (1,), (6,), ()):
            with self.assertRaises(ValueError):
                verify_studio_model(raw, other)
        for position in (90856, 92868, 92884, 93780):
            data = bytearray(zlib.decompress(raw[4:]))
            data[len(data) - len(STEREO_BUS) + position + 12] ^= 1
            with self.assertRaisesRegex(ValueError, 'bus binding'):
                verify_studio_model(raw[:4] + zlib.compress(data), widths)

    def test_historical_source_requires_independent_trim_and_path_evidence(self):
        edit, = self.project.sequences
        track = edit.tracks[0]
        original = replace(self.project.assets[0], frame_count=1, previous_paths=('/a/take.mov', '/old/take.mov'))
        candidate = replace(original, id='prior', path='/a/take.mov', previous_paths=('/old/take.mov',),
                            start_time=Fraction(0), frame_count=10000, width=1920, height=1080)
        cut = replace(track.clips[0], instance_name='take.mov', source_in=Time(0), source_out=Time(1))

        def match(assets, placement=cut, duration=Time(1)):
            witnesses = tuple(replace(cut, media_id=item.id, id=item.id, source_out=duration) for item in assets)
            project = replace(self.project, assets=(original, *assets), sync_groups=(), sequences=(
                replace(edit, tracks=(replace(track, clips=(placement,)),)),
                replace(edit, id='other', tracks=(replace(track, clips=witnesses),))))
            return _historical_sources(project).sequences[0].tracks[0].clips[0].historical_media_id

        self.assertEqual(match([candidate]), 'prior')
        self.assertIsNone(match([candidate, replace(candidate, id='second')]))
        self.assertIsNone(match([replace(candidate, path='/unknown/take.mov')]))
        self.assertIsNone(match([replace(candidate, previous_paths=())]))
        self.assertIsNone(match([candidate], duration=Time(2)))
        self.assertIsNone(match([candidate], replace(cut, time_map_error='unknown')))

    def test_mixer_automation_and_surround_are_not_baked_into_stereo_clips(self):
        edit, = self.project.sequences
        video, audio = edit.tracks
        fader = Effect('Fader', 'AudioFader', parameters=(EffectParameter('Volume', keyframes=(
            Keyframe(Time(0), 1), Keyframe(Time(1), .2))),))
        audio = replace(audio, output_bus_id='main', audio_effects=(fader,))
        master = AudioBus('main', 'Main', ('L', 'R', 'C', 'LFE', 'LS', 'RS'))
        project = replace(self.project, sequences=(replace(edit, tracks=(video, audio)),), audio_buses=(master,))
        output = self.folder / 'surround.drt'
        with self.assertRaises(ValueError) as failure:
            write_resolve_project(project, output, allow_lossy=True, review=True)
        self.assertIn('Unmapped mixer automation', str(failure.exception))
        self.assertIn('verified speaker routing', str(failure.exception))
        self.assertFalse(output.exists())

    def test_editorial_balance_never_silently_centers(self):
        for value, keys in (('0', ''), ('0.75', ''), ('1', ''), ('0.5', '0,0,0;254016000000,1,0')):
            xml = _linked_edit().decode().replace('</AudioComponent>',
                '<Component><Params><Param ObjectRef="pan"/></Params></Component></AudioComponent>')
            xml = xml.replace('</PremiereData>', f'''<AudioComponentParam ObjectID="pan"><Name>Balance</Name>
                <StartKeyframe>-1,{value},0</StartKeyframe><CurrentValue>{value}</CurrentValue>
                <Keyframes>{keys}</Keyframes></AudioComponentParam></PremiereData>''')
            self.source.write_bytes(gzip.compress(xml.encode()))
            project = read_premiere_project(self.source).project
            lane = project.sequences[0].tracks[1]
            if keys:
                self.assertEqual(lane.balance_error, 'Animated balance')
                self.assertEqual([key.value for key in lane.balance_control.keyframes], [0, 1])
            else:
                self.assertEqual(lane.static_balance, float(value))
            output = self.folder / 'pan.drp'
            with self.assertRaisesRegex(ValueError, 'Unmapped editorial track balance'):
                write_resolve_project(project, output, allow_lossy=True, review=True)
            self.assertFalse(output.exists())

    def test_audio_bypass_mute_and_unsupported_processing(self):
        sequence = self.project.sequences[0]
        clip = sequence.tracks[1].clips[0]
        volume = Effect('volume', 'Internal Volume Mono', parameters=(EffectParameter('Level', 0),))
        self.assertFalse(map_clip_levels(replace(clip, effects=(volume,))).enabled)
        self.assertTrue(map_clip_levels(replace(clip, effects=(replace(volume, enabled=False),))).enabled)
        ramp = EffectParameter('Level', keyframes=(Keyframe(Time(1), .1), Keyframe(Time(2), .2)))
        with self.assertRaisesRegex(ValueError, 'automation'):
            map_clip_levels(replace(clip, effects=(replace(volume, parameters=(ramp,)),)))
        stereo = Effect('channels', 'Internal Channel Volume Stereo', parameters=(
            EffectParameter('Left', .1), EffectParameter('Right', .2)))
        with self.assertRaisesRegex(ValueError, 'Independent stereo'):
            map_clip_levels(replace(clip, effects=(stereo,)))
        linked = replace(stereo, parameters=tuple(replace(ramp, name=name) for name in ('Left', 'Right')))
        self.assertEqual(len(map_clip_levels(replace(clip, effects=(linked,)), automation_rate=24).audio_level_keys), 25)
        audio = replace(sequence.tracks[1], clips=(replace(clip, effects=(linked,)),))
        edit = replace(sequence, tracks=(sequence.tracks[0], audio))
        inventory = plan_resolve(replace(self.project, sequences=(edit,))).inventory()
        entry = inventory['sequences'][0]['tracks'][1]['clips'][0]
        self.assertTrue(entry['strict_audio_blockers'])
        self.assertEqual(entry['review_audio_blockers'], [])
        limiter = Effect('Limiter', 'e0b23f05-f1a7-4ef7-9b50-7ec3e3002058')
        project = replace(self.project, sequences=(replace(sequence, master_audio_effects=(limiter,)),))
        path = self.folder / 'blocked.drt'
        with self.assertRaisesRegex(ValueError, 'Limiter not mapped .*master'):
            write_resolve_project(project, path, allow_lossy=True)
        self.assertFalse(path.exists())

    def test_static_limiter_review_is_explicit_and_automation_still_blocks(self):
        control = EffectParameter('Private control', .2)
        limiter = Effect('Limiter', 'e0b23f05-f1a7-4ef7-9b50-7ec3e3002058', parameters=(control,))
        edit = replace(self.project.sequences[0], master_audio_effects=(limiter,))
        project = replace(self.project, sequences=(edit,))
        path = self.folder / 'review.drt'
        with self.assertRaisesRegex(ValueError, 'Limiter not mapped'):
            write_resolve_project(project, path, allow_lossy=True)
        report = write_resolve_project(project, path, allow_lossy=True, review=True)
        self.assertEqual(review_summary(report.to_dict()), 'Master limiter not applied: 1')
        self.assertTrue(any('Private control=0.2' in issue.message for issue in report.issues))
        automated = replace(limiter, parameters=(replace(control, keyframes=(Keyframe(Time(0), .5),)),))
        edit = replace(edit, master_audio_effects=(automated,))
        with self.assertRaisesRegex(ValueError, 'Limiter not mapped'):
            write_resolve_project(replace(project, sequences=(edit,)), self.folder / 'animated.drt',
                                  allow_lossy=True, review=True)

    def test_trimmed_audio_envelope_uses_only_visible_fade(self):
        clip = self.project.sequences[0].tracks[1].clips[0]
        keys = tuple(Keyframe(Time(time), level) for time, level in ((0, 0), (1, .2), (2, .2), (3, 0), (4, .4)))
        volume = Effect('Volume', 'Internal Volume Mono', parameters=(EffectParameter('Level', .2, keys),))
        mapped = map_clip_levels(replace(clip, effects=(volume,)))
        self.assertIsNone(mapped.fade_in)
        self.assertEqual(mapped.fade_out.seconds, 1)

    def test_recording_origin_requires_complete_coverage_and_matching_clock(self):
        edit = self.project.sequences[0]
        asset = replace(self.project.assets[0], video_frame_rate=edit.frame_rate, frame_count=48,
                        start_time=Fraction(21, 2))
        video = edit.tracks[0]
        first = replace(video.clips[0], source_in=Time(Fraction(-3, 2)), source_out=Time(Fraction(-1, 2)))
        last = replace(first, id='tail', source_in=first.source_out, source_out=Time(Fraction(1, 2)))
        edit = replace(edit, tracks=(replace(video, clips=(last, first)),))
        self.assertEqual(_recording_origins(edit, {asset.id: asset}), {asset.id: Fraction(-3, 2)})
        self.assertEqual(_recording_origins(edit, {asset.id: replace(asset, frame_count=49)}), {})
        self.assertEqual(_recording_origins(edit, {asset.id: replace(asset, start_time=Fraction(10, 7))}), {})

    def test_overrun_reports_actual_source_and_trim_privately(self):
        asset = replace(self.project.assets[0], frame_count=48, path='/Private/wrong.mov')
        path = self.folder / 'overrun.drp'
        with self.assertRaises(ResolveBlockers) as raised:
            write_resolve_project(replace(self.project, assets=(asset,)), path, allow_lossy=True, review=True)
        detail, = raised.exception.details
        self.assertEqual((detail['source_path'], detail['requested_end'], detail['available_end'], detail['unit']),
                         (asset.path, '72', 48, 'frames'))
        self.assertEqual((detail['track_kind'], detail['track_number'], detail['record_frame']), ('video', 1, '0'))
        self.assertEqual(_status({'blockers': raised.exception.counts, 'details': [detail]}),
                         'blocked: trim exceeds the source duration: 1')
        self.assertFalse(path.exists())

    def test_audio_end_review_does_not_move_start_or_hide_large_overrun(self):
        edit = self.project.sequences[0]
        clip = edit.tracks[1].clips[0]
        report = ConversionReport('prproj', 'drp')
        end = int(clip.source_out.seconds * 48000)
        asset = replace(self.project.assets[0], audio_sample_rate=48000, audio_frame_count=end - 1)
        fixed = _review_timing(clip, asset, edit, True, report)
        self.assertEqual((fixed.record_start, fixed.source_in), (clip.record_start, clip.source_in))
        self.assertEqual(clip.record_end.seconds - fixed.record_end.seconds, Fraction(1, 48000))
        self.assertEqual(_review_timing(clip, replace(asset, audio_frame_count=end - 48000), edit, True, report), clip)
        self.assertEqual([issue.code for issue in report.issues], ['audio-tail'])

    def test_source_size_and_trimmed_motion_keys(self):
        edit = self.project.sequences[0]
        video, audio = edit.tracks
        height = EffectParameter('Scale', 50, (Keyframe(Time(1), 50), Keyframe(Time(2), 75)))
        position = EffectParameter('Position', '0.5:0.5', (
            Keyframe(Time(1), '0.5:0.5'), Keyframe(Time(2), '0.625:0.75')))
        for index, (uniform, policy, expected) in enumerate(((True, None, (1.5, 1.5)),
                                                            (False, None, (2, 1.5)),
                                                            (True, 1, (0.75, 0.75)))):
            transform = Transform(position=(position,), scale=(height, EffectParameter('Scale Width', 100)),
                                  uniform_scale=uniform)
            clip = replace(video.clips[0], transform=transform, scale_to_frame_policy=policy)
            project = replace(self.project, sequences=(replace(edit, tracks=(replace(video, clips=(clip,)), audio)),))
            path = self.folder / f'motion-{index}.drt'
            write_resolve_project(project, path, allow_lossy=True)
            result = read_resolve_project(path).project.sequences[0].tracks[0].clips[0].transform
            self.assertEqual(tuple(axis.keyframes[-1].value if axis.keyframes else axis.value
                                   for axis in result.scale), expected)
            self.assertEqual(tuple(key.time.seconds for key in result.scale[1].keyframes), (0, 1))
            self.assertEqual(tuple(axis.keyframes[-1].value for axis in result.position), (0.125, -0.25))

    def test_independent_timeline_and_source_clocks(self):
        edit, = self.project.sequences
        for rate in _RATE_LABELS:
            with self.subTest(rate=rate):
                path = self.folder / f'{rate.numerator}.drt'
                tracks = tuple(replace(track, clips=tuple(replace(clip, source_in=Time(0),
                    record_end=Time.at_rate(20, rate), source_out=Time.at_rate(20, rate)) for clip in track.clips))
                    for track in edit.tracks)
                project = replace(self.project, sequences=(replace(edit, frame_rate=rate, tracks=tracks),))
                write_resolve_project(project, path, allow_lossy=True)
                restored = read_resolve_project(path).project
                self.assertEqual(restored.sequences[0].frame_rate, rate)
                self.assertEqual(restored.assets[0].video_frame_rate, 24)

    def test_drop_frame_boundaries(self):
        for nominal in (30, 60):
            rate = Fraction(nominal * 1000, 1001)
            self.assertEqual(frame_label(nominal * 60, rate, drop=True), f'00:01:00;{nominal // 15:02}')
            hour = 107892 * nominal // 30
            for frame in (0, nominal * 60 - 1, nominal * 60, hour // 6, hour, hour * 24 - 1):
                self.assertEqual(_timecode_frame(frame_label(frame, rate, drop=True), rate), (frame, True))
            self.assertEqual(frame_label(hour * 24, rate, drop=True), '00:00:00;00')

    def test_normal_double_and_quarter_speed_sections(self):
        sequence, = self.project.sequences
        video, audio = sequence.tracks
        for name, positions in [('normal', ()), ('double', ((0, 24), (24, 72))),
                                ('quarter', ((0, 24), (12, 36), (36, 42), (48, 54)))]:
            with self.subTest(name=name):
                points = tuple((Fraction(record, 24), Fraction(source, 24)) for record, source in positions)
                cut = replace(video.clips[0], record_end=Time(1 if name == 'double' else 2),
                              source_out=Time(points[-1][1]) if points else Time(3), time_map=points)
                edit = replace(sequence, tracks=(replace(video, clips=(cut,)), audio))
                archive = self.folder / f'{name}.drp'
                write_resolve_project(replace(self.project, sequences=(edit,)), archive, allow_lossy=True)
                decoded = read_resolve_project(archive).project
                self.assertEqual(decoded.sequences[0].tracks[0].clips[0].time_map, points)
                output = archive.with_suffix('.prproj')
                write_premiere_project(decoded, output, allow_lossy=True)
                restored = read_premiere_project(output).project.sequences[0].tracks
                self.assertEqual(restored[0].clips[0].time_map, points)
                self.assertFalse(restored[1].clips[0].time_map)

    def test_gradual_speed_change_on_interpreted_video_only(self):
        second = TICKS_PER_SECOND
        xml = _linked_edit().decode().replace('</InPoint>', '</InPoint><TimeRemapping ObjectRef="curve"/>', 1)
        xml = xml.replace('</VideoStream>', f'<IsFrameRateOverridden>true</IsFrameRateOverridden>'
                          f'<OveriddenFrameRate>{second // 12}</OveriddenFrameRate></VideoStream>')
        xml = xml.replace('</PremiereData>', f'''<TimeRemapping ObjectID="curve"><Keyframes ObjectRef="points"/>
            </TimeRemapping><TimeComponentParam ObjectID="points"><Keyframes>0,0,6,0,0,0,0,0;{second},1,7,0,0,0,0,0;
            {second*3},2.5,8,0,0,0,0,0;{second*4},3,6,0,0,0,0,0;</Keyframes></TimeComponentParam></PremiereData>''')
        self.source.write_bytes(gzip.compress(xml.encode()))
        project = read_premiere_project(self.source).project
        video, audio = project.sequences[0].tracks
        points = dict(video.clips[0].time_map)
        self.assertEqual(len(points), 49)
        self.assertEqual((points[0], points[1], points[2]), (Fraction(1, 2), Fraction(15, 16), Fraction(5, 4)))
        self.assertFalse(audio.clips[0].time_map)
        self.assertEqual(project.assets[0].video_frame_rate, 24)

    def test_quarter_speed_ramps_preserve_every_visible_frame(self):
        second = TICKS_PER_SECOND
        keys = ''.join(f'{second * half_seconds // 2},{position},{code},0,0,0,0,0;'
                       for half_seconds, position, code in ((0, 0, 6), (2, 1, 7), (3, 1.3125, 8),
                                                           (5, 1.5625, 7), (6, 1.875, 8), (8, 2.875, 6)))
        xml = _linked_edit().decode().replace('</InPoint>', '</InPoint><TimeRemapping ObjectRef="curve"/>', 1)
        xml = xml.replace('</PremiereData>', f'''<TimeRemapping ObjectID="curve"><Keyframes ObjectRef="points"/>
            </TimeRemapping><TimeComponentParam ObjectID="points"><Keyframes>{keys}</Keyframes>
            </TimeComponentParam></PremiereData>''')
        self.source.write_bytes(gzip.compress(xml.encode()))
        project = read_premiere_project(self.source).project

        def check_frames(result):
            video, audio = result.sequences[0].tracks
            points = video.clips[0].time_map
            self.assertFalse(audio.clips[0].time_map)
            position = Fraction(1)
            for frame in range(48):
                time = Fraction(frame, 24)
                (left, first), (right, last) = next((start, end) for start, end in zip(points, points[1:])
                                                     if start[0] <= time < end[0])
                self.assertEqual(first + (last - first) * (time - left) / (right - left), position)
                midpoint = Fraction(2 * frame + 1, 48)
                speed = max(Fraction(1, 4), 1 - Fraction(3, 2) * min(midpoint, 2 - midpoint))
                position += speed / 24
            self.assertEqual(points[-1], (2, position))

        check_frames(project)
        for extension in ('drp', 'drt'):
            archive = self.folder / f'ramp.{extension}'
            write_resolve_project(project, archive, allow_lossy=True)
            restored = read_resolve_project(archive).project
            check_frames(restored)
            destination = self.folder / f'{extension}.prproj'
            write_premiere_project(restored, destination, allow_lossy=True)
            check_frames(read_premiere_project(destination).project)

    def test_eased_speed_keys_do_not_silently_become_linear(self):
        xml = _linked_edit().decode().replace('</InPoint>', '</InPoint><TimeRemapping ObjectRef="curve"/>', 1)
        xml = xml.replace('</PremiereData>', f'''<TimeRemapping ObjectID="curve"><Keyframes ObjectRef="points"/>
            </TimeRemapping><TimeComponentParam ObjectID="points"><Keyframes>{TICKS_PER_SECOND},1,6,0,.5,0,0,0;
            </Keyframes></TimeComponentParam></PremiereData>''')
        self.source.write_bytes(gzip.compress(xml.encode()))
        project = read_premiere_project(self.source).project
        self.assertIn('unsupported retime interpolation', project.sequences[0].tracks[0].clips[0].time_map_error)
        with self.assertRaisesRegex(ValueError, 'Unreadable Premiere time map'):
            write_resolve_project(project, self.folder / 'eased.drp', allow_lossy=True, review=True)

    def test_playback_speed_reverse_freeze_and_time_remap_archives(self):
        second = TICKS_PER_SECOND
        for case, control, finish, expected in (
            ('slow', '<PlaybackSpeed>0.5</PlaybackSpeed>', 2, ((0, 1), (2, 2))),
            ('reverse', '<PlaybackSpeed>-1</PlaybackSpeed>', 3, ((0, 71/24), (2, 23/24))),
            ('reverse_flag', '<PlayBackwards>true</PlayBackwards>', 3, ((0, 71/24), (2, 23/24))),
            ('reverse_slow', '<PlayBackwards>true</PlayBackwards><PlaybackSpeed>0.5</PlaybackSpeed>', 2,
             ((0, 47/24), (2, 23/24))),
            ('reverse_keys', '<TimeRemapping ObjectRef="curve"/>', 3, ((0, 3), (2, 1))),
            ('freeze', '<PlaybackSpeed>0</PlaybackSpeed>', 1, ((0, 1), (2, 1))),
            ('ramp', '<TimeRemapping ObjectRef="curve"/>', 3, ((0, 1), (1, 1.5), (2, 3))),
        ):
            with self.subTest(case=case):
                xml = _linked_edit().decode().replace(f'<OutPoint>{second * 3}</OutPoint>',
                    f'<OutPoint>{second * finish}</OutPoint>{control}', 1)
                keys = (f'{second},3,6,0;{second*3},1,6,0;' if case == 'reverse_keys' else
                        f'{second},1,6,0;{second*2},1.5,6,0;{second*3},3,6,0;')
                xml = xml.replace('</PremiereData>', f'''<TimeRemapping ObjectID="curve"><Keyframes ObjectRef="points"/>
                    </TimeRemapping><TimeComponentParam ObjectID="points"><Keyframes>{keys}</Keyframes>
                    </TimeComponentParam></PremiereData>''')
                self.source.write_bytes(gzip.compress(xml.encode()))
                project = read_premiere_project(self.source).project
                path = self.folder / f'{case}.drp'
                write_resolve_project(project, path, allow_lossy=True, review=True)
                decoded = read_resolve_project(path).project
                cut = decoded.sequences[0].tracks[0].clips[0]
                self.assertEqual(tuple((float(time), float(value)) for time, value in cut.time_map), expected)
                destination = self.folder / f'{case}.prproj'
                report = write_premiere_project(decoded, destination, allow_lossy=True)
                self.assertTrue(report.succeeded, report.issues)
                restored = read_premiere_project(destination).project.sequences[0].tracks[0].clips[0]
                native = ET.fromstring(gzip.decompress(destination.read_bytes()))
                if case.startswith('reverse'):
                    core = native.find("VideoClip/Clip[PlayBackwards='true']")
                    self.assertIsNotNone(core)
                    self.assertEqual(core.findtext('PlaybackSpeed', '1'), '0.5' if case == 'reverse_slow' else '1')
                if case == 'ramp':
                    core = native.find('VideoClip/Clip[TimeRemapping]')
                    tags = [child.tag for child in core]
                    self.assertEqual(tags.index('TimeRemapping'), tags.index('Source') + 1)
                    keys = native.findtext('TimeComponentParam/Keyframes').strip(';').split(';')
                    self.assertEqual([int(key.split(',')[0]) for key in keys], [second * index for index in range(5)])
                    self.assertIn('video-time-remapping', [issue.code for issue in report.issues])
                    self.assertEqual(restored.time_map, cut.time_map)
                else:
                    self.assertIsNone(restored.time_map_error)
                    self.assertEqual(len(restored.time_map), 2)
                    shift = Fraction(1, 24) if restored.reverse_exclusive_trim else 0
                    self.assertEqual(tuple((time, value - shift) for time, value in restored.time_map), cut.time_map)
                with ZipFile(path) as archive:
                    container = next(name for name in archive.namelist() if name.startswith('SeqContainer/'))
                    video = ET.fromstring(archive.read(container).replace(b'::', b'__')).find('.//Sm2TiVideoClip')
                    raw = bytes.fromhex(video.findtext('MediaTimemapBA'))
                    self.assertEqual(read_curve(raw, 2, 95/24), expected)
                    with self.assertRaises(ValueError):
                        read_curve(raw, 2, 90/24)

    def test_simple_title_size_and_position(self):
        text = Effect('Text', 'AE.ADBE Text', parameters=(EffectParameter('Position', '0.25:0.5', parameter_id=3),
                                                         EffectParameter('Scale', 50, parameter_id=4)))
        title = Clip('title', None, Time(0), Time(2), kind=ClipKind.TITLE, title_text='Test', effects=(text,))
        adjusted = _title_geometry(title, 1920, 1080)
        self.assertEqual(adjusted.title_size, 50)
        self.assertEqual(adjusted.title_center, (.25 + 60/1920, .5 - 17.5/1080))

    def test_rotation_source_clock_round_trip(self):
        edit = self.project.sequences[0]
        track = edit.tracks[0]
        anchor = EffectParameter('Anchor', '0.5:0.5', parameter_id=6)
        for index, keys in enumerate(((), (Keyframe(Time(1), 135), Keyframe(Time(3), -270)))):
            angle = EffectParameter('Rotation', 135, keys, parameter_id=5)
            effect = Effect('Motion', 'AE.ADBE Motion', parameters=(angle, anchor))
            clip = replace(track.clips[0], effects=(effect,))
            video = replace(track, name='Cutaways', muted=True, clips=(clip,))
            project = replace(self.project, sequences=(replace(edit, tracks=(video,)),), sync_groups=())
            path = self.folder / f'rotation{index}.drt'
            write_resolve_project(project, path, allow_lossy=True)
            resolved = read_resolve_project(path).project
            native = resolved.sequences[0].tracks[0].clips[0].transform.rotation[0]
            self.assertEqual(native.value, -135)
            self.assertEqual([(key.time.seconds, key.value) for key in native.keyframes],
                             [(0, -135), (2, 270)] if keys else [])
            output = path.with_suffix('.prproj')
            write_premiere_project(resolved, output, allow_lossy=True)
            restored = read_premiere_project(output).project.sequences[0].tracks[0]
            self.assertEqual((restored.name, restored.muted), ('Cutaways', True))
            rotation, = restored.clips[0].transform.rotation
            self.assertEqual(rotation.value, 135)
            self.assertEqual([(key.time.seconds, key.value) for key in rotation.keyframes],
                             [(key.time.seconds, key.value) for key in keys])

    def test_damaged_position_does_not_discard_zoom_and_rotation(self):
        block = fields({1: 4, 7: 2})
        for identifier, value in ((42, 1.25), (40, float('nan')), (47, 37.5)):
            block += fields({9: fields({1: identifier, 3: b'\x0a\x09\x11' + struct.pack('<d', value)})})
        item = ET.Element('Sm2TiVideoClip')
        ET.SubElement(item, 'EffectFiltersBA').text = envelope(fields({1: block})).hex()
        warnings = []
        clip = self.project.sequences[0].tracks[0].clips[0]
        result = _with_motion(clip, item, Fraction(24), warnings)
        self.assertEqual(result.transform.scale[0].value, 1.25)
        self.assertEqual(result.transform.rotation[0].value, 37.5)
        self.assertTrue(any(isinstance(note, SourceOmission) and 'motion 40' in note for note in warnings))

    def test_native_motion_layout_and_centered_rotation(self):
        angle = EffectParameter('Rotation', -17, parameter_id=5)
        anchor = EffectParameter('Anchor', '0.5:0.5', parameter_id=6)
        effect = Effect('Motion', 'AE.ADBE Motion', parameters=(angle, anchor))
        clip = replace(self.project.sequences[0].tracks[0].clips[0], effects=(effect,))
        text = filters(clip, 24, fit=.5).hex()
        block, = _effect_blocks(text)
        slots = [raw for key, wire, raw in block if key == 9]
        self.assertEqual([_fields(raw)[0][2] if raw else None for raw in slots],
                         [42, 43, None, 40, 41, 47, None, None, None, None, None, None])
        self.assertEqual(_read_rotation(text), 17)
        for unsupported in (replace(effect, enabled=False), replace(effect, parameters=(angle,)),
                            replace(effect, parameters=(angle, replace(anchor, value='0.25:0.5')))):
            self.assertIsNone(_read_rotation(filters(replace(clip, effects=(unsupported,)), 24, fit=.5).hex()))
        animated = replace(angle, keyframes=(Keyframe(Time(0), 0), Keyframe(Time(4), 80)))
        moving = replace(clip, effects=(replace(effect, parameters=(animated, anchor)),))
        self.assertEqual(_read_rotation(filters(moving, 24, fit=.5).hex()), ((24, -20), (72, -60)))
        pivot = replace(anchor, value='0.25:0.5')
        transform = Transform(anchor=(pivot,), rotation=(replace(angle, value=90),))
        edit = replace(self.project.sequences[0], width=1920, height=1080)
        adjusted = compensate_anchor(replace(clip, transform=transform), self.project.assets[0], edit)
        horizontal, vertical = adjusted.transform.position[0].value
        self.assertAlmostEqual(horizontal, .5)
        self.assertAlmostEqual(vertical, .5 + 960 / 1080)
        malformed = fields({1: 4, 7: 2}) + b''.join(fields({9: raw}) for raw in slots + [b''])
        with self.assertRaisesRegex(ValueError, 'slot count'):
            _read_rotation(envelope(fields({1: malformed})).hex())
        key = struct.pack('<iId', 12, 0x000c0000, 1.)
        for data in (struct.pack('>i', -32) + key, struct.pack('>i', -32) + key * 2,
                     struct.pack('>ii', -16, 0) + struct.pack('<Id', 0x000c0000, float('nan'))):
            slots[0] = fields({1: 42, 10: data})
            malformed = fields({1: 4, 7: 2}) + b''.join(fields({9: raw}) for raw in slots)
            with self.assertRaisesRegex(ValueError, 'motion key'):
                _read_rotation(envelope(fields({1: malformed})).hex())

    def test_fixed_motion_composes_with_animated_transform(self):
        def effect(identifier, values):
            return Effect(identifier, native_identifier=identifier, parameters=tuple(
                EffectParameter(str(code), value, parameter_id=code) for code, value in values.items()))

        outer = effect('AE.ADBE Motion', {1: '0.625:0.5', 2: 75, 3: 100, 4: 'true', 6: '0.5:0.5'})
        inner = effect('AE.ADBE Geometry2', {1: '0.5:0.5', 2: '0.5:0.5', 3: 100, 4: 100, 11: 'true'})
        keys = (Keyframe(Time(1), 100), Keyframe(Time(2), 130))
        inner = replace(inner, parameters=tuple(replace(param, keyframes=keys) if param.parameter_id == 3 else param
                                                 for param in inner.parameters))
        edit = self.project.sequences[0]
        video, audio = edit.tracks
        clip = replace(video.clips[0], effects=(outer, inner))
        edit = replace(edit, tracks=(replace(video, clips=(clip,)), audio))
        path = self.folder / 'stacked-motion.drt'
        write_resolve_project(replace(self.project, sequences=(edit,)), path, allow_lossy=True)
        result = read_resolve_project(path).project.sequences[0].tracks[0].clips[0].transform
        self.assertEqual(result.position[0].value, 0.125)
        for axis in result.scale:
            self.assertEqual([key.value for key in axis.keyframes], [1.5, 1.95])

    def test_stacked_adjustment_rotates_offset_in_timeline_pixels(self):
        def effect(name, controls):
            return Effect(name, name, parameters=tuple(EffectParameter(str(code), value, parameter_id=code)
                                                        for code, value in controls.items()))

        outer = effect('AE.ADBE Motion', {1: '.5:.5', 2: 100, 3: 100, 4: 'true', 6: '.5:.5'})
        keys = (Keyframe(Time(1), 0), Keyframe(Time(3), 90))
        outer = replace(outer, parameters=(*outer.parameters, EffectParameter('Rotation', 0, keys, parameter_id=5)))
        inner = effect('AE.ADBE Geometry2', {1: '.25:.5', 2: '.5:.5', 3: 50, 4: 100, 11: 'true'})
        edit, = self.project.sequences
        video, audio = edit.tracks
        layer = Clip('layer', None, Time(0), Time(2), Time(1), Time(3), kind=ClipKind.ADJUSTMENT,
                     effects=(outer, inner))
        edit = replace(edit, tracks=(video, replace(video, id='overlay', index=1, clips=(layer,)), audio))
        path = self.folder / 'animated-layer.drt'
        write_resolve_project(replace(self.project, sequences=(edit,)), path, allow_lossy=True)
        project = read_resolve_project(path).project
        motion = project.sequences[0].tracks[1].clips[0].transform
        self.assertAlmostEqual(motion.position[0].value, .125)
        self.assertAlmostEqual(motion.position[0].keyframes[-1].value, 0)
        self.assertAlmostEqual(motion.position[1].keyframes[-1].value, -.125 * edit.width / edit.height)
        self.assertEqual(motion.rotation[0].keyframes[-1].value, -90)
        destination = self.folder / 'animated-layer.prproj'
        write_premiere_project(project, destination, allow_lossy=True)
        restored = read_premiere_project(destination).project.sequences[0].tracks[1].clips[0].transform
        self.assertEqual(restored.scale[0].value, 50)
        self.assertEqual([(key.time.in_rate(24), key.value) for key in restored.rotation[0].keyframes],
                         [(frame, frame * 90 / 48) for frame in range(49)])

    def test_shared_lumetri_values_and_local_grade_ownership(self):
        builder = _Builder()
        builder.next_id = 1000
        builder.root.extend(ET.fromstring(_linked_edit()))
        owner = ET.SubElement(builder.root.find('VideoClipTrackItem/ClipTrackItem'), 'ComponentOwner')
        chain = builder.object('VideoComponentChain')
        builder.ref(owner, 'Components', chain)
        components = ET.SubElement(ET.SubElement(chain, 'ComponentChain'), 'Components')
        add_lumetri(builder, components, '/LUTs/Room + daylight.cube', 1)
        shader = next(item.find('StartKeyframeValue') for item in builder.root if item.findtext('ParameterID') == '1')
        shared = ET.SubElement(builder.root, 'StartKeyframeValue', shader.attrib)
        shared.text, shader.text = shader.text, None
        self.source.write_bytes(gzip.compress(ET.tostring(builder.root)))
        project = read_premiere_project(self.source).project
        edit = project.sequences[0]
        video, audio = edit.tracks
        clip = video.clips[0]
        effect, = clip.effects
        self.assertEqual(len(next(param.value for param in effect.parameters if param.parameter_id == 47)), 12)
        layer = Clip('layer', None, Time(0), Time(2), kind=ClipKind.ADJUSTMENT, effects=(effect,))
        for index, direct in enumerate((True, False)):
            base = replace(video, clips=(clip if direct else replace(clip, effects=()),))
            overlay = replace(video, id='overlay', index=1, clips=(replace(layer, effects=()) if direct else layer,))
            output = self.folder / f'grade-{index}.drp'
            write_resolve_project(replace(project, sequences=(replace(edit, tracks=(base, overlay, audio)),)),
                                  output, allow_lossy=True)
            restored = read_resolve_project(output).project.sequences[0]
            names = [track.clips[0].lut_names for track in restored.tracks if track.kind == 'video']
            self.assertEqual(names[index], ('Room + daylight.cube',))
            self.assertEqual(names[1-index], ())
        animated = replace(effect.parameters[0], keyframes=(Keyframe(Time(1), 0),))
        changed = replace(clip, effects=(replace(effect, parameters=(animated, *effect.parameters[1:])),))
        invalid = replace(edit, tracks=(replace(video, clips=(changed,)), audio))
        with self.assertRaisesRegex(ValueError, 'Animated Lumetri'):
            write_resolve_project(replace(project, sequences=(invalid,)), self.folder / 'bad.drp', allow_lossy=True)

    def test_gameplay_mixed_rate_stacked_cuts(self):
        rate = Fraction(24000, 1001)
        edit = self.project.sequences[0]
        video = edit.tracks[0]
        clip = replace(video.clips[0], record_start=Time(0), record_end=Time.at_rate(47, rate),
                       source_in=Time(Fraction(1110109, 4800)), source_out=Time(Fraction(233233, 1000)))
        def motion(identifier, values):
            return Effect(identifier, identifier, parameters=tuple(
                EffectParameter(str(code), value, parameter_id=code) for code, value in values.items()))

        clip = replace(clip, effects=(
            motion('AE.ADBE Motion', {1: '0.625:0.5', 2: 75, 3: 100, 4: 'true', 6: '0.5:0.5'}),
            motion('AE.ADBE Geometry2', {1: '0.5:0.5', 2: '0.5:0.5', 3: 100, 4: 100, 11: 'true'})))
        tracks = (replace(video, clips=()), *(replace(video, id=str(index), index=index,
                  clips=(replace(clip, id=f'cut-{index}'),)) for index in (1, 2)), replace(edit.tracks[1], clips=()))
        asset = replace(self.project.assets[0], video_frame_rate=Fraction(30000, 1001), frame_count=14460,
                        audio_frame_count=23159136, audio_sample_rate=48000, audio_channel_count=2)
        project = replace(self.project, sequences=(replace(edit, frame_rate=rate, width=3840, height=2160, tracks=tracks),),
                          assets=(asset,), sync_groups=())
        path = self.folder / 'stack.drt'
        write_resolve_project(project, path, allow_lossy=True)
        restored = read_resolve_project(path).project
        self.assertEqual(restored.assets[0].video_frame_rate, asset.video_frame_rate)
        self.assertEqual([len(track.clips) for track in restored.sequences[0].tracks], [0, 1, 1, 0])
        self.assertEqual(restored.sequences[0].tracks[2].clips[0].transform.position[0].value, .125)
        with ZipFile(path) as archive:
            member, = [name for name in archive.namelist() if name.startswith('SeqContainer/')]
            cuts = list(ET.fromstring(archive.read(member)).iter('Sm2TiVideoClip'))
            self.assertEqual(len(cuts), 2)
            for cut in cuts:
                version, endpoint = struct.unpack('>Bd', bytes.fromhex(cut.findtext('MediaTimemapBA')))
                self.assertEqual(version, 2)
                self.assertAlmostEqual(endpoint, 14459 * 1001 / 30000, places=10)
            folder = ET.fromstring(archive.read('MediaPool/Master/MpFolder.xml').replace(b'ListMgt::', b'ListMgt__'))
            timeline = folder.find('MediaVec/Element/Sm2MpTimelineClip')
            self.assertEqual(folder.find('MediaVec/Element/*'), timeline)
            sequence = timeline.find('TimelineSharedHandle/Sm2Timeline/Sequence/Sm2Sequence')
            settings = read_keyed_dictionary(bytes.fromhex(sequence.findtext('FieldsBlob')))
            self.assertEqual(settings['SequenceSetup'], sequence_setup(3840, 2160, Fraction(24000, 1001)))
            payload = bytes.fromhex(timeline.findtext('FieldsBlob'))
            self.assertEqual(struct.unpack('>II', payload[:8]), (2, len(payload) - 8))
            video_record = _fields(payload[9:])[0][2]
            source = {number: data for number, wire, data in _fields(_fields(video_record)[0][2])}
            output = read_keyed_dictionary(read_keyed_dictionary(source[5])['0'])
            self.assertEqual(output['MediaExtents'].hex(), sequence.findtext('MediaExtents'))
            channels = read_keyed_dictionary(output['ChannelVecBA'])
            self.assertEqual(set(channels), {'0', '1'})
            for index, data in channels.items():
                channel = read_keyed_dictionary(data)
                self.assertEqual(channel['MediaRef'], timeline.get('DbId'))
                self.assertEqual(channel.get('ChannelIdx', 0), int(index))
            table = sequence.find('pLmVerTable/ListMgt__LmVersionTable')
            version = table.find('Locals/Element/ListMgt__LmVersion')
            self.assertEqual(table.findtext('pActive'), version.get('DbId'))
            self.assertEqual(version.findtext('HasCorrection'), 'false')
            self.assertEqual(version.findtext('VerType'), '1')
            for field in ('RenderCacheBA', 'AuxRenderCacheBA'):
                cache = bytes.fromhex(sequence.findtext(field))
                self.assertEqual(zlib.decompress(cache[4:]), b'\x03\x00\x01\x00' + bytes(32))

    def test_motion_keys_beyond_edit_and_crossing_both_trims(self):
        rate = Fraction(24000, 1001)
        edit = self.project.sequences[0]
        video = edit.tracks[0]
        level = EffectParameter('Scale', 140, tuple(Keyframe(Time.at_rate(frame, rate), value)
                                for frame, value in ((25906, 140), (26247, 182))))
        position = EffectParameter('Position', '0.5:0.5', (
            Keyframe(Time.at_rate(5498, rate), '0.25:0.5'), Keyframe(Time.at_rate(5686, rate), '0.75:0.5')))
        clip = replace(video.clips[0], record_end=Time.at_rate(47, rate), source_in=Time.at_rate(5545, rate),
                       source_out=Time.at_rate(5592, rate), scale_to_frame_policy=1,
                       transform=Transform(scale=(level,), position=(position,)))
        edit = replace(edit, frame_rate=rate, tracks=(replace(video, clips=(clip,)),))
        asset = replace(self.project.assets[0], video_frame_rate=Fraction(30000, 1001), frame_count=14460)
        project = replace(self.project, sequences=(edit,), assets=(asset,), sync_groups=())
        path = self.folder / 'trim.drt'
        report = write_resolve_project(project, path, allow_lossy=True)
        self.assertTrue(any(issue.code == 'trimmed-motion' for issue in report.issues))
        motion = read_resolve_project(path).project.sequences[0].tracks[0].clips[0].transform
        self.assertEqual((motion.scale[0].value, motion.scale[0].keyframes), (1.4, ()))
        self.assertEqual([(key.time.frames, key.value) for key in motion.position[0].keyframes],
                         [(0, -.125), (47, 0)])

    def test_marker_native_metadata_survives_both_writers(self):
        marker = Marker(Time(1), 'Review', 'Cyan', native_type='WebLink', location='Cut + A', target='frame')
        edit = replace(self.project.sequences[0], markers=(marker,))
        path = self.folder / 'metadata.drp'
        write_resolve_project(replace(self.project, sequences=(edit,)), path, allow_lossy=True)
        decoded = read_resolve_project(path).project
        destination = self.folder / 'metadata.prproj'
        write_premiere_project(decoded, destination, allow_lossy=True)
        result, = read_premiere_project(destination).project.sequences[0].markers
        self.assertEqual((result.native_type, result.location, result.target, result.comment, result.color),
                         ('WebLink', 'Cut + A', 'frame', None, 'Cyan'))

    def test_marker_text_and_duration(self):
        try:
            import zstandard
        except ImportError:
            try:
                from compression import zstd
            except ImportError:
                self.skipTest('No Zstandard encoder installed')
        marker = Marker(Time(1), 'Review + café', 'Cyan', Time(Fraction(1, 2)), 'Note', custom_data='ref')
        edit = replace(self.project.sequences[0], markers=(marker, Marker(Time(0), 'Start', 'unknown')))
        path = self.folder / 'markers.drt'
        report = write_resolve_project(replace(self.project, sequences=(edit,)), path, allow_lossy=True)
        self.assertIn('Unknown marker colors mapped to blue: 1', review_summary(report.to_dict()))
        first, second = read_resolve_project(path).project.sequences[0].markers
        self.assertEqual(first.color, 'Blue')
        self.assertEqual(first.name, 'Start')
        self.assertEqual((second.name, second.comment, second.color, second.duration.frames, second.custom_data),
                         ('Review + café', 'Note', 'Cyan', 12, 'ref'))

    def test_premiere_direct_output_matrix(self):
        xml = _linked_edit().replace(b'<Panner ObjectRef="master-panner"', b'<Panner ObjectRef="patch"', 1)
        self.source.write_bytes(gzip.compress(xml.replace(b'</PremiereData>', b'''
          <StereoTo16ChannelPanProcessor ObjectID="patch"><DirectPanProcessor>
          <Matrix>[[0,[6]],[1,[7]]]</Matrix><PanProcessor><AudioComponent><Component><Params>
          <Param ObjectRef="pan"/></Params></Component></AudioComponent></PanProcessor>
          </DirectPanProcessor></StereoTo16ChannelPanProcessor><AudioComponentParam ObjectID="pan">
          <Name>Balance</Name><StartKeyframe>-1,0.,0</StartKeyframe><CurrentValue>0</CurrentValue>
          </AudioComponentParam></PremiereData>''')))
        audio = read_premiere_project(self.source).project.sequences[0].tracks[1]
        self.assertEqual(audio.direct_audio_matrix, ((0, (6,)), (1, (7,))))
        self.assertEqual(audio.static_balance, 0)

    def test_inverted_balance_requires_matching_hard_left_partner(self):
        track = ET.fromstring('<Track><AudioTrack><Panner ObjectRef="patch"/></AudioTrack></Track>')
        panner = ET.fromstring('''<StereoTo16ChannelPanProcessor><DirectPanProcessor>
          <Matrix>[[0,[6]],[1,[7]]]</Matrix><PanProcessor><AudioComponent><Component><Params>
          <Param ObjectRef="pan"/></Params></Component></AudioComponent></PanProcessor>
          </DirectPanProcessor></StereoTo16ChannelPanProcessor>''')
        parameter = ET.fromstring('<Param><Name>Balance</Name><IsInverted>true</IsInverted></Param>')
        graph = Mock()
        graph.resolve.side_effect = lambda ref: {'patch': panner, 'pan': parameter}[ref.get('ObjectRef')]
        matrix, balance = _direct_patch(track, graph)
        self.assertIsNone(balance)
        partner = replace(self.project.sequences[0].tracks[1], direct_audio_matrix=matrix, static_balance=0)
        self.assertEqual(_direct_patch(track, graph, partner)[1], 1)
        self.assertIsNone(_direct_patch(track, graph, replace(partner, static_balance=.5))[1])
        ET.SubElement(parameter, 'Keyframes').text = '0,0,0;1,1,0'
        self.assertIsNone(_direct_patch(track, graph, partner)[1])

    def test_multichannel_patch_keeps_output_order_without_assuming_balance(self):
        track = ET.fromstring('<Track><AudioTrack><Panner ObjectRef="patch"/></AudioTrack></Track>')
        panner = ET.fromstring('''<MultiChannelPanProcessor><DirectPanProcessor>
            <Matrix>[[0,[5,2]],[1,[4]],[2,[]],[3,[0]],[4,[3]],[5,[1]]]</Matrix>
            </DirectPanProcessor></MultiChannelPanProcessor>''')
        graph = Mock()
        graph.resolve.return_value = panner
        matrix, balance = _direct_patch(track, graph)
        self.assertEqual(matrix, ((0, (5, 2)), (1, (4,)), (2, ()), (3, (0,)), (4, (3,)), (5, (1,))))
        self.assertIsNone(balance)
        sequence = self.project.sequences[0]
        audio = sequence.tracks[1]
        item = replace(audio.clips[0], selected_audio_channels=tuple(range(6)))
        source = replace(sequence, tracks=(replace(audio, direct_audio_matrix=matrix, static_balance=None, clips=(item,)),))
        cut = replace(item, kind=ClipKind.MULTICAM, media_id=None, multicam_source_id='switch',
                      sequence_output_channels=(3,), selected_audio_channels=())
        self.assertEqual(_audio_lane(source, cut), ('Camera 1', 4))
        for invalid in ('[[0,[1,1]]]', '[[0,[1]],[0,[2]]]', '[[0,[64]]]'):
            panner.find('DirectPanProcessor/Matrix').text = invalid
            self.assertEqual(_direct_patch(track, graph), ((), None))

    def test_multicam_review_never_guesses_audible_mix(self):
        edit = self.project.sequences[0]
        track = edit.tracks[1]
        mono = replace(track, direct_audio_matrix=((0, (0,)),), static_balance=0.0)
        stereo = replace(mono, index=1, static_balance=.5, clips=(replace(track.clips[0], selected_audio_channels=(0, 1)),))
        child = replace(edit, tracks=(mono, stereo))
        cut = replace(track.clips[0], kind=ClipKind.MULTICAM, multicam_source_id='camera', media_id=None,
                      selected_audio_channels=(), sequence_output_channels=(0,), enabled=False)
        report = ConversionReport('prproj', 'drt')
        self.assertEqual(_audio_lane(child, cut, report), ('Camera 1', 0))
        self.assertEqual(report.issues[0].code, 'disabled-mix')
        with self.assertRaisesRegex(ValueError, 'Unresolved multicam'):
            _audio_lane(child, replace(cut, enabled=True), report)
        with self.assertRaisesRegex(ValueError, 'Unresolved multicam'):
            _audio_lane(child, cut)
        companions = []
        self.assertEqual(_audio_lane(child, replace(cut, enabled=True), companions=companions), ('Camera 1', 0))
        self.assertEqual(companions, [('Camera 2', 0)])
        centered = replace(mono, index=2, static_balance=.5)
        with self.assertRaisesRegex(ValueError, 'calibrated pan law'):
            _audio_lane(replace(child, tracks=(mono, centered)), cut, companions=[])
        peers = []
        self.assertEqual(_audio_lane(replace(child, tracks=(mono, centered)), cut, report,
                                     companions=peers, muted_parent=True), ('Camera 1', 0))
        self.assertEqual(peers, [('Camera 3', 0)])
        self.assertEqual(report.issues[-1].code, 'muted-pan-law')
        silent = replace(child, tracks=(replace(mono, clips=()),))
        self.assertEqual(_audio_lane(silent, replace(cut, enabled=True), report), ('Camera 1', 0))
        self.assertEqual(report.issues[-1].code, 'silent-output')
        self.assertEqual(report.issues[-1].severity, 'info')
        declared = replace(child, audio_output_count=6)
        slots = {}
        unused = replace(cut, sequence_output_channels=(5,))
        self.assertEqual(_audio_lane(declared, unused, report, silent_lanes=slots), ('Camera 3', 0))
        self.assertEqual(_audio_lane(declared, unused, report, silent_lanes=slots), ('Camera 3', 0))
        self.assertEqual(len(slots), 1)
        self.assertFalse(slots[5].clips)
        with self.assertRaisesRegex(ValueError, 'unassigned'):
            _audio_lane(declared, replace(cut, sequence_output_channels=(6,)), report, silent_lanes=slots)
        with self.assertRaisesRegex(ValueError, 'unassigned'):
            _audio_lane(silent, replace(cut, sequence_output_channels=(1,)), report)

    def test_multicam_mixer_tail_protects_selected_silence_and_custom_tracks(self):
        edit, = self.project.sequences
        video, audio = edit.tracks
        spare = replace(audio, index=1, id='spare', clips=(), name='Audio 2', audio_effects=(),
                        static_balance=.5, direct_audio_matrix=((0, (0,)), (1, (1,))))
        tail = replace(spare, index=2, id='tail', name='Audio 3', muted=True)
        report = ConversionReport('prproj', 'drt')
        for selected, changes in (((), {}), (('Camera 2',), {}), ((), {'name': 'Boom'}),
                                  ((), {'direct_audio_matrix': ((0, (5,)),)}), ((), {'static_balance': 0}),
                                  ((), {'audio_effects': (Effect('insert', 'Reverb'),)}),
                                  ((), {'clips': audio.clips}), ((), {'output_bus_id': 'custom'})):
            with self.subTest(selected=selected, changes=changes):
                child = replace(edit, is_multicam=True, tracks=(video, audio, replace(spare, **changes), tail))
                paired = _pair_multicam_tracks(child, selected, report)
                expected = [0, 1] if selected or changes else [0]
                for kind in ('video', 'audio'):
                    self.assertEqual(sorted(track.index for track in paired.tracks if track.kind == kind), expected)
                self.assertEqual(paired.tracks[:2], (video, audio))

    def test_multicam_patch_and_angle(self):
        edit = self.project.sequences[0]
        video, audio = edit.tracks
        angle = MulticamAngle('camera:angle:0', 'Wide', self.project.assets[0].id)
        source = MulticamSource('camera', 'Camera', (angle,), sequence_id='source')
        def lane(track):
            return replace(track, id='child-' + track.id, clips=(replace(track.clips[0],
                           id='child-' + track.clips[0].id, record_end=Time(3), source_out=Time(4)),))
        child = replace(edit, id='source', name='Camera', is_multicam=True, tracks=(lane(video),
                        replace(lane(audio), direct_audio_matrix=((0, (6,)), (1, (7,))), static_balance=0.0)))
        def cut(track, **values):
            return replace(track, clips=(replace(track.clips[0], kind=ClipKind.MULTICAM,
                           media_id=None, multicam_source_id='camera', selected_audio_channels=(), **values),))
        root = replace(edit, tracks=(cut(video, selected_video_angle=angle.id),
                                    cut(audio, sequence_output_channels=(6,), enabled=False)))
        project = replace(self.project, sequences=(root, child), multicam_sources=(source,))
        path = self.folder / 'camera.drt'
        write_resolve_project(project, path, allow_lossy=True)
        restored = read_resolve_project(path).project
        result = next(item for item in restored.sequences if item.is_editorial)
        self.assertEqual(result.tracks[0].clips[0].selected_video_angle, 'Camera 1')
        self.assertEqual(result.tracks[1].clips[0].selected_audio_lane, ('Camera 1', 0))
        self.assertFalse(result.tracks[1].clips[0].enabled)
        stereo = replace(lane(audio), direct_audio_matrix=((0, (0,)), (1, (1,))), static_balance=.5,
                         clips=(replace(lane(audio).clips[0], selected_audio_channels=(0, 1)),))
        stereo_root = replace(root, tracks=(root.tracks[0], cut(audio, sequence_output_channels=(0, 1))))
        stereo_path = self.folder / 'stereo.drt'
        write_resolve_project(replace(project, sequences=(stereo_root, replace(child, tracks=(lane(video), stereo)))),
                              stereo_path, allow_lossy=True)
        with ZipFile(stereo_path) as archive:
            outer, = [item for name in archive.namelist() if name.startswith('SeqContainer/')
                      for item in ET.fromstring(archive.read(name)).iter('Sm2TiAudioClip') if not item.findtext('MediaFilePath')]
            self.assertEqual(read_audio_selector_words(outer.findtext('VirtualAudioTrackBA')), (0x4001, 0x4002))
        volume = Effect('channels', 'Internal Channel Volume Stereo', parameters=(
            EffectParameter('Left', .177827939391), EffectParameter('Right', .0889139696955)))
        processed = replace(stereo, clips=(replace(stereo.clips[0], effects=(volume,)),))
        processed_child = replace(child, tracks=(lane(video), processed))
        with self.assertRaisesRegex(ValueError, 'Independent stereo'):
            write_resolve_project(replace(project, sequences=(stereo_root, processed_child)),
                                  self.folder / 'unsplit.drt', allow_lossy=True)
        mono_root = replace(root, tracks=(root.tracks[0], cut(audio, sequence_output_channels=(1,))))
        discrete_path = self.folder / 'discrete.drt'
        write_resolve_project(replace(project, sequences=(mono_root, processed_child)), discrete_path, allow_lossy=True)
        discrete = read_resolve_project(discrete_path).project
        parent = next(sequence for sequence in discrete.sequences if sequence.is_editorial)
        self.assertEqual(parent.tracks[1].clips[0].selected_audio_lane, ('Camera 2', 0))
        inner = next(sequence for sequence in discrete.sequences if sequence.is_multicam)
        left, right = [track.clips[0] for track in inner.tracks if track.kind == 'audio']
        with ZipFile(discrete_path) as archive:
            selectors = [read_audio_selector_words(item.findtext('VirtualAudioTrackBA'))
                         for name in archive.namelist() if name.startswith('SeqContainer/')
                         for item in ET.fromstring(archive.read(name)).iter('Sm2TiAudioClip') if item.findtext('MediaFilePath')]
        self.assertEqual(selectors, [(0x4001,), (0x4002,)])
        self.assertAlmostEqual(left.audio_gain_db, 0)
        self.assertAlmostEqual(right.audio_gain_db, -6.02059991328)
        with ZipFile(path) as archive:
            documents = {name: ET.fromstring(archive.read(name).replace(b'::', b'__')) for name in archive.namelist()}
        camera_path = next(clip.find('MediaFilePath') for document in documents.values()
                           for clip in document.iter('Sm2TiVideoClip') if clip.findtext('MediaFilePath'))
        original = camera_path.text
        camera_path.text = '/different-camera/' + Path(original).name
        with self.assertRaisesRegex(ValueError, 'camera placement path disagrees'):
            _verify_graph(documents)
        camera_path.text = original
        audio_lane = next(track for document in documents.values() for track in document.iter('Sm2TiTrack')
                          if track.findtext('Type') == '1' and
                          read_keyed_dictionary(bytes.fromhex(track.findtext('FieldsBlob'))).get('AngleId') == 'Camera 1')
        self.assertEqual(audio_lane.findtext('SubType'), '258')
        blob = audio_lane.find('FieldsBlob')
        blob.text = bytes.fromhex(blob.text).replace('Camera 1'.encode('utf-16-be'), 'Camera 2'.encode('utf-16-be')).hex()
        with self.assertRaisesRegex(ValueError, 'multicam angle or lane channel'):
            _verify_graph(documents)
        broken = replace(child, tracks=(lane(video), lane(audio)))
        with self.assertRaisesRegex(ValueError, 'audio matrix'):
            write_resolve_project(replace(project, sequences=(root, broken)), self.folder / 'bad.drt', allow_lossy=True)
        self.assertFalse((self.folder / 'bad.drt').exists())

    def test_nested_timeline_uses_selected_root(self):
        edit = self.project.sequences[0]
        video = edit.tracks[0]
        child = replace(edit, id='nest', name='Nest', tracks=(replace(video, id='inside', muted=True,
                        clips=(replace(video.clips[0], id='inner', record_end=Time(3), source_out=Time(4)),)),))
        outer = replace(video.clips[0], kind=ClipKind.NESTED_SEQUENCE, media_id=None, nested_sequence_id='nest')
        root = replace(edit, tracks=(replace(video, clips=(outer,)),))
        project = replace(self.project, sequences=(child, root), sync_groups=())
        path = self.folder / 'nested.drt'
        write_resolve_project(project, path, allow_lossy=True, timeline_id=root.id)
        restored = read_resolve_project(path).project
        nested = next(item for item in restored.sequences if item.is_compound)
        self.assertFalse(nested.tracks[0].enabled)
        self.assertEqual(next(item for item in restored.sequences if item.is_editorial).tracks[0].clips[0].nested_sequence_id, nested.id)
        full = self.folder / 'multi.drp'
        write_resolve_project(project, full, allow_lossy=True)
        result = read_resolve_project(full).project
        self.assertEqual({item.name for item in result.sequences if item.is_editorial}, {root.name, child.name})
        self.assertEqual(sum(item.is_compound for item in result.sequences), 1)
        with ZipFile(full) as archive:
            doc = ET.fromstring(archive.read('project.xml').replace(b'::', b'__'))
            self.assertEqual(len(doc.findall('TimelineHandleVec/Element')), 2)

    def test_same_source_used_as_both_nest_and_switched_camera(self):
        edit = self.project.sequences[0]
        video = edit.tracks[0]
        shot = replace(video.clips[0], id='shot', record_end=Time(3), source_out=Time(4))
        child = replace(edit, id='child', is_multicam=True, tracks=(replace(video, id='inner', clips=(shot,)),))
        source = MulticamSource('camera', child.name, (MulticamAngle('camera:angle:0', 'Wide'),), sequence_id='child')
        nested = replace(video.clips[0], kind=ClipKind.NESTED_SEQUENCE, media_id=None, nested_sequence_id='child')
        switched = replace(video.clips[0], id='switch', kind=ClipKind.MULTICAM, media_id=None,
                           multicam_source_id='camera', selected_video_angle='camera:angle:0')
        root = replace(edit, tracks=(replace(video, clips=(nested,)),
                                     replace(video, id='other', index=1, clips=(switched,))))
        project = replace(self.project, sequences=(root, child), multicam_sources=(source,), sync_groups=())
        path = self.folder / 'mixed.drt'
        write_resolve_project(project, path, allow_lossy=True)
        result = read_resolve_project(path).project
        self.assertEqual(sum(item.is_compound for item in result.sequences), 1)
        self.assertEqual(sum(item.is_multicam for item in result.sequences), 1)
        timeline, = [item for item in result.sequences if item.is_editorial]
        self.assertEqual([track.clips[0].kind for track in timeline.tracks],
                         [ClipKind.NESTED_SEQUENCE, ClipKind.MULTICAM])

    def test_nested_audio_keeps_explicit_stereo_and_rejects_unknown_outputs(self):
        edit = self.project.sequences[0]
        audio = edit.tracks[1]
        inner = replace(audio.clips[0], id='inner', record_end=Time(3), source_out=Time(4))
        child = replace(edit, id='nest', name='Nest', tracks=(replace(audio, id='inside', clips=(inner,)),))
        def export(outputs, path):
            outer = replace(audio.clips[0], kind=ClipKind.NESTED_SEQUENCE, media_id=None,
                            nested_sequence_id='nest', sequence_output_channels=outputs, selected_audio_channels=())
            root = replace(edit, tracks=(replace(audio, clips=(outer,)),))
            project = replace(self.project, sequences=(child, root), sync_groups=())
            return write_resolve_project(project, path, allow_lossy=True, timeline_id=root.id)

        for outputs in ((0,), (1,), (0, 1)):
            path = self.folder / f'compound-{outputs}.drt'
            report = export(outputs, path)
            self.assertIn('compound-audio', {issue.code for issue in report.issues})
            with ZipFile(path) as archive:
                clips = [clip for name in archive.namelist() if name.startswith('SeqContainer/')
                         for clip in ET.fromstring(archive.read(name)).iter('Sm2TiAudioClip')]
                outer, = [clip for clip in clips if not clip.findtext('MediaFilePath')]
                self.assertEqual(read_audio_selector_words(outer.findtext('VirtualAudioTrackBA')),
                                 tuple(0x4001 + channel for channel in outputs))
        for outputs in ((), (2,), (1, 0), (0, 0)):
            with self.assertRaisesRegex(ValueError, 'Unresolved nested sequence output'):
                export(outputs, self.folder / 'invalid.drt')

    def test_adjustment_title_and_generator(self):
        edit = self.project.sequences[0]
        scale = EffectParameter('Scale', 100, (Keyframe(Time(0), 100), Keyframe(Time(1), 125)))
        motion = Transform(position=(EffectParameter('Position', '0.75:0.25'),), scale=(scale,))
        adjustment = Clip('layer', None, Time(0), Time(2), kind=ClipKind.ADJUSTMENT, transform=motion)
        title = Clip('title', None, Time(2), Time(3), kind=ClipKind.TITLE, title_text='Café + 🎬\r第二行', title_size=52)
        block, = _effect_blocks(filters(title, edit.frame_rate).hex())
        self.assertEqual(block[:3], [(1, 0, 48), (3, 0, 0), (7, 0, 0)])
        self.assertEqual(len(block[3:]), 8)
        solid = Clip('black', None, Time(3), Time(4), kind=ClipKind.GENERATOR, instance_name='Black Video')
        title = replace(title, transform=motion, title_center=(.29, .33), title_size=52.1)
        solid = replace(solid, transform=motion)
        layer = replace(edit.tracks[0], id='layer-track', index=1, clips=(adjustment, title, solid))
        project = replace(self.project, sequences=(replace(edit, tracks=(*edit.tracks, layer)),))
        path = self.folder / 'graphics.drt'
        write_resolve_project(project, path, allow_lossy=True)
        result = read_resolve_project(path).project.sequences[0]
        overlay, text, black = next(track.clips for track in result.tracks if track.index == 1)
        self.assertEqual(overlay.transform.position[0].value, 0.25)
        self.assertEqual(overlay.transform.scale[1].keyframes[-1].value, 1.25)
        self.assertEqual(text.title_text, title.title_text)
        self.assertAlmostEqual(text.title_size, 52.1, places=5)
        self.assertEqual(black.kind, ClipKind.GENERATOR)

    def test_one_sided_fade_at_shared_cut_is_not_a_cross_blend(self):
        video = self.project.sequences[0].tracks[0]
        first = replace(video.clips[0], record_end=Time(1))
        second = replace(video.clips[0], id='incoming', record_start=Time(1))
        track = replace(video, clips=(first, second))
        fade = Transition('Cross Dissolve', Time(1), Time.at_rate(32, 24), alignment=Time(0),
                          parameters=(EffectParameter('HasOutgoingClip', 'false'),
                                      EffectParameter('HasIncomingClip', 'true')))
        for entry in (fade, replace(fade, name='Fade In', parameters=())):
            spec = placement(entry, track, 24)
            self.assertEqual(spec.position, 1)
            self.assertIsNone(spec.dissolve)

    def test_sequence_setup_resolution_fallback_requires_valid_timing(self):
        setup = sequence_setup(2048, 858, 24)
        zero = bytes(16).hex()
        self.assertEqual(_decode_resolution(zero, dictionary(SequenceSetup=setup).hex()), (2048, 858))
        for invalid in (setup[:56], bytes(128), setup[:32] + bytes(8) + setup[40:]):
            with self.assertRaisesRegex(ValueError, 'resolution'):
                _decode_resolution(zero, dictionary(SequenceSetup=invalid).hex())

    def test_missing_transition_side_does_not_create_orphan_references(self):
        edit = self.project.sequences[0]
        track = edit.tracks[0]
        first = replace(track.clips[0], record_end=Time(1), source_out=Time(2))
        transition = Transition('Cross Dissolve', Time.at_rate(21, 24), Time.at_rate(29, 24),
                                alignment=Time.at_rate(3, 24))
        cut = replace(track, clips=(first,), transitions=(transition,))
        project = replace(self.project, sequences=(replace(edit, tracks=(cut,)),), sync_groups=())
        path = self.folder / 'missing.prproj'
        report = write_premiere_project(project, path, allow_lossy=True)
        self.assertIn('transition-not-written', {issue.code for issue in report.issues})
        root = ET.fromstring(gzip.decompress(path.read_bytes()))
        for tag in ('HeadTransition', 'TailTransition', 'VideoTransitionTrackItem', 'TransitionItems/TrackItems'):
            self.assertIsNone(root.find(f'.//{tag}'))

    def test_bidirectional_transition_bindings_and_partial_progress(self):
        edit = self.project.sequences[0]
        for index, name in enumerate(('Cross Dissolve', 'Dip to Black', 'Constant Gain', 'Constant Power')):
            track = edit.tracks[int(index >= 2)]
            first = replace(track.clips[0], record_end=Time(1), source_out=Time(2))
            second = replace(track.clips[0], id='two', record_start=Time(1), source_in=Time(2))
            progress = ((0.2, 0.9), (0.95, 0.1), (0., 1.), (0., 1.))[index]
            transition = Transition(name, Time.at_rate(21, 24), Time.at_rate(29, 24),
                                    alignment=Time.at_rate(3, 24), progress=progress)
            cut = replace(track, clips=(first, second), transitions=(transition,))
            project = replace(self.project, sequences=(replace(edit, tracks=(cut,)),), sync_groups=())
            path = self.folder / f'cut{index}.prproj'
            write_premiere_project(project, path, allow_lossy=True)
            root = ET.fromstring(gzip.decompress(path.read_bytes()))
            reference, = root.findall('.//TransitionItems/TrackItems/TrackItem')
            for tag in ('HeadTransition', 'TailTransition'):
                binding, = root.findall(f'.//ClipTrackItem/{tag}')
                self.assertEqual(binding.get('ObjectRef'), reference.get('ObjectRef'))
            premiere = read_premiere_project(path).project
            restored, = [item for lane in premiere.sequences[0].tracks for item in lane.transitions]
            self.assertEqual(restored.progress, progress)
            output = path.with_suffix('.drt')
            write_resolve_project(premiere, output, allow_lossy=True)
            resolved = read_resolve_project(output).project
            result, = [item for lane in resolved.sequences[0].tracks for item in lane.transitions]
            self.assertEqual((result.name, result.progress, result.alignment.in_rate(24)), (name, progress, 3))
            self.assertEqual((result.record_start.in_rate(24), result.record_end.in_rate(24)), (21, 29))

    def test_retime_transition_handles_and_interpolation(self):
        edit, = self.project.sequences
        track = edit.tracks[0]
        first = replace(track.clips[0], record_end=Time(1), source_out=Time(Fraction(3, 2)),
                        time_map=((Fraction(0), Fraction(1)), (Fraction(1), Fraction(3, 2))))
        second = replace(first, id='two', record_start=Time(1), record_end=Time(2), time_interpolation=2)
        transition = Transition('Cross Dissolve', Time.at_rate(21, 24), Time.at_rate(29, 24),
                                alignment=Time.at_rate(3, 24))
        for index, (item, counts) in enumerate((
                (transition, {first.id: 5, second.id: 3}),
                (replace(transition, record_end=Time(1)), {second.id: 3}),
                (replace(transition, parameters=(EffectParameter('HasIncomingClip', False),)), {}),
                (replace(transition, name='Fade In'), {}))):
            lane = replace(track, clips=(first, second), transitions=(item,))
            project = replace(self.project, sequences=(replace(edit, tracks=(lane,)),), sync_groups=())
            report = write_resolve_project(project, self.folder / f'handles{index}.drt', allow_lossy=True)
            handles = [issue for issue in report.issues if issue.code == 'retime-handle']
            self.assertCountEqual([issue.location for issue in handles], list(counts))
            for issue in handles:
                self.assertIn(f'{counts[issue.location]} timeline frames', issue.message)
            interpolation, = [issue for issue in report.issues if issue.code == 'time-interpolation']
            self.assertEqual(interpolation.location, second.id)
            self.assertIn('TimeInterpolationType=2', interpolation.message)

    def test_retime_reader_drift_rejects_staged_archive(self):
        edit, = self.project.sequences
        video, audio = edit.tracks
        points = ((Fraction(0), Fraction(1)), (Fraction(1), Fraction(3, 2)), (Fraction(2), Fraction(2)))
        cut = replace(video.clips[0], source_out=Time(2), time_map=points)
        edit = replace(edit, tracks=(replace(video, clips=(cut,)), audio))
        project = replace(self.project, sequences=(edit,))

        def shifted_read(path):
            result = read_resolve_project(path)
            sequence, = result.project.sequences
            picture, sound = sequence.tracks
            changed = replace(picture.clips[0], time_map=(points[0], (Fraction(1), Fraction(37, 24)), points[2]))
            sequence = replace(sequence, tracks=(replace(picture, clips=(changed,)), sound))
            return replace(result, project=replace(result.project, sequences=(sequence,)))

        output = self.folder / 'drift.drp'
        with patch('premieresolve.writers.resolve.read_resolve_project', side_effect=shifted_read):
            with self.assertRaisesRegex(ValueError, 'source positions'):
                write_resolve_project(project, output, allow_lossy=True)
        self.assertFalse(output.exists())

    def test_native_transition_items_and_unknown_preset(self):
        edit = self.project.sequences[0]
        for index, name in enumerate(('Cross Dissolve', 'Dip to Black', 'Dip to White', 'Flash', 'Wipe',
                                      'Slide', 'Constant Power', 'Constant Gain', 'Custom Fade', 'Exponential Fade', 'Unknown')):
            track = edit.tracks[int(6 <= index <= 9)]
            first = replace(track.clips[0], record_end=Time(1), source_out=Time(2))
            second = replace(track.clips[0], id='two', record_start=Time(1), source_in=Time(2))
            transition = Transition(name, Time.at_rate(20, 24), Time.at_rate(28, 24), alignment=Time.at_rate(4, 24))
            cut = replace(track, clips=(first, second), transitions=(transition,))
            project = replace(self.project, sequences=(replace(edit, tracks=(cut,)),), sync_groups=())
            path = self.folder / f'{index}.drt'
            if name == 'Unknown':
                with self.assertRaisesRegex(ValueError, 'Unsupported transition'):
                    write_resolve_project(project, path, allow_lossy=True)
                self.assertFalse(path.exists())
                continue
            report = write_resolve_project(project, path, allow_lossy=True)
            self.assertTrue(any(issue.code == 'transition-preset' for issue in report.issues))
            xml = path.with_suffix('.xml')
            write_fcp7_xml(project, xml, allow_lossy=True)
            transition_item, = ET.parse(xml).iter('transitionitem')
            self.assertEqual(transition_item.findtext('start'), '20')
            if name in ('Dip to Black', 'Dip to White', 'Flash'):
                self.assertEqual(transition_item.findtext('effect/parameter/value/red'),
                                 '0' if name == 'Dip to Black' else '255')
            with ZipFile(path) as archive:
                member, = [entry for entry in archive.namelist() if entry.startswith('SeqContainer/')]
                root = ET.fromstring(archive.read(member))
                item, = root.iter('Sm2TiTransition')
                if name in ('Cross Dissolve', 'Dip to Black'):
                    self.assertEqual(item.findtext('Position'), '2')
                    self.assertTrue(item.findtext('FieldsBlob'))
                    block, = _fields(bytes.fromhex(item.findtext('EffectFiltersBA'))[9:])
                    settings = _fields(block[2])
                    kind, slot = (18, 4) if name == 'Cross Dissolve' else (22, 3)
                    self.assertEqual(settings[:2], [(1, 0, kind), (7, 0, 2)])
                    params = [value for number, wire, value in settings if number == 9]
                    self.assertEqual([index for index, value in enumerate(params) if value], [slot])
                    progress, keys = _fields(params[slot])
                    self.assertEqual(progress, (1, 0, 139))
                    self.assertEqual(list(struct.iter_unpack('<iId', keys[2][4:])),
                                     [(0, 0x000c0000, 0.0), (8, 0x000c0000, 1.0)])
                self.assertEqual((item.findtext('Start'), item.findtext('Duration'), item.findtext('AlignmentType')),
                                 ('20', '8', '2'))

    def test_custom_fade_keeps_asymmetric_subframe_audio_cut(self):
        edit, = self.project.sequences
        audio = edit.tracks[1]
        point = Fraction(1) + Fraction(1, 48000)
        first = replace(audio.clips[0], record_end=Time(point), source_out=Time(1 + point))
        second = replace(audio.clips[0], id='next', record_start=Time(point), source_in=Time(1 + point))
        start = Fraction(21, 24) + Fraction(1, 48000)
        fade = Transition('Custom Fade', Time(start), Time(Fraction(29, 24)), alignment=Time(point - start),
                          parameters=(EffectParameter('FadeShapeValue', .75),))
        lane = replace(audio, clips=(first, second), transitions=(fade,))
        project = replace(self.project, sequences=(replace(edit, tracks=(lane,)),), sync_groups=())
        path = self.folder / 'fade.drt'
        report = write_resolve_project(project, path, allow_lossy=True)
        self.assertIn('Custom fade curves not reproduced: 1', review_summary(report.to_dict()))
        self.assertIn('Transition boundaries rounded: 1', review_summary(report.to_dict()))
        with ZipFile(path) as archive:
            name, = [member for member in archive.namelist() if member.startswith('SeqContainer/')]
            items = ET.fromstring(archive.read(name)).findall('.//Sm2TiTrack/Items/Element/*')
            self.assertEqual([item.tag for item in items], ['Sm2TiAudioClip', 'Sm2TiTransition', 'Sm2TiAudioClip'])
        restored = read_resolve_project(path).project.sequences[0].tracks[0].clips
        for value in (restored[0].record_end, restored[1].record_start):
            self.assertEqual(round(value.seconds * TICKS_PER_SECOND), point * TICKS_PER_SECOND)

    def test_missing_angle_inferred_only_for_one_populated_lane(self):
        edit = self.project.sequences[0]
        video = edit.tracks[0]
        def camera(index):
            shot = replace(video.clips[0], id=f'shot-{index}', record_end=Time(3), source_out=Time(4))
            return replace(video, id=f'camera-{index}', index=index, clips=(shot,))
        child = replace(edit, id='source', name='Multicam', is_multicam=True, tracks=(camera(0),))
        source = MulticamSource('camera', 'Multicam', (MulticamAngle('camera:angle:0', 'Wide'),), sequence_id='source')
        cut = replace(video.clips[0], kind=ClipKind.MULTICAM, media_id=None, multicam_source_id='camera')
        root = replace(edit, tracks=(replace(video, clips=(cut,)),))
        project = replace(self.project, sequences=(root, child), multicam_sources=(source,), sync_groups=())
        path = self.folder / 'angle.drt'
        report = write_resolve_project(project, path, allow_lossy=True)
        self.assertTrue(any(issue.code == 'sole-angle' for issue in report.issues))
        invalid = replace(cut, source_angle_index='7', angle_selection_error='Unavailable angle')
        bad_root = replace(root, tracks=(replace(video, clips=(invalid,)),))
        with self.assertRaisesRegex(ValueError, 'Invalid explicit multicam selection') as rejected:
            write_resolve_project(replace(project, sequences=(bad_root, child)), self.folder / 'invalid.drt',
                                  allow_lossy=True, review=True)
        self.assertEqual(rejected.exception.details[0]['source_angle_index'], '7')
        ambiguous = replace(child, tracks=(camera(0), camera(1)))
        with self.assertRaisesRegex(ValueError, 'Missing multicam video angle') as blocked:
            write_resolve_project(replace(project, sequences=(root, ambiguous)), self.folder / 'ambiguous.drt', allow_lossy=True)
        detail, = blocked.exception.details
        self.assertEqual(detail['populated_video_lanes'], [1, 2])
        self.assertIsNone(detail['selected_angle'])

    def test_desktop_writes_reciprocal_links_and_preserves_source_trims(self):
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = Queue()
        window._export_worker(self.source, self.folder, '')
        kind, summary = window.result_queue.get_nowait()
        self.assertEqual(kind, 'export', summary)
        for suffix in ('drp', 'drt'):
            report = summary['resolve_archives'][suffix]
            self.assertTrue(report['succeeded'], report)
            path = Path(report['output_path'])
            with ZipFile(path) as archive:
                self.assertEqual('Gallery.xml' in archive.namelist(), suffix == 'drp')
                container, = [name for name in archive.namelist() if name.startswith('SeqContainer/')]
                root = ET.fromstring(archive.read(container))
                sequence, = [item for name in archive.namelist() if name.endswith('MpFolder.xml')
                             for item in ET.fromstring(archive.read(name).replace(b'::', b'__')).iter('Sm2Sequence')]
                metadata = read_keyed_dictionary(bytes.fromhex(sequence.findtext('FieldsBlob')))
                verify_studio_model(metadata['FLStudioModelBA'], (1,))
                video = root.find('.//Sm2TiVideoClip')
                audio = root.find('.//Sm2TiAudioClip')
                self.assertEqual(video.findtext('MediaRef'), audio.findtext('MediaRef'))
                self.assertEqual(read_audio_selector_words(audio.findtext('VirtualAudioTrackBA')), (0x4002,))
                for item, peer in ((video, audio), (audio, video)):
                    self.assertEqual(struct.unpack('>Bd', bytes.fromhex(item.findtext('MediaTimemapBA'))), (2, 95 / 24))
                    payload = bytes.fromhex(item.findtext('FieldsBlob'))[9:]
                    for depth in range(3):
                        payload = next(value for key, kind, value in _fields(payload) if key == 1)
                    self.assertEqual(read_keyed_dictionary(payload), {'0': peer.get('DbId')})
            restored = read_resolve_project(path).project
            asset, = restored.assets
            self.assertEqual((asset.path, asset.width, asset.audio_channel_count), (r'C:\Media\Café + A.mov', 3840, 2))
            self.assertEqual(len(restored.sequences[0].tracks), 2)
            for track in restored.sequences[0].tracks:
                clip, = track.clips
                self.assertEqual((clip.record_start.seconds, clip.record_end.seconds,
                                  clip.source_in.seconds, clip.source_out.seconds), (0, 2, 1, 3))

    def test_discrete_track_index_matches_group_not_local_channel(self):
        sequence, = self.project.sequences
        video, audio = sequence.tracks
        cut = replace(audio.clips[0], selected_audio_channels=(6,))
        sequence = replace(sequence, tracks=(video, replace(audio, clips=(cut,))))
        asset, = self.project.assets
        channels = tuple(replace(asset.audio_channels[0], index=index) for index in range(8))
        asset = replace(asset, audio_channel_count=8, audio_channels=channels, audio_sample_rate=96000,
                        audio_frame_count=384000)
        project = replace(self.project, assets=(asset,), sequences=(sequence,))
        path = self.folder / 'discrete.drt'
        write_resolve_project(project, path, allow_lossy=True)
        with ZipFile(path) as archive:
            documents = {name: ET.fromstring(archive.read(name).replace(b'::', b'__')) for name in archive.namelist()}
        clip, = [item for document in documents.values() for item in document.iter('Sm2TiAudioClip')]
        self.assertEqual(clip.findtext('MediaTrackIdx'), '6')
        self.assertEqual(read_audio_selector_words(clip.findtext('VirtualAudioTrackBA')), (0x1c001,))
        clip.find('MediaTrackIdx').text = '0'
        with self.assertRaisesRegex(ValueError, 'audio track selection'):
            _verify_graph(documents)

    def test_rejects_broken_graph_even_if_track_edits_are_unchanged(self):
        path = self.folder / 'graph.drt'
        write_resolve_project(self.project, path, allow_lossy=True)
        with ZipFile(path) as archive:
            documents = {name: ET.fromstring(archive.read(name).replace(b'::', b'__')) for name in archive.namelist()}
        _verify_graph(documents)
        container = next(root for root in documents.values() if root.tag == 'Sm2SequenceContainer')
        folder = documents['MediaPool/Master/MpFolder.xml']
        audio = folder.find('.//BtAudioInfo')
        original = audio.get('DbId')
        audio.set('DbId', 'other-audio')
        with self.assertRaisesRegex(ValueError, 'audio channel binding'):
            _verify_graph(documents)
        audio.set('DbId', original)
        for element, error in ((folder.find('.//pActive'), 'active grade version'),
                               (folder.find('.//Sm2MpVideoClip/MpFolder'), 'folder owner')):
            original = element.text
            element.text = 'wrong-owner'
            with self.assertRaisesRegex(ValueError, error):
                _verify_graph(documents)
            element.text = original
        linked = container.find('.//Sm2TiAudioClip/FieldsBlob')
        original = linked.text
        linked.text = envelope(fields({1: fields({1: fields({21: 0})})})).hex()
        with self.assertRaisesRegex(ValueError, 'nonreciprocal'):
            _verify_graph(documents)
        video = container.find('.//Sm2TiVideoClip/FieldsBlob')
        previous = video.text
        video.text = linked.text
        identity = container.findtext('.//Sm2TiTrack/Sequence')
        with self.assertRaisesRegex(ValueError, 'linked selection members'):
            _verify_graph(documents, originals={identity: self.project.sequences[0]}, groups=self.project.sync_groups)
        video.text = previous
        linked.text = original
        for tag in ('Sm2TiAudioClip', 'Sm2TiVideoClip'):
            mapping = container.find(f'.//{tag}/MediaTimemapBA')
            original = mapping.text
            mapping.text = struct.pack('>Bd', 2, 4).hex()
            with self.assertRaisesRegex(ValueError, 'last source frame'):
                _verify_graph(documents)
            mapping.text = original
        container.find('.//MediaRef').text = container.get('DbId')
        with self.assertRaisesRegex(ValueError, 'placement media reference'):
            _verify_graph(documents)
        container.set('DbId', 'wrong-container')
        with self.assertRaisesRegex(ValueError, 'sequence container'):
            _verify_graph(documents)

    def test_native_profiles_reject_role_geometry_track_and_cache_drift(self):
        for suffix in ('drp', 'drt'):
            path = self.folder / f'profile.{suffix}'
            write_resolve_project(self.project, path, allow_lossy=True)
            with ZipFile(path) as archive:
                documents = {name: ET.fromstring(archive.read(name).replace(b'::', b'__')) for name in archive.namelist()}
            sequence = next(root.find('.//Sm2Timeline/Sequence/Sm2Sequence') for root in documents.values()
                            if root.find('.//Sm2Timeline') is not None)
            audio = next(root.find('AudioTrackVec/Element/Sm2TiTrack') for root in documents.values()
                         if root.tag == 'Sm2SequenceContainer')
            blob = sequence.find('FieldsBlob')
            settings = read_keyed_dictionary(bytes.fromhex(blob.text))
            for element, changed, error in (
                    (blob, dictionary(**settings, SequenceType=2).hex(), 'sequence role'),
                    (blob, dictionary(**{**settings, 'FirstMainBusFormat': 1}).hex(), 'main bus'),
                    (sequence.find('Resolution'), struct.pack('>QQ', 320, 240).hex(), 'output setup'),
                    (audio.find('Type'), '0', 'track vector'),
                    (audio.find('FieldsBlob'), dictionary(ExcludeTrackFromSequenceCaching=suffix == 'drp').hex(),
                     'audio cache')):
                with self.subTest(suffix=suffix, error=error):
                    original = element.text
                    element.text = changed
                    with self.assertRaisesRegex(ValueError, error):
                        _verify_graph(documents)
                    element.text = original

    def test_drt_project_profile_and_independent_media_locators(self):
        path = self.folder / 'profile.drt'
        write_resolve_project(self.project, path, allow_lossy=True)
        with ZipFile(path) as archive:
            documents = {name: ET.fromstring(archive.read(name).replace(b'::', b'__')) for name in archive.namelist()}
        project = documents['project.xml']
        metadata = read_keyed_dictionary(bytes.fromhex(project.findtext('FieldsBlob')))
        self.assertTrue(metadata['GalleryRef'])
        self.assertIsNone(metadata['TextRenderItemVecBA'])
        self.assertNotIn('RenderCacheVersion', metadata)
        self.assertNotIn('Gallery.xml', documents)
        with self.assertRaisesRegex(ValueError, 'gallery profile'):
            _verify_graph(documents, full=True)
        folder = documents['MediaPool/Master/MpFolder.xml']
        video = folder.find('.//BtVideoInfo')
        audio = folder.find('.//BtAudioInfo')
        locators = [{number: value for number, wire, value in _fields(bytes.fromhex(item.findtext('Clip'))[9:])}
                    for item in (video, audio)]
        self.assertEqual(locators[0][6], 'Café + A.mov'.encode())
        self.assertEqual(locators[0][2], locators[1][2])
        self.assertNotIn(7, locators[1])
        self.assertEqual(read_keyed_dictionary(bytes.fromhex(video.findtext('Time')))['Timecode'], '00:00:00:00')
        video.find('Clip').text = audio.findtext('Clip')
        with self.assertRaisesRegex(ValueError, 'video descriptor'):
            _verify_graph(documents, full=False)

    def test_full_project_initializes_gallery_memory_and_system_records(self):
        path = self.folder / 'gallery.drp'
        write_resolve_project(self.project, path, allow_lossy=True)
        with ZipFile(path) as archive:
            documents = {name: ET.fromstring(archive.read(name).replace(b'::', b'__')) for name in archive.namelist()}
        project = documents['project.xml']
        gallery = documents['Gallery.xml']
        self.assertEqual(read_keyed_dictionary(bytes.fromhex(project.findtext('FieldsBlob')))['GalleryRef'],
                         gallery.get('DbId'))
        view = gallery.find('Views/Element/Gallery__GyView')
        timestamp = read_keyed_dictionary(bytes.fromhex(view.findtext('FieldsBlob')))['CreateTime']
        day, millis, spec = struct.unpack('>IIb', timestamp)
        self.assertGreater(day, 2440587)
        self.assertLess(millis, 86400000)
        self.assertEqual(spec, -1)
        memory = gallery.find('MemoryView/Gallery__GyMemView/Memories')
        self.assertEqual(len({slot.get('DbId') for slot in memory.iter('Gallery__GyStillRef')}), 26)
        systems = project.find('CommonConfig/SM_Config/MultiSysData')
        self.assertEqual(systems.findtext('Sm2MultiSysData/FieldsBlob'), '')
        for parent, message in ((memory, 'memory slots'), (systems, 'system configuration')):
            entry = parent[0]
            parent.remove(entry)
            with self.assertRaisesRegex(ValueError, message):
                _verify_graph(documents)
            parent.insert(0, entry)
        gallery.set('DbId', 'unrelated')
        with self.assertRaisesRegex(ValueError, 'gallery reference'):
            _verify_graph(documents)

    def test_unused_media_only_in_full_project(self):
        unused = replace(self.project.assets[0], id='unused', name='B.mov', path='/Volumes/Shoot/B.mov')
        project = replace(self.project, assets=(*self.project.assets, unused), bins=(
            ProjectBin('parent', 'Shoot'), ProjectBin('child', '../Extras', 'parent', ('unused',)),))
        for suffix in ('drp', 'drt'):
            path = self.folder / f'edit.{suffix}'
            write_resolve_project(project, path, allow_lossy=True)
            result = read_resolve_project(path).project
            self.assertEqual(unused.path in {item.path for item in result.assets}, suffix == 'drp')
            if suffix == 'drp':
                with ZipFile(path) as archive:
                    self.assertEqual([name for name in archive.namelist() if name.endswith('MpFolder.xml')], [
                        'MediaPool/Master/000_Shoot/000_.._Extras/MpFolder.xml',
                        'MediaPool/Master/000_Shoot/MpFolder.xml', 'MediaPool/Master/MpFolder.xml'])
                extras = next(item for item in result.bins if item.name == '../Extras')
                self.assertEqual(len(extras.asset_ids), 1)
                self.assertEqual(extras.parent_id, next(item.id for item in result.bins if item.name == 'Shoot'))

    def test_identically_named_timeline_versions_stay_in_separate_bins(self):
        edit, = self.project.sequences
        other = replace(edit, id='second', tracks=tuple(replace(track, clips=()) for track in edit.tracks))
        project = replace(self.project, sequences=(edit, other), bins=(
            ProjectBin('cuts', 'Cuts', sequence_ids=(edit.id,)),
            ProjectBin('versions', 'Versions', sequence_ids=(other.id,))))
        report = write_resolve_project(project, self.folder / 'versions.drp', allow_lossy=True)
        self.assertCountEqual(report.media_pool, [{'kind': 'timeline', 'name': edit.name, 'bins': ['Master', folder]}
                                                  for folder in ('Cuts', 'Versions')])

    def test_nested_timeline_requires_forward_bin_index_and_pool_registration(self):
        path = self.folder / 'nested.drp'
        edit, = self.project.sequences
        project = replace(self.project, bins=(ProjectBin('root', 'Root'),
                          ProjectBin('cuts', 'Cuts', 'root', sequence_ids=(edit.id,))))
        report = write_resolve_project(project, path, allow_lossy=True)
        self.assertEqual(report.media_pool, [{'kind': 'timeline', 'name': edit.name, 'bins': ['Master', 'Root', 'Cuts']}])
        with ZipFile(path) as archive:
            documents = {name: ET.fromstring(archive.read(name).replace(b'::', b'__')) for name in archive.namelist()}
        parent = documents['MediaPool/Master/000_Root/MpFolder.xml']
        self.assertEqual(parent.findtext('Folded'), 'false')
        cuts = documents['MediaPool/Master/000_Root/000_Cuts/MpFolder.xml']
        blob = parent.find('FieldsBlob')
        original = blob.text
        blob.text = None
        with self.assertRaisesRegex(ValueError, 'child folder index'):
            _verify_graph(documents)
        blob.text = original
        cuts.find('MediaVec').tag = 'Orphaned'
        with self.assertRaisesRegex(ValueError, 'Unregistered Resolve timeline'):
            _verify_graph(documents)

    def test_desktop_mixed_results_and_private_feedback(self):
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = Queue()
        edit = self.project.sequences[0]
        other = replace(edit, id='other', frame_rate=Fraction(12345, 997), tracks=())
        project = replace(self.project, sequences=(edit, other))
        with patch('premieresolve.desktop._read_source_project', return_value=(project, (SourceOmission('private note'),))):
            for attempt in range(2):
                window._export_worker(self.source, self.folder, '')
                kind, summary = window.result_queue.get_nowait()
                self.assertEqual(kind, 'export', summary)
                self.assertFalse(summary['resolve_archives']['drp']['succeeded'])
                self.assertEqual([item['report']['succeeded'] for item in summary['timelines']], [True, False])
                standalone = summary['timelines'][0]['timeline_project']
                self.assertTrue(standalone['succeeded'], standalone)
                self.assertNotIn('timeline_project', summary['timelines'][1])
                self.assertTrue(standalone['output_path'].endswith(' - Timeline Only.drp'))
                restored = read_resolve_project(standalone['output_path']).project
                self.assertEqual([sequence.name for sequence in restored.sequences], [edit.name])
                feedback = Path(summary['feedback_path']).read_text()
                self.assertIn('Timeline 1 only — DRP: written, import not verified', feedback)
                self.assertIn('Source omissions: 1', feedback)
                self.assertEqual(summary['reader_warnings'][summary['reader_omissions'][0]], 'private note')
                self.assertIn('Timeline 1:', feedback)
                self.assertIn('DRT: blocked: unsupported timeline frame rate', feedback)
                for private in ('Café', 'Interview', 'Slate', 'private note', str(self.folder)):
                    self.assertNotIn(private, feedback)
                self.assertIn('Interview', Path(summary['report_path']).read_text())
        self.assertEqual(len(list(self.folder.rglob('*.drt'))), 2)

    def test_cli_archive_references(self):
        path = self.folder / 'edit.drt'
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['convert', str(self.source), '--to', 'drt', '--allow-lossy',
                                   '--output', str(path)]), 0)
        with ZipFile(path) as archive:
            project = ET.fromstring(archive.read('project.xml').replace(b'ListMgt::', b'ListMgt__'))
            folder = ET.fromstring(archive.read('MediaPool/Master/MpFolder.xml').replace(b'ListMgt::', b'ListMgt__'))
            pool = project.find('MediaPool/Sm2MediaPool')
            self.assertEqual(project.findtext('.//Sm2MediaPoolLockableBlob/BlobOwner'), pool.get('DbId'))
            metadata = bytes.fromhex(project.findtext('FieldsBlob'))
            for key, kind in [('ProjectFeatures', 5), ('ProjectDbMigrationState', 4)]:
                self.assertEqual(metadata.split(key.encode('utf-16-be'))[1][:4], struct.pack('>I', kind))
            self.assertEqual(read_keyed_dictionary(bytes.fromhex(pool.findtext('FieldsBlob')))['RootFolderRef'],
                             folder.get('DbId'))
            handle = folder.find('.//Sm2Timeline')
            self.assertEqual(project.findtext('TimelineHandleVec/Element'), handle.get('DbId'))
            sequence = handle.find('Sequence/Sm2Sequence')
            reference = read_keyed_dictionary(bytes.fromhex(sequence.findtext('FieldsBlob')))['SeqRef']
            container = ET.fromstring(archive.read(f'SeqContainer/{reference}.xml'))
            systems = read_keyed_dictionary(bytes.fromhex(project.findtext('.//Sm2MultiSysData/FieldsBlob')))
            self.assertIn(project.findtext('SysId').encode('utf-16-be'), systems['DataBA'])
            video = container.find('.//Sm2TiVideoClip')
            self.assertEqual(video.findtext('PreConformMediaExtents'), '00000100000030c20000010000003042')
            self.assertEqual(video.findtext('Thumbnail/BtThumnail/ImgWidth'), '-1')
            self.assertEqual(reference, container.get('DbId'))
            self.assertEqual({track.findtext('Sequence') for track in container.iter('Sm2TiTrack')},
                             {sequence.get('DbId')})

    def test_subframe_audio_edit_and_fade_keep_sample_timing(self):
        sequence = self.project.sequences[0]
        video, audio = sequence.tracks
        clip = replace(audio.clips[0], record_start=Time.at_rate(1, 48000),
                       source_in=Time.at_rate(48001, 48000), fade_in=Time.at_rate(1503, 48000))
        sequence = replace(sequence, tracks=(video, replace(audio, clips=(clip,))))
        path = self.folder / 'sample.drt'
        write_resolve_project(replace(self.project, sequences=(sequence,)), path, allow_lossy=True)
        result = read_resolve_project(path).project.sequences[0].tracks[1].clips[0]
        for name in ('record_start', 'record_end', 'source_in', 'source_out', 'fade_in'):
            self.assertEqual(round(getattr(result, name).in_rate(48000)), getattr(clip, name).in_rate(48000))

    def test_empty_editorial_timeline_retains_tracks_and_clock(self):
        original = self.project.sequences[0]
        sequence = replace(original, frame_rate=Fraction(30000, 1001),
                           tracks=tuple(replace(track, clips=()) for track in original.tracks))
        project = replace(self.project, sequences=(sequence,), sync_groups=())
        path = self.folder / 'empty.drt'
        report = write_resolve_project(project, path, allow_lossy=True)
        self.assertTrue(any(issue.code == 'empty-timeline' for issue in report.issues))
        restored = read_resolve_project(path).project.sequences[0]
        self.assertEqual(restored.frame_rate, sequence.frame_rate)
        self.assertEqual([(track.kind, track.clips) for track in restored.tracks], [('video', ()), ('audio', ())])

    def test_fractional_rate_and_nonzero_origin(self):
        rate = Fraction(24000, 1001)
        original = self.project.sequences[0]
        tracks = tuple(replace(track, clips=tuple(replace(clip, record_start=Time.at_rate(12, rate),
            record_end=Time.at_rate(60, rate), source_in=Time.at_rate(24, rate), source_out=Time.at_rate(72, rate))
            for clip in track.clips)) for track in original.tracks)
        sequence = replace(original, frame_rate=rate, tracks=tracks, zero_point=Time.at_rate(86400, rate))
        project = replace(self.project, sequences=(sequence,), assets=(replace(self.project.assets[0], video_frame_rate=rate),))
        path = self.folder / 'fractional.drp'
        write_resolve_project(project, path, allow_lossy=True)
        restored = read_resolve_project(path).project.sequences[0]
        self.assertEqual(restored.record_origin.frames, 86400)
        self.assertEqual(restored.tracks[0].clips[0].record_start.frames, 12)

    def test_interrupted_archive_copy_leaves_no_export(self):
        path = self.folder / 'interrupted.drt'
        with patch('premieresolve.writers.resolve.shutil.copyfileobj', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                write_resolve_project(self.project, path, allow_lossy=True)
        self.assertFalse(path.exists())

    def test_refuses_unsafe_exports_and_overwrite(self):
        path = self.folder / 'edit.drt'
        self.assertFalse(write_resolve_project(self.project, path).succeeded)
        sequence = replace(self.project.sequences[0], zero_point=Time(Fraction(1, 48)))
        with self.assertRaisesRegex(ValueError, 'whole-frame'):
            write_resolve_project(replace(self.project, sequences=(sequence,)), path, allow_lossy=True)
        self.assertFalse(path.exists())
        path.write_bytes(b'original')
        with self.assertRaises(FileExistsError):
            write_resolve_project(self.project, path, allow_lossy=True)
        self.assertEqual(path.read_bytes(), b'original')
