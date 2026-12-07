import unittest

from pantry.domain import Problem
from pantry.usb_live import UsbLive


class DualUsbTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.live = UsbLive('test', clock=lambda: self.now)

    def feed(self, a=1000, b=-2000, n=10):
        for _ in range(n):
            self.now += 1.2
            self.live.accept_line('PANTRY_AB:%s,%s' % (a, b))

    def calibrated(self):
        self.feed()
        self.live.set_zero()
        # A: 100 counts/g. B: -25 counts/g. Same 230 g split differently.
        self.feed(19000, -3250)  # A carries 180 g, B carries 50 g
        self.live.calibrate(dict(stage='left', mass_g=230))
        self.feed(6000, -6500)   # A carries 50 g, B carries 180 g
        return self.live.calibrate(dict(stage='right', mass_g=230))

    def test_pair_zero_and_both_histories(self):
        self.feed()
        s = self.live.snapshot()
        self.assertTrue(s['dual'])
        self.assertEqual((s['zero'], s['zero_b']), (1000, -2000))
        self.feed(3000, -2500, n=1)
        s = self.live.snapshot()
        self.assertEqual((s['delta'], s['delta_b']), (2000, -500))
        self.assertEqual(s['samples'][-1]['delta_b'], -500)
        self.assertNotIn('weight_g', s)

    def test_two_positions_predict_independent_mass_and_zero(self):
        self.assertAlmostEqual(self.calibrated()['weight_g'], 230)
        self.feed(16000, -5750)  # New 300 g at center, 150 g on each support
        self.assertAlmostEqual(self.live.snapshot()['weight_g'], 300)
        self.feed(31000, -2000)  # Same 300 g all on A
        self.assertAlmostEqual(self.live.snapshot()['weight_g'], 300)
        self.feed(1000, -9500)   # Same 300 g all on B
        self.assertAlmostEqual(self.live.snapshot()['weight_g'], 300)
        self.feed()
        self.assertAlmostEqual(self.live.snapshot()['weight_g'], 0)
        self.live.set_zero()
        self.assertAlmostEqual(self.live.snapshot()['weight_g'], 0)
        self.assertTrue(self.live.snapshot()['calibration']['ready'])
        self.assertFalse(self.live.snapshot()['calibration']['reference_saved'])

    def test_identical_positions_and_dead_channel_cannot_calibrate(self):
        self.feed()
        self.feed(20000, -2000)
        self.live.calibrate(dict(stage='left', mass_g=230))
        with self.assertRaises(Problem):
            self.live.calibrate(dict(stage='right', mass_g=230))
        self.assertNotIn('weight_g', self.live.snapshot())

    def test_invalid_mass_missing_reference_and_moving_load(self):
        self.feed()
        self.feed(19000, -3250)
        for mass in (None, True, 0, float('nan'), float('inf'), 5001):
            with self.assertRaises(Problem):
                self.live.calibrate(dict(stage='left', mass_g=mass))
        with self.assertRaises(Problem):
            self.live.calibrate(dict(stage='right', mass_g=230))
        self.feed(6000, -6500, n=1)
        with self.assertRaises(Problem):
            self.live.calibrate(dict(stage='left', mass_g=230))

    def test_b_failure_and_staleness_hide_calibrated_weight(self):
        self.calibrated()
        count = self.live.count
        self.live.accept_line('PANTRY_AB:2000,8388607')
        s = self.live.snapshot()
        self.assertEqual(s['status'], 'error')
        self.assertIn('B', s['message'])
        self.assertIsNone(s['weight_g'])
        self.assertEqual(s['sample_count'], count)
        with self.assertRaises(Problem):
            self.live.calibrate(dict(stage='right', mass_g=230))
        self.feed(n=1)
        self.assertEqual(self.live.snapshot()['recent_count'], 1)
        self.now += 3.1
        self.assertEqual(self.live.snapshot()['status'], 'stale')
        self.assertIsNone(self.live.snapshot()['weight_g'])

    def test_malformed_partial_and_legacy_frames_never_fabricate_b(self):
        for line in ('PANTRY_AB:12,', 'PANTRY_AB:1,2,3', 'PANTRY_AB:4,nan', 'PANTRY_AB:4,8388608'):
            self.live.accept_line(line)
        self.assertEqual(self.live.count, 0)
        self.calibrated()
        self.live.accept_line('PANTRY_RAW:3000')
        s = self.live.snapshot()
        self.assertEqual(s['status'], 'error')
        self.assertTrue(s['calibration']['ready'])
        self.assertIsNone(s['weight_g'])
        with self.assertRaises(Problem):
            self.live.calibrate(dict(stage='left', mass_g=230))

    def test_long_gap_cannot_reuse_old_zero_samples(self):
        self.feed(n=9)
        self.now += 4
        self.feed(4000, 6000, n=1)
        self.assertIsNone(self.live.snapshot()['zero'])
        self.feed(4000, 6000, n=9)
        s = self.live.set_zero()
        self.assertEqual((s['zero'], s['zero_b']), (4000, 6000))
