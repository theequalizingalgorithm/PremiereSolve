import gzip
import json
from fractions import Fraction
from pathlib import Path
import tempfile
import unittest

from premieresolve.readers.premiere import read_premiere_project
from premieresolve.validation import validate_project


def _minimal_project_xml() -> bytes:
    ticks_per_frame = 8_475_667_200
    duration = ticks_per_frame * 150
    return f"""<PremiereData Version="3">
      <Project ObjectRef="1"/>
      <Project ObjectID="1" ObjectUID="project-uid">
        <RootProjectItem ObjectURef="root-bin"/>
      </Project>
      <RootProjectItem ObjectUID="root-bin">
        <ProjectItem><Name>Root Bin</Name></ProjectItem>
        <ProjectItemContainer><Items><Item ObjectURef="asset-item"/></Items></ProjectItemContainer>
      </RootProjectItem>
      <ClipProjectItem ObjectUID="asset-item">
        <ProjectItem><Name>Camera A.mov</Name></ProjectItem>
        <MasterClip ObjectURef="master-clip"/>
      </ClipProjectItem>
      <MasterClip ObjectUID="master-clip">
        <Clips><Clip ObjectRef="source-clip"/></Clips>
      </MasterClip>
      <VideoClip ObjectID="source-clip">
        <Clip>
          <Source ObjectRef="video-source"/>
          <InPoint>0</InPoint><OutPoint>{duration}</OutPoint>
        </Clip>
      </VideoClip>
      <VideoMediaSource ObjectID="video-source">
        <MediaSource><Media ObjectURef="media-uid"/></MediaSource>
      </VideoMediaSource>
      <Media ObjectUID="media-uid">
        <FilePath>C:\\Media\\Camera A.mov</FilePath>
        <VideoStream ObjectRef="video-stream"/>
        <AudioStream ObjectRef="audio-stream"/>
      </Media>
      <VideoStream ObjectID="video-stream">
        <FrameRate>{ticks_per_frame}</FrameRate>
      </VideoStream>
      <AudioStream ObjectID="audio-stream">
        <FrameRate>5292000</FrameRate>
        <AudioChannelLayout>[{{"channellabel":0}},{{"channellabel":1}}]</AudioChannelLayout>
      </AudioStream>
      <Sequence ObjectUID="sequence-uid">
        <Name>Interview</Name>
        <MarkerOwner><Markers ObjectRef="sequence-markers"/></MarkerOwner>
        <TrackGroups><TrackGroup>
          <Second ObjectRef="video-group"/>
        </TrackGroup></TrackGroups>
      </Sequence>
      <VideoTrackGroup ObjectID="video-group">
        <TrackGroup>
          <Tracks><Track Index="0" ObjectURef="video-track"/></Tracks>
          <FrameRate>{ticks_per_frame}</FrameRate>
        </TrackGroup>
        <FrameRect>0,0,1920,1080</FrameRect>
      </VideoTrackGroup>
      <VideoClipTrack ObjectUID="video-track">
        <ClipTrack><ClipItems><TrackItems><TrackItem ObjectRef="timeline-item"/></TrackItems></ClipItems></ClipTrack>
      </VideoClipTrack>
      <VideoClipTrackItem ObjectID="timeline-item">
        <ClipTrackItem>
          <TrackItem><Start>0</Start><End>{duration}</End></TrackItem>
          <SubClip ObjectRef="subclip"/>
        </ClipTrackItem>
      </VideoClipTrackItem>
      <SubClip ObjectID="subclip">
        <Clip ObjectRef="source-clip"/>
        <Name>Camera A.mov</Name>
      </SubClip>
      <Markers ObjectID="sequence-markers">
        <Markers><Marker><Second ObjectRef="sequence-marker"/></Marker></Markers>
      </Markers>
      <Marker ObjectID="sequence-marker">
        <DVAMarker>{{"DVAMarker":{{"mName":"Scene","mStartTime":{{"ticks":{ticks_per_frame}}},"mDuration":{{"ticks":{ticks_per_frame}}},"mComment":"Slate","mType":"Comment","mLocation":"https://example.com","mTarget":"frame"}}}}</DVAMarker>
      </Marker>
    </PremiereData>""".encode()


