from fractions import Fraction
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from premieresolve.model import (
    Clip,
    ClipKind,
    Marker,
    MediaAsset,
    MulticamAngle,
    MulticamSource,
    Project,
    Sequence,
    Time,
    Track,
)
from premieresolve.writers.fcp7 import write_fcp7_xml


class FCP7WriterTests(unittest.TestCase):
    def test_writes_simple_video_sequence_with_exact_rational_timing(self) -> None:
        clip = Clip(
            "clip-1",
            "media-1",
            Time.at_rate(25, Fraction(25)),
            Time.at_rate(75, Fraction(25)),
            source_in=Time.at_rate(50, Fraction(25)),
            source_out=Time.at_rate(100, Fraction(25)),
        )
        project = Project(
            "project",
            "Simple edit",
            assets=(
                MediaAsset(
                    "media-1",
                    "Camera.mov",
                    "/media/Camera.mov",
                    video_frame_rate=Fraction(25),
                    width=1920,
                    height=1080,
                ),
            ),
            sequences=(
                Sequence(
                    "sequence-1",
                    "Cut",
                    Fraction(25),
                    1920,
                    1080,
                    tracks=(Track("v1", "video", 0, clips=(clip,)),),
                    markers=(Marker(Time.at_rate(10, Fraction(25)), name="Scene"),),
                ),
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "cut.xml"
            report = write_fcp7_xml(project, output)

            self.assertTrue(report.succeeded)
            root = ET.parse(output).getroot()

        self.assertEqual(root.tag, "xmeml")
        clipitem = root.find("./sequence/media/video/track/clipitem")
        self.assertIsNotNone(clipitem)
        assert clipitem is not None
        self.assertEqual(clipitem.findtext("start"), "25")
        self.assertEqual(clipitem.findtext("end"), "75")
        self.assertEqual(clipitem.findtext("in"), "50")
        self.assertEqual(clipitem.findtext("out"), "100")
        self.assertEqual(clipitem.findtext("file/pathurl"), "file:///media/Camera.mov")
        self.assertEqual(root.findtext("./sequence/marker/name"), "Scene")
        self.assertEqual(report.issues, [])

    def test_requires_explicit_opt_in_before_omitting_multicam(self) -> None:
        project = Project(
            "project",
            "Multicam",
            sequences=(
                Sequence(
                    "sequence-1",
                    "Cut",
                    Fraction(24),
                    1920,
                    1080,
                    tracks=(
                        Track(
                            "v1",
                            "video",
                            0,
                            clips=(
                                Clip(
                                    "multicam-clip",
                                    None,
                                    Time.at_rate(0, Fraction(24)),
                                    Time.at_rate(24, Fraction(24)),
                                    selected_video_angle="angle-a",
                                    multicam_source_id="multicam-1",
                                    kind=ClipKind.MULTICAM,
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            multicam_sources=(
                MulticamSource(
                    "multicam-1",
                    "Interview",
                    (MulticamAngle("angle-a", "Camera A"),),
                ),
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "cut.xml"
            blocked = write_fcp7_xml(project, output)
            self.assertFalse(blocked.succeeded)
            self.assertFalse(output.exists())

            lossy = write_fcp7_xml(project, output, allow_lossy=True)

        self.assertTrue(lossy.succeeded)
        self.assertIn("non-media-clip-not-exported", {issue.code for issue in lossy.issues})

    def test_does_not_export_hidden_multicam_angle_sequence_as_editorial(self) -> None:
        project = Project(
            "project",
            "Multicam",
            sequences=(
                Sequence(
                    "editorial",
                    "Cut",
                    Fraction(24),
                    1920,
                    1080,
                ),
                Sequence(
                    "angles",
                    "Camera angles",
                    Fraction(24),
                    1920,
                    1080,
                    is_multicam=True,
                ),
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "cut.xml"
            report = write_fcp7_xml(project, output, allow_lossy=True)
            root = ET.parse(output).getroot()

        self.assertTrue(report.succeeded)
        self.assertEqual(
            [node.text for node in root.findall("./sequence/name")], ["Cut"]
        )
        self.assertIn(
            "multicam-sequence-not-exported",
            {issue.code for issue in report.issues},
        )

    def test_refuses_to_overwrite_an_existing_file(self) -> None:
        project = Project("project", "Empty")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "existing.xml"
            output.write_text("keep this", encoding="utf-8")

            report = write_fcp7_xml(project, output)

            self.assertFalse(report.succeeded)
            self.assertEqual(output.read_text(encoding="utf-8"), "keep this")
            self.assertIn("output-exists", {issue.code for issue in report.issues})

    def test_reports_unmapped_sequence_zero_point(self) -> None:
        project = Project(
            "project",
            "Timecode",
            sequences=(
                Sequence(
                    "sequence",
                    "Offset",
                    Fraction(25),
                    1920,
                    1080,
                    zero_point=Time.at_rate(25, Fraction(25)),
                ),
            ),
        )
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "offset.xml"
            report = write_fcp7_xml(project, output, allow_lossy=True)

        self.assertTrue(report.succeeded)
        self.assertIn(
            "sequence-zero-point-not-exported",
            {issue.code for issue in report.issues},
        )


if __name__ == "__main__":
    unittest.main()
