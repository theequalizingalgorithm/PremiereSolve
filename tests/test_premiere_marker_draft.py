from fractions import Fraction
import gzip
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from premieresolve.model import Clip, Marker, MediaAsset, Project, Sequence, Time, Track
from premieresolve.readers.premiere import read_premiere_project
from premieresolve.writers.premiere import write_premiere_project


class PremiereMarkerDraftTests(unittest.TestCase):
    def test_sequence_markers_are_reported_not_written(self) -> None:
        rate = Fraction(25)
        marker = Marker(
            Time.at_rate(30, rate), name="Scene", comment="Slate", color="Red",
            duration=Time.at_rate(2, rate), custom_data="custom",
        )
        clip = Clip(
            "c", "a", Time.at_rate(0, rate), Time.at_rate(50, rate),
            source_in=Time.at_rate(0, rate), source_out=Time.at_rate(50, rate),
        )
        project = Project(
            "p", "project",
            assets=(MediaAsset("a", "camera", "/media/camera.mov", video_frame_rate=rate),),
            sequences=(Sequence(
                "s", "cut", rate, 1920, 1080,
                tracks=(Track("v", "video", 0, clips=(clip,)),), markers=(marker,),
            ),),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cut.prproj"
            report = write_premiere_project(project, path, allow_lossy=True)
            self.assertTrue(report.succeeded, report.issues)
            with gzip.open(path, "rb") as stream:
                root = ET.parse(stream).getroot()
            sequence = next(node for node in root.findall("Sequence") if node.get("ObjectUID"))
            self.assertIsNone(sequence.find("MarkerOwner"))
            self.assertEqual(read_premiere_project(path).project.sequences[0].markers, ())
        self.assertIn("sequence-markers-not-written", {issue.code for issue in report.issues})
        self.assertIn("sequence-marker-color-not-mapped", {issue.code for issue in report.issues})
        self.assertIn("sequence-marker-custom-data-not-mapped", {issue.code for issue in report.issues})


if __name__ == "__main__":
    unittest.main()
