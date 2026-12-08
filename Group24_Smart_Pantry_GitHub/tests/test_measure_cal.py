import importlib
import json
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

from firmware.measure_cal import Calibrator, DEFAULT_BINS


class _PulseCountingPin:
    """Minimal Pin stub modeling HX711 24-bit output + channel MUX latch."""

    IN = 0
    OUT = 1

    def __init__(self, pin_id, mode, bus, value=0):
        self.pin_id = pin_id
        self.mode = mode
        self.bus = bus
        self._val = value

    def value(self, val=None):
        if val is None:
            if self.mode == _PulseCountingPin.IN:
                return self.bus.read_data_bit()
            return self._val
        prev = self._val
        self._val = val
        if self.mode == _PulseCountingPin.OUT:
            if prev == 0 and val == 1:
                self.bus.on_rising_edge()
            elif prev == 1 and val == 0:
                self.bus.on_falling_edge()


class _FakeHX711Bus:
    def __init__(self, value_fn):
        self.value_fn = value_fn
        self.channel = 'A'
        self.next_channel = 'A'
        self.pulses_in_read = 0
        self.bits = []
        self.completed_reads = []  # list of (channel_sampled, total_pulses, raw_returned)
        self.current_raw = 0
        self.clock_high = False

    def read_data_bit(self):
        if not self.bits and self.pulses_in_read == 0:
            return 0  # DOUT LOW = ready
        if self.bits:
            return self.bits[0]
        return 1

    def on_rising_edge(self):
        self.clock_high = True
        if self.pulses_in_read == 0:
            self.channel = self.next_channel
            self.current_raw = self.value_fn(self.channel, len(self.completed_reads))
            u24 = self.current_raw & 0xFFFFFF
            self.bits = [(u24 >> (23 - i)) & 1 for i in range(24)]
        self.pulses_in_read += 1

    def on_falling_edge(self):
        self.clock_high = False
        if self.bits:
            self.bits.pop(0)
        extra = self.pulses_in_read - 24
        if extra in (1, 2, 3):
            self.next_channel = {1: 'A', 2: 'B', 3: 'A64'}[extra]

    def on_power_down(self):
        self.channel = 'A'
        self.next_channel = 'A'
        self.pulses_in_read = 0
        self.bits = []


