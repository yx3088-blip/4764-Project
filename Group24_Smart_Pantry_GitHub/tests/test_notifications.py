import asyncio
import io
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Queue
from unittest.mock import patch
from urllib.error import HTTPError

from firmware.device_core import Detector, Outbox
from firmware.transport import Client
from pantry.domain import utcnow
from pantry.server import make_server


class NtfyReceiver(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        status = self.server.response_status
        self.server.messages.put((self.path, self.headers.get('Authorization'), body))
        self.send_response(status)
        self.end_headers()

    def log_message(self, *args):
        pass


class NotificationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.receiver = ThreadingHTTPServer(('127.0.0.1', 0), NtfyReceiver)
        self.receiver.messages = Queue()
        self.receiver.response_status = 200
        self.run_server(self.receiver)
        self.config = dict(NTFY_SERVER=f'http://127.0.0.1:{self.receiver.server_port}',
                           NTFY_TOPIC='pantry-test-topic', NTFY_TOKEN='test-publisher-token')

    def run_server(self, server):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def pantry(self, demo=False, enabled=True, start_worker=True):
        env = dict(self.config, GEMINI_API_KEY='') if enabled else dict(NTFY_TOPIC='', GEMINI_API_KEY='')
        token = 'test-rack-token-24'
        with patch.dict(os.environ, env):
            server = make_server('127.0.0.1', 0, self.root / 'pantry.db', demo, token)
        self.run_server(server)
        if start_worker and server.app.notifications:
            server.app.notifications.start()
            self.addCleanup(server.app.notifications.stop)
        return server, Client(f'http://127.0.0.1:{server.server_port}', token, allow_http=True)

    def request(self, client, path, body=None):
        return asyncio.run(client.request(path, body))

    def take_item(self, client):
        self.request(client, '/api/lanes/1', dict(count=2, product=dict(
            name='Sample tea', unit_g=250, basis='per_item', calories=20)))
        lane = self.request(client, '/api/device-config')['lanes'][0]
        detector = Detector(lane['baseline_g'])
        for _ in range(detector.window):
            change = detector.feed(250)
        self.assertEqual(change, (500, 250))
        outbox = Outbox(str(self.root / 'rack'), 'rack')
        outbox.enqueue(1, lane['revision'], *change, utcnow(), 'sensor')
        event = outbox.pending[0]
        self.assertFalse(self.request(client, '/api/events', event)['duplicate'])
        outbox.ack(event['event_id'])
        return event

    def wait_for(self, condition):
        end = time.monotonic() + 4
        while not condition():
            if time.monotonic() >= end:
                self.fail('Timed out waiting for notification state')
            time.sleep(.05)

    def install_advisor(self, server, sentence, unavailable_first=False):
        requests = []

        def response(request, timeout):
            requests.append(json.loads(request.data))
            if unavailable_first and len(requests) == 1:
                raise HTTPError(request.full_url, 503, 'Unavailable', {}, io.BytesIO(b'{}'))
            reply = dict(candidates=[dict(content=dict(parts=[dict(text=json.dumps(dict(sentence=sentence)))]))])
            return io.BytesIO(json.dumps(reply).encode())

        server.app.notifications.advisor.key = 'fake-gemini-key'
        server.app.notifications.advisor.opener = response
        return requests

    def test_sensor_events_update_web_and_publish_once_per_event_id(self):
        _, client = self.pantry()
        event = self.take_item(client)
        self.assertTrue(self.request(client, '/api/events', event)['duplicate'])
        state = self.request(client, '/api/state')
        self.assertEqual(state['lanes'][0]['count'], 1)
        self.assertEqual(len(state['events']), 1)
        self.assertEqual(state['events'][0]['payload']['source'], 'sensor')
        self.assertEqual(state['intake'], [])
        self.assertNotIn('test-publisher-token', json.dumps(state))
        path, auth, message = self.receiver.messages.get(timeout=4)
        self.assertEqual(path, '/')
        self.assertEqual(auth, 'Bearer test-publisher-token')
        self.assertEqual(message, dict(topic='pantry-test-topic', title='Smart Pantry',
            message='Lane 1: 1 item removed. Remaining: 1. Low stock. Open Smart Pantry to review.'))
        self.wait_for(lambda: self.request(client, '/api/state')['notifications']['pending'] == 0)
        self.assertTrue(self.receiver.messages.empty())

    def test_delivery_failure_preserves_queue_and_retries_after_restart(self):
        self.receiver.response_status = 503
        server, client = self.pantry()
        event = self.take_item(client)
        _, _, first_message = self.receiver.messages.get(timeout=4)
        self.wait_for(lambda: self.request(client, '/api/state')['notifications']['retrying'])
        self.assertEqual(self.request(client, '/api/state')['lanes'][0]['count'], 1)
        server.app.notifications.stop()
        self.receiver.response_status = 200
        restarted, new_client = self.pantry(start_worker=False)
        self.assertEqual(self.request(new_client, '/api/state')['notifications']['pending'], 1)
        with restarted.app.store.connection() as connection:
            connection.execute('UPDATE notification_outbox SET send_after=0 WHERE event_id=?',
                               (event['event_id'],))
        restarted.app.notifications.start()
        self.addCleanup(restarted.app.notifications.stop)
        _, _, retried_message = self.receiver.messages.get(timeout=4)
        self.assertEqual(retried_message, first_message)
        self.wait_for(lambda: self.request(new_client, '/api/state')['notifications']['pending'] == 0)

    def test_demo_push_test_button_and_delayed_simulated_removal(self):
        _, client = self.pantry(demo=True)
        self.assertTrue(self.request(client, '/api/notifications/test', {})['ok'])
        _, _, test_message = self.receiver.messages.get(timeout=4)
        self.assertEqual(test_message['title'], 'Smart Pantry test')
        self.request(client, '/api/simulate', dict(action='noise', lane_id=1))
        self.request(client, '/api/simulate', dict(action='offline'))
        self.request(client, '/api/simulate', dict(action='remove', lane_id=1))
        self.assertEqual(self.request(client, '/api/state')['notifications']['pending'], 0)
        self.assertTrue(self.receiver.messages.empty())
        self.request(client, '/api/simulate', dict(action='reconnect'))
        _, _, demo_message = self.receiver.messages.get(timeout=4)
        self.assertEqual(demo_message['title'], 'Smart Pantry demo')
        self.assertIn('Remaining: 3.', demo_message['message'])

    def test_unconfigured_notifications_keep_inventory_working(self):
        _, client = self.pantry(enabled=False)
        self.take_item(client)
        state = self.request(client, '/api/state')
        self.assertEqual(state['notifications'], dict(enabled=False))
        self.assertEqual(state['lanes'][0]['count'], 1)
        with self.assertRaisesRegex(OSError, 'HTTP 503'):
            self.request(client, '/api/notifications/test', {})
        self.assertTrue(self.receiver.messages.empty())

    def test_confirmed_intake_sends_configured_limit_and_grounded_insight(self):
        server, client = self.pantry(demo=True)
        model_requests = self.install_advisor(server, '[ACTION], which means [CHANGE] and [LIMIT].', unavailable_first=True)
        preferences = dict(caffeine_cutoff='15:00', low_stock=1, caffeine_limit_mg=100)
        self.request(client, '/api/settings', preferences)
        self.request(client, '/api/simulate', dict(action='remove', lane_id=1))
        self.receiver.messages.get(timeout=4)
        state = self.request(client, '/api/state')
        self.assertEqual(state['totals']['caffeine_mg'], 0)
        self.assertEqual(model_requests, [])
        path = '/api/events/' + state['events'][0]['id'] + '/resolve'
        self.request(client, path, dict(action='consume', units=1))
        _, _, push = self.receiver.messages.get(timeout=4)
        self.assertEqual(push['title'], 'Smart Pantry demo - caffeine limit exceeded')
        self.assertIn('120 mg caffeine, 15 kcal, 0 g sugar', push['message'])
        self.assertIn('20 mg over your configured 100 mg limit', push['message'])
        self.assertIn('AI explanation: Cold brew added 120 mg of caffeine', push['message'])
        self.assertIn('your known caffeine total rose from 0 to 120 mg', push['message'])
        self.assertEqual(len(model_requests), 2)
        self.assertNotIn('Cold brew', json.dumps(model_requests))
        after = self.request(client, '/api/state')
        self.assertEqual(after['totals']['caffeine_mg'], 120)
        self.assertIn('Confirmed caffeine total is above your 100 mg daily limit.', after['notices'])
        with self.assertRaisesRegex(OSError, 'HTTP 409'):
            self.request(client, path, dict(action='consume', units=1))
        self.assertTrue(self.receiver.messages.empty())

    def test_missing_caffeine_summary_retries_without_running_ai_again(self):
        server, client = self.pantry(demo=True)
        model_requests = self.install_advisor(server, '[ACTION], and today you consumed 600 mg of caffeine.')
        self.request(client, '/api/settings', dict(caffeine_cutoff='15:00', low_stock=1, caffeine_limit_mg=0))
        self.request(client, '/api/simulate', dict(action='remove', lane_id=3))
        self.receiver.messages.get(timeout=4)
        self.wait_for(lambda: self.request(client, '/api/state')['notifications']['pending'] == 0)
        self.receiver.response_status = 503
        state = self.request(client, '/api/state')
        path = '/api/events/' + state['events'][0]['id'] + '/resolve'
        self.request(client, path, dict(action='consume', units=.5))
        _, _, first = self.receiver.messages.get(timeout=4)
        self.assertEqual(first['title'], 'Smart Pantry demo - confirmed intake')
        self.assertIn('Caffeine unlisted for 0.5 item equivalent(s).', first['message'])
        self.assertNotIn('AI explanation', first['message'])
        self.assertNotIn('600 mg', first['message'])
        self.assertIn('Summary: You confirmed 0.5 items of Sparkling tea', first['message'])
        self.wait_for(lambda: self.request(client, '/api/state')['notifications']['retrying'])
        self.receiver.response_status = 200
        with server.app.store.connection() as connection:
            connection.execute('UPDATE intake_outbox SET send_after=0')
        _, _, retry = self.receiver.messages.get(timeout=4)
        self.assertEqual(retry, first)
        self.assertEqual(len(model_requests), 1)

    def test_second_bottle_crosses_daily_limit_and_first_late_bottle_alerts(self):
        _, client = self.pantry(demo=True)
        self.request(client, '/api/settings', dict(caffeine_cutoff='15:00', low_stock=1, caffeine_limit_mg=200))
        cases = (
            ('2026-12-02T18:00:00Z', 'confirmed intake', '120 mg caffeine'),
            ('2026-12-02T19:00:00Z', 'caffeine limit exceeded', '40 mg over your configured 200 mg limit'),
            ('2026-12-02T19:30:00Z', 'confirmed intake', '360 mg caffeine'),
            ('2026-12-03T20:00:00Z', 'caffeine after cutoff', 'at or after your 15:00 cutoff'),
        )
        for when, title, fragment in cases:
            with self.subTest(when=when):
                self.request(client, '/api/simulate', dict(action='remove', lane_id=1))
                self.receiver.messages.get(timeout=4)
                event = self.request(client, '/api/state')['events'][0]
                self.request(client, '/api/events/' + event['id'] + '/resolve',
                             dict(action='consume', units=1, consumed_at=when))
                _, _, push = self.receiver.messages.get(timeout=4)
                self.assertEqual(push['title'], 'Smart Pantry demo - ' + title)
                self.assertIn(fragment, push['message'])
                if title == 'caffeine limit exceeded':
                    self.assertIn('Cold brew added 120 mg of caffeine', push['message'])
                    self.assertIn('your known caffeine total rose from 120 to 240 mg', push['message'])

    def test_calorie_and_sugar_limits_keep_previous_client_compatibility(self):
        _, client = self.pantry(demo=True)
        preferences = dict(caffeine_cutoff='15:00', low_stock=1)
        self.request(client, '/api/settings', dict(preferences, calorie_limit_kcal=150, sugar_limit_g=5))
        saved = self.request(client, '/api/settings', preferences)
        self.assertEqual((saved['calorie_limit_kcal'], saved['sugar_limit_g']), (150, 5))
        self.request(client, '/api/simulate', dict(action='remove', lane_id=2))
        self.receiver.messages.get(timeout=4)
        event = self.request(client, '/api/state')['events'][0]
        self.request(client, '/api/events/' + event['id'] + '/resolve', dict(action='consume', units=1))
        _, _, push = self.receiver.messages.get(timeout=4)
        self.assertEqual(push['title'], 'Smart Pantry demo - intake limits exceeded')
        self.assertIn('30 kcal over your configured 150 kcal limit', push['message'])
        self.assertIn('2 g over your configured 5 g limit', push['message'])
        self.assertEqual(self.request(client, '/api/state')['totals']['calories'], 180)
        cleared = self.request(client, '/api/settings', dict(preferences, calorie_limit_kcal=None, sugar_limit_g=None))
        self.assertIsNone(cleared['calorie_limit_kcal'])
        self.assertIsNone(cleared['sugar_limit_g'])

    def test_daily_intake_sources_group_products_and_keep_unlisted_values(self):
        _, client = self.pantry(demo=True, enabled=False)
        for lane, units, date in ((1,1,'2026-12-01'), (1,1,'2026-12-02'), (2,1,'2026-12-02'),
                                  (2,1,'2026-12-02'), (3,1,'2026-12-02')):
            self.request(client, '/api/simulate', dict(action='remove', lane_id=lane))
            event = self.request(client, '/api/state')['events'][0]
            self.request(client, '/api/events/' + event['id'] + '/resolve',
                         dict(action='consume', units=units, consumed_at=date+'T18:00:00Z'))
        earlier = self.request(client, '/api/state?day=2026-12-01')
        self.assertEqual([row['name'] for row in earlier['intake_sources']], ['Cold brew'])
        current = self.request(client, '/api/state?day=2026-12-02')
        sources = {source['name']:source for source in current['intake_sources']}
        self.assertEqual(sources['Oat bar']['units'], 2)
        self.assertEqual(sources['Oat bar']['totals']['sugar_g'], 14)
        self.assertEqual(sources['Cold brew']['totals']['caffeine_mg'], 120)
        self.assertEqual(sources['Sparkling tea']['totals']['unknown_caffeine_items'], 1)
        self.assertEqual(current['totals']['sugar_g'], 20)
        self.assertEqual(current['totals']['unknown_caffeine_items'], 1)

    def test_web_ui_ntfy_config_enables_persists_and_disables_without_env(self):
        server, client = self.pantry(enabled=False)
        self.addCleanup(server.app.stop_notifications)
        initial = self.request(client, '/api/state')
        self.assertEqual(initial['notifications'], dict(enabled=False))
        self.assertEqual(initial['ntfy_config']['topic'], '')

        with self.assertRaisesRegex(OSError, 'HTTP 400'):
            self.request(client, '/api/notifications/config', dict(server='https://ntfy.sh', topic='bad topic!'))

        res = self.request(
            client,
            '/api/notifications/config',
            dict(
                server=f'http://127.0.0.1:{self.receiver.server_port}/ui-pantry-topic',
                topic='',
                token='ui-secret-token',
            ),
        )
        self.assertTrue(res['ok'])
        self.assertTrue(res['enabled'])
        self.assertEqual(res['ntfy_config']['topic'], 'ui-pantry-topic')
        self.assertTrue(res['ntfy_config']['has_token'])

        state = self.request(client, '/api/state')
        self.assertNotIn('ui-secret-token', json.dumps(state))
        self.assertTrue(state['notifications']['enabled'])

        self.assertTrue(self.request(client, '/api/notifications/test', {})['ok'])
        _, auth, msg = self.receiver.messages.get(timeout=4)
        self.assertEqual(auth, 'Bearer ui-secret-token')
        self.assertEqual(msg['topic'], 'ui-pantry-topic')
        self.assertEqual(msg['title'], 'Smart Pantry test')

        self.take_item(client)
        _, live_auth, live_msg = self.receiver.messages.get(timeout=4)
        self.assertEqual(live_auth, 'Bearer ui-secret-token')
        self.assertEqual(live_msg['topic'], 'ui-pantry-topic')
        self.wait_for(lambda: self.request(client, '/api/state')['notifications']['pending'] == 0)

        # Restart with empty env on same DB -> UI ntfy config reloads cleanly
        server.app.stop_notifications()
        restarted, new_client = self.pantry(enabled=False, start_worker=False)
        restarted.app.start_notifications()
        self.addCleanup(restarted.app.stop_notifications)
        restarted_state = self.request(new_client, '/api/state')
        self.assertTrue(restarted_state['notifications']['enabled'])
        self.assertEqual(restarted_state['ntfy_config']['topic'], 'ui-pantry-topic')
        self.assertTrue(self.request(new_client, '/api/notifications/test', {})['ok'])
        _, _, restart_msg = self.receiver.messages.get(timeout=4)
        self.assertEqual(restart_msg['topic'], 'ui-pantry-topic')

        # Disabling from Web UI removes active publisher and clears token
        cleared = self.request(
            new_client,
            '/api/notifications/config',
            dict(server='https://ntfy.sh', topic='', clear_token=True),
        )
        self.assertTrue(cleared['ok'])
        self.assertFalse(cleared['enabled'])
        self.assertEqual(self.request(new_client, '/api/state')['notifications'], dict(enabled=False))
        self.assertFalse(self.request(new_client, '/api/state')['ntfy_config']['has_token'])
