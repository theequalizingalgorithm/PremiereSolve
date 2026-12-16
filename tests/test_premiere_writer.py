import base64
from fractions import Fraction
import gzip
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from premieresolve.model import Clip, ClipKind, Marker, MediaAsset, Project, ProjectBin, Sequence, Time, Track
from premieresolve.readers.premiere import read_premiere_project
from premieresolve.writers.premiere import write_premiere_project


class PremiereWriterTests(unittest.TestCase):
    def test_graphics_keep_independent_unicode_text_and_timing(self):
        titles = ("Café & tea\r第二行", "Next 🎬")
        cuts = tuple(Clip(str(index), None, Time(index), Time(index + 1), kind=ClipKind.TITLE,
                          title_text=text) for index, text in enumerate(titles))
        project = Project("project", "Titles", sequences=(Sequence(
            "edit", "Edit", Fraction(24), 1920, 1080, tracks=(Track("titles", "video", 0, clips=cuts),)),))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "graphics.prproj"
            report = write_premiere_project(project, path, allow_lossy=True)
            self.assertTrue(report.succeeded, report.issues)
            with gzip.open(path) as stream:
                root = ET.parse(stream).getroot()
            restored = read_premiere_project(path).project.sequences[0].tracks[0].clips
        self.assertEqual(root.findtext("Media/FilePath"), "1196574294")
        for text, record, original, cut in zip(titles, root.findall("ArbVideoComponentParam"), cuts, restored, strict=True):
            payload = base64.b64decode(record.findtext("StartKeyframeValue"))
            length = int.from_bytes(payload[312:316], "little")
            self.assertEqual(payload[316:316 + length].decode(), text)
            self.assertEqual((cut.kind, cut.title_text), (ClipKind.TITLE, text))
            self.assertEqual(cut.record_start.seconds, original.record_start.seconds)
            self.assertEqual(cut.record_end.seconds, original.record_end.seconds)

    def test_audio_gain_and_source_relative_fades(self):
        clip = Clip("cut", "music", Time(4), Time(7), Time(10), Time(13), audio_gain_db=-20,
                    fade_in=Time(Fraction(1, 2)), fade_out=Time(1))
        asset = MediaAsset("music", "music.wav", "/media/music.wav", audio_sample_rate=44100, audio_channel_count=2)
        track = Track("music-track", "audio", 0, clips=(clip,))
        project = Project("project", "Mix", assets=(asset,), sequences=(
            Sequence("edit", "Cut", Fraction(24), 1920, 1080, tracks=(track,)),))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mix.prproj"
            report = write_premiere_project(project, path, allow_lossy=True)
            self.assertTrue(report.succeeded, report.issues)
            with gzip.open(path) as stream:
                root = ET.parse(stream).getroot()
        cut = next(item for item in root.findall("AudioClip") if item.find("Clip/InPoint") is not None)
        self.assertAlmostEqual(float(cut.findtext("Gain")), 0.1)
        self.assertEqual(root.findtext("AudioFilterComponent/FilterMatchName"), "Internal Volume Stereo")
        self.assertEqual(root.findtext("AudioFilterComponent/AudioComponent/FrameRate"), "5760000")
        keys = root.findtext("AudioComponentParam[Name='Level']/Keyframes").rstrip(";").split(";")
        self.assertEqual([int(key.split(",")[0]) / 254016000000 for key in keys], [10, 10.5, 12, 13])
        self.assertEqual([float(key.split(",")[1]) for key in keys], [0, 0.177827939391, 0.177827939391, 0])

    def test_adjustment_layer_uses_synthetic_media_and_preserves_disabled_state(self):
        layer = Clip("layer", None, Time(2), Time(5), kind=ClipKind.ADJUSTMENT, enabled=False)
        project = Project("project", "Edit", sequences=(Sequence(
            "edit", "Cut", Fraction(24), 3840, 2160, tracks=(Track("top", "video", 0, clips=(layer,)),),
        ),))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "edit.prproj"
            report = write_premiere_project(project, path, allow_lossy=True)
            self.assertTrue(report.succeeded, report.issues)
            self.assertIn("adjustment-effects-not-mapped", {issue.code for issue in report.issues})
            with gzip.open(path) as stream:
                root = ET.parse(stream).getroot()
            actual = read_premiere_project(path).project
        self.assertEqual(root.findtext("MasterClip[IsAdjustmentLayer]/IsAdjustmentLayer"), "true")
        self.assertEqual(root.findtext("VideoClip[AdjustmentLayer]/AdjustmentLayer"), "true")
        self.assertEqual(root.findtext("VideoClipTrackItem/ClipTrackItem/IsMuted"), "true")
        chain_ref = root.find("VideoClipTrackItem/ClipTrackItem/ComponentOwner/Components").get("ObjectRef")
        chain = root.find(f"VideoComponentChain[@ObjectID='{chain_ref}']")
        self.assertEqual(chain.findtext("DefaultMotion"), "true")
        self.assertEqual(chain.findtext("DefaultOpacity"), "true")
        self.assertEqual(root.findtext("VideoStream/FrameRect"), "0,0,3840,2160")
        result = actual.sequences[0].tracks[0].clips[0]
        self.assertFalse(result.enabled)
        self.assertEqual(result.kind, ClipKind.ADJUSTMENT)
        self.assertEqual(result.source_out.seconds, 3)

    def test_discrete_audio_group_and_track_mixer(self) -> None:
        rate = Fraction(24)
        clip = Clip("cut", "wav", Time(0), Time(1), Time(0), Time(1), selected_audio_channels=(7,))
        project = Project("project", "Edit", assets=(
            MediaAsset("wav", "audio.wav", "/media/audio.wav", audio_sample_rate=48000,
                       audio_channel_count=10),
        ), sequences=(Sequence("edit", "Cut", rate, 1920, 1080, tracks=(
            Track("first", "audio", 0, clips=(clip,)),
        )),))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "edit.prproj"
            report = write_premiere_project(project, path, allow_lossy=True)
            self.assertTrue(report.succeeded, report.issues)
            with gzip.open(path) as stream:
                root = ET.parse(stream).getroot()
            actual = read_premiere_project(path).project
        self.assertEqual(actual.assets[0].audio_channel_count, 10)
        self.assertEqual(actual.sequences[0].tracks[0].clips[0].selected_audio_channels, (7,))
        self.assertEqual(root.findtext("SubClip/OrigChGrp"), "7")
        self.assertEqual(len(root.findall("AudioFader")), 2)
        self.assertEqual(len(root.findall("AudioMeter")), 2)
        self.assertEqual(len(root.findall("StereoToStereoPanProcessor")), 1)
        self.assertEqual(len(root.findall("DefaultPanProcessor")), 1)
        self.assertEqual(len(root.findall("ClipChannelVectorSerializer[ChannelType='0']")), 10)

    def test_loss_gate_and_structural_round_trip(self) -> None:
        rate = Fraction(25)
        project = Project(
            "p", "project",
            bins=(ProjectBin("child", "Footage", parent_id="parent", asset_ids=("a",)),
                  ProjectBin("parent", "Master", sequence_ids=("s",), bin_ids=("child",))),
            assets=(MediaAsset("a", "Camera A", "/shared/Camera A/clip.mov",
                               video_frame_rate=rate, width=1920, height=1080),),
            sequences=(Sequence(
                "s", "Edit", rate, 1920, 1080,
                tracks=(
                    Track("v", "video", 0, clips=(Clip(
                        "video", "a", Time.at_rate(25, rate), Time.at_rate(75, rate),
                        source_in=Time.at_rate(50, rate), source_out=Time.at_rate(100, rate),
                    ),)),
                    Track("a", "audio", 0, clips=(Clip(
                        "audio", "a", Time.at_rate(25, rate), Time.at_rate(75, rate),
                        source_in=Time.at_rate(50, rate), source_out=Time.at_rate(100, rate),
                    ),)),
                ), record_origin=Time.at_rate(90_000, rate),
            ),),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output.prproj"
            blocked = write_premiere_project(project, path)
            self.assertFalse(blocked.succeeded)
            self.assertFalse(path.exists())
            report = write_premiere_project(project, path, allow_lossy=True)
            self.assertTrue(report.succeeded)
            self.assertFalse(report.has_losses, report.issues)
            with gzip.open(path, "rb") as stream:
                root = ET.parse(stream).getroot()
            ids = {e.get("ObjectID") for e in root if e.get("ObjectID")}
            objects = {element.get("ObjectID"): element for element in root if element.get("ObjectID")}
            groups = root.findall("Sequence/TrackGroups/TrackGroup/Second")
            self.assertEqual([objects[group.get("ObjectRef")].tag for group in groups],
                             ["VideoTrackGroup", "AudioTrackGroup", "DataTrackGroup"])
            self.assertEqual(root.findtext("DataTrackGroup/TrackGroup/FrameRate"),
                             root.findtext("VideoTrackGroup/TrackGroup/FrameRate"))
            self.assertIsNotNone(root.find("Sequence/PersistentGroupContainer/LinkContainer"))
            self.assertIsNotNone(root.find("AudioClipTrack/AudioTrack/Panner"))
            self.assertEqual(root.findtext("AudioMixTrack/Track/ID"), "1")
            self.assertEqual(root.findtext("AudioClipTrack/ClipTrack/Track/ID"), "2")
            self.assertEqual(root.findtext("AudioTrackGroup/TrackGroup/NextTrackID"), "3")
            self.assertGreater(int(root.findtext("Project/NextID")),
                               max(int(node.text) for node in root.findall("MasterClip/Node/ID")))
            uids = {e.get("ObjectUID") for e in root if e.get("ObjectUID")}
            for element in root.iter():
                if element.get("ObjectRef"):
                    self.assertIn(element.get("ObjectRef"), ids)
                if element.get("ObjectURef"):
                    self.assertIn(element.get("ObjectURef"), uids)
            parsed = read_premiere_project(path).project
        self.assertEqual(len(parsed.sequences), 1)
        folders = {folder.name: folder for folder in parsed.bins}
        self.assertEqual(folders["Footage"].parent_id, folders["Master"].id)
        self.assertEqual(folders["Footage"].asset_ids, (parsed.assets[0].id,))
        self.assertEqual(folders["Master"].sequence_ids, (parsed.sequences[0].id,))
        self.assertEqual(parsed.sequences[0].zero_point.seconds, 3600)
        self.assertEqual(len(parsed.assets), 1)
        self.assertEqual(parsed.assets[0].path, "/shared/Camera A/clip.mov")
        self.assertEqual(parsed.assets[0].name, "Camera A")
        self.assertEqual([track.kind for track in parsed.sequences[0].tracks], ["video", "audio"])
        clip = parsed.sequences[0].tracks[0].clips[0]
        self.assertEqual(clip.record_start.in_rate(rate), 25)
        self.assertEqual(clip.record_end.in_rate(rate), 75)
        self.assertEqual(clip.source_in.in_rate(rate), 50)
        self.assertEqual(clip.source_out.in_rate(rate), 100)

    def test_nested_sequence_reference_round_trips(self) -> None:
        rate = Fraction(24)
        project = Project("p", "project", sequences=(
            Sequence("outer", "Edit", rate, 1920, 1080, tracks=(
                Track("v", "video", 0, clips=(Clip(
                    "nested", None, Time.at_rate(0, rate), Time.at_rate(24, rate),
                    nested_sequence_id="inner", kind=ClipKind.NESTED_SEQUENCE,
                ),)),
            )),
            Sequence("inner", "Nested", rate, 1920, 1080, markers=(Marker(Time(0), name="Start"),)),
        ))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output.prproj"
            report = write_premiere_project(project, path, allow_lossy=True)
            self.assertTrue(report.succeeded)
            parsed = read_premiere_project(path).project
        clip = parsed.sequences[0].tracks[0].clips[0]
        self.assertEqual(clip.kind, ClipKind.NESTED_SEQUENCE)
        self.assertEqual(clip.nested_sequence_id, parsed.sequences[1].id)
        self.assertEqual([marker.name for marker in clip.markers], ["Start"])
        self.assertFalse(parsed.sequences[0].markers)
        self.assertIn("source-range-inferred", {issue.code for issue in report.issues})

    def test_never_overwrites_or_writes_media_without_path(self) -> None:
        rate = Fraction(24)
        project = Project("p", "project", assets=(MediaAsset("a", "camera"),), sequences=(
            Sequence("s", "Edit", rate, 1920, 1080, tracks=(
                Track("v", "video", 0, clips=(Clip(
                    "c", "a", Time.at_rate(0, rate), Time.at_rate(24, rate),
                ),)),
            )),
        ))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output.prproj"
            report = write_premiere_project(project, path)
            self.assertFalse(report.succeeded)
            self.assertFalse(path.exists())
            path.write_bytes(b"keep")
            report = write_premiere_project(project, path)
            self.assertFalse(report.succeeded)
            self.assertEqual(path.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
