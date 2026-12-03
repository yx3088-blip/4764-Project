import tempfile
import unittest
from pathlib import Path
from pantry.domain import Store, Problem, nytime
from pantry.simulator import Simulator


class RegressionTests(unittest.TestCase):
    def test_pending_events_survive_history_window(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'demo.db',demo=True)
            store.seed_demo()
            for seq in range(1,503):
                after=750 if seq%2 else 1000
                before=1000 if seq%2 else 750
                store.ingest(dict(event_id='t:'+str(seq),device_id='t',sequence=seq,lane_id=1,revision=1,
                    before_g=before,after_g=after,captured_at='2026-11-30T01:00:00Z',source='simulator'))
                if seq!=1:
                    store.resolve('t:'+str(seq),dict(action='dismiss'))
            self.assertIn('t:1',[e['id'] for e in store.snapshot()['events']])

    def test_dst_changes_keep_correct_new_york_day(self):
        self.assertEqual(nytime('2026-03-08T06:59:00Z').strftime('%H:%M %z'),'01:59 -0500')
        self.assertEqual(nytime('2026-03-08T07:00:00Z').strftime('%H:%M %z'),'03:00 -0400')
        self.assertEqual(nytime('2026-11-01T06:00:00Z').strftime('%H:%M %z'),'01:00 -0500')

    def test_saved_queue_survives_simulator_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'demo.db',demo=True)
            store.seed_demo()
            sim=Simulator(store)
            sim.action(dict(action='offline'))
            sim.action(dict(action='remove',lane_id=2))
            sim=Simulator(store)
            self.assertEqual(sim.status()['queued'],1)
            sim.action(dict(action='reconnect'))
            self.assertEqual(store.snapshot()['lanes'][1]['count'],5)

    def test_same_database_cannot_switch_modes(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'demo.db'
            Store(path,demo=True)
            with self.assertRaises(Problem):
                Store(path,demo=False)
