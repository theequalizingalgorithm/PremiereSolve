from contextlib import redirect_stdout
from dataclasses import replace
from fractions import Fraction
import gzip
import io
import struct
import zlib
from pathlib import Path
from queue import Queue
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from premieresolve.cli import main
from premieresolve.converters.resolve_audio import level_measurements, map_clip_levels
from premieresolve.desktop import PremiereSolveWindow
from premieresolve.model import (Clip, ClipKind, Effect, EffectParameter, Keyframe, Marker, MulticamAngle,
                                 MulticamSource, ProjectBin, Time, Transform, Transition)
from premieresolve.readers.premiere import read_premiere_project, TICKS_PER_SECOND
from premieresolve.readers.resolve import read_resolve_project
from premieresolve.readers.resolve_audio import read_audio_selector_words, read_keyed_dictionary
from premieresolve.readers.resolve_markers import _fields
from premieresolve.writers.fcp7 import write_fcp7_xml
from premieresolve.writers.resolve import write_resolve_project
from premieresolve.writers.lumetri import add_lumetri
from premieresolve.writers.premiere import _Builder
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
        limiter = Effect('Limiter', 'e0b23f05-f1a7-4ef7-9b50-7ec3e3002058')
        project = replace(self.project, sequences=(replace(sequence, master_audio_effects=(limiter,)),))
        path = self.folder / 'blocked.drt'
        with self.assertRaisesRegex(ValueError, 'Limiter not mapped .*master'):
            write_resolve_project(project, path, allow_lossy=True)
        self.assertFalse(path.exists())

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
            folder = ET.fromstring(archive.read('MediaPool/Master/MpFolder.xml').replace(b'ListMgt::', b'ListMgt__'))
            timeline = folder.find('MediaVec/Element/Sm2MpTimelineClip')
            self.assertEqual(folder.find('MediaVec/Element/*'), timeline)
            sequence = timeline.find('TimelineSharedHandle/Sm2Timeline/Sequence/Sm2Sequence')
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

    def test_marker_text_and_duration(self):
        try:
            import zstandard
        except ImportError:
            try:
                from compression import zstd
            except ImportError:
                self.skipTest('No Zstandard encoder installed')
        marker = Marker(Time(1), 'Review + café', 'Cyan', Time(Fraction(1, 2)), 'Note', custom_data='ref')
        edit = replace(self.project.sequences[0], markers=(marker, Marker(Time(0), 'Start')))
        path = self.folder / 'markers.drt'
        write_resolve_project(replace(self.project, sequences=(edit,)), path, allow_lossy=True)
        first, second = read_resolve_project(path).project.sequences[0].markers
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
        self.assertEqual(result.tracks[0].clips[0].selected_video_angle, angle.id)
        self.assertEqual(result.tracks[1].clips[0].selected_audio_lane, ('Audio 1', 0))
        self.assertFalse(result.tracks[1].clips[0].enabled)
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

    def test_adjustment_title_and_generator(self):
        edit = self.project.sequences[0]
        scale = EffectParameter('Scale', 100, (Keyframe(Time(0), 100), Keyframe(Time(1), 125)))
        motion = Transform(position=(EffectParameter('Position', '0.75:0.25'),), scale=(scale,))
        adjustment = Clip('layer', None, Time(0), Time(2), kind=ClipKind.ADJUSTMENT, transform=motion)
        title = Clip('title', None, Time(2), Time(3), kind=ClipKind.TITLE, title_text='Café + 🎬\r第二行', title_size=52)
        solid = Clip('black', None, Time(3), Time(4), kind=ClipKind.GENERATOR, instance_name='Black Video')
        layer = replace(edit.tracks[0], id='layer-track', index=1, clips=(adjustment, title, solid))
        project = replace(self.project, sequences=(replace(edit, tracks=(*edit.tracks, layer)),))
        path = self.folder / 'graphics.drt'
        write_resolve_project(project, path, allow_lossy=True)
        result = read_resolve_project(path).project.sequences[0]
        overlay, text, black = next(track.clips for track in result.tracks if track.index == 1)
        self.assertEqual(overlay.transform.position[0].value, 0.25)
        self.assertEqual(overlay.transform.scale[1].keyframes[-1].value, 1.25)
        self.assertEqual((text.title_text, text.title_size), (title.title_text, 52))
        self.assertEqual(black.kind, ClipKind.GENERATOR)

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
                self.assertEqual((item.findtext('Start'), item.findtext('Duration'), item.findtext('AlignmentType')),
                                 ('20', '8', '2'))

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
        ambiguous = replace(child, tracks=(camera(0), camera(1)))
        with self.assertRaisesRegex(ValueError, 'Missing multicam video angle'):
            write_resolve_project(replace(project, sequences=(root, ambiguous)), self.folder / 'ambiguous.drt', allow_lossy=True)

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
                video = root.find('.//Sm2TiVideoClip')
                audio = root.find('.//Sm2TiAudioClip')
                self.assertEqual(video.findtext('MediaRef'), audio.findtext('MediaRef'))
                self.assertEqual(read_audio_selector_words(audio.findtext('VirtualAudioTrackBA')), (0x4002,))
                for item, peer in ((video, audio), (audio, video)):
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
                extras = next(item for item in result.bins if item.name == '../Extras')
                self.assertEqual(len(extras.asset_ids), 1)
                self.assertEqual(extras.parent_id, next(item.id for item in result.bins if item.name == 'Shoot'))

    def test_desktop_mixed_results_and_private_feedback(self):
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = Queue()
        edit = self.project.sequences[0]
        other = replace(edit, id='other', frame_rate=Fraction(25), tracks=())
        project = replace(self.project, sequences=(edit, other))
        with patch('premieresolve.desktop._read_source_project', return_value=(project, ('private note',))):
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