def _multicam_project_xml() -> bytes:
    xml = _minimal_project_xml().decode()
    xml = xml.replace(
        '<MasterClip ObjectUID="master-clip">',
        '<MasterClip ObjectUID="master-clip">'
        '<Node><Properties><Source.Monitor.Multicam.Enabled>true'
        '</Source.Monitor.Multicam.Enabled></Properties></Node>',
    )
    xml = xml.replace(
        '<Clips><Clip ObjectRef="source-clip"/></Clips>',
        '<Clips><Clip ObjectRef="multicam-master-video"/></Clips>',
    )
    xml = xml.replace(
        '<SubClip ObjectID="subclip">',
        '<SubClip ObjectID="subclip"><MasterClip ObjectURef="master-clip"/>',
    )
    ticks_per_frame = 8_475_667_200
    duration = ticks_per_frame * 150
    xml = xml.replace(
        "</PremiereData>",
        f"""
      <VideoClip ObjectID="multicam-master-video">
        <Clip><Source ObjectRef="multicam-sequence-source"/></Clip>
      </VideoClip>
      <VideoSequenceSource ObjectID="multicam-sequence-source">
        <SequenceSource><Sequence ObjectURef="angle-sequence"/></SequenceSource>
      </VideoSequenceSource>
      <Sequence ObjectUID="angle-sequence">
        <Name>Camera angles</Name>
        <TrackGroups><TrackGroup><Second ObjectRef="angle-video-group"/></TrackGroup></TrackGroups>
      </Sequence>
      <VideoTrackGroup ObjectID="angle-video-group">
        <TrackGroup>
          <Tracks><Track Index="0" ObjectURef="angle-track"/></Tracks>
          <FrameRate>{ticks_per_frame}</FrameRate>
        </TrackGroup>
        <FrameRect>0,0,1920,1080</FrameRect>
      </VideoTrackGroup>
      <VideoClipTrack ObjectUID="angle-track">
        <ClipTrack><ClipItems><TrackItems><TrackItem ObjectRef="angle-item"/></TrackItems></ClipItems></ClipTrack>
      </VideoClipTrack>
      <VideoClipTrackItem ObjectID="angle-item">
        <ClipTrackItem>
          <TrackItem><End>{duration}</End></TrackItem>
          <SubClip ObjectRef="angle-subclip"/>
        </ClipTrackItem>
      </VideoClipTrackItem>
      <SubClip ObjectID="angle-subclip"><Clip ObjectRef="source-clip"/></SubClip>
      </PremiereData>""",
    )
    return xml.encode()


def _keyframed_project_xml() -> bytes:
    xml = _minimal_project_xml().decode()
    xml = xml.replace(
        '<SubClip ObjectRef="subclip"/>',
        '<SubClip ObjectRef="subclip"/>'
        '<ComponentOwner><Components ObjectRef="effect-chain"/></ComponentOwner>',
    )
    xml = xml.replace(
        "</PremiereData>",
        """
      <ComponentChain ObjectID="effect-chain">
        <ComponentChain><Components><Component ObjectRef="motion-component"/></Components></ComponentChain>
      </ComponentChain>
      <VideoFilterComponent ObjectID="motion-component">
        <Component>
          <DisplayName>Motion</DisplayName>
          <Params><Param ObjectRef="scale-param"/></Params>
        </Component>
        <MatchName>AE.ADBE Motion</MatchName>
      </VideoFilterComponent>
      <VideoComponentParam ObjectID="scale-param">
        <Name>Scale</Name><IsTimeVarying>true</IsTimeVarying>
        <StartKeyframe>-91445760000000000,100.,0,0,0,0,0,0</StartKeyframe>
        <Keyframes>8475667200,75.,4,0,50,0.16666666666666666,0,0.33333333333333331;</Keyframes>
      </VideoComponentParam>
      </PremiereData>""",
    )
    return xml.encode()


