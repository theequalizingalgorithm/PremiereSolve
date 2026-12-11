from fractions import Fraction
from pathlib import Path
import tempfile
import unittest

from premieresolve.model import AudioSourceReference, Clip, MediaAsset, Project, Sequence, Time, Track
from premieresolve.writers.premiere import write_premiere_project


class PremiereAudioWarningTests(unittest.TestCase):
    def test_custom_audio_links_are_reported_in_draft(self) -> None:
        project = Project(
            "p", "project",
            assets=(MediaAsset("camera", "camera", "/media/camera.mov", audio_source_references=(
                AudioSourceReference("native", "1", "0", native_sample_offset=-25),
            )),),
            sequences=(Sequence("s", "cut", Fraction(24), 1920, 1080, tracks=(
                Track("v", "video", 0, clips=(
                    Clip("c", "camera", Time.at_rate(0, Fraction(24)),
                         Time.at_rate(24, Fraction(24))),
                )),
            )),),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cut.prproj"
            report = write_premiere_project(project, path, allow_lossy=True)
            self.assertTrue(report.succeeded)
        self.assertIn("custom-audio-references-not-exported", {i.code for i in report.issues})


if __name__ == "__main__":
    unittest.main()
