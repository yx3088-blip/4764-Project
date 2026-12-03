import importlib.util
import tempfile
import unittest
from pathlib import Path

from pantry.domain import Store, Problem


class CausalReturnTests(unittest.TestCase):
    def test_addition_cannot_match_later_removal(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'test.db',demo=True)
            store.seed_demo()
            for seq,before,after in [(1,1000,1250),(2,1250,1000)]:
                store.ingest(dict(event_id='t:'+str(seq),device_id='t',sequence=seq,lane_id=1,revision=1,
                    before_g=before,after_g=after,captured_at='2026-11-30T01:00:00Z',source='simulator'))
            with self.assertRaises(Problem):
                store.resolve('t:1',dict(action='return',removal_id='t:2'))
            self.assertEqual([e['status'] for e in store.snapshot()['events']],['pending','pending'])


class FirmwareHealthTests(unittest.TestCase):
    def test_stuck_high_and_dropout_fail_visibly(self):
        from firmware.device_core import SensorWatchdog
        watchdog=SensorWatchdog(0,timeout_ms=1000)
        watchdog.check(999)
        with self.assertRaises(OSError):
            watchdog.check(1001)
        watchdog.observe(1100)
        watchdog.check(1500)
        with self.assertRaises(OSError):
            watchdog.check(2101)

    def test_queue_full_pauses_sampling_but_allows_drain(self):
        from firmware.sampling import Sampler
        from firmware.device_core import Outbox
        class Sensor:
            value=750
            def ready(self): return True
            def read_raw(self,timeout_ms=0): return self.value
        with tempfile.TemporaryDirectory() as folder:
            queue=Outbox(str(Path(folder)/'state'),'rack',limit=1)
            sensor=Sensor()
            lane=dict(id=1,revision=1,baseline_g=1000,unit_g=250)
            sampler=Sampler([(lane,sensor,dict(zero=0,counts_per_g=1))],queue,
                            lambda:'2026-11-30T01:00:00Z',0)
            for t in range(5): sampler.step(t*100)
            self.assertEqual(len(queue.pending),1)
            sensor.value=500
            for t in range(5,10): sampler.step(t*100)
            self.assertIn('Queue full',sampler.paused_reason)
            queue.ack(queue.pending[0]['event_id'])
            sampler.step(1500)
            self.assertEqual(len(queue.pending),0)
            self.assertTrue(sampler.paused_reason)

    def test_nonresponsive_sensor_pauses_and_discards_stale_window(self):
        from firmware.sampling import Sampler
        from firmware.device_core import Outbox
        class Sensor:
            online=True
            def ready(self): return self.online
            def read_raw(self,timeout_ms=0): return 750
        with tempfile.TemporaryDirectory() as folder:
            queue=Outbox(str(Path(folder)/'state'),'rack')
            sensor=Sensor()
            sampler=Sampler([(dict(id=1,revision=1,baseline_g=1000,unit_g=250),sensor,dict(zero=0,counts_per_g=1))],
                            queue,lambda:'2026-11-30T01:00:00Z',0)
            sampler.step(0)
            sensor.online=False
            sampler.step(3100)
            self.assertTrue(sampler.paused_reason)
            self.assertEqual(sampler.channels[0]['detector'].samples,[])
            self.assertFalse(queue.pending)


class StorageTests(unittest.TestCase):
    def test_io_error_does_not_initialize_empty_queue(self):
        from unittest.mock import patch
        from firmware.device_core import Outbox
        with patch('builtins.open',side_effect=OSError(5,'I/O error')):
            with self.assertRaises(OSError):
                Outbox('unused','rack')

    def test_generation_and_payload_schema_are_validated(self):
        import json
        from firmware.device_core import Outbox, digest
        with tempfile.TemporaryDirectory() as folder:
            path=str(Path(folder)/'state')
            q=Outbox(path,'rack')
            q.enqueue(1,1,1000,750,'2026-11-30T01:00:00Z','sensor')
            slot=Path(path+'.1')
            env=json.loads(slot.read_text())
            env['generation']=999
            slot.write_text(json.dumps(env))
            with self.assertRaises(ValueError): Outbox(path,'rack')
            payload=json.loads(env['payload']);payload['next_seq']=99
            env['payload']=json.dumps(payload)
            env['checksum']=digest(str(env['generation'])+':'+env['payload'])
            slot.write_text(json.dumps(env))
            with self.assertRaises(ValueError): Outbox(path,'rack')

    def test_queued_revision_must_match_active_config(self):
        from firmware.device_core import Outbox
        with tempfile.TemporaryDirectory() as folder:
            q=Outbox(str(Path(folder)/'state'),'rack')
            q.enqueue(1,1,1000,750,'2026-11-30T01:00:00Z','sensor')
            with self.assertRaises(ValueError):q.validate_lanes([dict(id=1,revision=2)])


class SupportedWeightTests(unittest.TestCase):
    def test_item_below_detection_range_is_rejected(self):
        from pantry.domain import normalize_nutrition
        with self.assertRaises(Problem):
            normalize_nutrition(dict(name='Tiny',unit_g=2,basis='per_item'))


class ConfigurationTests(unittest.TestCase):
    def test_partial_configuration_retains_custom_pin_map_for_later_lanes(self):
        from tools.configure_device import merge_lanes
        defaults=[dict(id=1,data_pin=18,clock_pin=17),dict(id=2,data_pin=9,clock_pin=8)]
        config=dict(lanes=[dict(id=1,data_pin=18,clock_pin=17),dict(id=2,data_pin=35,clock_pin=36)])
        first=merge_lanes(config,[dict(id=1,revision=1,baseline_g=500,unit_g=250)],defaults)
        self.assertEqual(len(first['lanes']),1)
        second=merge_lanes(first,[dict(id=1,revision=1,baseline_g=500,unit_g=250),dict(id=2,revision=1,baseline_g=300,unit_g=100)],defaults)
        self.assertEqual(second['lanes'][1]['data_pin'],35)