def _linked_project_xml() -> bytes:
    xml = _minimal_project_xml().decode()
    xml = xml.replace(
        "<Name>Interview</Name>",
        "<Name>Interview</Name>"
        '<PersistentGroupContainer><LinkContainer><Links>'
        '<Link ObjectRef="sync-link"/>'
        "</Links></LinkContainer></PersistentGroupContainer>",
    )
    xml = xml.replace(
        '<TrackItem ObjectRef="timeline-item"/>',
        '<TrackItem ObjectRef="timeline-item"/>'
        '<TrackItem ObjectRef="linked-item"/>',
    )
    ticks_per_frame = 8_475_667_200
    duration = ticks_per_frame * 150
    xml = xml.replace(
        "</PremiereData>",
        f"""
      <VideoClipTrackItem ObjectID="linked-item">
        <ClipTrackItem>
          <TrackItem><Start>{ticks_per_frame}</Start><End>{duration + ticks_per_frame}</End></TrackItem>
          <SubClip ObjectRef="subclip"/>
        </ClipTrackItem>
      </VideoClipTrackItem>
      <Link ObjectID="sync-link">
        <TrackItemGroup><TrackItems>
          <TrackItem ObjectRef="timeline-item"/>
          <TrackItem ObjectRef="linked-item"/>
        </TrackItems></TrackItemGroup>
      </Link>
      </PremiereData>""",
    )
    return xml.encode()


def _audio_bus_project_xml() -> bytes:
    xml = _minimal_project_xml().decode()
    xml = xml.replace(
        '<Second ObjectRef="video-group"/>',
        '<Second ObjectRef="video-group"/></TrackGroup>'
        '<TrackGroup><Second ObjectRef="audio-group"/>',
    )
    xml = xml.replace(
        "</PremiereData>",
        """
      <AudioTrackGroup ObjectID="audio-group">
        <TrackGroup>
          <Tracks><Track Index="0" ObjectURef="audio-track"/></Tracks>
          <FrameRate>5292000</FrameRate>
        </TrackGroup>
        <MasterTrack ObjectRef="audio-master"/>
      </AudioTrackGroup>
      <AudioClipTrack ObjectUID="audio-track">
        <ClipTrack><ClipItems><TrackItems/></ClipItems></ClipTrack>
        <AudioTrack><Panner ObjectRef="master-panner"/></AudioTrack>
      </AudioClipTrack>
      <AudioMixTrack ObjectID="audio-master">
        <AudioTrack><Panner ObjectRef="master-panner"/></AudioTrack>
      </AudioMixTrack>
      <StereoToStereoPanProcessor ObjectID="master-panner">
        <PanProcessor><AudioComponent>
          <AudioChannelLayout>[{"channellabel":100},{"channellabel":101}]</AudioChannelLayout>
        </AudioComponent></PanProcessor>
      </StereoToStereoPanProcessor>
      </PremiereData>""",
    )
    return xml.encode()