class HX711DriverTests(unittest.TestCase):
    def _load_hx711_with_bus(self, bus):
        saved_machine = sys.modules.get('machine')
        saved_hx711 = sys.modules.get('firmware.hx711')
        saved_time_attrs = {}
        def fake_sleep_us(us):
            if us >= 60 and bus.clock_high:
                bus.on_power_down()

        fake_time = {
            'ticks_ms': lambda: int(time.monotonic() * 1000),
            'ticks_diff': lambda a, b: a - b,
            'sleep_ms': lambda ms: None,
            'sleep_us': fake_sleep_us,
        }
        for k, v in fake_time.items():
            if hasattr(time, k):
                saved_time_attrs[k] = getattr(time, k)
            setattr(time, k, v)

        class PinStub:
            IN = 0
            OUT = 1

            def __init__(self, pin_id, mode, value=0):
                self._inner = _PulseCountingPin(pin_id, mode, bus, value=value)

            def value(self, val=None):
                return self._inner.value(val)

        fake_machine = types.ModuleType('machine')
        fake_machine.Pin = PinStub
        fake_machine.disable_irq = lambda: 0
        fake_machine.enable_irq = lambda irq: None
        sys.modules['machine'] = fake_machine
        sys.modules.pop('firmware.hx711', None)
        hx_mod = importlib.import_module('firmware.hx711')

        def cleanup():
            if saved_machine is None:
                sys.modules.pop('machine', None)
            else:
                sys.modules['machine'] = saved_machine
            if saved_hx711 is None:
                sys.modules.pop('firmware.hx711', None)
            else:
                sys.modules['firmware.hx711'] = saved_hx711
            for k in fake_time:
                if k in saved_time_attrs:
                    setattr(time, k, saved_time_attrs[k])
                else:
                    delattr(time, k)

        self.addCleanup(cleanup)
        return hx_mod

    def test_hx711_channel_pulse_counts_and_settling(self):
        reads_seen = []

        def value_fn(ch, idx):
            return 100000 if ch == 'A' else -25000

        bus = _FakeHX711Bus(value_fn)
        hx_mod = self._load_hx711_with_bus(bus)
        sensor = hx_mod.HX711(17, 18)

        orig_read_raw = sensor.read_raw

        def tracked_read_raw(timeout_ms=500, extra_pulses=1):
            bus.pulses_in_read = 0
            res = orig_read_raw(timeout_ms=timeout_ms, extra_pulses=extra_pulses)
            reads_seen.append((bus.channel, bus.pulses_in_read, res))
            bus.pulses_in_read = 0
            return res

        sensor.read_raw = tracked_read_raw

        # First read on A: 1 transition + 4 settling + 1 actual = 6 reads, all 25 pulses
        val_a = sensor.read_channel('A', settle_reads=4)
        self.assertEqual(val_a, 100000)
        self.assertEqual(len(reads_seen), 6)
        self.assertTrue(all(p == 25 for _, p, _ in reads_seen))

        # Subsequent read on A: 0 extra discards (only 1 read)
        reads_seen.clear()
        val_a2 = sensor.read_channel('A', settle_reads=4)
        self.assertEqual(val_a2, 100000)
        self.assertEqual(len(reads_seen), 1)
        self.assertEqual(reads_seen[0][1], 25)

        # Switch A -> B: 1 transition + 4 settling + 1 actual = 6 reads, all 26 pulses; last 5 sample B
        reads_seen.clear()
        val_b = sensor.read_channel('B', settle_reads=4)
        self.assertEqual(val_b, -25000)
        self.assertEqual(len(reads_seen), 6)
        self.assertTrue(all(p == 26 for _, p, _ in reads_seen))
        self.assertEqual(reads_seen[0][0], 'A')  # transition read still returned previous MUX
        self.assertTrue(all(ch == 'B' for ch, _, _ in reads_seen[1:]))

        # Staying on B performs 0 extra discards
        reads_seen.clear()
        self.assertEqual(sensor.read_channel('B', settle_reads=4), -25000)
        self.assertEqual(len(reads_seen), 1)

        # reset() clears cached channel so next read re-settles
        sensor.reset(settle_ms=0)
        self.assertIsNone(sensor._channel)
        reads_seen.clear()
        self.assertEqual(sensor.read_channel('B', settle_reads=4), -25000)
        self.assertEqual(len(reads_seen), 6)

    def test_hx711_saturation_and_backwards_compat(self):
        state = {'val': 42000}
        bus = _FakeHX711Bus(lambda ch, idx: state['val'])
        hx_mod = self._load_hx711_with_bus(bus)
        sensor = hx_mod.HX711(17, 18)

        orig_read_raw = sensor.read_raw

        def tracked_read_raw(timeout_ms=500, extra_pulses=1):
            bus.pulses_in_read = 0
            res = orig_read_raw(timeout_ms=timeout_ms, extra_pulses=extra_pulses)
            bus.pulses_in_read = 0
            return res

        sensor.read_raw = tracked_read_raw

        # Legacy default read_raw and average still work
        self.assertEqual(sensor.read_raw(), 42000)
        self.assertEqual(sensor.average(samples=10), 42000.0)

        # Saturation check raises ValueError when checked=True
        state['val'] = hx_mod.ADC_MAX
        with self.assertRaises(ValueError):
            sensor.read_channel('A', settle_reads=0, checked=True)
        self.assertEqual(sensor.read_channel('A', settle_reads=0, checked=False), hx_mod.ADC_MAX)

        state['val'] = hx_mod.ADC_MIN
        with self.assertRaises(ValueError):
            sensor.read_channel('B', settle_reads=0, checked=True)

    def test_hx711_transient_saturation_retries_cleanly(self):
        calls = {'n': 0}

        def value_fn(ch, idx):
            calls['n'] += 1
            # First read returns a transient conversion-boundary ADC_MAX spike, then valid reading
            return 8388607 if calls['n'] == 2 else 55000

        bus = _FakeHX711Bus(value_fn)
        hx_mod = self._load_hx711_with_bus(bus)
        sensor = hx_mod.HX711(17, 18)

        orig_read_raw = sensor.read_raw

        def tracked_read_raw(timeout_ms=500, extra_pulses=1):
            bus.pulses_in_read = 0
            res = orig_read_raw(timeout_ms=timeout_ms, extra_pulses=extra_pulses)
            bus.pulses_in_read = 0
            return res

        sensor.read_raw = tracked_read_raw

        self.assertEqual(sensor.read_channel('A', settle_reads=0, checked=True, retries=3), 55000)


