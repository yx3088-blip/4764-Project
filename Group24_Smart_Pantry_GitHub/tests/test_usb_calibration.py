import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pantry.domain import Problem
from pantry.usb_live import UsbLive
from pantry.usb_calibration import load_profile


class CalibrationPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name)/'usb_calibration.json'
        self.now = 0.0
        self.live = self.new()

    def new(self):
        return UsbLive('test', clock=lambda:self.now, calibration_path=self.path)

    def feed(self, a=1000, b=-2000, n=10):
        for _ in range(n):
            self.now += 1.2
            self.live.accept_line('PANTRY_AB:%s,%s' % (a,b))

    def calibrate(self):
        self.feed()
        self.live.set_zero()
        self.feed(19000,-3250)
        self.live.calibrate(dict(stage='left',mass_g=230))
        self.assertFalse(self.path.exists())
        self.feed(6000,-6500)
        self.live.calibrate(dict(stage='right',mass_g=230))

    def test_restart_preserves_zero_and_weights_with_goods_already_on_tray(self):
        self.calibrate()
        profile = load_profile(self.path)
        revision = self.live.snapshot()['calibration']['revision']
        self.live = self.new()
        self.assertTrue(self.live.snapshot()['calibration']['loaded'])
        self.assertEqual(self.live.snapshot()['calibration']['revision'],revision)
        self.feed(16000,-5750, n=20)
        s = self.live.snapshot()
        self.assertEqual((s['zero'],s['zero_b']), (profile['zero'],profile['zero_b']))
        self.assertAlmostEqual(s['weight_g'],300)
        self.assertTrue(s['calibration']['saved'])

    def test_tare_preserves_sensitivities_and_persists_new_offsets(self):
        self.calibrate()
        before = load_profile(self.path)
        # A small changed tray preload: explicit empty-tray tare, not auto tare.
        self.feed(1100,-2050)
        self.live.set_zero()
        after = load_profile(self.path)
        self.assertEqual(before['coefficients'],after['coefficients'])
        self.assertNotEqual(before['revision'],after['revision'])
        self.live = self.new()
        self.feed(16100,-5800)
        self.assertAlmostEqual(self.live.snapshot()['weight_g'],300)

    def test_reset_explicitly_removes_saved_profile(self):
        self.calibrate()
        self.live.reset_calibration()
        self.assertFalse(self.path.exists())
        self.assertNotIn('weight_g',self.live.snapshot())
        self.live = self.new()
        self.assertFalse(self.live.snapshot()['calibration']['ready'])
        self.feed()
        self.assertEqual(self.live.snapshot()['zero'],1000)

    def test_corrupted_file_never_silently_zeroes_loaded_tray(self):
        self.calibrate()
        data = json.loads(self.path.read_text())
        data['zero'] = 7000
        self.path.write_text(json.dumps(data))
        self.live = self.new()
        self.feed(16000,-5750)
        s = self.live.snapshot()
        self.assertEqual(s['status'],'calibration_error')
        self.assertFalse(s['calibration']['ready'])
        self.assertIsNone(s['zero'])
        self.assertNotIn('weight_g',s)
        self.live.reset_calibration()
        self.feed()
        self.assertEqual(self.live.snapshot()['status'],'live')

    def test_failed_atomic_save_preserves_previous_file_and_live_profile(self):
        self.calibrate()
        before = self.path.read_bytes()
        revision = self.live.calibration_revision
        self.feed(1100,-2050)
        with patch('pantry.usb_calibration.os.replace',side_effect=OSError('disk full')):
            with self.assertRaises(Problem):
                self.live.set_zero()
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(self.live.calibration_revision,revision)
        self.assertEqual(self.live.zero,1000)
        self.assertEqual(list(self.path.parent.glob('*.tmp')),[])
        self.live = self.new()
        self.feed(16000,-5750)
        self.assertAlmostEqual(self.live.snapshot()['weight_g'],300)

    def test_existing_profile_cannot_be_overwritten_by_accidental_left_click(self):
        self.calibrate()
        before = self.path.read_bytes()
        with self.assertRaises(Problem):
            self.live.calibrate(dict(stage='left',mass_g=230))
        self.assertEqual(self.path.read_bytes(),before)

    def test_old_single_channel_frame_preserves_profile_and_dual_can_recover(self):
        self.calibrate()
        before = self.path.read_bytes()
        self.live = self.new()
        self.live.accept_line('PANTRY_RAW:1000')
        self.assertEqual(self.live.snapshot()['status'], 'error')
        self.assertEqual(self.path.read_bytes(), before)
        self.feed(16000,-5750)
        self.assertAlmostEqual(self.live.snapshot()['weight_g'],300)
        self.assertTrue(self.live.snapshot()['calibration']['loaded'])
