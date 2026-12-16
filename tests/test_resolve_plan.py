from fractions import Fraction
import json
import unittest

from premieresolve.converters.resolve_plan import plan_resolve
from premieresolve.model import (
    AudioBus, AudioSourceReference, Clip, ClipKind, MediaAsset, MulticamAngle,
    MulticamSource, Project, Sequence, SyncGroup, Time, Track,
)


class ResolvePlanTests(unittest.TestCase):
    def test_nested_multicam_and_indirect_audio_are_packaged_by_identity(self):
        rate = Fraction(24000, 1001)
        start, end = Time.at_rate(1, Fraction(48000)), Time(2)
        camera = MediaAsset("a", "camera.mov", audio_source_references=(
            AudioSourceReference("native", "0", "0", media_id="wav", native_sample_offset=-51),
        ))
        multicam = MulticamSource("mc", "Cameras", (
            MulticamAngle("one", "A", video_asset_id="a"),
            MulticamAngle("two", "B", video_asset_id="b"),
        ), sequence_id="source")
        source = Sequence("source", "Cameras", rate, 1920, 1080, is_multicam=True, tracks=(
            Track("camera", "video", 0, clips=(Clip("video", "a", start, end),)),
            Track("mix", "audio", 0, output_bus_id="bus", clips=(Clip("audio", "sound", start, end),)),
        ))
        nest = Sequence("nest", "Edit", rate, 1920, 1080, tracks=(
            Track("v", "video", 0, clips=(Clip("switched", None, start, end, kind=ClipKind.MULTICAM,
                                              multicam_source_id="mc", selected_video_angle="one"),)),
        ))
        edit = Sequence("edit", "Edit", rate, 1920, 1080, tracks=(
            Track("stack", "video", 0, clips=(Clip("cut", None, start, end, kind=ClipKind.NESTED_SEQUENCE,
                                                  nested_sequence_id="nest", enabled=False),)),
        ))
        project = Project("p", "test", native_format="prproj", sequences=(edit, nest, source),
                          assets=(camera, MediaAsset("b", "camera.mov"), MediaAsset("wav", "mic.wav"),
                                  MediaAsset("sound", "music.wav"), MediaAsset("unused", "camera.mov")),
                          multicam_sources=(multicam,), sync_groups=(SyncGroup("link", ("video", "audio")),),
                          audio_buses=(AudioBus("bus", "Master"),))
        plan = plan_resolve(project)
        self.assertEqual(plan.sequence_order, ("source", "nest", "edit"))
        self.assertEqual([item.editorial_id for item in plan.timelines], ["edit", "nest"])
        timeline = plan.timelines[0]
        self.assertEqual(timeline.sequence_ids, plan.sequence_order)
        self.assertEqual(timeline.media_ids, ("a", "b", "sound", "wav"))
        self.assertEqual(timeline.multicam_ids, ("mc",))
        self.assertEqual(timeline.sync_group_ids, ("link",))
        self.assertEqual(timeline.bus_ids, ("bus",))
        inventory = json.loads(json.dumps(plan.inventory()))
        self.assertEqual(len(inventory["media"]), 5)
        cut = inventory["sequences"][-1]["tracks"][0]["clips"][0]
        self.assertFalse(cut["enabled"])
        self.assertEqual(cut["record_frames"][0], "1/2002")

    def test_rejects_dangling_and_circular_dependencies(self):
        for target, error in (("missing", "Unknown"), ("edit", "Cyclic")):
            sequence = Sequence("edit", "Edit", Fraction(24), 1920, 1080, nested_sequence_ids=(target,))
            with self.assertRaisesRegex(ValueError, error):
                plan_resolve(Project("p", "test", sequences=(sequence,), native_format="prproj"))
