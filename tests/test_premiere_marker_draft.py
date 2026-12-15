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
            self.assertEqual(root.find("VideoClip/Clip/MarkerOwner/Markers").get("ObjectRef"),
                             collection.get("ObjectID"))
            entry = collection.find("Markers/Marker")
            record = objects[entry.find("Second").get("ObjectRef")]
            data = json.loads(record.findtext("DVAMarker"))["DVAMarker"]
            self.assertEqual(entry.findtext("First"), data["mMarkerID"])
            self.assertEqual(data["mType"], "Comment")
            restored, = read_premiere_project(path).project.sequences[0].markers
            self.assertEqual((restored.name, restored.comment, restored.color), ("Scene", "Slate", "Red"))
            self.assertEqual(restored.time.seconds, marker.time.seconds)
            self.assertEqual(restored.duration.seconds, marker.duration.seconds)
        self.assertNotIn("sequence-marker-color-not-mapped", {issue.code for issue in report.issues})
        self.assertIn("sequence-marker-custom-data-not-mapped", {issue.code for issue in report.issues})


if __name__ == "__main__":
    unittest.main()
