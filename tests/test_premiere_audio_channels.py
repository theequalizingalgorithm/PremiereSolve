from fractions import Fraction
import gzip
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from premieresolve.model import AudioSourceReference, Clip, MediaAsset, Project, Sequence, Time, Track
from premieresolve.writers.premiere import write_premiere_project


class PremiereAudioChannelTests(unittest.TestCase):
    def test_routed_audio_clip_selects_its_recording_channel(self) -> None:
        rate = Fraction(24)
        project = Project(
            "p", "project",
            assets=(MediaAsset(
                "boom", "BOOM_007.wav", "/shared/BOOM_007.wav", audio_sample_rate=48_000,
                audio_source_references=(AudioSourceReference("info", "0", "0"),),
            ),),
            sequences=(Sequence(
                "s", "Edit", rate, 1920, 1080,
                tracks=(Track("a1", "audio", 0, clips=(Clip(
                    "boom-route", "boom", Time.at_rate(0, rate), Time.at_rate(24, rate),
                    source_in=Time.at_rate(0, rate), source_out=Time.at_rate(24, rate),
                    selected_audio_channels=(0,),
                ),)),),
            ),),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "routed.prproj"
            report = write_premiere_project(project, path, allow_lossy=True)
            self.assertTrue(report.succeeded)
            with gzip.open(path, "rb") as stream:
                root = ET.parse(stream).getroot()
        by_id = {e.get("ObjectID"): e for e in root if e.get("ObjectID")}
        contents = [e for e in root if e.tag == "SecondaryContent"]
        self.assertEqual(len(contents), 1)
        self.assertEqual(contents[0].findtext("ChannelIndex"), "0")
        audio_clip = next(e for e in root if e.tag == "AudioClip" and e.find("Clip/Source") is not None
                          and e.find("SecondaryContents") is not None)
        item = audio_clip.find("SecondaryContents/SecondaryContentItem")
        self.assertIsNotNone(item)
        self.assertIs(by_id[item.get("ObjectRef")], contents[0])
        source_ref = contents[0].find("Content").get("ObjectRef")
        self.assertEqual(source_ref, audio_clip.find("Clip/Source").get("ObjectRef"))


if __name__ == "__main__":
    unittest.main()
