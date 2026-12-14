from fractions import Fraction
from pathlib import Path
import tempfile
import unittest
import zipfile

from premieresolve.model import Clip, MediaAsset, Project, Sequence, Time, Track
from premieresolve.readers.resolve import read_resolve_project
from premieresolve.versions import (
    PREMIERE_PROFILES, premiere_fingerprint, profile_for_source, read_resolve_version,
    select_writer_profile,
)
from premieresolve.writers.premiere import write_premiere_project


_METADATA = b"""<Root><Sm2MpTimelineClip><Name>Edit</Name><TimelineSharedHandle>
<Sm2Timeline DbId="timeline"/></TimelineSharedHandle></Sm2MpTimelineClip>
<Sm2Sequence DbId="sequence"><Parent>timeline</Parent>
<FrameRate>00000000000038400000000000000000</FrameRate>
<Resolution>00000000000007800000000000000438</Resolution></Sm2Sequence></Root>"""
_TIMELINE = b"""<Root><Sm2TiTrack DbId="v"><Type>0</Type><Sequence>sequence</Sequence>
<Items/></Sm2TiTrack></Root>"""


class SourceVersionTests(unittest.TestCase):
    def test_resolve_version_comment_is_read(self) -> None:
        header = b'<?xml version="1.0" encoding="UTF-8"?>\n<!--DbAppVer="21.2.1.0007" DbPrjVer="17"-->\n'
        version = read_resolve_version(header)
        self.assertEqual((version.application, version.version, version.project_version),
                         ("DaVinci Resolve", "21.2.1.0007", "17"))

    def test_missing_or_unrelated_header_is_not_guessed(self) -> None:
        self.assertIsNone(read_resolve_version(b"<project/>"))
        self.assertIsNone(read_resolve_version(None))

    def test_premiere_fingerprint_selects_the_matching_profile(self) -> None:
        validated = premiere_fingerprint({"VideoStream": "23"})
        native_2026 = premiere_fingerprint({"VideoStream": "22"})
        self.assertEqual(profile_for_source(validated).name, "premiere-class-23")
        self.assertEqual(profile_for_source(native_2026).name, "premiere-class-22")
        self.assertIsNone(profile_for_source(premiere_fingerprint({"VideoStream": "99"})))
        self.assertIsNone(profile_for_source(None))

    def test_writer_profile_follows_the_premiere_target(self) -> None:
        profile, exact = select_writer_profile("26")
        self.assertEqual((profile.name, exact), ("premiere-class-22", True))
        profile, exact = select_writer_profile("99")
        self.assertEqual((profile.name, exact), ("premiere-class-23", False))
        self.assertEqual(len(PREMIERE_PROFILES), 2)

    def test_resolve_reader_records_the_source_version(self) -> None:
        project = (
            '<?xml version="1.0" encoding="UTF-8"?>\n<!--DbAppVer="20.3.2.0009" DbPrjVer="15"-->\n'
            "<SM_Project/>"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.drp"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("project.xml", project)
                archive.writestr("MediaPool/Master/MpFolder.xml", _METADATA)
                archive.writestr("SeqContainer/timeline.xml", _TIMELINE)
            result = read_resolve_project(path)
        self.assertEqual(result.project.source_version.version, "20.3.2.0009")
        self.assertEqual(result.project.source_version.project_version, "15")

    def test_writer_uses_the_target_profile_for_video_streams(self) -> None:
        rate = Fraction(24)
        project = Project(
            "p", "project",
            assets=(MediaAsset("a", "clip.mov", "/media/clip.mov", video_frame_rate=rate),),
            sequences=(Sequence("s", "Edit", rate, 1920, 1080, tracks=(Track("v", "video", 0, clips=(
                Clip("c", "a", Time.at_rate(0, rate), Time.at_rate(24, rate),
                     source_in=Time.at_rate(0, rate), source_out=Time.at_rate(24, rate)),
            )),)),),
        )
        with tempfile.TemporaryDirectory() as directory:
            report = write_premiere_project(project, Path(directory) / "out.prproj", allow_lossy=True)
        self.assertEqual(report.writer_profile, "premiere-class-22")
        self.assertEqual(report.to_dict()["writer_profile"], "premiere-class-22")
        self.assertNotIn("writer-profile-fallback", {issue.code for issue in report.issues})


if __name__ == "__main__":
    unittest.main()
