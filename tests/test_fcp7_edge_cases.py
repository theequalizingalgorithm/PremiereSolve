from fractions import Fraction
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from premieresolve.model import AudioSourceReference, Clip, ClipKind, MediaAsset, Project, Sequence, Time, Track
from premieresolve.writers.fcp7 import write_fcp7_xml


class FCP7EdgeCaseTests(unittest.TestCase):
    def test_custom_audio_references_require_lossy_opt_in(self) -> None:
        rate = Fraction(24)
        project = Project(
            "p", "project",
            assets=(MediaAsset("m", "camera", audio_source_references=(
                AudioSourceReference("native", "1", "0", native_sample_offset=-25),
            )),),
            sequences=(Sequence("s", "cut", rate, 1920, 1080),),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cut.xml"
            blocked = write_fcp7_xml(project, path)
            self.assertFalse(blocked.succeeded)
            self.assertFalse(path.exists())
            report = write_fcp7_xml(project, path, allow_lossy=True)
            self.assertTrue(report.succeeded)
        self.assertIn("custom-audio-references-not-exported", {i.code for i in report.issues})

    def test_mixed_rate_clip_uses_source_rate_for_source_frames(self) -> None:
        sequence_rate, source_rate = Fraction(24), Fraction(30)
        project = Project(
            "p", "cut",
            assets=(MediaAsset("m", "camera", "/media/camera.mov", video_frame_rate=source_rate,
                               width=1920, height=1080),),
            sequences=(Sequence(
                "s", "cut", sequence_rate, 1920, 1080,
                tracks=(Track("v", "video", 0, clips=(Clip(
                    "c", "m", Time.at_rate(24, sequence_rate), Time.at_rate(48, sequence_rate),
                    source_in=Time.at_rate(30, source_rate), source_out=Time.at_rate(60, source_rate),
                ),)),),
            ),),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cut.xml"
            report = write_fcp7_xml(project, path)
            clip = ET.parse(path).find("./sequence/media/video/track/clipitem")
        self.assertTrue(report.succeeded)
        assert clip is not None
        self.assertEqual((clip.findtext("start"), clip.findtext("end")), ("24", "48"))
        self.assertEqual((clip.findtext("in"), clip.findtext("out")), ("30", "60"))
        self.assertEqual(clip.findtext("rate/timebase"), "30")

    def test_infers_missing_source_out_relative_to_source_in(self) -> None:
        rate = Fraction(25)
        project = Project(
            "p",
            "cut",
            assets=(MediaAsset("m", "camera", "/media/camera.mov", video_frame_rate=rate, width=1920, height=1080),),
            sequences=(
                Sequence(
                    "s", "cut", rate, 1920, 1080,
                    tracks=(Track("v", "video", 0, clips=(
                        Clip("c", "m", Time.at_rate(0, rate), Time.at_rate(50, rate), source_in=Time.at_rate(100, rate)),
                    )),),
                ),
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cut.xml"
            report = write_fcp7_xml(project, path, allow_lossy=True)
            root = ET.parse(path).getroot()
        self.assertTrue(report.succeeded)
        clip = root.find("./sequence/media/video/track/clipitem")
        assert clip is not None
        self.assertEqual(clip.findtext("in"), "100")
        self.assertEqual(clip.findtext("out"), "150")
        self.assertIn("source-range-inferred", {issue.code for issue in report.issues})

    def test_fractional_frame_rate_does_not_imply_drop_frame(self) -> None:
        sequence = Sequence("s", "cut", Fraction(24_000, 1_001), 1920, 1080)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cut.xml"
            report = write_fcp7_xml(Project("p", "cut", sequences=(sequence,)), path)
            root = ET.parse(path).getroot()
        self.assertTrue(report.succeeded)
        self.assertEqual(root.findtext("./sequence/timecode/displayformat"), "NDF")

    def test_explicit_start_timecode_matches_frame_count(self) -> None:
        cases = (
            (Fraction(24_000, 1_001), "01:00:00:00", "86400", "NDF"),
            (Fraction(30_000, 1_001), "01:00:00;00", "107892", "DF"),
            (Fraction(60_000, 1_001), "00:01:00;04", "3600", "DF"),
        )
        for rate, label, expected_frame, display in cases:
            with self.subTest(rate=rate, label=label), tempfile.TemporaryDirectory() as directory:
                sequence = Sequence("s", "cut", rate, 1920, 1080, start_timecode=label)
                path = Path(directory) / "cut.xml"
                report = write_fcp7_xml(Project("p", "cut", sequences=(sequence,)), path)
                self.assertTrue(report.succeeded, report.issues)
                timecode = ET.parse(path).find("./sequence/timecode")
                assert timecode is not None
                self.assertEqual(timecode.findtext("string"), label)
                self.assertEqual(timecode.findtext("frame"), expected_frame)
                self.assertEqual(timecode.findtext("displayformat"), display)

    def test_invalid_start_timecode_blocks_even_lossy_export(self) -> None:
        cases = (
            (Fraction(30_000, 1_001), "00:01:00;00"),
            (Fraction(24), "01:00:00;00"),
            (Fraction(25), "01:00:00:25"),
            (Fraction(25), ""),
        )
        for rate, label in cases:
            with self.subTest(rate=rate, label=label), tempfile.TemporaryDirectory() as directory:
                sequence = Sequence("s", "cut", rate, 1920, 1080, start_timecode=label)
                path = Path(directory) / "cut.xml"
                report = write_fcp7_xml(
                    Project("p", "cut", sequences=(sequence,)), path, allow_lossy=True
                )
                self.assertFalse(report.succeeded)
                self.assertFalse(path.exists())
                self.assertIn("invalid-sequence-timecode", {issue.code for issue in report.issues})

    def test_nested_sequence_is_embedded_and_loss_gated(self) -> None:
        outer_rate, inner_rate = Fraction(24), Fraction(30)
        nested_clip = Clip(
            "nested-clip", None, Time.at_rate(24, outer_rate), Time.at_rate(48, outer_rate),
            source_in=Time.at_rate(60, inner_rate), source_out=Time.at_rate(90, inner_rate),
            nested_sequence_id="inner", kind=ClipKind.NESTED_SEQUENCE,
        )
        project = Project(
            "p", "project",
            assets=(MediaAsset("m", "camera", "/media/camera.mov", video_frame_rate=inner_rate,
                               width=1920, height=1080),),
            sequences=(
                Sequence("outer", "Edit", outer_rate, 1920, 1080, tracks=(
                    Track("outer-v", "video", 0, clips=(nested_clip,)),
                )),
                Sequence("inner", "Compound", inner_rate, 1920, 1080, tracks=(
                    Track("inner-v", "video", 0, clips=(Clip(
                        "media-clip", "m", Time.at_rate(0, inner_rate), Time.at_rate(90, inner_rate),
                        source_in=Time.at_rate(0, inner_rate), source_out=Time.at_rate(90, inner_rate),
                    ),)),
                )),
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cut.xml"
            blocked = write_fcp7_xml(project, path)
            self.assertFalse(blocked.succeeded)
            self.assertFalse(path.exists())
            report = write_fcp7_xml(project, path, allow_lossy=True)
            root = ET.parse(path).getroot()
        self.assertTrue(report.succeeded)
        self.assertIn("nested-sequence-experimental", {issue.code for issue in report.issues})
        clip = root.find("./sequence/media/video/track/clipitem")
        assert clip is not None
        self.assertEqual((clip.findtext("start"), clip.findtext("end")), ("24", "48"))
        self.assertEqual((clip.findtext("in"), clip.findtext("out")), ("60", "90"))
        self.assertEqual(clip.findtext("rate/timebase"), "30")
        self.assertEqual(clip.findtext("sequence/name"), "Compound")
        self.assertEqual(
            clip.findtext("sequence/media/video/track/clipitem/file/pathurl"),
            "file:///media/camera.mov",
        )
        self.assertEqual(root.findall("./sequence")[1].get("id"), clip.find("sequence").get("id"))

    def test_nested_sequence_cycle_blocks_even_lossy_export(self) -> None:
        rate = Fraction(24)
        project = Project("p", "project", sequences=(
            Sequence("s", "cycle", rate, 1920, 1080, tracks=(
                Track("v", "video", 0, clips=(Clip(
                    "c", None, Time.at_rate(0, rate), Time.at_rate(24, rate),
                    nested_sequence_id="s", kind=ClipKind.NESTED_SEQUENCE,
                ),)),
            )),
        ))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cycle.xml"
            report = write_fcp7_xml(project, path, allow_lossy=True)
            self.assertFalse(path.exists())
        self.assertFalse(report.succeeded)
        self.assertIn("nested-sequence-cycle-or-depth", {issue.code for issue in report.issues})

    def test_multiple_nested_uses_reference_a_previously_written_sequence(self) -> None:
        rate = Fraction(24)
        clips = tuple(
            Clip(
                f"c{i}", None, Time.at_rate(i * 24, rate), Time.at_rate((i + 1) * 24, rate),
                source_in=Time.at_rate(0, rate), source_out=Time.at_rate(24, rate),
                nested_sequence_id="inner", kind=ClipKind.NESTED_SEQUENCE,
            )
            for i in range(2)
        )
        project = Project("p", "project", sequences=(
            Sequence("inner", "Nested", rate, 1920, 1080),
            Sequence("outer", "Edit", rate, 1920, 1080, tracks=(
                Track("v", "video", 0, clips=clips),
            )),
        ))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cut.xml"
            report = write_fcp7_xml(project, path, allow_lossy=True)
            root = ET.parse(path).getroot()
        self.assertTrue(report.succeeded)
        inner, outer = root.findall("./sequence")
        references = outer.findall("./media/video/track/clipitem/sequence")
        self.assertEqual(len(references), 2)
        self.assertTrue(all(node.get("id") == inner.get("id") for node in references))
        self.assertTrue(all(len(node) == 0 for node in references))

    def test_retiming_is_reported(self) -> None:
        rate = Fraction(24)
        project = Project(
            "p", "project",
            assets=(MediaAsset("m", "camera", "/media/camera.mov", video_frame_rate=rate,
                               width=1920, height=1080),),
            sequences=(Sequence("s", "cut", rate, 1920, 1080, tracks=(
                Track("v", "video", 0, clips=(Clip(
                    "c", "m", Time.at_rate(0, rate), Time.at_rate(24, rate),
                    source_in=Time.at_rate(0, rate), source_out=Time.at_rate(48, rate),
                ),)),
            )),),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cut.xml"
            blocked = write_fcp7_xml(project, path)
            self.assertFalse(blocked.succeeded)
            self.assertFalse(path.exists())
            report = write_fcp7_xml(project, path, allow_lossy=True)
        self.assertIn("clip-retiming-not-exported", {issue.code for issue in report.issues})


if __name__ == "__main__":
    unittest.main()
