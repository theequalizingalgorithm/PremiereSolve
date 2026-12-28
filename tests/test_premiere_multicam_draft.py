from fractions import Fraction
from dataclasses import replace
import gzip
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from premieresolve.model import (
    Clip, ClipKind, MediaAsset, MulticamAngle, MulticamSource, Project, ProjectBin,
    Sequence, Time, Track,
)
from premieresolve.writers.premiere import write_premiere_project
from premieresolve.readers.premiere import read_premiere_project


def _project(*, trim: bool = True, ambiguous: bool = False, coverage: bool = True) -> Project:
    rate = Fraction(24)
    camera = Clip(
        "camera", "media", Time.at_rate(0, rate), Time.at_rate(48 if coverage else 20, rate),
        source_in=Time.at_rate(0, rate), source_out=Time.at_rate(48 if coverage else 20, rate),
    )
    cut = Clip(
        "cut", None, Time.at_rate(0, rate), Time.at_rate(24, rate),
        source_in=Time.at_rate(12, rate) if trim else None,
        source_out=Time.at_rate(36, rate) if trim else None,
        multicam_source_id="multi", selected_video_angle="angle",
        kind=ClipKind.MULTICAM,
    )
    tracks = (Track("v", "video", 0, clips=(camera,)),)
    if ambiguous:
        tracks += (Track("v2", "video", 1, clips=(camera,)),)
    return Project(
        "p", "project",
        assets=(MediaAsset("media", "camera", "/shared/camera.mov", video_frame_rate=rate),),
        sequences=(
            Sequence("edit", "Edit", rate, 1920, 1080, tracks=(
                Track("edit-video", "video", 0, clips=(cut,)),
            )),
            Sequence("source", "Angles", rate, 1920, 1080, tracks=tracks, is_multicam=True),
        ),
        multicam_sources=(
            MulticamSource("multi", "Cameras", (MulticamAngle("angle", "A", "media"),),
                           sequence_id="source"),
        ),
    )


