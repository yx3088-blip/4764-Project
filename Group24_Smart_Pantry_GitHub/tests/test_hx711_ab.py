"""Model HX711's next-conversion selection, rather than returning canned read_raw values."""
import importlib.util
from pathlib import Path
import types
import unittest
from unittest.mock import patch


class Bus:
    def __init__(self):
        self.selected = 'A'
        self.values = {'A': -123456, 'B': 654321}
        self.bits = []
        self.frames = []
        self.calls = 0
        self.value = 0

    def finish(self):
        if self.calls:
            assert self.calls in (25, 26), self.calls
            self.frames.append((self.selected, self.calls))
            self.selected = 'A' if self.calls == 25 else 'B'
            self.calls = 0

    def ready(self):
        self.finish()
        self.value = self.values[self.selected] & 0xffffff
        return True

    def pulse(self):
        bit = (self.value >> (23-self.calls)) & 1 if self.calls < 24 else 0
        self.calls += 1
        return bit


class DriverTests(unittest.TestCase):
    def setUp(self):
        self.clock = 0
        self.sleeps = []
        def sleep(ms):
            self.sleeps.append(ms)
            self.clock += ms
        fake_time = types.SimpleNamespace(ticks_ms=lambda: self.clock,
            ticks_diff=lambda a,b:a-b, sleep_ms=sleep, sleep_us=lambda _:None)
        fake_machine = types.SimpleNamespace(Pin=None, disable_irq=lambda:0, enable_irq=lambda _:None)
        spec = importlib.util.spec_from_file_location('hx711_test_driver', Path(__file__).resolve().parents[1]/'firmware/hx711.py')
        module = importlib.util.module_from_spec(spec)
        with patch.dict('sys.modules', {'machine':fake_machine, 'time':fake_time}):
            spec.loader.exec_module(module)
        self.sensor = module.HX711.__new__(module.HX711)
        self.sensor.channel = 'A'
        self.bus = Bus()
        self.sensor.pulse = self.bus.pulse
        self.sensor.ready = self.bus.ready

    def test_switch_discards_previous_channel_and_waits_for_settling(self):
        self.assertEqual(self.sensor.read_raw(), -123456)
        self.assertEqual(self.sensor.read_raw(channel='B'), 654321)
        self.assertEqual(self.sensor.read_raw(channel='A'), -123456)
        self.bus.finish()
        self.assertEqual(self.bus.frames, [('A',25), ('A',26), ('B',26), ('B',25), ('A',25)])
        self.assertEqual(self.sleeps, [500,500])

    def test_same_channel_has_no_extra_settling_and_signed_extremes(self):
        self.bus.values['A'] = -8388608
        self.assertEqual(self.sensor.read_raw(), -8388608)
        self.bus.values['B'] = 8388607
        self.assertEqual(self.sensor.read_raw(channel='B'), 8388607)
        self.assertEqual(self.sensor.read_raw(channel='B'), 8388607)
        self.assertEqual(self.sleeps, [500])

    def test_invalid_channel_does_not_clock_and_timeout_is_bounded(self):
        with self.assertRaises(ValueError):
            self.sensor.read_raw(channel='C')
        self.assertEqual(self.bus.calls, 0)
        self.sensor.ready = lambda:False
        with self.assertRaises(OSError):
            self.sensor.read_raw(timeout_ms=10, channel='B')
        self.assertEqual(self.clock, 10)
