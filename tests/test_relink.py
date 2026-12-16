from pathlib import Path
from fractions import Fraction
import struct
import tempfile
import unittest
from unittest.mock import patch

from premieresolve.converters.relink import media_availability, reconcile_video_sizes, relink_missing_media
from premieresolve.model import MediaAsset, Project


class RelinkTests(unittest.TestCase):
    def test_special_character_matches_prefer_literal_and_reject_ambiguity(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for filename in ("A+B.wav", "A B.wav", "AB.wav", "C+D.wav", "E&F.mov", "GH.wav", "G H.wav"):
                (folder / filename).touch()
            project = Project("p", "edit", assets=tuple(
                MediaAsset(name, name, "/old/" + name)
                for name in ("A+B.wav", "C D.wav", "E%26F.mov", "G+H.wav")
            ))
            linked, warnings = relink_missing_media(project, folder)
            self.assertEqual([asset.path for asset in linked.assets], [
                str(folder / "A+B.wav"), str(folder / "C+D.wav"), str(folder / "E&F.mov"), "/old/G+H.wav",
            ])
            self.assertIn("variant", warnings[1])
            self.assertIn("multiple files", warnings[3])
            competing = Project("p", "edit", assets=(MediaAsset("one", "C+D.wav"), MediaAsset("two", "CD.wav")))
            self.assertIsNone(relink_missing_media(competing, folder)[0].assets[1].path)
            known = MediaAsset("one", "C+D.wav", str(folder / "C+D.wav"))
            competing = Project("p", "edit", assets=(known, MediaAsset("two", "CD.wav")))
            self.assertIsNone(relink_missing_media(competing, folder)[0].assets[1].path)

    def test_local_video_dimensions_only_replace_compatible_geometry(self):
        def box(tag, payload):
            return struct.pack(">I4s", len(payload) + 8, tag) + payload

        def track(width, height):
            matrix = struct.pack(">9i", 65536, 0, 0, 0, 65536, 0, 0, 0, 1 << 30)
            header = bytes(40) + matrix + struct.pack(">II", width << 16, height << 16)
            return box(b"trak", box(b"tkhd", header))

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.mov"
            asset = MediaAsset("media", path.name, str(path), video_frame_rate=Fraction(24), width=1920, height=1080)
            project = Project("project", "Edit", assets=(asset,))
            path.write_bytes(box(b"mdat", bytes(16)) + box(b"moov", track(3840, 2160) + track(0, 0)))
            changed, warnings = reconcile_video_sizes(project)
            self.assertEqual((changed.assets[0].width, changed.assets[0].height), (3840, 2160))
            self.assertIn("3840×2160", warnings[0])
            for payload in (box(b"moov", track(1080, 1920)), box(b"moov", track(1280, 720) + track(3840, 2160)),
                            b"\x00\x00\x00\x03moov", b"\x00\x00\x00\x01moov"):
                path.write_bytes(payload)
                self.assertEqual(reconcile_video_sizes(project)[0], project)

    def test_only_matching_files_use_search_budget(self):
        project = Project("p", "project", assets=(MediaAsset("shot", "shot.mov"),))
        with tempfile.TemporaryDirectory() as directory, patch("premieresolve.converters.relink._MAX_MEDIA_FILES", 1):
            for filename in ("other.mov", "shot.mov", "notes.txt"):
                (Path(directory) / filename).touch()
            linked, _ = relink_missing_media(project, directory)
            self.assertEqual(linked.assets[0].path, str((Path(directory) / "shot.mov").resolve()))
            with patch("premieresolve.converters.relink.os.walk") as walk:
                relink_missing_media(linked, directory)
                walk.assert_not_called()

    def test_multiple_roots_are_searched_together_without_double_counting_subfolders(self):
        project = Project("p", "project", assets=(
            MediaAsset("shot", "shot.mov", "/old/shot.mov"),
            MediaAsset("sound", "sound.wav", "/old/sound.wav"),
            MediaAsset("duplicate", "clip.mov", "/old/clip.mov"),
        ))
        with tempfile.TemporaryDirectory() as directory:
            camera = Path(directory) / "Camera"
            nested = camera / "Day 1"
            nested.mkdir(parents=True)
            audio = Path(directory) / "Audio"
            audio.mkdir()
            for path in (nested / "shot.mov", audio / "sound.wav", camera / "clip.mov", audio / "clip.mov"):
                path.touch()
            for roots in ((nested, camera, audio), (audio, camera, nested)):
                result, warnings = relink_missing_media(project, *roots)
                self.assertEqual(result.assets[0].path, str((nested / "shot.mov").resolve()))
                self.assertEqual(result.assets[1].path, str((audio / "sound.wav").resolve()))
                self.assertEqual(result.assets[2].path, "/old/clip.mov")
                self.assertIn("multiple files", warnings[-1])

    def test_moved_media_preserves_real_spelling_and_reports_unavailable_paths(self):
        project = Project("p", "project", assets=(
            MediaAsset("camera", "Interview", "/old/Shoot  /Café.MOV"),
            MediaAsset("missing", "missing.wav", "/old/missing.wav"),
        ))
        with tempfile.TemporaryDirectory() as directory:
            for folder in ("Shoot", "Backup"):
                media = Path(directory) / folder / "Cafe\u0301.mov"
                media.parent.mkdir()
                media.touch()
            result, warnings = relink_missing_media(project, directory)
            self.assertEqual(result.assets[0].path, str((Path(directory) / "Shoot" / media.name).resolve()))
            self.assertIn("normalized", warnings[0])
            self.assertEqual(media_availability(result), {
                "total": 2, "found": 1, "unavailable": [
                    {"name": "missing.wav", "path": "/old/missing.wav", "used_in_timeline": False},
                ],
            })

    def test_normalized_duplicate_names_stay_unlinked(self):
        project = Project("p", "project", assets=(MediaAsset("camera", "Clip.mov"),))
        with tempfile.TemporaryDirectory() as directory:
            for folder, filename in (("one", "CLIP.MOV"), ("two", "clip.mov")):
                media = Path(directory) / folder / filename
                media.parent.mkdir()
                media.touch()
            result, warnings = relink_missing_media(project, directory)
        self.assertIsNone(result.assets[0].path)
        self.assertIn("multiple files", warnings[0])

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
