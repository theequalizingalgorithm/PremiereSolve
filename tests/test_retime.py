from fractions import Fraction
from pathlib import Path
import unittest

from premieresolve.retime import source_delta, speed_area
from scripts.calibrate_retime import analyze, intervals, score
from scripts.inspect_premiere_probe import inspect
from scripts.retime_models import models, power_area, power_position


class SpeedEnvelopeTests(unittest.TestCase):
    def test_unknown_sdk_precision_and_offset_are_not_inferred(self):
        rows = ['media,1,0,0,,,0,100,10', 'media,1,1,0,,,0,107,10',
                'timecode,1,0,,0,1,0,10,', 'timecode,1,1,,0,1,0,11,', 'media,1,2,0,,,1,0,0']
        result = inspect([row.split(',') for row in rows], {'0': 0, '1': 1}, Fraction(10))
        self.assertEqual(len(result['errors']), 1)
        media, timecode = result['channels'].values()
        self.assertTrue(media['changing_subframe_phase'])
        self.assertFalse(timecode['changing_subframe_phase'])
        self.assertEqual((media['floor_mismatches'], media['nearest_mismatches']), (1, 0))

    def test_power_integral_symmetry_and_velocities(self):
        for exponent in (.5, 1, 2, 4, 77, 10000):
            for fraction in (0, .1, .25, .5, .75, .9, 1):
                self.assertAlmostEqual(power_area(1 - fraction, exponent),
                                       .5 - fraction + power_area(fraction, exponent))
                if exponent == 1:
                    self.assertAlmostEqual(power_area(fraction, exponent), fraction ** 2 / 2)
            for entering, exiting in ((1, .25), (.25, 1), (-2, -.5), (-1, 1)):
                def position(time):
                    return power_position(time / 3, exponent, 5, 3, entering, exiting)

                self.assertEqual(position(0), 5)
                self.assertAlmostEqual(position(3), 5 + 1.5 * (entering + exiting))
                step = 1e-8
                self.assertAlmostEqual((position(step) - position(0)) / step, entering, delta=.0002)
                self.assertAlmostEqual((position(3) - position(3 - step)) / step, exiting, delta=.0002)
        for invalid in (0, -1, float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                power_area(.5, invalid)

    def test_model_families_do_not_force_source_clock_endpoint(self):
        for name, curve in models(1, .25, 74).items():
            self.assertEqual(curve(0), 0)
            self.assertAlmostEqual(curve(1), .4 if name == 'source-clock-power-2' else .625)
        self.assertNotIn('source-clock-power-2', models(-1, 1, 74))
        self.assertAlmostEqual(models(1, 0, 74)['hard-midpoint'](.75), .5)

    def test_measurements_and_split_isolation(self):
        rows = [dict(ticks=str(index), fraction=index / 4, probe=True, predictions={'model': value})
                for index, value in ((1, 2.25), (2, 3.75))]
        reports = [dict(id='project:clip', frames=rows, landmarks=[])]
        observations = [dict(id='project:clip', ticks=str(index), premiere_version='test', split='calibration',
                             source_frame=actual, displayed_frame=2, sampling='floor')
                        for index, actual in ((1, 2), (2, 3))]
        self.assertEqual(score(reports, []), {})
        result = score(reports, observations)['calibration']['model']
        self.assertEqual((result['maximum'], result['mean'], result['midpoint_mean']), (.75, .5, .75))
        self.assertAlmostEqual(result['rms'], .3125 ** .5)
        self.assertEqual(result['displayed_mismatches'], 1)
        observations[-1]['split'] = 'held-out'
        with self.assertRaisesRegex(ValueError, 'distinct projects'):
            score(reports, observations)

    def test_fractional_clock_and_unverified_combined_speed(self):
        ticks = 254016000000
        keys = [[str(time * ticks), str(value), str(code), '0', '50', '0', '50', '0']
                for time, value, code in ((0, 0, 6), (1, 1, 7), (2, 1.625, 8), (3, 1.875, 6))]
        context = dict(raw_keys=keys, interpreted_fps='60000/1001', sequence_fps='24000/1001',
                       record_seconds='0', trim_seconds='5/4', reverse=False, constant_speed='1', enabled=True)
        result = analyze(context, Fraction(1, 2))
        self.assertEqual([row['frame'] for row in result['frames']], [str(frame) for frame in range(-5, 18)])
        self.assertEqual(sum(row['probe'] for row in result['frames']), 12)
        self.assertEqual([row['fraction'] for row in result['landmarks']], [.1, .25, .5, .75, .9])
        for changes in ({'reverse': True}, {'constant_speed': '2'}):
            result = analyze({**context, **changes}, Fraction(1, 2))
            self.assertFalse(any(row['probe'] for row in result['frames']))

    def test_live_reference_probe_selection(self):
        folder = Path(__file__).resolve().parents[1] / 'docs' / 'refernce tests'
        path = next(folder.glob('Live Class Trending 02-2--*.prproj'), None)
        if not path:
            self.skipTest('Live Class reference unavailable')
        reports = list(intervals(path))
        self.assertEqual(len(reports), 20)
        probes = [row for item in reports for row in item['frames'] if row['probe']]
        self.assertEqual(len(probes), 51)
        peak = max(probes, key=lambda row: row['spread'])
        self.assertEqual(peak['frame'], '65')
        self.assertAlmostEqual(peak['predictions']['speed-bezier-100'] - peak['predictions']['speed-bezier-200'],
                               7.751397248, places=7)

    def test_linear_speed_on_nonlinear_time_axis(self):
        for controls in ((0, 0, 0, 0), (1, 1, 0, 0), (.3, .3, .8, .8)):
            for fraction in (0, .01, .25, .5, .99, 1):
                self.assertAlmostEqual(speed_area(fraction, controls), fraction ** 2 / 2, places=12)

    def test_smoothstep_and_reverse(self):
        controls = (1 / 3, 0, 2 / 3, 1)
        self.assertAlmostEqual(speed_area(.5, controls), .09375)
        self.assertAlmostEqual(source_delta(1, 2, -1, 1, controls), -.625)
        self.assertAlmostEqual(source_delta(2, 2, -1, 1, controls), 0)

    def test_matching_totals_do_not_prove_matching_positions(self):
        candidates = ((.74, 0, .26, 1), (.37, 0, .63, 1))
        for controls in candidates:
            self.assertAlmostEqual(source_delta(2, 2, 1, .25, controls), 1.25)
        self.assertNotAlmostEqual(*(source_delta(1, 2, 1, .25, controls) for controls in candidates))

    def test_invalid_time_axis(self):
        with self.assertRaises(ValueError):
            speed_area(.5, (1.1, 0, .7, 1))
