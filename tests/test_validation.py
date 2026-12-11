from fractions import Fraction
import unittest

from premieresolve.model import (
    AudioBus,
    AudioChannel,
    AudioRouting,
    AudioSourceReference,
    Clip,
    ClipKind,
    MediaAsset,
    MulticamAngle,
    MulticamSource,
    Project,
    ProjectBin,
    Sequence,
    Time,
    Track,
)
from premieresolve.validation import validate_project


class ProjectValidationTests(unittest.TestCase):
    def test_detects_missing_associated_audio(self) -> None:
        project = Project("p", "project", assets=(
            MediaAsset("camera", "camera", audio_source_references=(
                AudioSourceReference("native", "1", "0", media_id="missing"),
            )),
        ))
        self.assertIn(
            "missing-associated-audio",
            {issue.code for issue in validate_project(project).errors},
        )

    def test_detects_missing_multicam_source_sequence(self) -> None:
        project = Project(
            "p", "project",
            multicam_sources=(MulticamSource("mc", "multicam", (), sequence_id="missing"),),
        )
        self.assertIn(
            "missing-multicam-sequence",
            {issue.code for issue in validate_project(project).errors},
        )

    def test_detects_dangling_media_and_multicam_angle_references(self) -> None:
        missing_media_clip = Clip(
            "clip-1", "missing-media", Time(Fraction(0)), Time(Fraction(24))
        )
        missing_angle_clip = Clip(
            "clip-2",
            None,
            Time(Fraction(24)),
            Time(Fraction(48)),
            selected_video_angle="missing-angle",
            multicam_source_id="mc-1",
            kind=ClipKind.MULTICAM,
        )
        project = Project(
            "project",
            "Project",
            sequences=(
                Sequence(
                    "sequence",
                    "Edit",
                    Fraction(24),
                    1920,
                    1080,
                    tracks=(
                        Track("v1", "video", 0, clips=(missing_media_clip, missing_angle_clip)),
                    ),
                ),
            ),
            multicam_sources=(
                MulticamSource("mc-1", "Interview", (MulticamAngle("angle-1", "A"),)),
            ),
        )

        result = validate_project(project)

        self.assertFalse(result.is_valid)
        self.assertEqual(
            {issue.code for issue in result.errors},
            {"missing-media", "missing-multicam-angle"},
        )

    def test_checks_channel_indexes_and_reports_unknown_layout(self) -> None:
        known_layout_clip = Clip(
            "clip-1",
            "media-1",
            Time(Fraction(0)),
            Time(Fraction(24)),
            audio_routing=AudioRouting((1,), (0,)),
        )
        unknown_layout_clip = Clip(
            "clip-2",
            "media-2",
            Time(Fraction(0)),
            Time(Fraction(24)),
            selected_audio_channels=(0,),
        )
        project = Project(
            "project",
            "Project",
            assets=(
                MediaAsset("media-1", "Stereo", audio_channels=(AudioChannel(0),)),
                MediaAsset("media-2", "Unknown"),
            ),
            sequences=(
                Sequence(
                    "sequence",
                    "Edit",
                    Fraction(24),
                    1920,
                    1080,
                    tracks=(
                        Track("a1", "audio", 0, clips=(known_layout_clip, unknown_layout_clip)),
                    ),
                ),
            ),
        )

        result = validate_project(project)

        self.assertFalse(result.is_valid)
        self.assertEqual([issue.code for issue in result.errors], ["missing-audio-channel"])
        self.assertEqual([issue.code for issue in result.warnings], ["unknown-audio-layout"])

    def test_valid_project_has_no_issues(self) -> None:
        project = Project(
            "project",
            "Project",
            assets=(MediaAsset("media", "Shot"),),
            sequences=(
                Sequence(
                    "sequence",
                    "Edit",
                    Fraction(24),
                    1920,
                    1080,
                    tracks=(
                        Track(
                            "v1",
                            "video",
                            0,
                            clips=(
                                Clip(
                                    "clip",
                                    "media",
                                    Time(Fraction(0)),
                                    Time(Fraction(24)),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )

        result = validate_project(project)

        self.assertTrue(result.is_valid)
        self.assertEqual(result.errors, ())
        self.assertEqual(result.warnings, ())

    def test_validates_audio_bus_and_output_channel_references(self) -> None:
        clip = Clip(
            "clip",
            "media",
            Time(Fraction(0)),
            Time(Fraction(24)),
            audio_routing=AudioRouting((1,), (2,), bus_id="unknown"),
        )
        invalid_output_clip = Clip(
            "clip-2",
            "media",
            Time(Fraction(24)),
            Time(Fraction(48)),
            audio_routing=AudioRouting((1,), (2,), bus_id="main"),
        )
        project = Project(
            "project",
            "Project",
            assets=(
                MediaAsset(
                    "media",
                    "Recorder",
                    audio_channels=(AudioChannel(0), AudioChannel(1)),
                ),
            ),
            sequences=(
                Sequence(
                    "sequence",
                    "Edit",
                    Fraction(24),
                    1920,
                    1080,
                    tracks=(
                        Track(
                            "a1",
                            "audio",
                            0,
                            output_bus_id="main",
                            clips=(clip, invalid_output_clip),
                        ),
                    ),
                ),
            ),
            audio_buses=(AudioBus("main", "Main", ("L", "R")),),
        )

        result = validate_project(project)

        self.assertEqual(
            {issue.code for issue in result.errors},
            {"missing-audio-bus", "missing-audio-output-channel"},
        )

    def test_validates_nested_sequences_and_bin_contents(self) -> None:
        nested_clip = Clip(
            "nested",
            None,
            Time(Fraction(0)),
            Time(Fraction(24)),
            nested_sequence_id="missing-sequence",
            kind=ClipKind.NESTED_SEQUENCE,
        )
        project = Project(
            "project",
            "Project",
            bins=(
                ProjectBin("bin", "Footage", asset_ids=("missing-asset",)),
            ),
            sequences=(
                Sequence(
                    "sequence",
                    "Edit",
                    Fraction(24),
                    1920,
                    1080,
                    tracks=(Track("v1", "video", 0, clips=(nested_clip,)),),
                ),
            ),
        )

        result = validate_project(project)

        self.assertEqual(
            {issue.code for issue in result.errors},
            {"missing-bin-asset", "missing-nested-sequence"},
        )


if __name__ == "__main__":
    unittest.main()
