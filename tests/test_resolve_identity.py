from fractions import Fraction
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

from premieresolve.readers.resolve import read_resolve_project
from premieresolve.writers.fcp7 import write_fcp7_xml
import xml.etree.ElementTree as ET


_METADATA = b"""<Root><Sm2MpTimelineClip><Name>Edit</Name><TimelineSharedHandle>
<Sm2Timeline DbId="timeline"/></TimelineSharedHandle></Sm2MpTimelineClip>
<Sm2Sequence DbId="sequence"><Parent>timeline</Parent>
<FrameRate>00000000000038400000000000000000</FrameRate>
<Resolution>00000000000007800000000000000438</Resolution></Sm2Sequence></Root>"""


def _read_clip(timemap: bytes, *, source_start: str = "0", media_rate: str | None = None):
    source_rate = media_rate if media_rate is not None else (struct.pack("<d", 30).hex() + "00" * 8)
    timeline = f"""<Root><Sm2TiTrack DbId="v"><Type>0</Type><Sequence>sequence</Sequence>
    <Items><Element><Sm2TiVideoClip DbId="c"><Name>camera.mov</Name>
    <Start>24</Start><Duration>48</Duration><In>120</In>
    <MediaRef>m</MediaRef><MediaFilePath>/shared/camera.mov</MediaFilePath>
    <MediaStartTime>{source_start}</MediaStartTime><MediaFrameRate>{source_rate}</MediaFrameRate>
    <MediaTimemapBA>{timemap.hex()}</MediaTimemapBA>
    </Sm2TiVideoClip></Element></Items></Sm2TiTrack></Root>"""
    directory = tempfile.TemporaryDirectory()
    path = Path(directory.name) / "project.drp"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("project.xml", "<project/>")
        archive.writestr("MediaPool/Master/MpFolder.xml", _METADATA)
        archive.writestr("SeqContainer/timeline.xml", timeline)
    return directory, read_resolve_project(path)


class ResolveIdentityTests(unittest.TestCase):
    def test_compact_one_to_one_trims_preserve_source_seconds_at_different_rates(self) -> None:
        directory, result = _read_clip(b"\x02" + struct.pack(">d", 9.0))
        try:
            clip = result.project.sequences[0].tracks[0].clips[0]
            self.assertEqual(clip.source_in.seconds, Fraction(5))
            self.assertEqual(clip.source_out.seconds, Fraction(7))
            self.assertFalse(any("cannot be decoded safely" in w for w in result.warnings))
            output = Path(directory.name) / "cut.xml"
            report = write_fcp7_xml(result.project, output, allow_lossy=True)
            self.assertTrue(report.succeeded)
            item = ET.parse(output).find(".//clipitem")
            assert item is not None
            self.assertEqual((item.findtext("in"), item.findtext("out")), ("150", "210"))
            self.assertEqual(item.findtext("rate/timebase"), "30")
        finally:
            directory.cleanup()

    def test_nonzero_media_timecode_origin_keeps_file_relative_source_in(self) -> None:
        # Native Resolve stores the media timecode origin in MediaStartTime, while
        # In is measured from the file start (validated against the V8 output).
        directory, result = _read_clip(b"\x02" + struct.pack(">d", 9.0), source_start="3600")
        try:
            clip = result.project.sequences[0].tracks[0].clips[0]
            self.assertEqual(clip.source_in.seconds, Fraction(5))
            self.assertEqual(clip.source_out.seconds, Fraction(7))
            self.assertFalse(any("cannot be decoded safely" in w for w in result.warnings))
        finally:
            directory.cleanup()

    def test_sub_frame_start_offset_in_a_one_to_one_map_is_accepted(self) -> None:
        # Resolve stores the start entry about 8 ms before the media length in 1x maps.
        directory, result = _read_clip(b"\x02" + struct.pack(">5d", 9.0, 0, 9.0 - 0.008375, 0, 9.0))
        try:
            clip = result.project.sequences[0].tracks[0].clips[0]
            self.assertEqual(clip.source_in.seconds, Fraction(5))
            self.assertEqual(clip.source_out.seconds, Fraction(7))
        finally:
            directory.cleanup()

    def test_half_second_start_offset_in_a_one_to_one_map_is_still_rejected(self) -> None:
        directory, result = _read_clip(b"\x02" + struct.pack(">5d", 9.0, 0, 8.5, 0, 9.0))
        try:
            clip = result.project.sequences[0].tracks[0].clips[0]
            self.assertIsNone(clip.source_in)
        finally:
            directory.cleanup()

    def test_ambiguous_time_maps_offsets_and_extents_are_not_guessed(self) -> None:
        cases = (
            (b"\x00\x00\x00\x01", "0", None),
            (b"\x02" + struct.pack(">5d", 9, 0, 8, 0, 9), "0", None),
            (b"\x02" + struct.pack(">d", 9), "not-a-number", None),
            (b"\x02" + struct.pack(">d", 2), "0", None),
            (b"\x02" + struct.pack(">d", 9), "0", "invalid"),
        )
        for timemap, start, rate in cases:
            with self.subTest(timemap=timemap.hex(), start=start, rate=rate):
                directory, result = _read_clip(timemap, source_start=start, media_rate=rate)
                try:
                    clip = result.project.sequences[0].tracks[0].clips[0]
                    self.assertIsNone(clip.source_in)
                    self.assertIsNone(clip.source_out)
                    self.assertTrue(any("cannot be decoded safely" in w for w in result.warnings))
                finally:
                    directory.cleanup()


if __name__ == "__main__":
    unittest.main()
