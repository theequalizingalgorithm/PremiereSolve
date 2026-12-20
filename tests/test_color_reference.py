from importlib.util import find_spec
import json
from pathlib import Path
import tempfile
import unittest

from premieresolve.color_reference import calibrate_control, calibration_chart, compare_frames


@unittest.skipUnless(find_spec('PIL'), 'Desktop image dependency not installed')
class ColorReferenceTests(unittest.TestCase):
    def test_calibration_requires_baseline_and_independent_validation(self):
        from PIL import Image, PngImagePlugin

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            chart = folder / 'chart.png'
            calibration_chart(chart)
            self.assertEqual(compare_frames(chart, chart)['size'], (1920, 1080))
            tags = PngImagePlugin.PngInfo()
            tags.add(b'sRGB', bytes([0]))
            for level in (10, 20, 30, 40):
                Image.new('RGB', (2, 2), (level, 0, 0)).save(folder / f'{level}.png', pnginfo=tags)
            config = dict(control='synthetic', source_value=1, peak_limit=1,
                          training=dict(premiere_neutral='10.png', resolve_neutral='10.png', premiere='20.png',
                                        candidates={'A': '20.png', 'B': '30.png'}),
                          validation=dict(premiere_neutral='30.png', resolve_neutral='30.png', premiere='40.png',
                                          candidates={'A': '40.png', 'B': '20.png'}))
            manifest = folder / 'sweep.json'

            def run():
                manifest.write_text(json.dumps(config))
                return calibrate_control(manifest)

            self.assertEqual(run()['measured_setting'], 'A')
            config['validation']['candidates']['A'] = '30.png'
            self.assertIsNone(run()['measured_setting'])
            config['validation']['resolve_neutral'] = '10.png'
            with self.assertRaisesRegex(ValueError, 'Neutral'):
                run()
            config['validation'] = config['training']
            with self.assertRaisesRegex(ValueError, 'different image'):
                run()

    def test_comparison_requires_matched_encoding_and_measures_each_channel(self):
        from PIL import Image, PngImagePlugin

        with tempfile.TemporaryDirectory() as directory:
            reference, candidate = (Path(directory) / name for name in ('before.png', 'after.png'))
            frame = Image.new('RGB', (2, 2), (20, 40, 60))
            tags = PngImagePlugin.PngInfo()
            tags.add(b'sRGB', bytes([0]))
            frame.save(reference, pnginfo=tags)
            self.assertIsNone(compare_frames(reference, reference)['changed_bounds'])
            frame.putpixel((1, 0), (24, 40, 60))
            frame.save(candidate, pnginfo=tags)
            result = compare_frames(reference, candidate)
            self.assertEqual(result['changed_bounds'], (1, 0, 2, 1))
            self.assertEqual(result['channels']['R'], dict(peak=4, rms=2, changed_pixels=1))
            self.assertEqual(result['channels']['G']['peak'], 0)
            frame.save(candidate)
            with self.assertRaisesRegex(ValueError, 'Missing ICC'):
                compare_frames(reference, candidate)
            frame.save(candidate, icc_profile=b'different profile')
            with self.assertRaisesRegex(ValueError, 'profiles differ'):
                compare_frames(reference, candidate)
