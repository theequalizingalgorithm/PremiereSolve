from contextlib import redirect_stdout
from dataclasses import replace
from fractions import Fraction
import gzip
import io
from pathlib import Path
from queue import Queue
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from premieresolve.cli import main
from premieresolve.desktop import PremiereSolveWindow
from premieresolve.model import ProjectBin, Time
from premieresolve.readers.premiere import read_premiere_project, TICKS_PER_SECOND
from premieresolve.readers.resolve import read_resolve_project
from premieresolve.readers.resolve_audio import read_audio_selector_words, read_keyed_dictionary
from premieresolve.readers.resolve_markers import _fields
from premieresolve.writers.resolve import write_resolve_project
from test_premiere_reader import _audio_bus_project_xml


def _linked_edit():
    second = TICKS_PER_SECOND
    xml = _audio_bus_project_xml().decode().replace('8475667200', str(second // 24))
    xml = xml.replace(str(8475667200 * 150), str(second * 2))
    xml = xml.replace('<InPoint>0</InPoint>', f'<InPoint>{second}</InPoint>')
    xml = xml.replace(f'<OutPoint>{second * 2}', f'<OutPoint>{second * 3}')
    xml = xml.replace('Camera A.mov', 'Café + A.mov')
    xml = xml.replace('</VideoStream>', f'<FrameRect>0,0,3840,2160</FrameRect><Duration>{second*4}</Duration></VideoStream>')
    xml = xml.replace('</AudioStream>', f'<Duration>{second*4}</Duration></AudioStream>')
    xml = xml.replace('<TrackItems/>', '<TrackItems><TrackItem ObjectRef="sound"/></TrackItems>')
    xml = xml.replace('</Sequence>', '''<PersistentGroupContainer><LinkContainer><Links>
        <Link ObjectRef="pair"/></Links></LinkContainer></PersistentGroupContainer></Sequence>''')
    return xml.replace('</PremiereData>', f'''
        <Link ObjectID="pair"><TrackItemGroup><TrackItems><TrackItem ObjectRef="timeline-item"/>
        <TrackItem ObjectRef="sound"/></TrackItems></TrackItemGroup></Link>
        <AudioClipTrackItem ObjectID="sound"><ClipTrackItem><TrackItem><Start>0</Start><End>{second*2}</End>
        </TrackItem><SubClip ObjectRef="sub"/></ClipTrackItem></AudioClipTrackItem>
        <SubClip ObjectID="sub"><Clip ObjectRef="cut"/></SubClip>
        <AudioClip ObjectID="cut"><Clip><Source ObjectRef="mic"/><InPoint>{second}</InPoint>
        <OutPoint>{second*3}</OutPoint></Clip><SecondaryContents><SecondaryContentItem ObjectRef="selection"/>
        </SecondaryContents></AudioClip>
        <AudioMediaSource ObjectID="mic"><MediaSource><Media ObjectURef="media-uid"/></MediaSource></AudioMediaSource>
        <SecondaryContent ObjectID="selection"><Content ObjectRef="mic"/><ChannelIndex>1</ChannelIndex></SecondaryContent>
        </PremiereData>''').encode()


class ResolveWriterTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.source = self.folder / 'Cut.prproj'
        self.source.write_bytes(gzip.compress(_linked_edit()))
        self.project = read_premiere_project(self.source).project

    def test_desktop_writes_reciprocal_links_and_preserves_source_trims(self):
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = Queue()
        window._export_worker(self.source, self.folder, '')
        kind, summary = window.result_queue.get_nowait()
        self.assertEqual(kind, 'export', summary)
        for suffix in ('drp', 'drt'):
            report = summary['resolve_archives'][suffix]
            self.assertTrue(report['succeeded'], report)
            path = Path(report['output_path'])
            with ZipFile(path) as archive:
                self.assertEqual('Gallery.xml' in archive.namelist(), suffix == 'drp')
                container, = [name for name in archive.namelist() if name.startswith('SeqContainer/')]
                root = ET.fromstring(archive.read(container))
                video = root.find('.//Sm2TiVideoClip')
                audio = root.find('.//Sm2TiAudioClip')
                self.assertEqual(video.findtext('MediaRef'), audio.findtext('MediaRef'))
                self.assertEqual(read_audio_selector_words(audio.findtext('VirtualAudioTrackBA')), (0x4002,))
                for item, peer in ((video, audio), (audio, video)):
                    payload = bytes.fromhex(item.findtext('FieldsBlob'))[9:]
                    for depth in range(3):
                        payload = next(value for key, kind, value in _fields(payload) if key == 1)
                    self.assertEqual(read_keyed_dictionary(payload), {'0': peer.get('DbId')})
            restored = read_resolve_project(path).project
            asset, = restored.assets
            self.assertEqual((asset.path, asset.width, asset.audio_channel_count), (r'C:\Media\Café + A.mov', 3840, 2))
            self.assertEqual(len(restored.sequences[0].tracks), 2)
            for track in restored.sequences[0].tracks:
                clip, = track.clips
                self.assertEqual((clip.record_start.seconds, clip.record_end.seconds,
                                  clip.source_in.seconds, clip.source_out.seconds), (0, 2, 1, 3))

    def test_unused_media_only_in_full_project(self):
        unused = replace(self.project.assets[0], id='unused', name='B.mov', path='/Volumes/Shoot/B.mov')
        project = replace(self.project, assets=(*self.project.assets, unused), bins=(
            ProjectBin('parent', 'Shoot'), ProjectBin('child', '../Extras', 'parent', ('unused',)),))
        for suffix in ('drp', 'drt'):
            path = self.folder / f'edit.{suffix}'
            write_resolve_project(project, path, allow_lossy=True)
            result = read_resolve_project(path).project
            self.assertEqual(unused.path in {item.path for item in result.assets}, suffix == 'drp')
            if suffix == 'drp':
                extras = next(item for item in result.bins if item.name == '../Extras')
                self.assertEqual(len(extras.asset_ids), 1)
                self.assertEqual(extras.parent_id, next(item.id for item in result.bins if item.name == 'Shoot'))

    def test_desktop_mixed_results_and_private_feedback(self):
        window = PremiereSolveWindow.__new__(PremiereSolveWindow)
        window.result_queue = Queue()
        edit = self.project.sequences[0]
        other = replace(edit, id='other', frame_rate=Fraction(25), tracks=())
        project = replace(self.project, sequences=(edit, other))
        with patch('premieresolve.desktop._read_source_project', return_value=(project, ('private note',))):
            for attempt in range(2):
                window._export_worker(self.source, self.folder, '')
                kind, summary = window.result_queue.get_nowait()
                self.assertEqual(kind, 'export', summary)
                self.assertFalse(summary['resolve_archives']['drp']['succeeded'])
                self.assertEqual([item['report']['succeeded'] for item in summary['timelines']], [True, False])
                feedback = Path(summary['feedback_path']).read_text()
                self.assertIn('Timeline 1:', feedback)
                self.assertIn('DRT: blocked: unsupported timeline frame rate', feedback)
                for private in ('Café', 'Interview', 'Slate', 'private note', str(self.folder)):
                    self.assertNotIn(private, feedback)
                self.assertIn('Interview', Path(summary['report_path']).read_text())
        self.assertEqual(len(list(self.folder.rglob('*.drt'))), 2)

    def test_cli_archive_references(self):
        path = self.folder / 'edit.drt'
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['convert', str(self.source), '--to', 'drt', '--allow-lossy',
                                   '--output', str(path)]), 0)
        with ZipFile(path) as archive:
            project = ET.fromstring(archive.read('project.xml').replace(b'ListMgt::', b'ListMgt__'))
            folder = ET.fromstring(archive.read('MediaPool/Master/MpFolder.xml'))
            pool = project.find('MediaPool/Sm2MediaPool')
            self.assertEqual(read_keyed_dictionary(bytes.fromhex(pool.findtext('FieldsBlob')))['RootFolderRef'],
                             folder.get('DbId'))
            handle = folder.find('.//Sm2Timeline')
            self.assertEqual(project.findtext('TimelineHandleVec/Element'), handle.get('DbId'))
            sequence = handle.find('Sequence/Sm2Sequence')
            reference = read_keyed_dictionary(bytes.fromhex(sequence.findtext('FieldsBlob')))['SeqRef']
            container = ET.fromstring(archive.read(f'SeqContainer/{reference}.xml'))
            self.assertEqual(reference, container.get('DbId'))
            self.assertEqual({track.findtext('Sequence') for track in container.iter('Sm2TiTrack')},
                             {sequence.get('DbId')})

    def test_fractional_rate_and_nonzero_origin(self):
        rate = Fraction(24000, 1001)
        original = self.project.sequences[0]
        tracks = tuple(replace(track, clips=tuple(replace(clip, record_start=Time.at_rate(12, rate),
            record_end=Time.at_rate(60, rate), source_in=Time.at_rate(24, rate), source_out=Time.at_rate(72, rate))
            for clip in track.clips)) for track in original.tracks)
        sequence = replace(original, frame_rate=rate, tracks=tracks, zero_point=Time.at_rate(86400, rate))
        project = replace(self.project, sequences=(sequence,), assets=(replace(self.project.assets[0], video_frame_rate=rate),))
        path = self.folder / 'fractional.drp'
        write_resolve_project(project, path, allow_lossy=True)
        restored = read_resolve_project(path).project.sequences[0]
        self.assertEqual(restored.record_origin.frames, 86400)
        self.assertEqual(restored.tracks[0].clips[0].record_start.frames, 12)

    def test_refuses_unsafe_exports_and_overwrite(self):
        path = self.folder / 'edit.drt'
        self.assertFalse(write_resolve_project(self.project, path).succeeded)
        sequence = replace(self.project.sequences[0], zero_point=Time(Fraction(1, 48)))
        with self.assertRaisesRegex(ValueError, 'whole-frame'):
            write_resolve_project(replace(self.project, sequences=(sequence,)), path, allow_lossy=True)
        self.assertFalse(path.exists())
        path.write_bytes(b'original')
        with self.assertRaises(FileExistsError):
            write_resolve_project(self.project, path, allow_lossy=True)
        self.assertEqual(path.read_bytes(), b'original')
