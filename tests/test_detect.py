import gzip
from pathlib import Path
import tempfile
import unittest
import zipfile

from premieresolve.detect import detect_format
from premieresolve.formats import ProjectFormat, UnsupportedFormatError


class DetectFormatTests(unittest.TestCase):
    def test_detects_premiere_project_by_gzip_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "misnamed.data"
            with gzip.open(path, "wb") as stream:
                stream.write(b'<?xml version="1.0"?><PremiereData/>')
            self.assertEqual(detect_format(path), ProjectFormat.PREMIERE)

    def test_detects_resolve_project_by_project_xml_member(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "anything.bin"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", "<Project/>")
            self.assertEqual(detect_format(path), ProjectFormat.RESOLVE_PROJECT)

    def test_detects_resolve_timeline_by_container_member(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "timeline.archive"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("SeqContainer/timeline.xml", "<Timeline/>")
            self.assertEqual(detect_format(path), ProjectFormat.RESOLVE_TIMELINE)

    def test_detects_drt_with_project_xml_and_timeline_members(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "timeline.drt"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", "<Project/>")
                archive.writestr("SeqContainer/timeline.xml", "<Timeline/>")
            self.assertEqual(detect_format(path), ProjectFormat.RESOLVE_TIMELINE)

    def test_rejects_unrecognized_zip(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "not-a-project.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("readme.txt", "no project data")
            with self.assertRaises(UnsupportedFormatError):
                detect_format(path)


if __name__ == "__main__":
    unittest.main()
