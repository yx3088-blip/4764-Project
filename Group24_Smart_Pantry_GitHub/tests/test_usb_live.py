import importlib
import importlib.util
import json
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pantry.domain import Problem
from pantry.server import make_server


class LiveTests(unittest.TestCase):
    def live(self, **kwargs):
        self.assertIsNotNone(importlib.util.find_spec('pantry.usb_live'),
                             'USB readings need a separate live stream')
        return importlib.import_module('pantry.usb_live').UsbLive('test-port', **kwargs)

    def test_raw_readings_zero_and_signed_changes(self):
        now = [100.0]
        live = self.live(clock=lambda: now[0])
        live.accept_line('MicroPython boot banner')
        for raw in range(1000, 1010):
            live.accept_line('PANTRY_RAW:' + str(raw))
        s = live.snapshot()
        self.assertEqual(s['status'], 'live')
        self.assertEqual(s['sample_count'], 10)
        self.assertEqual(s['zero'], 1004.5)
        live.accept_line('PANTRY_RAW:2004')
        self.assertEqual(live.snapshot()['delta'], 999.5)
        live.accept_line('PANTRY_RAW:-1000')
        self.assertEqual(live.snapshot()['delta'], -2004.5)
        self.assertEqual(live.snapshot()['unit'], 'counts')
        self.assertNotIn('weight_g', live.snapshot())

    def test_no_reading_is_not_zero_and_bad_frames_do_not_become_samples(self):
        live = self.live()
        self.assertIsNone(live.snapshot()['delta'])
        for line in ('noise 123', 'PANTRY_RAW:nan', 'PANTRY_RAW:1.2',
                     'PANTRY_RAW:8388608', 'PANTRY_RAW:True'):
            live.accept_line(line)
        self.assertEqual(live.snapshot()['sample_count'], 0)
        with self.assertRaises(Problem):
            live.set_zero()
        live.accept_line('PANTRY_RAW:-1')
        self.assertEqual(live.snapshot()['raw'], -1)
        self.assertIsNone(live.snapshot()['delta'])

    def test_stale_error_and_recovery_cannot_present_old_data_as_live(self):
        now = [100.0]
        live = self.live(clock=lambda: now[0])
        for _ in range(10):
            live.accept_line('PANTRY_RAW:1000')
        now[0] += 4
        self.assertEqual(live.snapshot()['status'], 'stale')
        with self.assertRaises(Problem):
            live.set_zero()
        live.accept_line('PANTRY_ERROR:HX711 timeout')
        self.assertEqual(live.snapshot()['status'], 'error')
        live.accept_line('PANTRY_RAW:1100')
        self.assertEqual(live.snapshot()['status'], 'live')
        live.accept_line('PANTRY_RAW:8388607')
        self.assertEqual(live.snapshot()['status'], 'error')
        self.assertIn('range', live.snapshot()['message'].lower())

    def test_first_reading_timeout_and_zero_exclude_old_samples(self):
        now = [0.0]
        live = self.live(clock=lambda: now[0])
        now[0] = 21
        self.assertEqual(live.snapshot()['status'], 'error')
        for _ in range(9):
            live.accept_line('PANTRY_RAW:1000')
        now[0] += 4
        live.accept_line('PANTRY_RAW:2000')
        self.assertIsNone(live.snapshot()['zero'])
        for _ in range(9):
            live.accept_line('PANTRY_RAW:2000')
        self.assertEqual(live.snapshot()['zero'], 2000)
        self.assertEqual(live.snapshot()['status'], 'live')

    def test_termination_signals_release_capture_and_server(self):
        from pantry.server import main
        for signum in (signal.SIGTERM, getattr(signal, 'SIGHUP', signal.SIGTERM)):
            server = Mock()
            registered = {}
            def register(number, handler):
                registered[number] = handler
            def terminate():
                self.assertIn(signum, registered, 'Termination must enter normal cleanup')
                registered[signum](signum, None)
            server.serve_forever.side_effect = terminate
            with patch('pantry.server.make_server', return_value=server), \
                 patch('sys.argv', ['run.py']), patch('signal.signal', side_effect=register):
                main()
            server.app.usb_live.stop.assert_called_once()
            server.server_close.assert_called_once()

    def test_zero_uses_recent_samples_and_history_is_bounded(self):
        now = [0.0]
        live = self.live(clock=lambda: now[0])
        for n in range(600):
            now[0] += .2
            live.accept_line('PANTRY_RAW:' + str(1000 + n))
        s = live.set_zero()
        self.assertEqual(s['zero'], 1594.5)
        self.assertEqual(s['delta'], 4.5)
        self.assertLessEqual(len(s['samples']), 300)
        self.assertEqual(s['sample_count'], 600)
        self.assertGreater(s['samples'][-1]['elapsed_ms'], s['samples'][0]['elapsed_ms'])

    def test_real_subprocess_stdout_is_streamed_and_child_is_closed(self):
        children = []
        def fixture_process(_command, **kwargs):
            child = subprocess.Popen([sys.executable, '-u', '-c',
                "import time; print('boot'); [print('PANTRY_RAW:'+str(1000+i)) for i in range(12)]; time.sleep(30)"], **kwargs)
            children.append(child)
            return child
        live = self.live(popen=fixture_process)
        live.start()
        try:
            deadline = time.monotonic() + 5
            while live.snapshot()['sample_count'] < 12 and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual(live.snapshot()['sample_count'], 12)
            self.assertEqual(live.snapshot()['status'], 'live')
        finally:
            live.stop()
        self.assertIsNotNone(children[0].poll())
        self.assertEqual(live.snapshot()['status'], 'stopped')


