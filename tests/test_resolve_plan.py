from fractions import Fraction
import json
import unittest

from premieresolve.converters.resolve_plan import plan_resolve
from premieresolve.audio_graph import signal_graph, trace_output
from premieresolve.model import (
    AudioBus, AudioSourceReference, Clip, ClipKind, MediaAsset, MulticamAngle,
    Effect, EffectParameter, Keyframe, MulticamSource, Project, Sequence, SyncGroup, Time, Track,
)


class ResolvePlanTests(unittest.TestCase):
    def test_historical_media_retains_original_and_associated_audio(self):
        clip = Clip('cut', 'original', Time(0), Time(1), historical_media_id='prior')
        edit = Sequence('edit', 'Edit', Fraction(24), 1920, 1080, tracks=(Track('video', 'video', 0, clips=(clip,)),))
        assets = (MediaAsset('original', 'current.mov'), MediaAsset('prior', 'old.mov', audio_source_references=(
            AudioSourceReference('audio', '0', '0', media_id='wav'),)), MediaAsset('wav', 'boom.wav'))
        def plan(items):
            return plan_resolve(Project('project', 'Edit', native_format='prproj', sequences=(edit,), assets=items))
        self.assertEqual(plan(assets).timelines[0].media_ids, ('original', 'prior', 'wav'))
        with self.assertRaisesRegex(ValueError, 'Unresolved media dependency'):
            plan(assets[:1])
        self.assertEqual(clip.media_id, 'original')

    def test_speaker_order_and_track_automation_survive_without_guessing_from_width(self):
        labels = ('C', 'L', 'R', 'RS', 'LS', 'LFE')
        key = Keyframe(Time(Fraction(1, 48000)), .25)
        fader = Effect('Fader', 'AudioFader', parameters=(EffectParameter('Volume', 1, (key,)),))
        lane = Track('channel', 'audio', 0, output_bus_id='mix', audio_effects=(fader,),
                     direct_audio_matrix=((0, (5, 0)),))
        sequence = Sequence('edit', 'Edit', Fraction(24), 1920, 1080, tracks=(lane,))
        for layout, expected in ((labels, '5.1'), (('0',) * 6, None)):
            graph = signal_graph(Project('id', 'Test', sequences=(sequence,), audio_buses=(AudioBus('mix', 'Main', layout),)))
            bus, = [node for node in graph['nodes'] if node['stage'] == 'bus']
            self.assertEqual(bus['layout'], expected)
            patch, = [edge for edge in graph['edges'] if edge['target'] == bus['id']]
            self.assertEqual([item['label'] for item in patch['assignments']], [layout[5], layout[0]])
            effect, = [node for node in graph['nodes'] if node['stage'] == 'effect']
            self.assertEqual(effect['controls'][0]['initial'], 1)
            curve, = effect['automation']
            self.assertEqual((curve['clock'], curve['keys'][0]['seconds']), ('sequence', '1/48000'))

    def test_graph_preserves_overlaps_inactive_paths_and_processing_order(self):
        def microphone(index):
            clip = Clip(str(index), 'wav', Time(index), Time(6), selected_audio_channels=(0,),
                        audio_gain_db=-3, effects=(Effect('clip insert'),))
            return Track(f'lane{index}', 'audio', index, clips=(clip,), muted=index == 2,
                         audio_effects=(Effect('track insert'),), direct_audio_matrix=((0, (3,)),),
                         output_bus_id='main')

        child = Sequence('child', 'Mix', Fraction(24), 1920, 1080, tracks=tuple(map(microphone, range(3))),
                         master_audio_effects=(Effect('limiter'),))
        cut = Clip('cut', None, Time(0), Time(4), Time(0), Time(4), kind=ClipKind.NESTED_SEQUENCE,
                   nested_sequence_id='child', sequence_output_channels=(3,))
        parent = Sequence('edit', 'Edit', Fraction(24), 1920, 1080, tracks=(Track('audio', 'audio', 0, clips=(cut,)),))
        project = Project('p', 'project', assets=(MediaAsset('wav', 'mic.wav', recording_channel_index=5),),
                          sequences=(parent, child), audio_buses=(AudioBus('main', 'Main'),))
        route = trace_output(child, cut, 3)
        self.assertEqual(route.status, 'routed')
        self.assertEqual(trace_output(child, cut, 4).status, 'unassigned')
        silent = Sequence('empty', 'Empty', Fraction(24), 1920, 1080, tracks=(
            Track('lane', 'audio', 0, direct_audio_matrix=((0, (3,)),)),))
        self.assertEqual(trace_output(silent, cut, 3).status, 'explicit-empty-track')
        unknown = Sequence('unknown', 'Unknown', Fraction(24), 1920, 1080, tracks=(
            Track('lane', 'audio', 0, clips=microphone(0).clips),))
        self.assertEqual(trace_output(unknown, cut, 3).status, 'unresolved')
        muted = Sequence('muted', 'Muted', Fraction(24), 1920, 1080, tracks=(microphone(2),))
        self.assertEqual(trace_output(muted, cut, 3).status, 'inactive')
        self.assertEqual([(item.start, item.end, item.inactive) for item in route.contributors],
                         [(0, 4, None), (1, 4, None), (2, 4, 'muted track')])
        graph = signal_graph(project)
        stages = {node['id']: node['stage'] for node in graph['nodes']}
        self.assertEqual(len(stages), len(graph['nodes']))
        for edge in graph['edges']:
            self.assertIn(edge['source'], stages)
            self.assertIn(edge['target'], stages)
        recordings = [edge for edge in graph['edges'] if edge['source'] == ('media', 'wav')]
        self.assertEqual([edge['physical_channels'] for edge in recordings], [(5,)] * 3)
        current = recordings[0]['target']
        path = []
        while current != ('output', 'child'):
            path.append(stages[current])
            current, = [edge['target'] for edge in graph['edges'] if edge['source'] == current]
        self.assertEqual(path, ['selection', 'clip-gain', 'effect', 'track', 'effect', 'patch', 'bus', 'master', 'effect'])
        json.dumps(graph)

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
