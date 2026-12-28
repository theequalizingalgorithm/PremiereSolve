from fractions import Fraction
import gzip
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from premieresolve.model import Clip, Marker, MediaAsset, Project, Sequence, Time, Track
from premieresolve.readers.premiere import read_premiere_project
from premieresolve.writers.premiere import write_premiere_project


class PremiereMarkerDraftTests(unittest.TestCase):
    def test_resolve_marker_notes_and_literal_media_filename(self):
        filename = "Café+100% & #2.wav"
        source = "/Volumes/Sounds/" + filename
        clip = Clip("clip", "audio", Time(0), Time(3), Time(0), Time(3))
        markers = (Marker(Time(1), name="Marker 6"), Marker(Time(2), name="Edit", comment="A+B & C\n🎬"))
        project = Project("p", "edit", native_format="drp", assets=(
            MediaAsset("audio", "Editor's label", source, audio_sample_rate=48000, audio_channel_count=2),
        ), sequences=(Sequence("s", "cut", Fraction(24), 1920, 1080, markers=markers,
                               tracks=(Track("a", "audio", 0, clips=(clip,)),)),))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "edit.prproj"
            report = write_premiere_project(project, path, allow_lossy=True)
            self.assertTrue(report.succeeded, report.issues)
            with gzip.open(path) as stream:
                root = ET.parse(stream).getroot()
        self.assertEqual(root.findtext("Media/Title"), filename)
        self.assertEqual(root.findtext("Media/FilePath"), source)
        self.assertEqual(root.findtext("Media/ActualMediaFilePath"), source)
        self.assertEqual(root.findtext("SubClip/Name"), "Editor's label")
        records = [json.loads(node.text)["DVAMarker"] for node in root.findall("Marker/DVAMarker")]
        self.assertEqual({item["mName"]: item["mComment"] for item in records},
                         {"Marker 6": "Marker 6", "Edit": "A+B & C\n🎬"})

    def test_sequence_marker_native_reference_and_payload(self) -> None:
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
            objects = {node.get("ObjectID"): node for node in root}
            collection = objects[sequence.find("MarkerOwner/Markers").get("ObjectRef")]
            self.assertIsNone(root.find("VideoClip/Clip/MarkerOwner"))
            entry = collection.find("Markers/Marker")
            record = objects[entry.find("Second").get("ObjectRef")]
            data = json.loads(record.findtext("DVAMarker"))["DVAMarker"]
            self.assertEqual(list(data), sorted(data))
            self.assertEqual(entry.findtext("First"), data["mMarkerID"])
            self.assertEqual(data["mType"], "Comment")
            restored, = read_premiere_project(path).project.sequences[0].markers
            self.assertEqual((restored.name, restored.comment, restored.color), ("Scene", "Slate", "Red"))
            self.assertEqual(restored.time.seconds, marker.time.seconds)
            self.assertEqual(restored.duration.seconds, marker.duration.seconds)
        self.assertNotIn("sequence-marker-color-not-mapped", {issue.code for issue in report.issues})
        self.assertEqual(restored.custom_data, 'custom')
        self.assertIn('sequence-marker-metadata', {issue.code for issue in report.issues})


if __name__ == "__main__":
    unittest.main()
