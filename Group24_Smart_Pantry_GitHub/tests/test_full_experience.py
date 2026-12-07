import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from firmware.device_core import Detector, Outbox
from firmware.sampling import Sampler, resolve_lane_cal
from pantry.domain import Store


class _MockDualHardwareSensor:
    """Simulates a physical HX711 with A/B MUX switching and transition contamination."""

    def __init__(self, zero_a=100000.0, zero_b=-40000.0, cpg_a=400.0, cpg_b=-100.0, settle_reads=4):
        self.zero = {'A': zero_a, 'B': zero_b}
        self.cpg = {'A': cpg_a, 'B': cpg_b}
        self.load_g = {'A': 0.0, 'B': 0.0}
        self.settle_reads = settle_reads
        self.active_channel = 'A'
        self.dirty_reads_left = 0

    def ready(self):
        return True

    def read_raw(self, timeout_ms=0, extra_pulses=1):
        ch = self.active_channel
        if self.dirty_reads_left > 0:
            self.dirty_reads_left -= 1
            # Return bogus transient value during filter settling to prove discards work
            raw = 7777777 if ch == 'A' else -7777777
        else:
            raw = int(round(self.zero[ch] + self.load_g[ch] * self.cpg[ch]))

        next_ch = 'B' if extra_pulses == 2 else 'A'
        if next_ch != self.active_channel:
            self.active_channel = next_ch
            self.dirty_reads_left = self.settle_reads
        return raw


def _run_dual_cycle(sampler, now_ms, step_ms=100):
    """Advance Sampler through one full dual-channel cycle (A+B = 14 raw ticks at settle_reads=4)."""
    emitted = []
    for _ in range(14):
        emitted.extend(sampler.step(now_ms))
        now_ms += step_ms
    return emitted, now_ms


