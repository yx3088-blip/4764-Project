import tempfile
import unittest
from pathlib import Path

from pantry.domain import Store, Problem, normalize_nutrition


def product(**overrides):
    value = dict(name='Oat drink', unit_g=250, basis='per_serving', servings=2,
                 net_g=240, calories=60, sugar_g=3, caffeine_mg=None)
    value.update(overrides)
    return value


class DomainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Store(Path(self.tmp.name) / 'pantry.db', demo=True)
        self.db.configure_lane(1, dict(product=product(), count=4))
        self.seq = 0

    def tearDown(self):
        self.tmp.cleanup()

    def event(self, before=1000, after=750, **overrides):
        self.seq += 1
        event = dict(event_id=f'dev-{self.seq}', device_id='test', sequence=self.seq,
                     lane_id=1, revision=1, before_g=before, after_g=after,
                     captured_at='2026-11-30T01:00:00Z', source='simulator')
        event.update(overrides)
        return event

    def test_removal_only_counts_after_explicit_confirmation(self):
        event = self.event()
        self.db.ingest(event)
        snap = self.db.snapshot('2026-11-29')
        self.assertEqual(snap['lanes'][0]['count'], 3)
        self.assertEqual(snap['totals']['calories'], 0)
        self.db.resolve(event['event_id'], dict(action='consume', units=1,
                        consumed_at='2026-11-30T01:02:00Z'))
        snap = self.db.snapshot('2026-11-29')
        self.assertEqual(snap['totals']['calories'], 120)
        self.assertEqual(snap['totals']['sugar_g'], 6)
        self.assertEqual(snap['totals']['unknown_caffeine_items'], 1)
        with self.assertRaises(Problem):
            self.db.resolve(event['event_id'], dict(action='consume', units=1))

    def test_identical_retry_is_safe_conflicting_id_is_not(self):
        e = self.event()
        self.db.ingest(e)
        self.assertTrue(self.db.ingest(e)['duplicate'])
        with self.assertRaises(Problem):
            self.db.ingest(dict(e, after_g=500))
        self.assertEqual(len(self.db.snapshot()['events']), 1)

    def test_return_links_pending_removal_without_nutrition(self):
        removed = self.event()
        self.db.ingest(removed)
        returned = self.event(750, 1000)
        self.db.ingest(returned)
        self.db.resolve(returned['event_id'], dict(action='return', removal_id=removed['event_id']))
        snap = self.db.snapshot()
        self.assertEqual(snap['lanes'][0]['count'], 4)
        self.assertEqual({e['status'] for e in snap['events']}, {'returned'})
        self.assertEqual(len(snap['intake']), 0)

    def test_ambiguous_weight_requires_review(self):
        e = self.event(1000, 610)
        self.db.ingest(e)
        self.assertIsNone(self.db.snapshot()['lanes'][0]['count'])
        with self.assertRaises(Problem):
            self.db.resolve(e['event_id'], dict(action='consume', units=1))
        self.db.resolve(e['event_id'], dict(action='review', units=1))
        self.db.resolve(e['event_id'], dict(action='dismiss'))
        self.assertEqual(self.db.snapshot()['events'][0]['status'], 'dismissed')

    def test_sequence_revision_and_baseline_guards(self):
        for changes in [dict(sequence=2), dict(revision=7), dict(before_g=9999),
                        dict(after_g=float('nan')), dict(lane_id=4), dict(sequence=True)]:
            with self.subTest(changes=changes), self.assertRaises(Problem):
                self.db.ingest(self.event(sequence=1, **{k:v for k,v in changes.items() if k!='sequence'})
                               if 'sequence' not in changes else self.event(**changes))
        self.assertEqual(len(self.db.snapshot()['events']), 0)

    def test_refill_is_separate_from_return_and_consumption(self):
        e = self.event(1000, 1250)
        self.db.ingest(e)
        self.db.resolve(e['event_id'], dict(action='refill'))
        self.assertEqual(self.db.snapshot()['events'][0]['status'], 'refill')
        self.assertEqual(self.db.snapshot()['lanes'][0]['count'], 5)

    def test_reconfiguration_blocks_unresolved_events_and_snapshots_history(self):
        e = self.event()
        self.db.ingest(e)
        with self.assertRaises(Problem):
            self.db.configure_lane(1, dict(product=product(), count=3))
        self.db.resolve(e['event_id'], dict(action='consume', units=.5,
                        consumed_at='2026-11-30T01:02:00Z'))
        self.db.configure_lane(1, dict(product=product(calories=900), count=3))
        self.assertEqual(self.db.snapshot('2026-11-29')['totals']['calories'], 60)

    def test_hardware_mode_rejects_simulator(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Store(Path(folder)/'real.db', demo=False)
            db.configure_lane(1, dict(product=product(), count=4))
            with self.assertRaises(Problem):
                db.ingest(self.event())

    def test_day_boundary_is_new_york_and_consumption_time_is_used(self):
        e = self.event(captured_at='2026-11-29T23:00:00Z')
        self.db.ingest(e)
        self.db.resolve(e['event_id'], dict(action='consume', units=1,
                        consumed_at='2026-11-30T05:01:00Z'))
        self.assertEqual(self.db.snapshot('2026-11-29')['totals']['calories'], 0)
        self.assertEqual(self.db.snapshot('2026-11-30')['totals']['calories'], 120)


class NutritionTests(unittest.TestCase):
    def test_per_100_g_and_unknown_remain_distinct(self):
        p = normalize_nutrition(product(basis='per_100g', net_g=200))
        self.assertEqual(p['per_item']['calories'], 120)
        self.assertIsNone(p['per_item']['caffeine_mg'])
        self.assertEqual(normalize_nutrition(product(caffeine_mg=0))['per_item']['caffeine_mg'], 0)

    def test_invalid_and_missing_conversions(self):
        for values in [dict(unit_g=0), dict(calories=-1), dict(basis='per_100g',net_g=None),
                       dict(basis='per_serving',servings=None), dict(name=''), dict(sugar_g=float('inf'))]:
            with self.subTest(values=values), self.assertRaises(Problem):
                normalize_nutrition(product(**values))
