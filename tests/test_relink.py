from pathlib import Path
import tempfile
import unittest

from premieresolve.converters.relink import relink_missing_media
from premieresolve.model import MediaAsset, Project


class RelinkTests(unittest.TestCase):
    def test_finds_unique_missing_media_without_changing_original_project(self) -> None:
        project = Project(
            "p", "project", assets=(MediaAsset("a", "camera.mov", r"C:\old\camera.mov"),)
        )
        with tempfile.TemporaryDirectory() as directory:
            media = Path(directory) / "camera.mov"
            media.touch()
            result, warnings = relink_missing_media(project, directory)
            self.assertEqual(result.assets[0].path, str(media.resolve()))
        self.assertEqual(project.assets[0].path, r"C:\old\camera.mov")
        self.assertIn("verify", warnings[0])

    def test_ambiguous_names_are_not_relinked(self) -> None:
        project = Project("p", "project", assets=(MediaAsset("a", "camera.mov"),))
        with tempfile.TemporaryDirectory() as directory:
            for name in ("one", "two"):
                folder = Path(directory) / name
                folder.mkdir()
                (folder / "camera.mov").touch()
            result, warnings = relink_missing_media(project, directory)
        self.assertIsNone(result.assets[0].path)
        self.assertIn("multiple files", warnings[0])

    def test_duplicate_filenames_can_match_an_unambiguous_camera_folder(self) -> None:
        project = Project(
            "p", "project",
            assets=(MediaAsset("a", "Camera A", r"Z:\old\Camera A\clip.mov"),),
        )
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for name in ("Camera A", "Camera B"):
                (folder / name).mkdir()
                (folder / name / "clip.mov").touch()
            result, warnings = relink_missing_media(project, folder)
            self.assertEqual(
                result.assets[0].path, str((folder / "Camera A" / "clip.mov").resolve())
            )
        self.assertIn("folder and filename", warnings[0])
        self.assertIn("verify", warnings[0])

    def test_equal_folder_suffixes_remain_ambiguous(self) -> None:
        project = Project("p", "project", assets=(
            MediaAsset("a", "Camera A", r"Z:\old\Camera A\clip.mov"),
        ))
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for name in ("backup-one", "backup-two"):
                camera = folder / name / "Camera A"
                camera.mkdir(parents=True)
                (camera / "clip.mov").touch()
            result, warnings = relink_missing_media(project, folder)
        self.assertEqual(result.assets[0].path, r"Z:\old\Camera A\clip.mov")
        self.assertIn("multiple files", warnings[0])


if __name__ == "__main__":
    unittest.main()


class RelinkSystemFolderTests(unittest.TestCase):
    def test_macos_system_folders_are_skipped_instead_of_aborting(self) -> None:
        project = Project("p", "project", assets=(MediaAsset("a", "camera.mov"),))
        with tempfile.TemporaryDirectory() as directory:
            system = Path(directory) / ".Spotlight-V100"
            system.mkdir()
            (system / "camera.mov").touch()
            media = Path(directory) / "Shoot" / "camera.mov"
            media.parent.mkdir()
            media.touch()
            result, warnings = relink_missing_media(project, directory)
        self.assertEqual(result.assets[0].path, str(media.resolve()))
        self.assertFalse(any("could not be read" in w for w in warnings))

    def test_unreadable_folder_is_reported_not_fatal(self) -> None:
        project = Project("p", "project", assets=(MediaAsset("a", "camera.mov"),))
        with tempfile.TemporaryDirectory() as directory:
            locked = Path(directory) / "Locked"
            locked.mkdir()
            (locked / "camera.mov").touch()
            locked.chmod(0)
            try:
                result, warnings = relink_missing_media(project, directory)
            finally:
                locked.chmod(0o755)
        if result.assets[0].path is None:  # running as root can still read the folder
            self.assertTrue(any("could not be read" in w for w in warnings))
