import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from pantry.domain import Store, Problem
from pantry.notifications import NotificationWorker
from pantry.server import App
from pantry.usb_inventory import UsbInventory


class FakeLive:
    def __init__(self):
        self.value = dict(status='live', dual=True, weight_g=690.0, sample_count=0,
            calibration=dict(ready=True, revision='cal-1', saved=True))

    def snapshot(self):
        return dict(self.value, calibration=dict(self.value['calibration']))


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name)/'hardware.db', notification_target='local-test-target')
        self.product = dict(name='Test drink', unit_g=230, basis='per_item', calories=50, sugar_g=5, caffeine_mg=20)
        self.store.configure_lane(1, dict(product=self.product, count=3))
        self.live = FakeLive()
        self.bridge = UsbInventory(self.store, self.live)

    def feed(self, weight, n=5):
        for _ in range(n):
            self.live.value['weight_g'] = weight
            self.live.value['sample_count'] += 1
            self.bridge.step()

    def enable(self):
        self.feed(690)
        self.bridge.configure(dict(enabled=True,lane_id=1))

    def rows(self, table):
        with self.store.connection() as c:
            return [dict(r) for r in c.execute('SELECT * FROM '+table)]

    def test_startup_is_not_removal_and_single_sample_cannot_arm(self):
        with self.assertRaises(Problem):
            self.bridge.configure(dict(enabled=True,lane_id=1))
        self.feed(690,n=1)
        for _ in range(10):
            self.bridge.step()
        with self.assertRaises(Problem):
            self.bridge.configure(dict(enabled=True,lane_id=1))
        self.feed(690,n=4)
        self.bridge.configure(dict(enabled=True,lane_id=1))
        self.feed(690)
        self.assertEqual(self.rows('events'), [])
        self.assertEqual(self.bridge.snapshot()['status'],'active')

    def test_physical_removal_and_return_use_inventory_and_notification_outbox(self):
        self.enable()
        self.feed(460)
        events = self.rows('events')
        self.assertEqual(len(events),1)
        self.assertEqual((events[0]['kind'],events[0]['units']),('removal',1))
        self.assertEqual(json.loads(events[0]['payload'])['source'],'sensor')
        self.assertEqual(self.rows('lanes')[0]['weight'],460)
        self.assertEqual(len(self.rows('notification_outbox')),1)
        for _ in range(10):
            self.bridge.step()
        self.feed(460,n=20)
        self.assertEqual(len(self.rows('events')),1)
        sender=Mock()
        worker=NotificationWorker(self.store,sender,Mock())
        sender.publish.side_effect=lambda *_:worker.stopped.set()
        worker.run()
        sender.publish.assert_called_once()
        self.assertIn('1 item removed',sender.publish.call_args.args[1])
        self.assertEqual(self.rows('notification_outbox'),[])
        self.feed(690)
        self.assertEqual(len(self.rows('events')),2)
        self.assertEqual(self.rows('events')[-1]['kind'],'addition')
        self.assertEqual(self.rows('intake'),[])

    def test_auto_log_routes_sensor_removal_to_intake_summary(self):
        self.store.settings(dict(caffeine_cutoff='15:00',low_stock=1,auto_log=True))
        self.enable()
        self.feed(460)
        self.assertEqual(len(self.rows('intake')),1)
        self.assertEqual(len(self.rows('intake_outbox')),1)
        self.assertEqual(self.rows('notification_outbox'),[])

    def test_noise_and_transient_touch_do_not_change_stock(self):
        self.enable()
        self.feed(689)
        self.feed(460,n=2)
        self.feed(690)
        self.assertEqual(self.rows('events'),[])

    def test_reopen_preserves_binding_and_rejects_offline_mismatch(self):
        self.enable()
        self.feed(460)
        self.bridge = UsbInventory(self.store,self.live)
        self.assertTrue(self.bridge.snapshot()['enabled'])
        self.feed(460)
        self.assertEqual(self.bridge.snapshot()['status'],'active')
        self.assertEqual(len(self.rows('events')),1)
        self.bridge = UsbInventory(self.store,self.live)
        self.feed(230)
        self.assertEqual(self.bridge.snapshot()['status'],'paused')
        self.assertEqual(len(self.rows('events')),1)
        self.feed(460)
        self.bridge.configure(dict(enabled=True,lane_id=1))
        self.feed(230)
        self.assertEqual(len(self.rows('events')),2)

    def test_calibration_change_and_dropout_pause_without_guessing_events(self):
        self.enable()
        self.live.value['status']='stale'
        self.bridge.step()
        self.live.value['status']='live'
        self.feed(460)
        self.assertEqual(self.bridge.snapshot()['status'],'paused')
        self.assertEqual(self.rows('events'),[])
        self.feed(690)
        self.bridge.configure(dict(enabled=True,lane_id=1))
        self.live.value['calibration']['revision']='cal-2'
        self.feed(460)
        self.assertEqual(self.bridge.snapshot()['status'],'paused')
        self.assertEqual(self.rows('events'),[])

    def test_unmatched_change_creates_review_and_pauses(self):
        self.enable()
        self.feed(620)
        self.assertEqual(self.rows('events')[0]['status'],'review')
        self.assertEqual(len(self.rows('notification_outbox')),1)
        self.assertEqual(self.bridge.snapshot()['status'],'paused')
        self.feed(460)
        self.assertEqual(len(self.rows('events')),1)

    def test_post_commit_crash_replays_same_event_without_double_notification(self):
        self.enable()
        ingest = self.store.ingest
        def committed_but_no_ack(event):
            ingest(event)
            raise OSError('simulate crash after commit')
        with patch.object(self.store,'ingest',side_effect=committed_but_no_ack):
            self.feed(460)
        self.assertEqual(len(self.rows('events')),1)
        self.assertIsNotNone(self.bridge.state['pending'])
        self.bridge=UsbInventory(self.store,self.live)
        self.feed(460)
        self.assertEqual(len(self.rows('events')),1)
        self.assertEqual(len(self.rows('notification_outbox')),1)
        self.assertIsNone(self.bridge.state['pending'])
        self.assertEqual(self.bridge.snapshot()['status'],'active')

    def test_foreign_lane_mutation_is_detected(self):
        self.enable()
        self.store.configure_lane(1,dict(product=self.product,count=2))
        self.feed(460)
        self.assertEqual(self.bridge.snapshot()['status'],'paused')
        self.assertEqual(self.rows('events'),[])

    def test_enable_requires_registered_product_and_matching_physical_count(self):
        self.feed(230)
        with self.assertRaises(Problem):
            self.bridge.configure(dict(enabled=True,lane_id=1))
        self.assertEqual(self.rows('events'),[])
        with self.assertRaises(Problem):
            self.bridge.configure(dict(enabled=True,lane_id=2))

    def test_initial_tolerated_offset_is_not_a_phantom_movement(self):
        self.feed(715)  # 25 g offset: >23 g detection threshold, <27.6 g tolerance
        self.bridge.configure(dict(enabled=True,lane_id=1))
        self.feed(715,n=15)
        self.assertEqual(self.rows('events'),[])
        self.bridge=UsbInventory(self.store,self.live)
        self.feed(715,n=15)
        self.assertEqual(self.rows('events'),[])
        self.feed(485)  # A genuine 230 g removal from the physical baseline
        self.assertEqual(len(self.rows('events')),1)
        self.assertEqual(self.rows('events')[0]['units'],1)

    def test_missing_sample_breaks_stability_and_rechecks_baseline(self):
        self.enable()
        self.feed(460,n=4)
        self.live.value['sample_count'] += 1  # A dropped frame
        self.feed(460,n=1)
        self.assertEqual(self.rows('events'),[])
        self.feed(460,n=4)
        self.assertEqual(self.bridge.snapshot()['status'],'paused')
        self.assertEqual(self.rows('events'),[])

    def test_server_blocks_competing_writes_and_calibration_until_paused(self):
        with patch.dict('os.environ',{'NTFY_TOPIC':''}):
            app=App(Path(self.tmp.name)/'app.db',False,'')
        app.store.configure_lane(1,dict(product=self.product,count=3))
        app.usb_live=self.live
        app.usb_inventory=UsbInventory(app.store,self.live,app.lock)
        self.bridge=app.usb_inventory
        self.enable()
        for path,body in (
            ('/api/usb-live/zero',{}),('/api/usb-live/calibrate',{}),
            ('/api/usb-live/calibration/reset',{}),
            ('/api/lanes/1',dict(product=self.product,count=3)),
            ('/api/events',dict(lane_id=1))):
            with self.assertRaises(Problem) as error:
                app.post(path,body)
            self.assertEqual(error.exception.status,409)
        app.post('/api/usb-inventory',dict(enabled=False))
        app.post('/api/lanes/1',dict(product=self.product,count=3))
