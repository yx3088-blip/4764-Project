from machine import Pin, disable_irq, enable_irq
from time import ticks_ms, ticks_diff, sleep_ms, sleep_us


class HX711:
    def __init__(self, data_pin, clock_pin):
        self.data=Pin(data_pin,Pin.IN)
        self.clock=Pin(clock_pin,Pin.OUT,value=0)

    def ready(self):
        return self.data.value()==0

    def pulse(self):
        irq=disable_irq()
        try:
            self.clock.value(1)
            sleep_us(1)
            bit=self.data.value()
            self.clock.value(0)
        finally:
            self.clock.value(0)
            enable_irq(irq)
        sleep_us(1)
        return bit

    def read_raw(self, timeout_ms=500):
        start=ticks_ms()
        while not self.ready():
            if ticks_diff(ticks_ms(),start)>=timeout_ms:
                raise OSError('HX711 timeout; inspect power and wiring')
            sleep_ms(1)
        value=0
        for _ in range(24):
            value=(value<<1)|self.pulse()
        self.pulse()
        return value-0x1000000 if value&0x800000 else value

    def average(self, samples=20):
        values=sorted(self.read_raw() for _ in range(samples))
        trimmed=values[2:-2] if samples>=10 else values
        return sum(trimmed)/len(trimmed)
