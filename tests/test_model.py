from fractions import Fraction
import unittest

from premieresolve.model import (
    AudioRouting,
    Clip,
    ClipKind,
    Keyframe,
    Marker,
    MulticamAngle,
    MulticamSource,
    Sequence,
    SyncGroup,
    Time,
    Transition,
)


class ExactTimeModelTests(unittest.TestCase):
    def test_time_conversion_is_rational(self) -> None:
        time = Time.at_rate(1001, Fraction(30000, 1001))
        self.assertEqual(time.seconds, Fraction(1001 * 1001, 30000))
        self.assertEqual(time.in_rate(Fraction(30000, 1001)), Fraction(1001))

    def test_time_comparison_uses_seconds_across_frame_rates(self) -> None:
        one_second_at_24 = Time.at_rate(24, Fraction(24))
        one_second_at_ntsc = Time.at_rate(Fraction(30000, 1001), Fraction(30000, 1001))
        self.assertEqual(one_second_at_24.seconds, Fraction(1))
        self.assertEqual(one_second_at_ntsc.seconds, Fraction(1))

    def test_rejects_nonpositive_sequence_geometry(self) -> None:
        with self.assertRaises(ValueError):
            Sequence("s", "Sequence", Fraction(24), 0, 1080)

    def test_rejects_nonpositive_clip_duration(self) -> None:
        with self.assertRaises(ValueError):
            Clip("c", "m", Time(Fraction(3)), Time(Fraction(3)))

    def test_preserves_non_media_clip_references_explicitly(self) -> None:
        nested = Clip(
            "nested",
            None,
            Time(Fraction(0)),
            Time(Fraction(24)),
            nested_sequence_id="sequence-1",
            kind=ClipKind.NESTED_SEQUENCE,
        )
        multicam = Clip(
            "mc",
            None,
            Time(Fraction(24)),
            Time(Fraction(48)),
            selected_video_angle="angle-2",
            multicam_source_id="multicam-1",
            kind=ClipKind.MULTICAM,
        )
        self.assertEqual(nested.nested_sequence_id, "sequence-1")
        self.assertEqual(multicam.selected_video_angle, "angle-2")

    def test_rejects_nested_clip_without_sequence_reference(self) -> None:
        with self.assertRaisesRegex(ValueError, "reference exactly one sequence"):
            Clip(
                "nested",
                None,
                Time(Fraction(0)),
                Time(Fraction(24)),
                kind=ClipKind.NESTED_SEQUENCE,
            )

    def test_preserves_independent_audio_channel_routing(self) -> None:
        routing = AudioRouting((0, 2), (1, 0), bus_id="dialog")
        self.assertEqual(routing.source_channels, (0, 2))
        self.assertEqual(routing.output_channels, (1, 0))

    def test_rejects_mismatched_audio_channel_routing(self) -> None:
        with self.assertRaisesRegex(ValueError, "equal lengths"):
            AudioRouting((0, 1), (0,))

    def test_preserves_sync_offsets_and_keyframe_timing(self) -> None:
        sync = SyncGroup("sync-1", ("camera", "recorder"), (("recorder", Fraction(1, 48_000)),))
        keyframe = Keyframe(Time.at_rate(12, Fraction(24)), 1.5, "bezier")
        self.assertEqual(sync.offsets[0][1], Fraction(1, 48_000))
        self.assertEqual(keyframe.time.seconds, Fraction(1, 2))
        self.assertEqual(keyframe.interpolation, "bezier")

    def test_validates_multicam_angles_and_transitions(self) -> None:
        source = MulticamSource(
            "mc",
            "Interview",
            (
                MulticamAngle("a1", "Camera A"),
                MulticamAngle("a2", "Camera B"),
            ),
        )
        transition = Transition("Cross Dissolve", Time(Fraction(10)), Time(Fraction(12)))
        self.assertEqual(len(source.angles), 2)
        self.assertEqual(transition.record_end.seconds, Fraction(12))
        with self.assertRaisesRegex(ValueError, "must be unique"):
            MulticamSource(
                "duplicate",
                "Invalid",
                (MulticamAngle("same", "A"), MulticamAngle("same", "B")),
            )

    def test_rejects_negative_marker_duration(self) -> None:
        with self.assertRaisesRegex(ValueError, "cannot be negative"):
            Marker(Time(Fraction(0)), duration=Time(Fraction(-1)))


if __name__ == "__main__":
    unittest.main()
