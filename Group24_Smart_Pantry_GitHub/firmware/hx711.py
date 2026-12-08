from machine import Pin, disable_irq, enable_irq
from time import ticks_ms, ticks_diff, sleep_ms, sleep_us

ADC_MIN = -8388608
ADC_MAX = 8388607

CHANNEL_PULSES = {
    'A': 1,
    'B': 2,
    'A64': 3,
}

CHANNEL_GAINS = {
    'A': 128,
    'B': 32,
    'A64': 64,
}


def _normalize_channel(channel):
    if not isinstance(channel, str):
        raise ValueError('Channel must be A, B, or A64')
    ch = channel.upper()
    if ch not in CHANNEL_PULSES:
        raise ValueError('Channel must be A, B, or A64')
    return ch


class HX711:
    """MicroPython HX711 24-bit ADC driver with A/B channel switching."""

    def __init__(self, data_pin, clock_pin):
        self.data_pin = data_pin
        self.clock_pin = clock_pin
        self._channel = None
        self.data = Pin(data_pin, Pin.IN)
        self.clock = Pin(clock_pin, Pin.OUT, value=0)

    def ready(self):
        return self.data.value() == 0

    def power_down(self):
        self.clock.value(0)
        self.clock.value(1)
        sleep_us(100)

    def power_up(self):
        self.clock.value(0)

    def reset(self, settle_ms=450):
        self.power_down()
        sleep_ms(1)
        self.power_up()
        sleep_ms(settle_ms)
        self._channel = None

    def pulse(self):
        irq = disable_irq()
        try:
            self.clock.value(1)
            sleep_us(1)
            bit = self.data.value()
            self.clock.value(0)
        finally:
            self.clock.value(0)
            enable_irq(irq)
        sleep_us(1)
        return bit

    def _read_bits(self, extra_pulses=1):
        value = 0
        for _ in range(24):
            value = (value << 1) | self.pulse()
        for _ in range(extra_pulses):
            self.pulse()
        return value - 0x1000000 if value & 0x800000 else value

    def try_read_raw(self, extra_pulses=1):
        """Return signed 24-bit sample if ready right now, else None (non-blocking)."""
        if not self.ready():
            return None
        return self._read_bits(extra_pulses=extra_pulses)

    def read_raw(self, timeout_ms=500, extra_pulses=1):
        start = ticks_ms()
        while not self.ready():
            if ticks_diff(ticks_ms(), start) >= timeout_ms:
                raise OSError('HX711 timeout; inspect power and wiring')
            sleep_us(200)
        return self._read_bits(extra_pulses=extra_pulses)

    def select_channel(self, channel='A', settle_reads=4, timeout_ms=1200):
        ch = _normalize_channel(channel)
        if self._channel == ch:
            return
        pulses = CHANNEL_PULSES[ch]
        # First read latches the MUX/PGA setting; discard settle_reads conversions so 10-SPS filter settles.
        self.read_raw(timeout_ms=timeout_ms, extra_pulses=pulses)
        for _ in range(settle_reads):
            self.read_raw(timeout_ms=timeout_ms, extra_pulses=pulses)
        self._channel = ch

    def read_channel(self, channel='A', timeout_ms=1200, settle_reads=4, checked=True, retries=3):
        ch = _normalize_channel(channel)
        raw = 0
        for attempt in range(retries + 1):
            self.select_channel(ch, settle_reads=settle_reads, timeout_ms=timeout_ms)
            raw = self.read_raw(timeout_ms=timeout_ms, extra_pulses=CHANNEL_PULSES[ch])
            if not checked or raw not in (ADC_MIN, ADC_MAX):
                return raw
            if attempt < retries:
                self._channel = None
        raise ValueError('HX711 ADC saturated (%d) on channel %s' % (raw, ch))

    def read_stats(self, channel='A', samples=15, trim=2, settle_reads=4, timeout_ms=1200, checked=True):
        if samples < 1:
            raise ValueError('samples must be >= 1')
        ch = _normalize_channel(channel)
        self.select_channel(ch, settle_reads=settle_reads, timeout_ms=timeout_ms)
        values = [
            self.read_channel(ch, timeout_ms=timeout_ms, settle_reads=0, checked=checked)
            for _ in range(samples)
        ]
        ordered = sorted(values)
        cut = trim if (trim > 0 and samples > 2 * trim) else 0
        trimmed = ordered[cut:samples - cut] if cut else ordered

        # Shift by first value so 32-bit ESP32 floats retain full precision.
        base = trimmed[0]
        n = len(trimmed)
        mean_offset = sum(v - base for v in trimmed) / float(n)
        mean = base + mean_offset
        if n > 1:
            var = sum(((v - base) - mean_offset) ** 2 for v in trimmed) / float(n - 1)
            std = var ** 0.5
        else:
            std = 0.0

        mid = n // 2
        if n % 2 == 1:
            median = float(trimmed[mid])
        else:
            median = (trimmed[mid - 1] + trimmed[mid]) / 2.0

        return {
            'channel': ch,
            'gain': CHANNEL_GAINS[ch],
            'mean': mean,
            'median': median,
            'min': ordered[0],
            'max': ordered[-1],
            'trimmed_min': trimmed[0],
            'trimmed_max': trimmed[-1],
            'spread': ordered[-1] - ordered[0],
            'trimmed_spread': trimmed[-1] - trimmed[0],
            'std': std,
            'count': samples,
            'trimmed_count': n,
            'values': values,
        }

    def average(self, samples=20, channel=None):
        if channel is not None:
            return self.read_stats(channel=channel, samples=samples, trim=2)['mean']
        values = sorted(self.read_raw() for _ in range(samples))
        trimmed = values[2:-2] if samples >= 10 else values
        return sum(trimmed) / len(trimmed)
