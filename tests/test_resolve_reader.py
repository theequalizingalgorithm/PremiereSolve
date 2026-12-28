from pathlib import Path
import ctypes.util
from fractions import Fraction
import struct
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

from premieresolve.converters.relink import relink_missing_media
from premieresolve.model import Clip, ClipKind, MediaAsset, Time
from premieresolve.readers.resolve import _read_audio_routes
from premieresolve.readers.resolve_audio import read_custom_audio_groups
from premieresolve.readers.resolve import _linear_audio_trim, _read_rich_title, _with_audio_levels, read_resolve_project
from premieresolve.readers.resolve_markers import read_timeline_markers
from premieresolve.validation import validate_project
from premieresolve.writers.fcp7 import write_fcp7_xml


_PROJECT = b"""<Root>
<Sm2MpTimelineClip><Name>Interview</Name><TimelineSharedHandle>
<Sm2Timeline DbId="timeline"/></TimelineSharedHandle></Sm2MpTimelineClip>
<Sm2Sequence DbId="sequence"><Parent>timeline</Parent>
<FrameRate>00000000000038400000000000000000</FrameRate>
<Resolution>00000000000007800000000000000438</Resolution></Sm2Sequence>
</Root>"""
_TIMELINE = b"""<Sm2SequenceContainer><VideoTrackVec><Element>
<Sm2TiTrack DbId="track"><Type>0</Type><Flags>0</Flags><Sequence>sequence</Sequence>
<Items><Element><Sm2TiVideoClip DbId="clip">
<Name>camera.mov</Name><Start>25</Start><Duration>50</Duration>
<MediaRef>media</MediaRef><MediaFilePath>/media/camera.mov</MediaFilePath>
<MediaFrameRate>00000000000038400000000000000000</MediaFrameRate>
</Sm2TiVideoClip></Element></Items></Sm2TiTrack>
</Element></VideoTrackVec></Sm2SequenceContainer>"""


def _varint(value: int) -> bytes:
    data = bytearray()
    while value >= 128:
        data.append((value & 127) | 128)
        value >>= 7
    data.append(value)
    return bytes(data)


def _bytes_field(number: int, value: bytes) -> bytes:
    return _varint((number << 3) | 2) + _varint(len(value)) + value


def _dictionary_fixture(values: dict[str, int | str | bytes]) -> bytes:
    output = struct.pack(">II", 1, len(values))
    for key, value in values.items():
        encoded_key = key.encode("utf-16-be")
        output += struct.pack(">I", len(encoded_key)) + encoded_key
        if isinstance(value, bytes):
            output += struct.pack(">IBI", 12, 0, len(value)) + value
        elif isinstance(value, str):
            encoded = value.encode("utf-16-be")
            output += struct.pack(">IBI", 10, 0, len(encoded)) + encoded
        else:
            output += struct.pack(">IBq", 4, 0, value)
    return output


def _custom_audio_fixture() -> str:
    linked = _dictionary_fixture({"SampleOffset": -125, "MediaRef": "audio-info"})
    unknown = _dictionary_fixture({"SampleOffset": 42, "MediaRef": "missing-info"})
    groups = _dictionary_fixture({
        "1": _dictionary_fixture({"Origin": 1, "ChannelVecBA": _dictionary_fixture({"0": linked})}),
        "2": _dictionary_fixture({"Origin": 1, "ChannelVecBA": _dictionary_fixture({"0": unknown})}),
    })
    payload = _bytes_field(1, _bytes_field(1, _bytes_field(5, groups)))
    return (struct.pack(">II", 2, len(payload) + 1) + b"\x80" + payload).hex()


def _audio_path_fixture(directory: str, filename: str) -> str:
    payload = _bytes_field(1, directory.encode()) + _bytes_field(2, filename.encode())
    return (struct.pack(">II", 2, len(payload) + 1) + b"\x80" + payload).hex()


def _marker_fixture() -> tuple[str, bytes]:
    body = (
        b"\x08\x20" + _bytes_field(3, b"Slate")
        + _bytes_field(3, b"2") + _bytes_field(3, b"Action")
        + _bytes_field(6, b"custom")
    )
    inner = _bytes_field(1, body)
    wrapped = struct.pack(">II", 2, len(inner)) + inner
    position = _bytes_field(1, b"\x08" + _varint(24))
    payload = _bytes_field(2, _bytes_field(2, position + _bytes_field(2, wrapped)))
    frame = b"\x28\xb5\x2f\xfd" + bytes((0x20, len(payload)))
    frame += ((len(payload) << 3) | 1).to_bytes(3, "little") + payload
    value = struct.pack(">II", 10001, len(frame) + 1) + b"\x81" + frame
    key = "BlobData".encode("utf-16-be")
    blob = struct.pack(">III", 1, 1, len(key)) + key
    blob += struct.pack(">IBI", 12, 0, len(value)) + value
    return blob.hex(), payload