class FakeDualSensor:
    """In-memory dual-channel sensor simulating independent loads on Channel A and Channel B."""

    def __init__(self, data_pin, clock_pin, zero_a=100000.0, zero_b=-50000.0, cpg_a=400.0, cpg_b=-100.0):
        self.data_pin = data_pin
        self.clock_pin = clock_pin
        self.zero = {'A': zero_a, 'B': zero_b}
        self.cpg = {'A': cpg_a, 'B': cpg_b}
        self.load_g = {'A': 0.0, 'B': 0.0}
        self.reset_count = 0

    def reset(self):
        self.reset_count += 1

    def read_stats(self, channel='A', samples=15, trim=2, settle_reads=4, timeout_ms=1200, checked=True):
        ch = channel.upper()
        val = int(round(self.zero[ch] + self.load_g[ch] * self.cpg[ch]))
        if checked and val in (-8388608, 8388607):
            raise ValueError('ADC saturated')
        values = [val for _ in range(samples)]
        return {
            'channel': ch,
            'gain': 128 if ch == 'A' else 32,
            'mean': float(val),
            'median': float(val),
            'min': val,
            'max': val,
            'spread': 0 if val in (-8388608, 8388607) else 2,
            'trimmed_spread': 0,
            'std': 0.5,
            'count': samples,
            'trimmed_count': samples,
            'values': values,
        }


