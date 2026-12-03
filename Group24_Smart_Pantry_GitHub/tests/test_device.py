import json
import random
import tempfile
import unittest
from pathlib import Path

from firmware.device_core import Detector, Outbox


class DeviceTests(unittest.TestCase):
    def test_noise_and_transient_touch_do_not_emit(self):
        d = Detector(1000, threshold=20)
        events = [d.feed(x) for x in [1000,1001,999,1000,1000,700,1000,1001,999,1000,1000]]
        self.assertFalse(any(events))

    def test_100_synthetic_actions_detected_once_each(self):
        rng = random.Random(24)
        d = Detector(1000, threshold=20)
        found = 0
        for action in range(100):
            target = 750 if action % 2 == 0 else 1000
            for _ in range(12):
                change = d.feed(target + rng.uniform(-.4,.4))
                if change:
                    found += 1
                    self.assertAlmostEqual(change[1], target, delta=.5)
                    d.accept(change[1])
        self.assertEqual(found, 100)

    def test_queue_restarts_and_acknowledges_in_order(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder)/'state.json')
            q = Outbox(path, 'rack')
            e = q.enqueue(1, 1, 1000, 750, '2026-11-30T01:00:00Z', 'sensor')
            q = Outbox(path, 'rack')
            self.assertEqual(q.pending[0], e)
            self.assertEqual(q.weight(1, 1, 1000), 750)
            with self.assertRaises(ValueError):
                q.ack('wrong')
            q.ack(e['event_id'])
            q = Outbox(path, 'rack')
            self.assertFalse(q.pending)
            self.assertEqual(q.enqueue(1,1,750,500,'2026-11-30T01:01:00Z','sensor')['sequence'],2)

    def test_full_queue_never_silently_drops_event(self):
        with tempfile.TemporaryDirectory() as folder:
            q = Outbox(str(Path(folder)/'state'), 'rack', limit=1)
            q.enqueue(1,1,1000,750,'2026-11-30T01:00:00Z','sensor')
            with self.assertRaises(OverflowError):
                q.enqueue(1,1,750,500,'2026-11-30T01:00:01Z','sensor')
            self.assertEqual(q.weight(1,1,1000), 750)

    def test_corrupt_latest_slot_recovers_previous_and_both_corrupt_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder)/'state')
            q = Outbox(path,'rack')
            e = q.enqueue(1,1,1000,750,'2026-11-30T01:00:00Z','sensor')
            q.ack(e['event_id'])
            Path(path + '.' + str(q.generation % 2)).write_text('truncated')
            self.assertEqual(Outbox(path,'rack').pending[0], e)
            for suffix in ('.0','.1'):
                Path(path+suffix).write_text('bad')
            with self.assertRaises(ValueError):
                Outbox(path,'rack')
