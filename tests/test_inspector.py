import gzip
from pathlib import Path
import tempfile
import unittest
import zipfile

from premieresolve.readers.archive_inspector import inspect_project


class InspectorTests(unittest.TestCase):
    def test_inspects_premiere_object_ids_and_sequences(self) -> None:
        xml = b"""<PremiereData>
          <Sequence ObjectID="1"><Name>Cut</Name></Sequence>
          <Clip ObjectID="2" ObjectRef="1"><FilePath>/media/a.mov</FilePath></Clip>
        </PremiereData>"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.prproj"
            with gzip.open(path, "wb") as stream:
                stream.write(xml)
            report = inspect_project(path)
        self.assertEqual(report.format, "prproj")
        self.assertEqual(report.sequence_names, ["Cut"])
        self.assertEqual(report.object_ids, 2)
        self.assertEqual(report.object_references, 1)
        self.assertEqual(report.media_paths, 1)

    def test_rejects_zip_member_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", "<Project/>")
                archive.writestr("../outside.xml", "<bad/>")
            with self.assertRaisesRegex(ValueError, "unsafe member path"):
                inspect_project(path)


if __name__ == "__main__":
    unittest.main()