class LiveHttpTests(unittest.TestCase):
    def test_authorized_live_stream_and_zero_do_not_change_inventory(self):
        with tempfile.TemporaryDirectory() as folder:
            server = make_server('127.0.0.1', 0, Path(folder)/'demo.db', True, 'test-live-token')
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            def request(path, body=None, authorized=True):
                headers = {'Content-Type': 'application/json'}
                if authorized:
                    headers['Authorization'] = 'Bearer test-live-token'
                req = Request('http://127.0.0.1:%s%s' % (server.server_port, path),
                              data=None if body is None else json.dumps(body).encode(), headers=headers)
                try:
                    response = urlopen(req, timeout=3)
                except HTTPError as error:
                    response = error
                return response.status, json.loads(response.read())
            try:
                status, disabled = request('/api/usb-live')
                self.assertEqual(status, 200)
                self.assertFalse(disabled['enabled'])
                self.assertEqual(request('/api/usb-live', authorized=False)[0], 401)
                self.assertEqual(request('/api/usb-live/zero', {}, False)[0], 401)
                before = request('/api/state')[1]
                module = importlib.import_module('pantry.usb_live')
                server.app.usb_live = module.UsbLive('test-port')
                self.assertEqual(request('/api/usb-live/zero', {})[0], 409)
                for i in range(15):
                    server.app.usb_live.accept_line('PANTRY_RAW:' + str(2000 + i))
                status, reading = request('/api/usb-live')
                self.assertEqual(status, 200)
                self.assertEqual(reading['raw'], 2014)
                self.assertEqual(request('/api/usb-live/zero', {})[1]['zero'], 2009.5)
                # Dual calibration uses the same auth boundary and cannot mutate inventory.
                self.assertEqual(request('/api/usb-live/calibrate', {}, False)[0], 401)
                for a, b, stage in ((1000,-2000,None),(19000,-3250,'left'),(6000,-6500,'right')):
                    for _ in range(10):
                        server.app.usb_live.accept_line('PANTRY_AB:%s,%s' % (a,b))
                    if stage:
                        status, result = request('/api/usb-live/calibrate', dict(stage=stage,mass_g=230))
                        self.assertEqual(status, 200)
                self.assertAlmostEqual(result['weight_g'], 230)
                after = request('/api/state')[1]
                for key in ('lanes', 'totals', 'events', 'intake'):
                    self.assertEqual(before[key], after[key])
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


if __name__ == '__main__':
    unittest.main()