class FullExperienceTests(unittest.TestCase):
    def test_dual_channel_nonblocking_sampler_and_corner_invariance(self):
        calibration = {
            'format': 'dual_ab_v1',
            'board': 'qtpy_esp32s3',
            'rate': 'L',
            'bins': {
                '1': {
                    'data_pin': 17,
                    'clock_pin': 18,
                    'channels': {
                        'A': {'gain': 128, 'module_zero': 100000.0, 'zero': 100000.0, 'counts_per_g': 400.0},
                        'B': {'gain': 32, 'module_zero': -40000.0, 'zero': -40000.0, 'counts_per_g': -100.0},
                    },
                    'tared': True,
                    'tare_box_g': 315.0,
                },
                '2': {
                    'data_pin': 8,
                    'clock_pin': 9,
                    'channels': {
                        'A': {'gain': 128, 'module_zero': 50000.0, 'zero': 50000.0, 'counts_per_g': 410.0},
                        'B': {'gain': 32, 'module_zero': 10000.0, 'zero': 10000.0, 'counts_per_g': 105.0},
                    },
                    'tared': True,
                    'tare_box_g': 310.0,
                },
            },
        }
        cal1 = resolve_lane_cal(calibration, 1)
        cal2 = resolve_lane_cal(calibration, 2)
        s1 = _MockDualHardwareSensor(100000.0, -40000.0, 400.0, -100.0, settle_reads=4)
        s2 = _MockDualHardwareSensor(50000.0, 10000.0, 410.0, 105.0, settle_reads=4)

        lane1 = dict(id=1, revision=1, baseline_g=0.0, unit_g=382.0)
        lane2 = dict(id=2, revision=1, baseline_g=0.0, unit_g=382.0)

        with tempfile.TemporaryDirectory() as folder:
            queue = Outbox(str(Path(folder) / 'state'), 'rack24')
            sampler = Sampler(
                [(lane1, s1, cal1), (lane2, s2, cal2)],
                queue,
                lambda: '2026-12-07T15:00:00Z',
                0,
            )
            now_ms = 0
            # Prime initial reads (1 init + 14 cycle ticks)
            for _ in range(16):
                sampler.step(now_ms)
                now_ms += 100
            self.assertTrue(sampler.ready)
            self.assertEqual(sampler.paused_reason, '')
            self.assertIn('Lane 1:', sampler.status_summary())
            self.assertIn('Lane 2:', sampler.status_summary())

            # Place 382 g can in front, center, and rear on Lane 1 -> all sum to ~382 g
            for load_a, load_b in [(382.0, 0.0), (191.0, 191.0), (0.0, 382.0)]:
                s1.load_g = {'A': load_a, 'B': load_b}
                for _ in range(4):
                    _, now_ms = _run_dual_cycle(sampler, now_ms)
                self.assertAlmostEqual(sampler.channels[0]['last_g'], 382.0, delta=0.2)

    def test_bump_collision_and_transient_overload_do_not_halt_or_misfire(self):
        cal = {
            'mode': 'dual_ab',
            'channels': {
                'A': {'zero': 0.0, 'counts_per_g': 400.0},
                'B': {'zero': 0.0, 'counts_per_g': 100.0},
            },
            'settle_reads': 0,
            'samples_per_channel': 1,
        }
        sensor = _MockDualHardwareSensor(0.0, 0.0, 400.0, 100.0, settle_reads=0)
        sensor.load_g = {'A': 764.0, 'B': 764.0}  # 1528 g = 4 cans
        lane = dict(id=1, revision=1, baseline_g=1528.0, unit_g=382.0, settle_ms=1200)

        with tempfile.TemporaryDirectory() as folder:
            queue = Outbox(str(Path(folder) / 'state'), 'rack24')
            sampler = Sampler([(lane, sensor, cal)], queue, lambda: '2026-12-07T15:00:00Z', 0, oor_notice_ms=1500)

            now_ms = 0
            # Initial sample (1 init + 2 ticks)
            for _ in range(3):
                sampler.step(now_ms)
                now_ms += 100

            # Simulate violent hand collision: momentary > 5 kg overload, negative lift, and wild wobble
            collision_loads = [
                (3000.0, 2800.0),  # 5800 g (> 5 kg)
                (-20.0, -15.0),    # -35 g (< 0)
                (1200.0, 900.0),   # 2100 g
                (450.0, 450.0),    # 900 g
                (800.0, 800.0),    # 1600 g
            ]
            events = []
            for la, lb in collision_loads:
                sensor.load_g = {'A': la, 'B': lb}
                for _ in range(2):
                    events.extend(sampler.step(now_ms))
                    now_ms += 100
            self.assertEqual(sampler.paused_reason, '')
            self.assertEqual(events, [])

            # Hand leaves; tray settles cleanly at 3 cans (1146 g)
            sensor.load_g = {'A': 573.0, 'B': 573.0}
            for _ in range(12):
                events.extend(sampler.step(now_ms))
                now_ms += 200
            self.assertEqual(sampler.paused_reason, '')
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]['before_g'], 1528.0)
            self.assertEqual(events[0]['after_g'], 1146.0)

            # Lifting box off the scale for > 5000 ms pauses only this lane and keeps live readings updating
            sensor.load_g = {'A': -150.0, 'B': -150.0}
            for _ in range(30):
                sampler.step(now_ms)
                now_ms += 250
            self.assertEqual(sampler.paused_reason, '')
            self.assertEqual(sampler.channels[0]['state'], 'box_lifted')
            self.assertEqual(sampler.channels[0]['last_g'], -300.0)
            self.assertIn('BOX LIFTED', sampler.status_summary())
            notices = sampler.pop_notices()
            self.assertTrue(any('Box lifted off tray' in n for n in notices))

            # Placing box back (with 2 cans added while off-scale -> 1910 g) auto-resumes and emits 1 restock event
            sensor.load_g = {'A': 955.0, 'B': 955.0}
            resumed_events = []
            for _ in range(12):
                resumed_events.extend(sampler.step(now_ms))
                now_ms += 200
            self.assertEqual(sampler.paused_reason, '')
            self.assertEqual(sampler.channels[0]['state'], 'active')
            resumed_notices = sampler.pop_notices()
            self.assertTrue(any('Auto-resumed' in n for n in resumed_notices))
            self.assertEqual(len(resumed_events), 1)
            self.assertEqual(resumed_events[0]['before_g'], 1146.0)
            self.assertEqual(resumed_events[0]['after_g'], 1910.0)

    def test_fast_rate_respects_settle_ms_dwell_time(self):
        d = Detector(1000.0, threshold=20.0, spread=4.0, window=3, settle_ms=1200)
        # 3 samples at 180 ms intervals -> only 360 ms elapsed, must NOT fire yet
        self.assertIsNone(d.feed(750.0, now_ms=0))
        self.assertIsNone(d.feed(750.5, now_ms=180))
        self.assertIsNone(d.feed(750.0, now_ms=360))
        self.assertIsNone(d.feed(750.2, now_ms=540))

        # Bump at t=720 resets stability timer
        self.assertIsNone(d.feed(775.0, now_ms=720))

        # Re-stabilize starting at t=900
        self.assertIsNone(d.feed(750.0, now_ms=900))
        self.assertIsNone(d.feed(750.4, now_ms=1080))
        self.assertIsNone(d.feed(750.1, now_ms=1260))
        self.assertIsNone(d.feed(750.0, now_ms=1980))

        # At t=2160 (2160 - 900 = 1260 >= 1200 ms), confirms once with median of [750.1, 750.0, 750.2]
        self.assertEqual(d.feed(750.2, now_ms=2160), (1000.0, 750.1))

    def test_zero_friction_end_to_end_grab_quick_return_restock_and_review(self):
        base_time = datetime(2026, 12, 7, 15, 0, 0, tzinfo=timezone.utc)
        clock_state = {'t': base_time}

        def clock():
            return clock_state['t'].isoformat().replace('+00:00', 'Z')

        cal = {
            'mode': 'dual_ab',
            'channels': {
                'A': {'zero': 0.0, 'counts_per_g': 400.0},
                'B': {'zero': 0.0, 'counts_per_g': 100.0},
            },
            'settle_reads': 0,
            'samples_per_channel': 1,
        }
        sensor = _MockDualHardwareSensor(0.0, 0.0, 400.0, 100.0, settle_reads=0)
        sensor.load_g = {'A': 764.0, 'B': 764.0}  # 1528 g = 4 cans
        lane = dict(id=1, revision=1, baseline_g=1528.0, unit_g=382.0, settle_ms=1200)

        with tempfile.TemporaryDirectory() as folder:
            db = Store(Path(folder) / 'hardware.db', demo=False)
            db.configure_lane(
                1,
                dict(
                    product=dict(
                        name='Cola Can',
                        unit_g=382,
                        basis='per_item',
                        calories=150,
                        sugar_g=39,
                        caffeine_mg=34,
                    ),
                    count=4,
                ),
            )
            db.settings(dict(caffeine_cutoff='15:00', low_stock=1, auto_log=True))

            queue = Outbox(str(Path(folder) / 'state'), 'rack24')
            sampler = Sampler([(lane, sensor, cal)], queue, clock, 0)

            now_ms = 0
            for _ in range(3):
                sampler.step(now_ms)
                now_ms += 100

            def run_until_event(target_a, target_b, delta_seconds):
                nonlocal now_ms
                clock_state['t'] += timedelta(seconds=delta_seconds)
                sensor.load_g = {'A': target_a, 'B': target_b}
                emitted = []
                for _ in range(12):
                    emitted.extend(sampler.step(now_ms))
                    now_ms += 200
                self.assertEqual(len(emitted), 1)
                ev = emitted[0]
                res = db.ingest(ev)
                self.assertTrue(res['ok'])
                queue.ack(ev['event_id'])
                return ev

            # 1. Grab 1 can -> auto-consumed
            run_until_event(573.0, 573.0, 10)  # 1146 g
            snap = db.snapshot('2026-12-07')
            self.assertEqual(snap['lanes'][0]['count'], 3)
            self.assertEqual(snap['totals']['calories'], 150)
            self.assertEqual(snap['events'][0]['status'], 'consumed')

            # 2. Grab 1 can and put it back 45 s later -> auto-returned (cancels intake!)
            grab_ev = run_until_event(382.0, 382.0, 60)   # 764 g
            put_ev = run_until_event(573.0, 573.0, 45)    # 1146 g (within 120s)
            snap = db.snapshot('2026-12-07')
            self.assertEqual(snap['lanes'][0]['count'], 3)
            self.assertEqual(snap['totals']['calories'], 150)
            by_id = {ev['id']: ev for ev in snap['events']}
            self.assertEqual(by_id[grab_ev['event_id']]['status'], 'returned')
            self.assertEqual(by_id[put_ev['event_id']]['status'], 'returned')
            self.assertEqual(by_id[put_ev['event_id']]['related'], grab_ev['event_id'])

            # 3. Restock 2 cans (+764 g) -> auto-refill
            refill_ev = run_until_event(955.0, 955.0, 75)  # 1910 g
            snap = db.snapshot('2026-12-07')
            self.assertEqual(snap['lanes'][0]['count'], 5)
            self.assertEqual(snap['totals']['calories'], 150)
            self.assertEqual(snap['events'][0]['id'], refill_ev['event_id'])
            self.assertEqual(snap['events'][0]['status'], 'refill')
            self.assertEqual([e for e in snap['events'] if e['status'] in ('pending', 'review')], [])

            # 4. Half-drunk can (+180 g) -> requires manual review
            half_ev = run_until_event(1045.0, 1045.0, 30)  # 2090 g
            snap = db.snapshot('2026-12-07')
            self.assertIsNone(snap['lanes'][0]['count'])
            self.assertEqual(snap['events'][0]['id'], half_ev['event_id'])
            self.assertEqual(snap['events'][0]['status'], 'review')
            self.assertEqual(snap['totals']['calories'], 150)

    def test_transient_adc_saturation_recovers_while_sustained_saturation_halts(self):
        class GlitchableSensor(_MockDualHardwareSensor):
            def __init__(self):
                super().__init__(0.0, 0.0, 400.0, 100.0, settle_reads=0)
                self.glitch_b_count = 0
                self.lock_b_sat = False

            def read_raw(self, timeout_ms=0, extra_pulses=1):
                ch = self.active_channel
                raw = super().read_raw(timeout_ms=timeout_ms, extra_pulses=extra_pulses)
                if ch == 'B' and (self.lock_b_sat or self.glitch_b_count > 0):
                    if self.glitch_b_count > 0:
                        self.glitch_b_count -= 1
                    return 8388607
                return raw

        cal = {
            'mode': 'dual_ab',
            'channels': {
                'A': {'zero': 0.0, 'counts_per_g': 400.0},
                'B': {'zero': 0.0, 'counts_per_g': 100.0},
            },
            'settle_reads': 0,
            'samples_per_channel': 2,
            'max_sat_streak': 4,
        }
        sensor = GlitchableSensor()
        sensor.load_g = {'A': 191.0, 'B': 191.0}  # 382 g
        lane = dict(id=1, revision=1, baseline_g=382.0, unit_g=382.0)

        with tempfile.TemporaryDirectory() as folder:
            queue = Outbox(str(Path(folder) / 'state'), 'rack24')
            sampler = Sampler([(lane, sensor, cal)], queue, lambda: '2026-12-07T16:15:00Z', 0)

            now_ms = 0
            # Initial settled read
            for _ in range(5):
                sampler.step(now_ms)
                now_ms += 20
            self.assertAlmostEqual(sampler.channels[0]['last_g'], 382.0, delta=0.2)

            # Inject 1 transient 8388607 glitch on Channel B -> recovers cleanly without halting
            sensor.glitch_b_count = 1
            sensor.load_g = {'A': 195.0, 'B': 187.0}
            for _ in range(10):
                sampler.step(now_ms)
                now_ms += 20
            self.assertEqual(sampler.paused_reason, '')
            self.assertAlmostEqual(sampler.channels[0]['last_g'], 382.0, delta=0.2)

            # Sustained saturation (e.g., loose B+/B- wire) halts within max_sat_streak cycles
            sensor.lock_b_sat = True
            for _ in range(30):
                sampler.step(now_ms)
                now_ms += 20
            self.assertIn('ADC saturated on channel B', sampler.paused_reason)

    def test_toctou_ready_glitch_does_not_halt_while_real_dropout_triggers_watchdog(self):
        class ToctouSensor(_MockDualHardwareSensor):
            def __init__(self):
                super().__init__(0.0, 0.0, 400.0, 100.0, settle_reads=0)
                self.raise_once = False
                self.offline = False

            def read_raw(self, timeout_ms=0, extra_pulses=1):
                if self.offline:
                    raise OSError('HX711 timeout; inspect power and wiring')
                if self.raise_once:
                    self.raise_once = False
                    raise OSError('HX711 timeout; inspect power and wiring')
                return super().read_raw(timeout_ms=timeout_ms, extra_pulses=extra_pulses)

        cal = {
            'mode': 'dual_ab',
            'channels': {
                'A': {'zero': 0.0, 'counts_per_g': 400.0},
                'B': {'zero': 0.0, 'counts_per_g': 100.0},
            },
            'settle_reads': 0,
            'samples_per_channel': 2,
        }
        sensor = ToctouSensor()
        sensor.load_g = {'A': 191.0, 'B': 191.0}
        lane = dict(id=1, revision=1, baseline_g=382.0, unit_g=382.0)

        with tempfile.TemporaryDirectory() as folder:
            queue = Outbox(str(Path(folder) / 'state'), 'rack24')
            sampler = Sampler([(lane, sensor, cal)], queue, lambda: '2026-12-07T16:18:00Z', 0)

            now_ms = 0
            for _ in range(5):
                sampler.step(now_ms)
                now_ms += 20
            self.assertAlmostEqual(sampler.channels[0]['last_g'], 382.0, delta=0.2)

            # Transient TOCTOU timeout between ready() and read_raw(0) recovers cleanly
            sensor.raise_once = True
            sensor.load_g = {'A': 200.0, 'B': 182.0}
            for _ in range(6):
                sampler.step(now_ms)
                now_ms += 20
            self.assertEqual(sampler.paused_reason, '')
            self.assertAlmostEqual(sampler.channels[0]['last_g'], 382.0, delta=0.2)

            # Genuine sensor dropout for > 3000 ms still triggers SensorWatchdog
            sensor.offline = True
            for _ in range(20):
                sampler.step(now_ms)
                now_ms += 200
            self.assertIn('HX711 has not produced a sample', sampler.paused_reason)
