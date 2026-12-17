from contextlib import redirect_stderr
from fractions import Fraction
import io
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

from premieresolve.cli import main
from premieresolve.converters.media_inventory import media_inventory
from premieresolve.formats import ProjectFormat
from premieresolve.model import (
    AudioSourceReference, Clip, MediaAsset, Project, ProjectBin, Sequence, Time, Track,
)


class MediaInventoryTests(unittest.TestCase):
    def test_inventory_preserves_source_identity_and_aggregates_track_usage(self) -> None:
        rate = Fraction(24)
        project = Project("p", "project", native_format="drp", assets=(
            MediaAsset(
                "camera", "Camera A", r"Z:\Camera A\clip.mov",
                audio_source_references=(
                    AudioSourceReference(
                        "native-id", "1", "0", media_id="other", native_sample_offset=-25
                    ),
                    AudioSourceReference("unresolved", "2", "0"),
                ),
            ),
            MediaAsset("other", "Camera B", "/media/Camera B/CLIP.MOV"),
        ), bins=(ProjectBin("bin", "Cameras", asset_ids=("camera",)),), sequences=(
            Sequence("s", "Edit", rate, 1920, 1080, tracks=(
                Track("v", "video", 0, clips=(
                    Clip("v1", "camera", Time.at_rate(0, rate), Time.at_rate(24, rate)),
                    Clip("v2", "camera", Time.at_rate(24, rate), Time.at_rate(48, rate)),
                )),
                Track("a", "audio", 0, clips=(
                    Clip("a1", "camera", Time.at_rate(0, rate), Time.at_rate(24, rate)),
                )),
            )),
        ))
        inventory = media_inventory(project)
        self.assertEqual(inventory["media_count"], 2)
        camera, other = inventory["media"]
        self.assertEqual(camera["source_id"], "camera")
        self.assertEqual(camera["source_name"], "Camera A")
        self.assertEqual(camera["original_path"], r"Z:\Camera A\clip.mov")
        self.assertTrue(camera["duplicate_filename"])
        self.assertTrue(other["duplicate_filename"])
        self.assertEqual(camera["bins"], [{"id": "bin", "name": "Cameras"}])
        self.assertEqual(other["bins"], [])
        self.assertEqual(inventory["bins"][0]["name"], "Cameras")
        self.assertEqual(camera["audio_source_references"][0]["native_sample_offset"], -25)
        self.assertEqual(camera["audio_source_references"][0]["media_name"], "Camera B")
        self.assertEqual(camera["audio_source_references"][0]["media_path"], "/media/Camera B/CLIP.MOV")
        self.assertIsNone(camera["audio_source_references"][1]["media_name"])
        self.assertEqual(other["referenced_by"][0]["source_name"], "Camera A")
        self.assertEqual(
            [(entry["track_kind"], entry["clip_count"]) for entry in camera["uses"]],
            [("video", 2), ("audio", 1)],
        )
        self.assertEqual(other["uses"], [])

    def test_cli_writes_private_inventory_without_overwriting(self) -> None:
        project = Project("p", "project", native_format="drp", assets=(
            MediaAsset("camera", "Camera A", "/shared/camera.mov"),
        ))
        result = types.SimpleNamespace(project=project, warnings=("incomplete source",))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "inventory.json"
            with patch("premieresolve.cli.detect_format", return_value=ProjectFormat.RESOLVE_PROJECT), \
                    patch("premieresolve.readers.resolve.read_resolve_project", return_value=result):
                self.assertEqual(main(["media-inventory", "source.drp", "--output", str(path)]), 0)
                data = json.loads(path.read_text())
                self.assertEqual(data["media"][0]["source_name"], "Camera A")
                self.assertEqual(data["reader_warnings"], ["incomplete source"])
                with redirect_stderr(io.StringIO()):
                    self.assertEqual(main(["media-inventory", "source.drp", "--output", str(path)]), 2)
            self.assertEqual(json.loads(path.read_text()), data)


if __name__ == "__main__":
    unittest.main()