class PremiereReaderTests(unittest.TestCase):
    def test_unplaced_source_owns_proxy_not_a_second_camera(self):
        xml = _minimal_project_xml().replace(b"</PremiereData>", b"""
          <VideoMediaSource ObjectID="unused"><MediaSource><Content><ProxyMedia ObjectURef="proxy"/></Content>
          <Media ObjectURef="master"/></MediaSource></VideoMediaSource>
          <Media ObjectUID="master"><FilePath>///camera/A+B.mov</FilePath>
          <MediaFileHistory0>/old/Original+take.mov</MediaFileHistory0></Media>
          <Media ObjectUID="proxy"><FilePath>/proxy/A+B.mp4</FilePath><IsProxy>true</IsProxy></Media>
          <AudioMediaSource ObjectID="sound"><MediaSource><Content><AudioProxies>
          <AudioProxyItem ObjectRef="mapping"/></AudioProxies></Content>
          <Media ObjectURef="master"/></MediaSource></AudioMediaSource>
          <AudioProxy ObjectID="mapping"><ProxyMedia ObjectURef="sound-proxy"/>
          <OriginalSecondaryIndex>1</OriginalSecondaryIndex><ProxyStreamIndex>0</ProxyStreamIndex></AudioProxy>
          <Media ObjectUID="sound-proxy"><FilePath>/proxy/A+B.wav</FilePath><IsProxy>true</IsProxy></Media>
          <PreviewMediaSerializer ObjectID="render"><Media ObjectURef="cache"/></PreviewMediaSerializer>
          <Media ObjectUID="cache"><FilePath>/cache/render.mov</FilePath></Media>
          </PremiereData>""")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.prproj"
            path.write_bytes(gzip.compress(xml))
            assets = read_premiere_project(path).project.assets
        self.assertEqual([asset.id for asset in assets], ["media-uid", "master"])
        self.assertEqual(assets[1].path, "/camera/A+B.mov")
        self.assertEqual(assets[1].previous_filenames, ('Original+take.mov',))
        proxy, audio = assets[1].proxies
        self.assertEqual((proxy.id, proxy.path), ("proxy", "/proxy/A+B.mp4"))
        self.assertEqual((audio.id, audio.original_secondary_index, audio.proxy_stream_index), ("sound-proxy", 1, 0))

    def test_reads_source_clocks_and_transition_geometry(self):
        xml = _minimal_project_xml().replace(b"<FilePath>", b"""
          <Start>0</Start><UseAlternateStart>true</UseAlternateStart>
          <AlternateStart>127008000000</AlternateStart><Title>Original.mov</Title><FilePath>""")
        xml = xml.replace(b"</VideoStream>", b"<Duration>16951334400</Duration></VideoStream>")
        xml = xml.replace(b"</AudioStream>", b"<Duration>254016000000</Duration></AudioStream>")
        xml = xml.replace(b"<ClipTrack>", b"""<ClipTrack><Track><IsMuted>true</IsMuted>
          <Node><Properties><MZ.TrackName>Camera</MZ.TrackName></Properties></Node></Track>
          <TransitionItems><TrackItems><TrackItem ObjectRef="fade"/></TrackItems></TransitionItems>""")
        xml = xml.replace(b"</PremiereData>", b"""<VideoTransitionTrackItem ObjectID="fade">
          <TransitionTrackItem><TrackItem><Start>1</Start><End>8475667200</End></TrackItem>
          <MatchName>AE.AE_Impact_Dissolve</MatchName><DisplayName>Cross Dissolve</DisplayName>
          <Alignment>4237833600</Alignment></TransitionTrackItem></VideoTransitionTrackItem></PremiereData>""")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.prproj"
            path.write_bytes(gzip.compress(xml))
            project = read_premiere_project(path).project
        asset, = project.assets
        self.assertEqual((asset.start_time, asset.frame_count, asset.audio_frame_count), (Fraction(1, 2), 2, 48000))
        track, = project.sequences[0].tracks
        self.assertEqual((track.name, track.muted), ("Camera", True))
        self.assertEqual((asset.name, track.clips[0].instance_name), ("Original.mov", "Camera A.mov"))
        transition, = track.transitions
        self.assertEqual(transition.name, "Cross Dissolve")
        self.assertEqual(transition.record_start.seconds, Fraction(1, 254016000000))
        self.assertEqual(transition.alignment.in_rate(project.sequences[0].frame_rate), Fraction(1, 2))

    def test_audio_sequence_output_is_not_a_recording_channel(self):
        xml = _audio_bus_project_xml().replace(b"<TrackItems/>", b'<TrackItems><TrackItem ObjectRef="sound"/></TrackItems>')
        xml = xml.replace(b"</PremiereData>", b"""
          <Sequence ObjectUID="mix"><Name>Mix</Name><TrackGroups><TrackGroup>
          <Second ObjectRef="video-group"/></TrackGroup></TrackGroups></Sequence>
          <AudioClipTrackItem ObjectID="sound"><ClipTrackItem><TrackItem><End>254016000000</End></TrackItem>
          <SubClip ObjectRef="sub"/></ClipTrackItem></AudioClipTrackItem>
          <SubClip ObjectID="sub"><Clip ObjectRef="cut"/></SubClip>
          <AudioClip ObjectID="cut"><Clip><Source ObjectRef="mix-source"/></Clip><Gain>0.5</Gain>
          <SecondaryContents><SecondaryContentItem ObjectRef="selection"/></SecondaryContents></AudioClip>
          <AudioSequenceSource ObjectID="mix-source"><SequenceSource><Sequence ObjectURef="mix"/></SequenceSource></AudioSequenceSource>
          <SecondaryContent ObjectID="selection"><Content ObjectRef="mix-source"/><ChannelIndex>3</ChannelIndex></SecondaryContent>
          </PremiereData>""")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mix.prproj"
            path.write_bytes(gzip.compress(xml))
            project = read_premiere_project(path).project
        clip, = project.sequences[0].tracks[1].clips
        self.assertEqual(clip.sequence_output_channels, (3,))
        self.assertEqual(clip.selected_audio_channels, ())
        self.assertAlmostEqual(clip.audio_gain_db, -6.020599913)

    def test_reads_media_bins_sequence_and_clip_timing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.prproj"
            with gzip.open(path, "wb") as stream:
                stream.write(_minimal_project_xml())

            result = read_premiere_project(path)

        project = result.project
        sequence = project.sequences[0]
        clip = sequence.tracks[0].clips[0]
        self.assertEqual(project.id, "project-uid")
        self.assertEqual(sequence.name, "Interview")
        self.assertEqual(sequence.frame_rate.numerator, 30_000)
        self.assertEqual(sequence.frame_rate.denominator, 1_001)
        self.assertIsNone(sequence.zero_point)
        self.assertEqual((sequence.width, sequence.height), (1920, 1080))
        self.assertEqual(clip.record_end.seconds, Fraction(1001, 200))
        self.assertEqual(clip.source_out.seconds, Fraction(1001, 200))
        self.assertEqual(project.assets[0].video_frame_rate, sequence.frame_rate)
        self.assertEqual(project.assets[0].path, r"C:\Media\Camera A.mov")
        self.assertEqual(project.assets[0].audio_sample_rate, 48_000)
        self.assertEqual(
            [channel.name for channel in project.assets[0].audio_channels],
            ["0", "1"],
        )
        self.assertEqual(sequence.markers[0].name, "Scene")
        self.assertEqual(sequence.markers[0].comment, "Slate")
        self.assertEqual(sequence.markers[0].native_type, "Comment")
        self.assertEqual(sequence.markers[0].location, "https://example.com")
        self.assertEqual(project.bins[0].asset_ids, ("media-uid",))
        self.assertTrue(validate_project(project).is_valid)
        self.assertEqual(result.warnings, ())

    def test_reads_exact_sequence_timecode_zero_point(self) -> None:
        xml = _minimal_project_xml().replace(
            b"<Name>Interview</Name>",
            b"<Name>Interview</Name><Node><Properties>"
            b"<MZ.ZeroPoint>8475667200</MZ.ZeroPoint>"
            b"</Properties></Node>",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "timecode.prproj"
            with gzip.open(path, "wb") as stream:
                stream.write(xml)

            result = read_premiere_project(path)

        zero_point = result.project.sequences[0].zero_point
        self.assertIsNotNone(zero_point)
        assert zero_point is not None
        self.assertEqual(zero_point.seconds, Fraction(1001, 30_000))

    def test_smart_bin_resolves_query_and_merged_sequence_is_not_editorial(self):
        xml = _minimal_project_xml().replace(b'</Items>', b'<Item ObjectURef="smart"/></Items>')
        xml = xml.replace(b'<Name>Interview</Name>', b'''<Node><Properties>
            <BE.Sequence.IsMergedClip>true</BE.Sequence.IsMergedClip></Properties></Node>''')
        xml = xml.replace(b'</PremiereData>', b'''<SmartBinProjectItem ObjectUID="smart"><BinProjectItem>
            <ProjectItem><Name>Camera search</Name></ProjectItem></BinProjectItem><QueryDefinition ObjectRef="rule"/>
            </SmartBinProjectItem><QueryDefinition ObjectID="rule"><Operator>0</Operator><Operand>Camera</Operand>
            <IsEnabled>true</IsEnabled></QueryDefinition></PremiereData>''')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'search.prproj'
            path.write_bytes(gzip.compress(xml))
            project = read_premiere_project(path).project
        self.assertFalse(project.sequences[0].is_editorial)
        self.assertTrue(project.sequences[0].is_merged)
        smart = next(item for item in project.bins if item.id == 'smart')
        self.assertEqual(smart.name, 'Camera search')
        self.assertIn('<Operand>Camera</Operand>', smart.search_rule_xml)

    def test_source_and_sequence_display_flags_are_independent(self):
        xml = _minimal_project_xml().replace(b'<Name>Interview</Name>', b'''<Node><Properties>
            <MZ.Sequence.VideoTimeDisplayFormat>102</MZ.Sequence.VideoTimeDisplayFormat>
            <MZ.ZeroPoint>15256200960000</MZ.ZeroPoint></Properties></Node>''')
        xml = xml.replace(b'<ClipTrack>', b'''<ClipTrack><Track><IsLocked>true</IsLocked>
            <IsSyncLocked>false</IsSyncLocked><Node><Properties><MZ.TrackTargeted>0</MZ.TrackTargeted>
            </Properties></Node></Track>''')
        xml = xml.replace(b'</MasterClip>', b'''<LoggingInfo ObjectRef="logging"/></MasterClip>
            <ClipLoggingInfo ObjectID="logging"><TimecodeFormat>103</TimecodeFormat></ClipLoggingInfo>''')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'display.prproj'
            path.write_bytes(gzip.compress(xml))
            project = read_premiere_project(path).project
        sequence, = project.sequences
        track, = sequence.tracks
        self.assertEqual((track.locked, track.sync_locked, track.targeted), (True, False, False))
        self.assertEqual(sequence.start_timecode, '00:01:00;02')
        self.assertEqual(project.assets[0].timecode_format, 103)
        self.assertEqual(json.loads(sequence.markers[0].custom_data)['DVAMarker']['mTarget'], 'frame')

    def test_identifies_multicam_master_and_angle_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "multicam.prproj"
            with gzip.open(path, "wb") as stream:
                stream.write(_multicam_project_xml())

            result = read_premiere_project(path)

        project = result.project
        main_clip = project.sequences[0].tracks[0].clips[0]
        self.assertEqual(main_clip.kind.value, "multicam")
        self.assertEqual(main_clip.multicam_source_id, "master-clip")
        angle_sequence = next(sequence for sequence in project.sequences if sequence.is_multicam)
        self.assertEqual(angle_sequence.id, "angle-sequence")
        source = project.multicam_sources[0]
        self.assertEqual(source.id, "master-clip")
        self.assertEqual(len(source.angles), 1)
        self.assertEqual(source.angles[0].video_asset_id, "media-uid")
        self.assertTrue(validate_project(project).is_valid)
        self.assertEqual(main_clip.multicam_mode, 'inherited')

    def test_plain_sequence_placement_is_a_compound_regardless_of_name(self) -> None:
        xml = _multicam_project_xml().decode().replace('Camera angles', 'Interview')
        xml = xml.replace('<Source.Monitor.Multicam.Enabled>true', '<Source.Monitor.Multicam.Enabled>false')
        xml = xml.replace('<Clip ObjectRef="source-clip"/>\n        <Name>Camera A.mov</Name>',
                          '<Clip ObjectRef="multicam-master-video"/>\n        <Name>Camera A.mov</Name>')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'nest.prproj'
            path.write_bytes(gzip.compress(xml.encode()))
            project = read_premiere_project(path).project
        parent, = [item for item in project.sequences if item.is_editorial]
        child, = [item for item in project.sequences if item.is_compound]
        self.assertEqual(parent.name, child.name)
        self.assertEqual(parent.tracks[0].clips[0].nested_sequence_id, child.id)
        self.assertFalse(project.multicam_sources)

    def test_disabled_placement_overrides_multicam_master_and_stored_angle(self) -> None:
        xml = _multicam_project_xml().decode().replace(
            '<Clip ObjectRef="source-clip"/>\n        <Name>Camera A.mov</Name>',
            '<Clip ObjectRef="disabled-video"/>\n        <Name>Camera A.mov</Name>',
        ).replace('</PremiereData>',
                  '<VideoClip ObjectID="disabled-video"><Clip>'
                  '<Source ObjectRef="multicam-sequence-source"/>'
                  '<IsMulticam>false</IsMulticam><SelectedTrackIndex>0</SelectedTrackIndex>'
                  '</Clip></VideoClip></PremiereData>')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'disabled.prproj'
            path.write_bytes(gzip.compress(xml.encode()))
            project = read_premiere_project(path).project
        source, = project.multicam_sources
        parent, = [sequence for sequence in project.sequences if sequence.is_editorial]
        placement = parent.tracks[0].clips[0]
        self.assertEqual(placement.nested_sequence_id, source.sequence_id)
        self.assertIsNone(placement.multicam_source_id)
        self.assertIsNone(placement.selected_video_angle)
        self.assertEqual((placement.multicam_mode, placement.source_angle_index), ('disabled', '0'))

    def test_reads_clip_flagged_multicam_and_selected_track(self) -> None:
        xml = _multicam_project_xml().decode()
        xml = xml.replace(
            '<Node><Properties><Source.Monitor.Multicam.Enabled>true'
            '</Source.Monitor.Multicam.Enabled></Properties></Node>', ''
        )
        xml = xml.replace(
            '<SubClip ObjectID="subclip"><MasterClip ObjectURef="master-clip"/>\n'
            '        <Clip ObjectRef="source-clip"/>',
            '<SubClip ObjectID="subclip"><MasterClip ObjectURef="master-clip"/>\n'
            '        <Clip ObjectRef="multicam-timeline-video"/>',
        )
        xml = xml.replace(
            '</PremiereData>',
            '<VideoClip ObjectID="multicam-timeline-video"><Clip>'
            '<Source ObjectRef="multicam-sequence-source"/>'
            '<IsMulticam>true</IsMulticam><SelectedTrackIndex>0</SelectedTrackIndex>'
            '</Clip></VideoClip></PremiereData>',
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip-multicam.prproj"
            with gzip.open(path, "wb") as stream:
                stream.write(xml.encode())
            result = read_premiere_project(path)
        clip = result.project.sequences[0].tracks[0].clips[0]
        self.assertEqual(clip.kind.value, "multicam")
        self.assertEqual(clip.selected_video_angle, "master-clip:angle:0")
        self.assertEqual(clip.multicam_mode, 'explicit')
        self.assertEqual(result.project.multicam_sources[0].sequence_id, "angle-sequence")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'bad-index.prproj'
            for value in ('17', '-1', 'invalid', ''):
                changed = xml.replace('<SelectedTrackIndex>0', f'<SelectedTrackIndex>{value}')
                path.write_bytes(gzip.compress(changed.encode()))
                invalid = read_premiere_project(path).project.sequences[0].tracks[0].clips[0]
                self.assertEqual(invalid.source_angle_index, value)
                self.assertIsNone(invalid.selected_video_angle)
                self.assertTrue(invalid.angle_selection_error)
        self.assertTrue(validate_project(result.project).is_valid)

    def test_reads_transform_keyframe_time_and_value_without_claiming_tangent_fidelity(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "keyframes.prproj"
            with gzip.open(path, "wb") as stream:
                stream.write(_keyframed_project_xml())

            result = read_premiere_project(path)

        clip = result.project.sequences[0].tracks[0].clips[0]
        self.assertIsNotNone(clip.transform)
        assert clip.transform is not None
        scale = clip.transform.scale[0]
        self.assertEqual(scale.value, 100.0)
        self.assertEqual(len(scale.keyframes), 1)
        self.assertEqual(scale.keyframes[0].time.seconds, Fraction(1, 30_000) * 1001)
        self.assertEqual(scale.keyframes[0].value, 75.0)
        self.assertTrue(any("temporal handles" in warning for warning in result.warnings))

    def test_localized_motion_uses_id_without_changing_source_inventory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'localized.prproj'
            xml = _keyframed_project_xml().replace(b'<Name>Scale</Name>',
                                                  b'<Name>Skalierung</Name><ParameterID>2</ParameterID>')
            path.write_bytes(gzip.compress(xml))
            clip = read_premiere_project(path).project.sequences[0].tracks[0].clips[0]
        self.assertEqual(clip.effects[0].parameters[0].name, 'Skalierung')
        self.assertEqual(clip.transform.scale[0].name, 'Scale')
        self.assertEqual(clip.transform.scale[0].keyframes[0].value, 75)

    def test_reads_linked_track_item_members_and_relative_offsets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "linked.prproj"
            with gzip.open(path, "wb") as stream:
                stream.write(_linked_project_xml())

            result = read_premiere_project(path)

        sync = result.project.sync_groups[0]
        self.assertEqual(sync.id, "sync-link")
        self.assertEqual(sync.member_ids, ("timeline-item", "linked-item"))
        self.assertEqual(
            dict(sync.offsets)["linked-item"],
            Fraction(1001, 30_000),
        )
        self.assertTrue(any("other sync mechanisms" in warning for warning in result.warnings))

    def test_missing_or_duplicate_link_member_does_not_create_a_partial_pair(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'broken-link.prproj'
            for member in ('missing', 'timeline-item'):
                xml = _linked_project_xml().replace(b'</TrackItems></TrackItemGroup>',
                    f'<TrackItem ObjectRef="{member}"/></TrackItems></TrackItemGroup>'.encode())
                path.write_bytes(gzip.compress(xml))
                if member == 'missing':
                    with self.assertRaisesRegex(ValueError, 'dangling ObjectRef'):
                        read_premiere_project(path)
                    continue
                result = read_premiere_project(path)
                self.assertFalse(result.project.sync_groups)
                self.assertTrue(any('incomplete or duplicate linked selection' in note for note in result.warnings))

    def test_reads_audio_master_bus_layout_and_sample_rate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "audio-bus.prproj"
            with gzip.open(path, "wb") as stream:
                stream.write(_audio_bus_project_xml())

            result = read_premiere_project(path)

        audio_track = next(
            track
            for track in result.project.sequences[0].tracks
            if track.kind == "audio"
        )
        bus = result.project.audio_buses[0]
        self.assertEqual(audio_track.output_bus_id, "audio-master")
        self.assertEqual(bus.channel_layout, ("100", "101"))
        self.assertEqual(bus.sample_rate_hz, 48_000)
        self.assertTrue(validate_project(result.project).is_valid)

    def test_fails_explicitly_on_dangling_native_object_reference(self) -> None:
        xml = _minimal_project_xml().replace(
            b'ObjectRef="video-group"', b'ObjectRef="missing-group"'
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.prproj"
            with gzip.open(path, "wb") as stream:
                stream.write(xml)

            with self.assertRaisesRegex(ValueError, "dangling ObjectRef"):
                read_premiere_project(path)


if __name__ == "__main__":
    unittest.main()