class ResolveReaderTests(unittest.TestCase):
    def test_rich_title_reads_active_lines_not_template(self):
        def title_data(lines):
            payload = b"\x0b\xb1" + bytes(6) + b"\x38\x04\x00"
            for line in lines:
                encoded = line.encode("utf-16-le")
                payload += struct.pack("<II", len(encoded) + 14, len(encoded) + 4) + encoded + bytes(6)
            payload += struct.pack("<IIf", 75, 4, 45)
            return struct.pack("<I", len(payload) + 4) + payload

        clip = Clip("title", None, Time(0), Time(2), kind=ClipKind.TITLE)
        active = title_data(["Café", "第二行"])
        template = _bytes_field(4, _bytes_field(1, _bytes_field(8, title_data(["Basic Title"]))))
        for current in (active, active[:-1]):
            parameter = b"\x08\x0f" + _bytes_field(3, _bytes_field(1, _bytes_field(8, current))) + template
            position = b"\x08\x11" + _bytes_field(3, b"\x0a\x12\x3a\x10" + struct.pack(">dd", 0.25, 0.125))
            data = b"\x80" + _bytes_field(1, b"\x08\x30" + _bytes_field(9, parameter) + _bytes_field(9, position))
            item = ET.Element("Sm2TiGenerator")
            ET.SubElement(item, "EffectFiltersBA").text = (struct.pack(">II", 2, len(data)) + data).hex()
            if current == active:
                result = _read_rich_title(clip, item)
                self.assertEqual(result.title_text, "Café\r第二行")
                self.assertEqual(result.title_size, 45)
                self.assertEqual(result.title_center, (0.25, 0.875))
            else:
                with self.assertRaises(ValueError):
                    _read_rich_title(clip, item)

    def test_audio_level_filter_and_invalid_values(self):
        def parameter(identifier, value):
            encoded = b"\x0a\x09\x11" + struct.pack("<d", value)
            return _bytes_field(9, bytes((8, identifier)) + _bytes_field(3, encoded))

        clip = Clip("audio", "recording", Time(0), Time(2))
        for gain in (-15.0, float("nan")):
            block = b"\x08\x7c\x38\x00" + parameter(95, gain) + parameter(97, 3) + parameter(98, 4.5)
            data = b"\x80" + _bytes_field(1, block)
            item = ET.Element("Sm2TiAudioClip")
            ET.SubElement(item, "EffectFiltersBA").text = (struct.pack(">II", 2, len(data)) + data).hex()
            warnings = []
            result = _with_audio_levels(clip, item, Fraction(24), warnings)
            if warnings:
                self.assertNotEqual(gain, -15)
                self.assertEqual(result, clip)
            else:
                self.assertEqual(result.audio_gain_db, -15)
                self.assertEqual(result.fade_in.seconds, Fraction(1, 8))
                self.assertEqual(result.fade_out.seconds, Fraction(3, 16))

    def test_two_point_audio_time_map_preserves_trim_not_speed(self):
        item = ET.fromstring("<Sm2TiAudioClip><In>48</In><MediaTimemapBA/></Sm2TiAudioClip>")
        keys = b"\x80\x0a\x00\x0a\x12\x09" + struct.pack("<dBd", 8, 17, 10)
        for extra in (b"", b"\x0a\x00"):
            item.find("MediaTimemapBA").text = _dictionary_fixture({
                "DbType": "Sm2TimeMap", "XMax": 8, "LastValidYOffset": 10, "KeyframesBA": keys + extra,
            }).hex()
            result = _linear_audio_trim(item, Fraction(24), Fraction(24))
            self.assertEqual(result, None if extra else (Time(Fraction(5, 2)), Time(Fraction(7, 2))))

    def test_retains_folder_hierarchy_and_media_sequence_membership(self) -> None:
        project = (_PROJECT.replace(
            b"<Name>Interview</Name>", b"<Name>Interview</Name><MpFolder>child</MpFolder>"
        ).replace(
            b"</Root>",
            b'<Sm2MpFolder DbId="root"><Name>Master</Name></Sm2MpFolder>'
            b'<Sm2MpFolder DbId="child"><Name>Cameras</Name><MpFolder>root</MpFolder></Sm2MpFolder>'
            b'<Sm2MpVideoClip DbId="media"><Name>camera.mov</Name>'
            b'<MpFolder>child</MpFolder></Sm2MpVideoClip></Root>',
        ))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", _TIMELINE)
            result = read_resolve_project(path)
        root, child = result.project.bins
        self.assertEqual(root.bin_ids, ("child",))
        self.assertEqual(child.parent_id, "root")
        self.assertEqual(child.asset_ids, ("media",))
        self.assertEqual(child.sequence_ids, ("sequence",))
        self.assertTrue(validate_project(result.project).is_valid)
        self.assertFalse(any("folder membership" in w for w in result.warnings))

    def test_invalid_folder_parents_are_reported_and_do_not_create_cycles(self) -> None:
        from premieresolve.readers.resolve import _read_bins

        folders = {
            "a": ET.fromstring('<Sm2MpFolder><MpFolder>b</MpFolder></Sm2MpFolder>'),
            "b": ET.fromstring('<Sm2MpFolder><MpFolder>a</MpFolder></Sm2MpFolder>'),
            "c": ET.fromstring('<Sm2MpFolder><MpFolder>missing</MpFolder></Sm2MpFolder>'),
        }
        warnings: list[str] = []
        bins = _read_bins(folders, {}, [], {}, {}, warnings)
        parents = {item.id: item.parent_id for item in bins}
        self.assertIsNone(parents["a"])
        self.assertIsNone(parents["c"])
        self.assertEqual(parents["b"], "a")
        self.assertTrue(any("cyclic parent" in warning for warning in warnings))
        self.assertTrue(any("unknown parent" in warning for warning in warnings))

    def test_audio_pool_path_recovers_source_and_supplies_missing_timeline_path(self) -> None:
        audio = _audio_path_fixture("/shared/sound", "boom.wav")
        project = _PROJECT.replace(
            b"</Root>",
            f'<Sm2MpAudioClip DbId="media"><Name>boom.wav</Name>'
            f'<EmbeddedAudioVec><BtAudioInfo><Clip>{audio}</Clip></BtAudioInfo>'
            '</EmbeddedAudioVec></Sm2MpAudioClip></Root>'.encode(),
        )
        timeline = (_TIMELINE.replace(b"<Type>0</Type>", b"<Type>1</Type>")
                    .replace(b"Sm2TiVideoClip", b"Sm2TiAudioClip")
                    .replace(b"<MediaFilePath>/media/camera.mov</MediaFilePath>", b""))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", timeline)
            result = read_resolve_project(path)
        self.assertEqual(result.project.assets[0].path, "/shared/sound/boom.wav")
        self.assertEqual(result.project.sequences[0].tracks[0].clips[0].media_id, "media")
        self.assertTrue(any("audio-pool paths" in warning for warning in result.warnings))

    def test_video_pool_path_fallback_and_disabled_clip(self) -> None:
        blob = _audio_path_fixture("/shared/video", "camera.mov")
        project = _PROJECT.replace(b"</Root>", (
            f'<Sm2MpVideoClip DbId="media"><Name>camera.mov</Name><Video><BtVideoInfo>'
            f'<Clip>{blob}</Clip></BtVideoInfo></Video></Sm2MpVideoClip></Root>'
        ).encode())
        timeline = _TIMELINE.replace(b"<MediaFilePath>/media/camera.mov</MediaFilePath>", b"<Flags>2</Flags>")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", timeline)
            result = read_resolve_project(path)
        self.assertEqual(result.project.assets[0].path, "/shared/video/camera.mov")
        track = result.project.sequences[0].tracks[0]
        self.assertTrue(track.enabled)
        self.assertFalse(track.clips[0].enabled)

    def test_missing_path_retains_clip_and_media_identity_for_relink(self) -> None:
        from premieresolve.writers.premiere import write_premiere_project

        project = _PROJECT.replace(
            b"</Root>",
            b'<Sm2MpVideoClip DbId="media"><Name>camera.mov</Name></Sm2MpVideoClip></Root>',
        )
        timeline = _TIMELINE.replace(
            b"<MediaFilePath>/media/camera.mov</MediaFilePath>", b""
        )
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source = folder / "project.drp"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", timeline)
            result = read_resolve_project(source)
            self.assertIsNone(result.project.assets[0].path)
            self.assertEqual(result.project.sequences[0].tracks[0].clips[0].media_id, "media")
            self.assertTrue(any("requires relinking" in warning for warning in result.warnings))
            blocked = write_premiere_project(result.project, folder / "before.prproj")
            self.assertFalse(blocked.succeeded)
            before = write_premiere_project(result.project, folder / "before.prproj",
                                            allow_lossy=True)
            self.assertIn("media-path-not-located", {issue.code for issue in before.issues})
            media = folder / "camera.mov"
            media.touch()
            relinked, _ = relink_missing_media(result.project, folder)
            self.assertEqual(relinked.assets[0].path, str(media))
            report = write_premiere_project(relinked, folder / "after.prproj", allow_lossy=True)
            self.assertTrue(report.succeeded, report.issues)

    def test_invalid_or_conflicting_audio_pool_paths_are_not_guessed(self) -> None:
        from premieresolve.readers.resolve_audio import read_audio_pool_path

        self.assertEqual(
            read_audio_pool_path(_audio_path_fixture(r"C:\shared\sound", "boom.wav")),
            r"C:\shared\sound\boom.wav",
        )
        for directory, filename in (("relative", "boom.wav"), ("/shared", "../boom.wav")):
            with self.subTest(directory=directory, filename=filename):
                with self.assertRaises(ValueError):
                    read_audio_pool_path(_audio_path_fixture(directory, filename))
        first = _audio_path_fixture("/shared/one", "boom.wav")
        second = _audio_path_fixture("/shared/two", "boom.wav")
        project = _PROJECT.replace(
            b"</Root>",
            f'<Sm2MpAudioClip DbId="sound"><Name>boom.wav</Name>'
            f'<EmbeddedAudioVec><BtAudioInfo><Clip>{first}</Clip></BtAudioInfo>'
            f'<BtAudioInfo><Clip>{second}</Clip></BtAudioInfo></EmbeddedAudioVec>'
            '</Sm2MpAudioClip></Root>'.encode(),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", _TIMELINE)
            result = read_resolve_project(path)
        asset = next(item for item in result.project.assets if item.id == "sound")
        self.assertIsNone(asset.path)
        self.assertTrue(any("conflicting audio-pool paths" in w for w in result.warnings))

    @unittest.skipUnless(ctypes.util.find_library("zstd"), "Zstandard library not available")
    def test_compressed_audio_pool_path(self) -> None:
        from premieresolve.readers.resolve_audio import read_audio_pool_path

        payload = _bytes_field(1, b"/shared/sound") + _bytes_field(2, b"boom.wav")
        frame = b"\x28\xb5\x2f\xfd" + bytes((0x20, len(payload)))
        frame += ((len(payload) << 3) | 1).to_bytes(3, "little") + payload
        blob = (struct.pack(">II", 2, len(frame) + 1) + b"\x81" + frame).hex()
        self.assertEqual(read_audio_pool_path(blob), "/shared/sound/boom.wav")

    def test_normalizes_explicit_origin_without_removing_leading_gap(self) -> None:
        extents = struct.pack("<dd", 3600.0, 100.0).hex().encode()
        project = _PROJECT.replace(
            b"<FrameRate>", b"<MediaExtents>" + extents + b"</MediaExtents><FrameRate>"
        )
        timeline = _TIMELINE.replace(b"<Start>25</Start>", b"<Start>86425</Start>")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", timeline)
            result = read_resolve_project(path)
            sequence = result.project.sequences[0]
            self.assertEqual(sequence.record_origin.frames, 86400)
            self.assertEqual(sequence.tracks[0].clips[0].record_start.frames, 25)
            self.assertFalse(any("position origin" in w for w in result.warnings))
            output = Path(directory) / "cut.xml"
            report = write_fcp7_xml(result.project, output, allow_lossy=True)
            self.assertTrue(report.succeeded)
            self.assertIn("sequence-record-origin-not-exported", {i.code for i in report.issues})

    def test_invalid_or_fractional_origin_is_not_guessed(self) -> None:
        from premieresolve.readers.resolve import _sequence_origin

        self.assertIsNone(_sequence_origin("bad", Fraction(24)))
        self.assertIsNone(_sequence_origin(struct.pack("<dd", 0.1, 10).hex(), Fraction(24)))
        self.assertEqual(_sequence_origin(struct.pack("<dd", 3603.6, 10).hex(),
                                          Fraction(30_000, 1_001)), 108000)

    def test_multicam_source_range_requires_matching_clock_and_compact_identity_map(self) -> None:
        from premieresolve.model import Time
        from premieresolve.readers.resolve import _multicam_source_range

        encoded = struct.pack(">B5d", 2, 2176.9080667, 0, 2176.8997667, 0, 2176.9080667).hex()
        item = ET.fromstring(
            f"<Clip><MediaStartTime>3603.6</MediaStartTime><In>48</In>"
            f"<MediaTimemapBA>{encoded}</MediaTimemapBA>"
            "<MediaFrameRate>00000000000038400000000000000000</MediaFrameRate></Clip>"
        )
        origin = Time.at_rate(108000, Fraction(30_000, 1_001))
        read = lambda: _multicam_source_range(item, Fraction(24), Fraction(24), origin)
        start, end = read()
        self.assertEqual((start.seconds, end.seconds), (Fraction(2), Fraction(3)))
        item.find("In").text = None
        self.assertEqual(read()[0].seconds, 0)
        item.find("MediaStartTime").text = "3603.7"
        self.assertIsNone(read())
        item.find("MediaStartTime").text = "3603.6"
        item.find("MediaTimemapBA").text = "bad"
        self.assertIsNone(read())
        item.find("MediaTimemapBA").text = struct.pack(
            ">B5d", 2, 100, 1, 100, 0, 100
        ).hex()
        self.assertIsNone(read())
        item.find("MediaTimemapBA").text = encoded
        item.find("In").text = "-1"
        self.assertIsNone(read())
        item.find("In").text = "1000000"
        self.assertIsNone(read())

    def test_unresolved_first_microphone_does_not_shift_or_discard_second_lane(self):
        groups = read_custom_audio_groups(_custom_audio_fixture(), {'audio-info': 'sound'})
        recording = MediaAsset('sound', 'boom.wav', audio_sample_rate=48000, audio_channel_count=1)
        base = Clip('edit', 'media', Time(0), Time.at_rate(24, 24), source_in=Time(0),
                    enabled=False, audio_gain_db=-6, fade_out=Time.at_rate(3, 24))
        item = ET.Element('Sm2TiAudioClip')
        vector = struct.pack('>4I', 2, 2, 0x20008001, 0x20004001)
        ET.SubElement(item, 'VirtualAudioTrackBA').text = _dictionary_fixture({'ChannelsBA': vector}).hex()
        warnings = []
        (lane, routed), = _read_audio_routes(item, base, Fraction(24), {'sound': recording},
                                             {'media': groups}, warnings, 'Interview')
        self.assertEqual((lane, routed.media_id, routed.selected_audio_channels), (1, 'sound', (0,)))
        self.assertEqual(routed.record_start.seconds, Fraction(125, 48000))
        self.assertEqual((routed.enabled, routed.audio_gain_db, routed.fade_out), (False, -6, base.fade_out))
        self.assertIn('unresolved lanes omitted', warnings[0])

    def test_retains_custom_audio_references_without_guessing_sync(self) -> None:
        blob = _custom_audio_fixture()
        project = _PROJECT.replace(
            b"</Root>",
            f'<Sm2MpVideoClip DbId="media"><Name>camera.mov</Name>'
            f'<AudioSource>AUDIO_SOURCE_CUSTOM</AudioSource><FieldsBlob>{blob}</FieldsBlob>'
            f'</Sm2MpVideoClip><Sm2MpAudioClip DbId="sound"><Name>boom.wav</Name>'
            f'<EmbeddedAudioVec><BtAudioInfo DbId="audio-info"/></EmbeddedAudioVec>'
            f'</Sm2MpAudioClip></Root>'.encode(),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", _TIMELINE)
            result = read_resolve_project(path)
            invalid_path = Path(directory) / "invalid-audio.drp"
            with zipfile.ZipFile(invalid_path, "w") as archive:
                archive.writestr("project.xml", project.replace(blob.encode(), b"broken"))
                archive.writestr("SeqContainer/timeline.xml", _TIMELINE)
            invalid_result = read_resolve_project(invalid_path)
        camera = next(asset for asset in result.project.assets if asset.id == "media")
        self.assertEqual(camera.path, "/media/camera.mov")
        first, second = camera.audio_source_references
        self.assertEqual((first.media_id, first.native_sample_offset), ("sound", -125))
        self.assertEqual((second.media_id, second.native_media_ref), (None, "missing-info"))
        self.assertTrue(any("synchronization are not verified" in w for w in result.warnings))
        self.assertTrue(any("could not be associated" in w for w in result.warnings))
        self.assertTrue(validate_project(result.project).is_valid)
        invalid_camera = next(a for a in invalid_result.project.assets if a.id == "media")
        self.assertEqual(invalid_camera.audio_source_references, ())
        self.assertTrue(any("custom audio references not decoded" in w for w in invalid_result.warnings))

    def test_retains_unreferenced_media_pool_audio_for_relinking(self) -> None:
        project = _PROJECT.replace(
            b"</Root>",
            b'<Sm2MpAudioClip DbId="sound"><Name>boom.wav</Name></Sm2MpAudioClip></Root>',
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", _TIMELINE)
            result = read_resolve_project(path)
            audio = next(asset for asset in result.project.assets if asset.id == "sound")
            self.assertEqual(audio.name, "boom.wav")
            self.assertIsNone(audio.path)
            self.assertIn(b"Sm2MpAudioClip", audio.raw_metadata)
            self.assertTrue(any("media-pool items have no decoded source path" in w for w in result.warnings))
            sound = Path(directory) / "boom.wav"
            sound.write_bytes(b"test")
            relinked, warnings = relink_missing_media(result.project, directory)
            candidate = next(asset for asset in relinked.assets if asset.id == "sound")
            self.assertEqual(candidate.path, str(sound))
            self.assertTrue(any("verify the source identity" in w for w in warnings))

    def test_retains_multicam_cuts_angles_and_source_sequence(self) -> None:
        angle_body = _bytes_field(1, b"\xa8\x01\x00") + _bytes_field(3, b"Camera 2") + b"\x20\x01"
        payload = _bytes_field(1, angle_body) + _bytes_field(2, b"\x00" * 16)
        angle_blob = (struct.pack(">II", 2, len(payload) + 1) + b"\x80" + payload).hex()
        track_angle_blob = _dictionary_fixture({"AngleId": "Camera 2"}).hex()
        project = _PROJECT.replace(
            b"</Root>",
            b'<Sm2MpMulticamClip DbId="multi"><Name>Multicam</Name><Sequence>'
            b'<Sm2Sequence DbId="angles"><Parent>multi</Parent>'
            b'<FrameRate>00000000000038400000000000000000</FrameRate>'
            b'<Resolution>00000000000007800000000000000438</Resolution>'
            b'</Sm2Sequence></Sequence></Sm2MpMulticamClip></Root>',
        )
        timeline = f"""<Sm2SequenceContainer><VideoTrackVec>
        <Sm2TiTrack DbId="edit"><Type>0</Type><Sequence>sequence</Sequence><Items>
          <Element><Sm2TiVideoClip DbId="cut"><Name>Multicam</Name>
            <Start>25</Start><Duration>50</Duration><MediaRef>multi</MediaRef>
            <FieldsBlob>{angle_blob}</FieldsBlob>
          </Sm2TiVideoClip></Element>
        </Items></Sm2TiTrack>
        <Sm2TiTrack DbId="source"><Type>0</Type><Sequence>angles</Sequence>
          <FieldsBlob>{track_angle_blob}</FieldsBlob><Items>
          <Element><Sm2TiVideoClip DbId="camera"><Start>0</Start><Duration>100</Duration>
            <MediaRef>media</MediaRef><MediaFilePath>/shared/camera.mov</MediaFilePath>
          </Sm2TiVideoClip></Element>
        </Items></Sm2TiTrack></VideoTrackVec>
        <AudioTrackVec><Sm2TiTrack DbId="audio"><Type>1</Type><Sequence>sequence</Sequence>
          <Items><Element><Sm2TiAudioClip DbId="sound"><Start>25</Start><Duration>50</Duration>
          <MediaRef>multi</MediaRef></Sm2TiAudioClip></Element></Items>
        </Sm2TiTrack></AudioTrackVec></Sm2SequenceContainer>""".encode()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", timeline)
            result = read_resolve_project(path)
            invalid_path = Path(directory) / "invalid-angle.drp"
            with zipfile.ZipFile(invalid_path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", timeline.replace(angle_blob.encode(), b"bad"))
            invalid_result = read_resolve_project(invalid_path)
            duplicate_path = Path(directory) / "duplicate-angle.drp"
            duplicate_track = (
                f'<Sm2TiTrack DbId="second-source"><Type>0</Type><Sequence>angles</Sequence>'
                f'<FieldsBlob>{track_angle_blob}</FieldsBlob><Items/></Sm2TiTrack>'
            ).encode()
            with zipfile.ZipFile(duplicate_path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", timeline.replace(
                    b"</VideoTrackVec>", duplicate_track + b"</VideoTrackVec>"
                ))
            duplicate_result = read_resolve_project(duplicate_path)
        edit = next(s for s in result.project.sequences if s.id == "sequence")
        source = next(s for s in result.project.sequences if s.id == "angles")
        video, audio = edit.tracks[0].clips[0], edit.tracks[1].clips[0]
        self.assertTrue(source.is_multicam)
        self.assertEqual((video.kind, video.multicam_source_id), (ClipKind.MULTICAM, "multi"))
        self.assertEqual((video.record_start.frames, video.record_end.frames), (25, 75))
        self.assertEqual(video.selected_video_angle, "Camera 2")
        self.assertIsNone(video.source_in)
        self.assertEqual(audio.kind, ClipKind.MULTICAM)
        self.assertEqual(result.project.multicam_sources[0].sequence_id, "angles")
        self.assertEqual(result.project.multicam_sources[0].angles[0].id, "Camera 2")
        self.assertEqual(result.project.multicam_sources[0].angles[0].video_asset_id, "media")
        self.assertTrue(validate_project(result.project).is_valid)
        self.assertTrue(any("source trims" in w and "not verified" in w for w in result.warnings))
        invalid_clip = next(s for s in invalid_result.project.sequences if s.id == "sequence").tracks[0].clips[0]
        self.assertEqual(invalid_clip.kind, ClipKind.MULTICAM)
        self.assertIsNone(invalid_clip.selected_video_angle)
        self.assertTrue(any("angle not decoded" in w for w in invalid_result.warnings))
        self.assertIsNone(duplicate_result.project.multicam_sources[0].angles[0].video_asset_id)
        self.assertTrue(any("angle-to-media links are missing or ambiguous" in w for w in duplicate_result.warnings))

    def test_rejects_invalid_multicam_angle_metadata(self) -> None:
        from premieresolve.readers.resolve import _read_multicam_angle

        with self.assertRaisesRegex(ValueError, "not hexadecimal"):
            _read_multicam_angle("bad data")

    @unittest.skipUnless(ctypes.util.find_library("zstd"), "Zstandard library not available")
    def test_decodes_compressed_timeline_marker_blob(self) -> None:
        blob, _ = _marker_fixture()
        markers, warnings = read_timeline_markers(blob, Fraction(24))
        self.assertEqual(len(markers), 1)
        self.assertEqual(markers[0].time.frames, 12)
        self.assertEqual(markers[0].name, "Action")
        self.assertEqual(markers[0].custom_data, "custom")
        self.assertTrue(any("custom data" in warning for warning in warnings))

    def test_reads_timeline_markers_and_reports_unmapped_data(self) -> None:
        blob, payload = _marker_fixture()
        project = _PROJECT.replace(
            b"</Root>",
            f"<Sm2SequenceLockableBlob><BlobOwner>sequence</BlobOwner>"
            f"<FieldsBlob>{blob}</FieldsBlob></Sm2SequenceLockableBlob></Root>".encode(),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", _TIMELINE)
            with patch("premieresolve.readers.resolve_markers._decompress", return_value=payload):
                result = read_resolve_project(path)
            marker = result.project.sequences[0].markers[0]
            self.assertEqual((marker.time.frames, marker.duration.frames), (12, 2))
            self.assertEqual((marker.name, marker.comment, marker.color), ("Action", "Slate", "Red"))
            self.assertEqual(marker.custom_data, "custom")
            self.assertTrue(any("custom data" in warning for warning in result.warnings))
            self.assertTrue(any("alignment" in warning for warning in result.warnings))
            output = Path(directory) / "output.xml"
            report = write_fcp7_xml(
                result.project, output, source_warnings=result.warnings, allow_lossy=True
            )
            self.assertTrue(report.succeeded)
            self.assertIn("marker-native-metadata-not-exported", {i.code for i in report.issues})
            self.assertEqual(ET.parse(output).findtext("./sequence/marker/name"), "Action")
            self.assertEqual(ET.parse(output).findtext("./sequence/marker/in"), "12")

    def test_unavailable_marker_decompressor_is_reported(self) -> None:
        blob, _ = _marker_fixture()
        project = _PROJECT.replace(
            b"</Root>",
            f"<Sm2SequenceLockableBlob><BlobOwner>sequence</BlobOwner>"
            f"<FieldsBlob>{blob}</FieldsBlob></Sm2SequenceLockableBlob></Root>".encode(),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", _TIMELINE)
            with patch.dict("sys.modules", {"zstandard": None}), patch(
                "premieresolve.readers.resolve_markers.ctypes.util.find_library", return_value=None
            ):
                result = read_resolve_project(path)
        self.assertEqual(result.project.sequences[0].markers, ())
        self.assertTrue(any("Zstandard library is unavailable" in w for w in result.warnings))

    def test_invalid_marker_blob_is_reported(self) -> None:
        project = _PROJECT.replace(
            b"</Root>",
            b"<Sm2SequenceLockableBlob><BlobOwner>sequence</BlobOwner>"
            b"<FieldsBlob>invalid</FieldsBlob></Sm2SequenceLockableBlob></Root>",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("SeqContainer/timeline.xml", _TIMELINE)
            result = read_resolve_project(path)
        self.assertEqual(result.project.sequences[0].markers, ())
        self.assertTrue(any("markers could not be decoded" in w for w in result.warnings))

    def test_reads_timeline_and_requires_lossy_opt_in_for_xml(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", "<project/>")
                archive.writestr("MediaPool/Master/MpFolder.xml", _PROJECT)
                archive.writestr("SeqContainer/timeline.xml", _TIMELINE)
            result = read_resolve_project(path)
            sequence = result.project.sequences[0]
            clip = sequence.tracks[0].clips[0]
            self.assertEqual(sequence.name, "Interview")
            self.assertEqual(sequence.frame_rate, 24)
            self.assertEqual((sequence.width, sequence.height), (1920, 1080))
            self.assertEqual((clip.record_start.frames, clip.record_end.frames), (25, 75))
            self.assertEqual(result.project.assets[0].path, "/media/camera.mov")
            self.assertEqual(result.project.assets[0].video_frame_rate, 24)
            output = Path(directory) / "result.xml"
            blocked = write_fcp7_xml(result.project, output, source_warnings=result.warnings)
            self.assertFalse(blocked.succeeded)
            self.assertFalse(output.exists())
            lossy = write_fcp7_xml(
                result.project, output, source_warnings=result.warnings, allow_lossy=True
            )
            self.assertTrue(lossy.succeeded)
            self.assertTrue(output.exists())

    def test_fails_when_timeline_metadata_missing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "timeline.drt"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("SeqContainer/timeline.xml", _TIMELINE)
            with self.assertRaisesRegex(ValueError, "No supported Resolve timeline"):
                read_resolve_project(path)

    def test_reads_drt_with_embedded_sequence_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "timeline.drt"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("Timeline/metadata.xml", _PROJECT)
                archive.writestr("SeqContainer/timeline.xml", _TIMELINE)
            result = read_resolve_project(path)
        self.assertEqual(result.project.native_format, "drt")
        self.assertEqual(result.project.sequences[0].name, "Interview")

    def test_warns_when_source_in_point_cannot_be_preserved(self) -> None:
        timeline = _TIMELINE.replace(b"<Start>25</Start>", b"<In>123</In><Start>25</Start>")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", "<project/>")
                archive.writestr("MediaPool/Master/MpFolder.xml", _PROJECT)
                archive.writestr("SeqContainer/timeline.xml", timeline)
            result = read_resolve_project(path)
        self.assertTrue(any("In='123'" in warning for warning in result.warnings))
        self.assertIsNone(result.project.sequences[0].tracks[0].clips[0].source_in)

    def test_warns_when_timeline_origin_is_unknown(self) -> None:
        timeline = _TIMELINE.replace(b"<Start>25</Start>", b"<Start>86400</Start>")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", "<project/>")
                archive.writestr("MediaPool/Master/MpFolder.xml", _PROJECT)
                archive.writestr("SeqContainer/timeline.xml", timeline)
            result = read_resolve_project(path)
            self.assertTrue(any("position origin" in warning for warning in result.warnings))
            self.assertEqual(
                result.project.sequences[0].tracks[0].clips[0].record_start.frames,
                86400,
            )
            report = write_fcp7_xml(
                result.project, Path(directory) / "blocked.xml",
                source_warnings=result.warnings,
            )
            self.assertFalse(report.succeeded)
            self.assertTrue(any("leading gap" in issue.message for issue in report.issues))

    def test_does_not_invent_zero_start_for_clip_with_missing_position(self) -> None:
        timeline = _TIMELINE.replace(b"<Start>25</Start>", b"")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", "<project/>")
                archive.writestr("MediaPool/Master/MpFolder.xml", _PROJECT)
                archive.writestr("SeqContainer/timeline.xml", timeline)
            result = read_resolve_project(path)
        self.assertEqual(result.project.sequences[0].tracks[0].clips, ())
        self.assertTrue(any("missing start position" in warning for warning in result.warnings))

    def test_fractional_clip_timing_is_preserved(self) -> None:
        for field in ("Start", "Duration"):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as directory:
                fraction = struct.pack("<d", 0.25).hex()
                timeline = _TIMELINE.replace(
                    f"</{field}>".encode(), f"|{fraction}</{field}>".encode()
                )
                path = Path(directory) / "project.drp"
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("project.xml", "<project/>")
                    archive.writestr("MediaPool/Master/MpFolder.xml", _PROJECT)
                    archive.writestr("SeqContainer/timeline.xml", timeline)
                result = read_resolve_project(path)
                clip = result.project.sequences[0].tracks[0].clips[0]
                expected_start = Fraction(101, 4) if field == "Start" else Fraction(25)
                expected_duration = Fraction(201, 4) if field == "Duration" else Fraction(50)
                self.assertEqual(clip.record_start.frames, expected_start)
                self.assertEqual(clip.record_end.frames, expected_start + expected_duration)

    def test_invalid_fractional_clip_timing_is_reported(self) -> None:
        timeline = _TIMELINE.replace(b"<Start>25</Start>", b"<Start>25|ff</Start>")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", "<project/>")
                archive.writestr("MediaPool/Master/MpFolder.xml", _PROJECT)
                archive.writestr("SeqContainer/timeline.xml", timeline)
            result = read_resolve_project(path)
        self.assertEqual(result.project.sequences[0].tracks[0].clips, ())
        self.assertTrue(any("invalid fractional frame position" in w for w in result.warnings))

    def test_relative_media_path_requires_relink_and_keeps_filename(self) -> None:
        timeline = _TIMELINE.replace(
            b"<Name>camera.mov</Name>", b"<Name>Interview angle</Name>"
        ).replace(b"/media/camera.mov", b"footage/camera.mov")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", "<project/>")
                archive.writestr("MediaPool/Master/MpFolder.xml", _PROJECT)
                archive.writestr("SeqContainer/timeline.xml", timeline)
            result = read_resolve_project(path)
            self.assertEqual(result.project.assets[0].path, "footage/camera.mov")
            output = Path(directory) / "unlinked.xml"
            report = write_fcp7_xml(result.project, output, allow_lossy=True)
            self.assertIn("media-path-invalid", {issue.code for issue in report.issues})
            self.assertIsNone(ET.parse(output).find(".//clipitem"))

            media_folder = Path(directory) / "media"
            media_folder.mkdir()
            media = media_folder / "camera.mov"
            media.touch()
            project, warnings = relink_missing_media(result.project, media_folder)
            self.assertEqual(project.assets[0].path, str(media.resolve()))
            self.assertIn("verify", warnings[0])
            linked_output = Path(directory) / "linked.xml"
            report = write_fcp7_xml(project, linked_output, allow_lossy=True)
            self.assertTrue(report.succeeded)
            self.assertEqual(
                ET.parse(linked_output).findtext(".//clipitem/file/pathurl"),
                media.resolve().as_uri(),
            )

    def test_retains_media_pool_name_for_camera_identity(self) -> None:
        project = _PROJECT.replace(
            b"</Root>",
            b'<Sm2MpVideoClip DbId="media"><Name>Camera A</Name></Sm2MpVideoClip></Root>',
        )
        timeline = _TIMELINE.replace(b"camera.mov</Name>", b"Edited label</Name>")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", "<project/>")
                archive.writestr("MediaPool/Master/MpFolder.xml", project)
                archive.writestr("SeqContainer/timeline.xml", timeline)
            result = read_resolve_project(path)
            self.assertEqual(result.project.assets[0].name, "Camera A")
            output = Path(directory) / "result.xml"
            write_fcp7_xml(result.project, output, allow_lossy=True)
            self.assertEqual(ET.parse(output).findtext(".//clipitem/name"), "Camera A")

    def test_identifies_compound_clip_as_nested_sequence(self) -> None:
        project = _PROJECT.replace(
            b"</Root>",
            b'<Sm2MpCompoundClip DbId="compound"><Name>Nested</Name><Sequence>'
            b'<Sm2Sequence DbId="nested"><Parent>compound</Parent>'
            b'<FrameRate>00000000000038400000000000000000</FrameRate>'
            b'<Resolution>00000000000007800000000000000438</Resolution>'
            b"</Sm2Sequence></Sequence></Sm2MpCompoundClip></Root>",
        )
        timeline = _TIMELINE.replace(
            b"<MediaRef>media</MediaRef><MediaFilePath>/media/camera.mov</MediaFilePath>",
            b"<MediaRef>compound</MediaRef><MediaFilePath/>",
        )
        nested_track = b"""<Root><Sm2TiTrack DbId="nested-track"><Type>0</Type>
        <Sequence>nested</Sequence><Items/></Sm2TiTrack></Root>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drt"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", "<project/>")
                archive.writestr("MediaPool/Master/MpFolder.xml", project)
                archive.writestr("SeqContainer/timeline.xml", timeline)
                archive.writestr("SeqContainer/nested.xml", nested_track)
            result = read_resolve_project(path)
        clip = result.project.sequences[0].tracks[0].clips[0]
        self.assertEqual(clip.kind.value, "nested_sequence")
        self.assertEqual(clip.nested_sequence_id, "nested")
        self.assertEqual(result.project.sequences[1].name, "Nested")
        self.assertTrue(result.project.sequences[0].is_editorial)
        self.assertFalse(result.project.sequences[1].is_editorial)

    def test_finds_zstd_bundled_with_frozen_app(self) -> None:
        from premieresolve.readers import resolve_markers

        with tempfile.TemporaryDirectory() as directory:
            bundled = Path(directory) / "libzstd.1.dylib"
            bundled.write_bytes(b"")
            with patch.object(resolve_markers.ctypes.util, "find_library", return_value=None), \
                    patch.object(resolve_markers.sys, "_MEIPASS", directory, create=True):
                self.assertEqual(resolve_markers._zstd_library_candidates(), [str(bundled)])


if __name__ == "__main__":
    unittest.main()
