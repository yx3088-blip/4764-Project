import io
import json
import tempfile
import threading
import unittest
import zipfile
from datetime import date
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pantry.apple_health import parse_apple_health
from pantry.domain import Problem, Store, normalize_nutrition
from pantry.health_coach import HealthCoach
from pantry.server import make_server


class PlaygroundFeatureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = make_server(
            '127.0.0.1',
            0,
            Path(self.tmp.name) / 'demo.db',
            demo=True,
            token='testing-secret-24',
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def request(self, path, body=None):
        headers = {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer testing-secret-24',
        }
        req = Request(
            self.url + path,
            data=json.dumps(body).encode('utf-8') if body is not None else None,
            headers=headers,
        )
        try:
            res = urlopen(req, timeout=5)
        except HTTPError as error:
            res = error
        raw = res.read()
        content_type = res.headers.get('Content-Type', '')
        data = json.loads(raw) if 'application/json' in content_type else raw.decode('utf-8')
        return res.status, data

    def test_product_icons_persist_and_validate(self):
        clean_without_icon = normalize_nutrition(
            dict(name='Plain water', unit_g=500, basis='per_item', calories=0, sugar_g=0, caffeine_mg=0)
        )
        self.assertNotIn('icon', clean_without_icon)

        with self.assertRaises(Problem):
            normalize_nutrition(
                dict(name='Bad icon', unit_g=250, basis='per_item', icon='spaceship')
            )

        status, _ = self.request(
            '/api/lanes/2',
            dict(
                product=dict(
                    name='Protein shake',
                    unit_g=330,
                    basis='per_item',
                    calories=160,
                    sugar_g=2,
                    caffeine_mg=0,
                    icon='protein',
                ),
                count=4,
            ),
        )
        self.assertEqual(status, 200)
        _, state = self.request('/api/state')
        self.assertEqual(state['lanes'][1]['product']['icon'], 'protein')
        self.assertEqual(state['lanes'][0]['product']['icon'], 'coffee')

    def test_passive_auto_log_and_undo(self):
        _, initial = self.request('/api/state')
        self.assertFalse(initial['settings']['auto_log'])

        # Turn on zero-friction auto-log mode
        status, saved = self.request(
            '/api/settings',
            dict(caffeine_cutoff='15:00', low_stock=1, auto_log=True),
        )
        self.assertEqual(status, 200)
        self.assertTrue(saved['auto_log'])

        # Removing an item now logs directly without manual confirmation
        status, _ = self.request('/api/simulate', dict(action='remove', lane_id=1))
        self.assertEqual(status, 200)
        _, after = self.request('/api/state')
        self.assertEqual(after['lanes'][0]['count'], 3)
        self.assertEqual(after['totals']['caffeine_mg'], 120)
        self.assertEqual(after['totals']['calories'], 15)
        self.assertEqual(after['events'][0]['status'], 'consumed')

        # Undo reverts the auto-logged intake
        event_id = after['events'][0]['id']
        status, _ = self.request(f'/api/events/{event_id}/resolve', dict(action='undo'))
        self.assertEqual(status, 200)
        _, undone = self.request('/api/state')
        self.assertEqual(undone['totals']['caffeine_mg'], 0)
        self.assertEqual(undone['events'][0]['status'], 'dismissed')

    def test_health_context_presets_and_custom_metrics(self):
        status, ctx = self.request('/api/health-context', dict(preset='caffeine_stress'))
        self.assertEqual(status, 200)
        self.assertEqual(ctx['preset'], 'caffeine_stress')
        self.assertEqual(ctx['today']['resting_hr_bpm'], 71)
        self.assertEqual(ctx['today']['hrv_ms'], 38)

        status, custom = self.request('/api/health-context', dict(today=dict(resting_hr_bpm=75, steps=9200)))
        self.assertEqual(status, 200)
        self.assertEqual(custom['preset'], 'custom')
        self.assertEqual(custom['today']['resting_hr_bpm'], 75)
        self.assertEqual(custom['today']['steps'], 9200)

        bad_status, _ = self.request('/api/health-context', dict(today=dict(resting_hr_bpm=999)))
        self.assertEqual(bad_status, 400)

    def test_insights_analyze_local_fallback_and_gemini_mode(self):
        # Enable auto-log, take 2 Cold brews (240 mg caffeine), set caffeine_limit_mg=200 & stress preset
        self.request('/api/settings', dict(caffeine_cutoff='15:00', low_stock=1, auto_log=True, caffeine_limit_mg=200))
        self.request('/api/simulate', dict(action='remove', lane_id=1))
        self.request('/api/simulate', dict(action='remove', lane_id=1))
        self.request('/api/health-context', dict(preset='caffeine_stress'))

        status, local_report = self.request('/api/insights/analyze', {})
        self.assertEqual(status, 200)
        self.assertEqual(local_report['engine'], 'local_rules')
        self.assertEqual(local_report['status'], 'alert')
        self.assertIn('Cold brew', ' '.join(local_report['key_drivers']))
        self.assertIn('evidence', local_report)
        self.assertTrue(25 <= local_report['evidence']['score'] <= 98)
        self.assertEqual(local_report['evidence']['bridge']['shelf']['tag'], 'SHELF TRIGGER')
        self.assertEqual(len(local_report['evidence']['comparisons']), 3)

        # Now test mocked Gemini path
        fake_reply = {
            'status': 'alert',
            'headline': 'Elevated caffeine aligns with heart rate spike',
            'metabolism_signal': 'Elevated sympathetic load',
            'trend_summary': 'Cold brew pushed caffeine to 240 mg alongside RHR +9 bpm.',
            'key_drivers': ['Cold brew supplied 240 mg caffeine above your 200 mg limit.'],
            'recommendations': ['Switch to water for the rest of the day.'],
        }

        def fake_gemini(request, timeout):
            return io.BytesIO(
                json.dumps(dict(candidates=[dict(content=dict(parts=[dict(text=json.dumps(fake_reply))]))])).encode()
            )

        self.server.app.coach = HealthCoach('fake-key', 'gemini-3.5-flash-lite', opener=fake_gemini)
        status, llm_report = self.request('/api/insights/analyze', {})
        self.assertEqual(status, 200)
        self.assertEqual(llm_report['engine'], 'gemini')
        self.assertEqual(llm_report['headline'], fake_reply['headline'])
        self.assertIn('evidence', llm_report)
        self.assertEqual(llm_report['evidence']['bridge']['body']['tag'], 'BODY RESPONSE')

    def test_zero_intake_is_honest_and_ask_shelf_works(self):
        self.request('/api/settings', dict(caffeine_cutoff='15:00', low_stock=1, auto_log=True))
        status, report = self.request('/api/insights/analyze', {})
        self.assertEqual(status, 200)
        self.assertEqual(report['evidence']['bridge']['shelf']['value'], 'Awaiting first grab')
        self.assertNotIn('enable Auto-log', report['evidence']['bridge']['shelf']['detail'])
        self.assertNotIn('Intake matches 7-day baseline', report['evidence']['bridge']['verdict']['detail'])

        status, ask_res = self.request('/api/insights/ask', dict(question='What is the best pick on my shelf right now?'))
        self.assertEqual(status, 200)
        self.assertIn('Slot', ask_res['answer'])
        self.assertIn(ask_res['tone'], ('good', 'caution', 'info'))

    def test_manual_intake_calendar_range_and_delete(self):
        status, created = self.request('/api/manual-intake', dict(
            name='Coca-Cola (Zero Sugar)',
            icon='soda',
            consumed_at='2026-12-06T14:30:00-05:00',
            portion_label='US Can · 12 oz / 355 ml',
            unit_kind='liquid',
            amount=355,
            calories=0,
            sugar_g=0,
            caffeine_mg=34,
            protein_g=0,
        ))
        self.assertEqual(status, 200)
        event_id = created['event_id']
        self.assertTrue(event_id.startswith('cal-'))

        status, cal = self.request('/api/calendar?start=2026-12-01&end=2026-12-07')
        self.assertEqual(status, 200)
        day_events = cal['days']['2026-12-06']['events']
        self.assertEqual(len(day_events), 1)
        self.assertEqual(day_events[0]['name'], 'Coca-Cola (Zero Sugar)')
        self.assertEqual(day_events[0]['caffeine_mg'], 34)
        self.assertEqual(cal['days']['2026-12-06']['totals']['caffeine_mg'], 34)

        status, _ = self.request(f'/api/manual-intake/{event_id}/delete', {})
        self.assertEqual(status, 200)
        _, cal_after = self.request('/api/calendar?start=2026-12-06&end=2026-12-06')
        self.assertEqual(len(cal_after['days']['2026-12-06']['events']), 0)

    def test_demo_reset_restores_clean_state(self):
        self.request('/api/settings', dict(caffeine_cutoff='15:00', low_stock=1, auto_log=True))
        self.request('/api/simulate', dict(action='remove', lane_id=1))
        _, dirty = self.request('/api/state')
        self.assertEqual(dirty['lanes'][0]['count'], 3)
        self.assertEqual(dirty['totals']['caffeine_mg'], 120)

        status, _ = self.request('/api/demo/reset', {})
        self.assertEqual(status, 200)
        _, clean = self.request('/api/state')
        self.assertEqual(clean['lanes'][0]['count'], 4)
        self.assertEqual(clean['totals']['caffeine_mg'], 0)
        self.assertFalse(clean['settings']['auto_log'])
        self.assertEqual(len(clean['events']), 0)

    def test_apple_health_parser_on_synthetic_zip(self):
        xml = '''<?xml version="1.0" encoding="UTF-8"?>
<HealthData>
  <Record type="HKQuantityTypeIdentifierBodyMass" unit="kg" startDate="2026-10-01 08:00:00 -0500" endDate="2026-10-01 08:00:00 -0500" value="82.5" sourceName="Health"/>
  <Record type="HKQuantityTypeIdentifierRestingHeartRate" unit="count/min" startDate="2026-12-05 08:00:00 -0500" endDate="2026-12-05 08:00:00 -0500" value="60" sourceName="User Apple Watch"/>
  <Record type="HKQuantityTypeIdentifierRestingHeartRate" unit="count/min" startDate="2026-12-06 08:00:00 -0500" endDate="2026-12-06 08:00:00 -0500" value="66" sourceName="User Apple Watch"/>
  <Record type="HKQuantityTypeIdentifierHeartRate" unit="count/min" startDate="2026-12-06 14:15:00 -0500" endDate="2026-12-06 14:15:00 -0500" value="78" sourceName="User Apple Watch"/>
  <Record type="HKQuantityTypeIdentifierOxygenSaturation" unit="%" startDate="2026-12-06 10:00:00 -0500" endDate="2026-12-06 10:00:00 -0500" value="0.97" sourceName="User Apple Watch"/>
  <Record type="HKQuantityTypeIdentifierStepCount" unit="count" startDate="2026-12-06 10:00:00 -0500" endDate="2026-12-06 10:05:00 -0500" value="3200" sourceName="User Apple Watch"/>
  <Record type="HKQuantityTypeIdentifierStepCount" unit="count" startDate="2026-12-06 10:00:00 -0500" endDate="2026-12-06 10:05:00 -0500" value="1500" sourceName="iPhone"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisAsleepCore" startDate="2026-12-06 00:00:00 -0500" endDate="2026-12-06 06:00:00 -0500" sourceName="User Apple Watch"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisAsleepDeep" startDate="2026-12-06 01:00:00 -0500" endDate="2026-12-06 07:00:00 -0500" sourceName="User Apple Watch"/>
</HealthData>'''
        zpath = Path(self.tmp.name) / 'export.zip'
        with zipfile.ZipFile(zpath, 'w') as zf:
            zf.writestr('apple_health_export/export.xml', xml)
        parsed = parse_apple_health(zpath, days=30, reference_date=date(2026, 12, 6))
        d6 = parsed['days']['2026-12-06']
        self.assertEqual(d6['today']['resting_hr_bpm'], 66.0)
        self.assertEqual(d6['today']['spo2_pct'], 97.0)
        self.assertEqual(d6['today']['steps'], 3200)
        self.assertEqual(d6['today']['sleep_hours'], 7.0)
        self.assertEqual(d6['today']['weight_kg'], 82.5)
        self.assertEqual(d6['hourly_hr']['14'], 78)

    def test_early_morning_calendar_event(self):
        status, created = self.request('/api/manual-intake', dict(
            name='Coca-Cola (Classic)',
            icon='soda',
            consumed_at='2026-12-06T03:26:00-05:00',
            portion_label='US Can · 12 oz / 355 ml',
            unit_kind='liquid',
            amount=355,
            calories=149,
            sugar_g=37.6,
            caffeine_mg=34.1,
            protein_g=0,
        ))
        self.assertEqual(status, 200)
        status, cal = self.request('/api/calendar?start=2026-12-06&end=2026-12-06')
        self.assertEqual(status, 200)
        evs = cal['days']['2026-12-06']['events']
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]['hour'], 3)
        self.assertEqual(evs[0]['minute'], 26)
        self.assertEqual(evs[0]['time_label'], '03:26')

    def test_automation_rules_crud_and_evaluation(self):
        _, st0 = self.request('/api/state?day=2026-12-06')
        self.assertGreaterEqual(len(st0['rules']), 3)

        # Log a 500 ml sparkling water + two espressos close together + sugar over cap
        self.request('/api/manual-intake', dict(
            name='Sparkling Water',
            icon='water',
            consumed_at='2026-12-06T11:00:00-05:00',
            portion_label='500 ml',
            unit_kind='liquid',
            amount=500,
            calories=0,
            sugar_g=0,
            caffeine_mg=0,
            protein_g=0,
        ))
        self.request('/api/manual-intake', dict(
            name='Cold Brew',
            icon='coffee',
            consumed_at='2026-12-06T16:15:00-05:00',
            portion_label='355 ml',
            unit_kind='liquid',
            amount=355,
            calories=10,
            sugar_g=0,
            caffeine_mg=180,
            protein_g=0,
        ))
        # Also add a weekly sugar rule & hourly burst rule
        status, hourly_rule = self.request('/api/rules', dict(
            name='Hourly Caffeine Burst',
            nutrient='caffeine_mg',
            condition='max',
            threshold=150,
            window='hourly',
            use_cutoff=False,
            action='both',
        ))
        self.assertEqual(status, 200)
        status, weekly_rule = self.request('/api/rules', dict(
            name='Weekly Sugar Budget',
            nutrient='sugar_g',
            condition='max',
            threshold=100,
            window='weekly',
            use_cutoff=False,
            action='dashboard',
        ))
        self.assertEqual(status, 200)

        _, st = self.request('/api/state?day=2026-12-06')
        by_id = {r['id']: r for r in st['rules']}
        # Water tracks both 500 ml water + 355 ml cold brew (liquids) = 855 ml
        self.assertEqual(by_id['rule-water-daily']['current'], 855.0)
        self.assertEqual(by_id['rule-water-daily']['status'], 'pending')
        # Caffeine logged at 16:15 triggers cutoff 15:00 even though total 180 < 400
        self.assertTrue(by_id['rule-caffeine-daily']['cutoff_triggered'])
        self.assertTrue(by_id['rule-caffeine-daily']['triggered'])
        # Hourly burst 180 > 150 triggers
        self.assertTrue(by_id[hourly_rule['id']]['triggered'])
        self.assertEqual(by_id[weekly_rule['id']]['window'], 'weekly')

        # Toggle & delete custom rule
        status, toggled = self.request(f"/api/rules/{hourly_rule['id']}/toggle", {})
        self.assertEqual(status, 200)
        self.assertFalse(toggled['enabled'])
        status, _ = self.request(f"/api/rules/{hourly_rule['id']}/delete", {})
        self.assertEqual(status, 200)
        _, st_after = self.request('/api/state?day=2026-12-06')
        self.assertFalse(any(r['id'] == hourly_rule['id'] for r in st_after['rules']))

    def test_web_assets_serve_200(self):
        for path in ('/', '/app.js', '/catalog.js', '/style.css', '/ui_state.js', '/live_sensor.js'):
            status, body = self.request(path)
            self.assertEqual(status, 200)
            self.assertTrue(len(body) > 100)

    def test_apple_health_webhook_sync_updates_cache_and_calendar(self):
        status, empty_resp = self.request('/api/apple-health/sync', {})
        self.assertEqual(status, 400)
        self.assertIn('error', empty_resp)

        status, res = self.request(
            '/api/apple-health/sync',
            dict(
                day='2026-12-08',
                resting_hr_bpm=61,
                hrv_ms=52,
                heart_rate_bpm=84,
                hour='15',
                steps=7200,
            ),
        )
        self.assertEqual(status, 200)
        self.assertTrue(res['ok'])
        self.assertEqual(res['day'], '2026-12-08')
        self.assertEqual(res['today']['resting_hr_bpm'], 61)
        self.assertEqual(res['today']['steps'], 7200)

        cal_status, cal = self.request('/api/calendar?start=2026-12-08&end=2026-12-08')
        self.assertEqual(cal_status, 200)
        day_data = cal['days']['2026-12-08']
        self.assertEqual(day_data['apple_health']['resting_hr_bpm'], 61)
        self.assertEqual(day_data['apple_health']['steps'], 7200)
        self.assertEqual(day_data['hourly_hr']['15'], 84)

        st_status, st = self.request('/api/state?day=2026-12-08')
        self.assertEqual(st_status, 200)
        self.assertEqual(st['health_context']['today']['resting_hr_bpm'], 61)