class PremiereMulticamDraftTests(unittest.TestCase):
    def test_audio_uses_its_own_angle_and_lane_and_preserves_recording_gaps(self) -> None:
        project = _project()
        edit, source = project.sequences
        cut = Clip(
            "sound", None, Time(Fraction(2)), Time(Fraction(3)),
            source_in=Time(Fraction(1, 2)), source_out=Time(Fraction(3, 2)),
            kind=ClipKind.MULTICAM, multicam_source_id="multi", selected_audio_lane=("B", 1),
        )
        route = Clip(
            "route", "recording", Time(Fraction(3, 4)), Time(Fraction(2)),
            source_in=Time(Fraction(1, 48000)), source_out=Time(Fraction(60001, 48000)),
            selected_audio_channels=(0,),
        )
        lane = Track("lane", "audio", 0, clips=(route,), multicam_audio_lane=("B", 1))
        edit = replace(edit, tracks=edit.tracks + (Track("sound", "audio", 0, clips=(cut,)),))
        recording = MediaAsset("recording", "audio", "/audio.wav", audio_sample_rate=48000,
                               audio_frame_count=24001, audio_channel_count=1)
        with tempfile.TemporaryDirectory() as directory:
            for ambiguous in (False, True):
                lanes = (lane, replace(lane, id="other", index=1)) if ambiguous else (lane,)
                updated = replace(project, assets=project.assets + (recording,), sequences=(
                    edit, replace(source, tracks=source.tracks + lanes),
                ))
                path = Path(directory) / f"{ambiguous}.prproj"
                report = write_premiere_project(updated, path, allow_lossy=True)
                self.assertTrue(report.succeeded, report.issues)
                clips = read_premiere_project(path).project.sequences[0].tracks[1].clips
                if ambiguous:
                    self.assertFalse(clips)
                    self.assertIn("omitted-clip-detail", {issue.code for issue in report.issues})
                else:
                    self.assertIn("multicam-audio-expanded", {issue.code for issue in report.issues})
                    self.assertEqual(len(clips), 1)
                    self.assertEqual(clips[0].record_start.seconds, Fraction(9, 4))
                    self.assertEqual(clips[0].record_end.seconds, Fraction(11, 4))
                    self.assertEqual(clips[0].source_in.seconds, Fraction(1, 48000))
                    self.assertEqual(clips[0].source_out.seconds, Fraction(24001, 48000))

    def test_explicit_multicam_video_writes_selected_track_and_warns(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "draft.prproj"
            report = write_premiere_project(_project(), path, allow_lossy=True)
            self.assertTrue(report.succeeded, report.issues)
            with gzip.open(path, "rb") as stream:
                root = ET.parse(stream).getroot()
        clips = [item.find("Clip") for item in root.findall("VideoClip")]
        multicam = [clip for clip in clips if clip is not None and clip.findtext("IsMulticam") == "true"]
        self.assertEqual(len(multicam), 1)
        self.assertEqual(multicam[0].findtext("SelectedTrackIndex"), "0")
        self.assertEqual(root.findtext("MasterClip/Node/Properties/Source.Monitor.Multicam.Enabled"), "true")
        self.assertIn("multicam-video-review", {issue.code for issue in report.issues})

    def test_missing_trim_or_ambiguous_angle_is_omitted_and_reported(self) -> None:
        for project in (_project(trim=False), _project(ambiguous=True)):
            with self.subTest(project=project), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "draft.prproj"
                report = write_premiere_project(project, path, allow_lossy=True)
                self.assertTrue(report.succeeded, report.issues)
                with gzip.open(path, "rb") as stream:
                    root = ET.parse(stream).getroot()
                self.assertFalse(any(
                    item.findtext("Clip/IsMulticam") == "true"
                    for item in root.findall("VideoClip")
                ))
                self.assertTrue(any(
                    issue.code == "clip-kind-not-exported" and "unmapped-multicam" in issue.message
                    for issue in report.issues
                ))
                detail = next(issue for issue in report.issues if issue.code == "omitted-clip-detail")
                self.assertEqual(detail.location, "edit/edit-video/cut")
                self.assertIn("timeline seconds 0 to 1", detail.message)

    def test_source_track_gaps_are_retained_and_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "draft.prproj"
            report = write_premiere_project(_project(coverage=False), path, allow_lossy=True)
            self.assertTrue(report.succeeded, report.issues)
            with gzip.open(path, "rb") as stream:
                root = ET.parse(stream).getroot()
            self.assertTrue(any(
                item.findtext("Clip/IsMulticam") == "true"
                for item in root.findall("VideoClip")
            ))
        self.assertIn("multicam-source-track-gaps", {issue.code for issue in report.issues})

    def test_relative_media_path_is_written_as_a_reported_relink_need(self) -> None:
        project = _project()
        project = replace(project, assets=(replace(project.assets[0], path="camera/clip.mov"),))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "draft.prproj"
            blocked = write_premiere_project(project, path)
            self.assertFalse(blocked.succeeded)
            self.assertFalse(path.exists())
            report = write_premiere_project(project, path, allow_lossy=True)
            self.assertTrue(report.succeeded)
            self.assertIn("media-path-not-located", {issue.code for issue in report.issues})
            self.assertTrue(any("absolute path" in issue.message for issue in report.issues))

    def test_disabled_track_and_name_survive_export(self) -> None:
        project = _project()
        sequence = project.sequences[1]
        disabled = replace(sequence.tracks[0], enabled=False, name='Alternate + wide')
        project = replace(project, sequences=(project.sequences[0], replace(
            sequence, tracks=(disabled,)
        )))
        with tempfile.TemporaryDirectory() as directory:
            report = write_premiere_project(project, Path(directory) / "draft.prproj",
                                            allow_lossy=True)
            restored = read_premiere_project(Path(directory) / 'draft.prproj').project
        self.assertTrue(report.succeeded)
        lane, = [track for edit in restored.sequences for track in edit.tracks if track.name == disabled.name]
        self.assertTrue(lane.muted)

    def test_omission_details_are_bounded(self) -> None:
        project = _project(trim=False)
        sequence = project.sequences[0]
        track = sequence.tracks[0]
        clip = track.clips[0]
        clips = tuple(replace(
            clip, id=f"cut-{i}", record_start=Time.at_rate(i * 24, 24),
            record_end=Time.at_rate((i + 1) * 24, 24),
        ) for i in range(201))
        project = replace(project, sequences=(replace(
            sequence, tracks=(replace(track, clips=clips),)
        ), project.sequences[1]))
        with tempfile.TemporaryDirectory() as directory:
            report = write_premiere_project(project, Path(directory) / "draft.prproj",
                                            allow_lossy=True)
        self.assertTrue(report.succeeded)
        self.assertEqual(sum(issue.code == "omitted-clip-detail" for issue in report.issues), 200)
        self.assertIn("omitted-clip-details-limited", {issue.code for issue in report.issues})

    def test_reports_unwritten_media_bins_and_inferred_clip_location(self) -> None:
        project = _project()
        source = project.sequences[1]
        track = source.tracks[0]
        clip = replace(track.clips[0], source_in=None, source_out=None)
        project = replace(
            project,
            assets=project.assets + (MediaAsset("unused", "microphone.wav", "/shared/microphone.wav"),),
            bins=(ProjectBin("bin", "Sources", asset_ids=("media", "unused")),),
            sequences=(project.sequences[0], replace(
                source, tracks=(replace(track, clips=(clip,)),)
            )),
        )
        with tempfile.TemporaryDirectory() as directory:
            report = write_premiere_project(project, Path(directory) / "draft.prproj",
                                            allow_lossy=True)
        self.assertTrue(report.succeeded, report.issues)
        codes = {issue.code for issue in report.issues}
        self.assertIn("media-pool-items-not-exported", codes)
        self.assertNotIn("project-bin-hierarchy-not-exported", codes)
        detail = next(issue for issue in report.issues if issue.code == "source-range-inferred-detail")
        self.assertEqual(detail.location, "source/v/camera")

    def test_inferred_source_range_details_are_bounded(self) -> None:
        project = _project()
        source = project.sequences[1]
        track = source.tracks[0]
        camera = track.clips[0]
        clips = tuple(replace(
            camera, id=f"camera-{i}", record_start=Time.at_rate(i * 24, 24),
            record_end=Time.at_rate((i + 1) * 24, 24), source_in=None, source_out=None,
        ) for i in range(21))
        project = replace(project, sequences=(project.sequences[0], replace(
            source, tracks=(replace(track, clips=clips),)
        )))
        with tempfile.TemporaryDirectory() as directory:
            report = write_premiere_project(project, Path(directory) / "draft.prproj",
                                            allow_lossy=True)
        self.assertTrue(report.succeeded, report.issues)
        self.assertEqual(sum(i.code == "source-range-inferred-detail" for i in report.issues), 20)
        self.assertIn("source-range-inferred-details-limited", {i.code for i in report.issues})


if __name__ == "__main__":
    unittest.main()