class MeasureCalWorkflowTests(unittest.TestCase):
    def test_full_dual_ab_calibration_tare_and_sum_workflow(self):
        sensors = {}

        def factory(data_pin, clock_pin):
            s = FakeDualSensor(data_pin, clock_pin, zero_a=120000.0, zero_b=-40000.0, cpg_a=400.0, cpg_b=-100.0)
            sensors[(data_pin, clock_pin)] = s
            return s

        with tempfile.TemporaryDirectory() as folder:
            cal_path = str(Path(folder) / 'calibration.json')
            cal = Calibrator(cal_file=cal_path, sensor_factory=factory)
            sensor = cal.get_sensor(1)

            # 1. Calibrate Channel A alone with 187 g phone
            sensor.load_g = {'A': 0.0, 'B': 0.0}
            # Trigger loaded step right before second prompt by swapping load via custom input_fn
            step_state = {'n': 0}

            def scripted_input(_prompt):
                step_state['n'] += 1
                idx = step_state['n']
                if idx == 1:
                    sensor.load_g = {'A': 0.0, 'B': 0.0}
                elif idx == 2:
                    sensor.load_g = {'A': 187.0, 'B': 0.0}
                elif idx == 3:
                    sensor.load_g = {'A': 0.0, 'B': 0.0}
                elif idx == 4:
                    sensor.load_g = {'A': 0.0, 'B': 187.0}
                elif idx == 5:
                    # Empty pantry box: 320 g split 170 g on A, 150 g on B
                    sensor.load_g = {'A': 170.0, 'B': 150.0}
                return ''

            cal._input = scripted_input

            res_a = cal.calibrate_channel(1, 'A', known_grams=187.0)
            self.assertIsNotNone(res_a)
            self.assertAlmostEqual(res_a['counts_per_g'], 400.0, places=2)
            self.assertAlmostEqual(res_a['module_zero'], 120000.0, places=2)

            # 2. Calibrate Channel B alone with 187 g phone (negative slope!)
            res_b = cal.calibrate_channel(1, 'B', known_grams=187.0)
            self.assertIsNotNone(res_b)
            self.assertAlmostEqual(res_b['counts_per_g'], -100.0, places=2)
            self.assertAlmostEqual(res_b['module_zero'], -40000.0, places=2)

            # 3. Assemble 320 g empty pantry box and run tare
            tare_res = cal.tare_bin(1)
            self.assertIsNotNone(tare_res)
            self.assertAlmostEqual(tare_res['tare_box_g'], 320.0, places=1)
            self.assertAlmostEqual(cal.read_bin_grams(1)['total_g'], 0.0, places=1)

            # 4. Reload fresh Calibrator from disk (simulate ESP32 reboot)
            reloaded = Calibrator(cal_file=cal_path, sensor_factory=factory)
            self.assertTrue(reloaded.is_bin_calibrated(1))
            reloaded_sensor = reloaded.get_sensor(1)

            # Place 380 g soda can at front (all on A), center (split 50/50), and rear (all on B)
            for load_a, load_b in [(380.0, 0.0), (190.0, 190.0), (0.0, 380.0)]:
                reloaded_sensor.load_g = {'A': 170.0 + load_a, 'B': 150.0 + load_b}
                reading = reloaded.read_bin_grams(1)
                self.assertAlmostEqual(reading['grams_a'], load_a, delta=0.2)
                self.assertAlmostEqual(reading['grams_b'], load_b, delta=0.2)
                self.assertAlmostEqual(reading['total_g'], 380.0, delta=0.2)

    def test_bin1_and_bin2_default_pins_and_independent_persistence(self):
        self.assertEqual(DEFAULT_BINS[1]['data_pin'], 17)   # A1 DATA
        self.assertEqual(DEFAULT_BINS[1]['clock_pin'], 18)  # A0 SCK
        self.assertEqual(DEFAULT_BINS[2]['clock_pin'], 9)   # A2 SCK
        self.assertEqual(DEFAULT_BINS[2]['data_pin'], 8)    # A3 DATA

        sensors = {}

        def factory(data_pin, clock_pin):
            s = FakeDualSensor(data_pin, clock_pin, cpg_a=410.0, cpg_b=105.0)
            sensors[(data_pin, clock_pin)] = s
            return s

        with tempfile.TemporaryDirectory() as folder:
            cal_path = str(Path(folder) / 'calibration.json')
            cal = Calibrator(cal_file=cal_path, sensor_factory=factory)

            for bin_id in (1, 2):
                s = cal.get_sensor(bin_id)
                phase = {'n': 0}

                def bin_input(_p, s=s, phase=phase):
                    phase['n'] += 1
                    if phase['n'] == 1:
                        s.load_g = {'A': 0.0, 'B': 0.0}
                    elif phase['n'] == 2:
                        s.load_g = {'A': 200.0, 'B': 0.0}
                    elif phase['n'] == 3:
                        s.load_g = {'A': 0.0, 'B': 0.0}
                    elif phase['n'] == 4:
                        s.load_g = {'A': 0.0, 'B': 200.0}
                    elif phase['n'] == 5:
                        s.load_g = {'A': 160.0, 'B': 140.0}
                    return ''

                cal._input = bin_input
                cal.calibrate_channel(bin_id, 'A', known_grams=200.0)
                cal.calibrate_channel(bin_id, 'B', known_grams=200.0)
                cal.tare_bin(bin_id)

            saved = json.loads(Path(cal_path).read_text(encoding='utf-8'))
            self.assertEqual(saved['bins']['1']['data_pin'], 17)
            self.assertEqual(saved['bins']['1']['clock_pin'], 18)
            self.assertEqual(saved['bins']['2']['data_pin'], 8)
            self.assertEqual(saved['bins']['2']['clock_pin'], 9)
            self.assertTrue(saved['bins']['1']['tared'])
            self.assertTrue(saved['bins']['2']['tared'])

    def test_zero_signal_rejected_and_corrupt_file_handled(self):
        def factory(data_pin, clock_pin):
            return FakeDualSensor(data_pin, clock_pin, cpg_a=0.0, cpg_b=0.0)

        with tempfile.TemporaryDirectory() as folder:
            cal_path = Path(folder) / 'calibration.json'
            cal_path.write_text('{broken json', encoding='utf-8')

            cal = Calibrator(cal_file=str(cal_path), sensor_factory=factory, input_fn=lambda _: '')
            self.assertEqual(cal.data['bins'], {})

            res = cal.calibrate_channel(1, 'A', known_grams=200.0)
            self.assertIsNone(res)
            self.assertFalse(cal.is_bin_calibrated(1))
