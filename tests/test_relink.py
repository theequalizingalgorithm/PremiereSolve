from pathlib import Path
from fractions import Fraction
import struct
import tempfile
import unittest
import wave
from unittest.mock import patch

from premieresolve.converters.relink import media_availability, reconcile_video_sizes, relink_missing_media, supplement_media
from premieresolve.model import MediaAsset, Project


class RelinkTests(unittest.TestCase):
    def test_auto_rejects_conflicts_and_does_not_break_ties_by_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for folder in ('A', 'B'):
                (root / folder).mkdir()
                with wave.open(str(root / folder / 'take.wav'), 'wb') as audio:
                    audio.setparams((2, 2, 48000, 0, 'NONE', ''))
                    audio.writeframes(bytes(480))
            for path, samples in [('/remote/A/take.wav', 120), (str(root / 'A/take.wav'), 90)]:
                asset = MediaAsset('id', 'take.wav', path, audio_frame_count=samples)
                project = Project('project', 'edit', assets=(asset,), native_format='prproj')
                result, status = supplement_media(project, root / 'edit.prproj')
                self.assertEqual(result, project)
                self.assertEqual(status['found'], 0)

    def test_recording_metadata_beats_conflicting_literal_and_unreadable_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, samples in [('take.wav', 55), ('Original.wav', 120)]:
                with wave.open(str(root / name), 'wb') as audio:
                    audio.setparams((2, 2, 48000, 0, 'NONE', ''))
                    audio.writeframes(bytes(samples * 4))
            (root / 'TAKE.wav').touch()
            asset = MediaAsset('id', 'take.wav', '/old/take.wav', previous_filenames=('Original.wav',),
                               audio_frame_count=120, audio_sample_rate=48000, audio_channel_count=2)
            project = Project('project', 'edit', assets=(asset,), native_format='prproj')
            linked, warnings = relink_missing_media(project, root, automatic=True)
            self.assertEqual(linked.assets[0].path, str(root / 'Original.wav'))
            self.assertIn('source properties and previous filename', warnings[0])

    def test_video_sample_count_disambiguates_same_name_and_geometry(self):
        def box(tag, data):
            return struct.pack('>I4s', len(data) + 8, tag) + data

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for folder, samples in [('A', 48), ('B', 96)]:
                (root / folder).mkdir()
                sizes = box(b'stsz', struct.pack('>III', 0, 100, samples))
                handler = box(b'hdlr', bytes(8) + b'vide')
                media = box(b'mdia', handler + box(b'minf', box(b'stbl', sizes)))
                (root / folder / 'clip.mov').write_bytes(box(b'moov', box(b'trak', media)))
            asset = MediaAsset('id', 'clip.mov', '/old/A/clip.mov', frame_count=96)
            project = Project('project', 'edit', assets=(asset,), native_format='prproj')
            linked, _ = relink_missing_media(project, root)
            self.assertEqual(linked.assets[0].path, str(root / 'B/clip.mov'))

    def test_already_linked_card_is_not_reused_for_an_offline_card(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            online = root / '0001.mov'
            online.touch()
            project = Project('project', 'edit', native_format='prproj', assets=(
                MediaAsset('offline', online.name, '/old/B/0001.mov'),
                MediaAsset('online', online.name, str(online))))
            linked, warnings = relink_missing_media(project, root, automatic=True)
            self.assertEqual(linked, project)
            self.assertIn('already linked', warnings[0])
            other = root / 'renamed' / online.name
            other.parent.mkdir()
            other.touch()
            linked, _ = relink_missing_media(project, root, automatic=True)
            self.assertEqual([asset.path for asset in linked.assets], [str(other), str(online)])

    def test_automatic_search_does_not_merge_different_camera_cards(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / '0001.mov').touch()
            project = Project('project', 'edit', native_format='prproj', assets=tuple(
                MediaAsset(card, '0001.mov', f'/old/{card}/0001.mov') for card in ('A', 'B')))
            linked, warnings = relink_missing_media(project, directory, automatic=True)
            self.assertEqual(linked, project)
            self.assertTrue(all('multiple original paths' in text for text in warnings))

    def test_premiere_duplicate_recordings_prefer_matching_audio_over_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for folder, samples in [('Day 1', 10), ('Renamed', 20)]:
                (root / folder).mkdir()
                with wave.open(str(root / folder / 'take.wav'), 'wb') as audio:
                    audio.setparams((2, 2, 48000, 0, 'NONE', ''))
                    audio.writeframes(bytes(samples * 4))
            project = Project('project', 'edit', native_format='prproj', assets=tuple(
                MediaAsset(str(count), 'take.wav', '/other/Day 1/take.wav', audio_frame_count=count)
                for count in (20, 30)))
            linked, warnings = relink_missing_media(project, root, automatic=True)
            self.assertEqual(linked.assets[0].path, str(root / 'Renamed/take.wav'))
            self.assertEqual(linked.assets[1].path, '/other/Day 1/take.wav')
            self.assertIn('conflict', warnings[1])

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
