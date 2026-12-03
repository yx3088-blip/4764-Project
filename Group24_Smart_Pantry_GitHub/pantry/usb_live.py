"""Session-only USB diagnostics. Raw ADC data never enters the inventory store."""
from collections import deque
from pathlib import Path
import os
import re
import subprocess
import sys
import threading
import time

from .domain import Problem


class UsbLive:
    def __init__(self, port=None, *, clock=time.monotonic, popen=subprocess.Popen):
        self.port = port
        self.clock = clock
        self.popen = popen
        self.lock = threading.RLock()
        self.samples = deque(maxlen=300)
        self.recent = deque(maxlen=10)
        self.zero = None
        self.raw = None
        self.last = None
        self.count = 0
        self.started_at = clock()
        self.error = ''
        self.stopped = False
        self._stop = threading.Event()
        self._thread = None
        self._process = None

    def accept_line(self, line):
        line = line.strip()
        if line.startswith('PANTRY_ERROR:'):
            with self.lock:
                self.error = line.partition(':')[2][:300] or 'HX711 read failed'
            return
        match = re.fullmatch(r'PANTRY_RAW:(-?\d{1,8})', line)
        if not match:
            return
        raw = int(match[1])
        if not -8388608 <= raw <= 8388607:
            return
        with self.lock:
            self.raw = raw
            if raw in (-8388608, 8388607):
                self.error = 'ADC range limit reached. Check the load cell and its wiring.'
                return
            now = self.clock()
            if self.last is not None and now - self.last > 3:
                self.recent.clear()
            self.last = now
            self.count += 1
            self.error = ''
            self.recent.append((now, raw))
            self.samples.append((now, self.count, raw))
            if self.zero is None and len(self.recent) == 10:
                self.zero = sum(value for _, value in self.recent) / 10

    def snapshot(self):
        with self.lock:
            now = self.clock()
            age = None if self.last is None else max(0, int((now - self.last) * 1000))
            if not self.port:
                status, message = 'disabled', 'USB live readings are not enabled.'
            elif self.stopped:
                status, message = 'stopped', 'USB capture has stopped.'
            elif self.error:
                status, message = 'error', self.error
            elif age is not None and age > 3000:
                status, message = 'stale', 'No fresh reading for over 3 seconds. Check USB; restart capture if disconnected.'
            elif self.last is None:
                if now - self.started_at > 20:
                    status, message = 'error', 'No sensor reading received within 20 seconds. Check the port and wiring, then restart capture.'
                else:
                    status, message = 'connecting', 'Connecting to MicroPython. Close other serial / REPL sessions.'
            elif self.zero is None:
                status, message = 'zeroing', 'Keep the load end released while collecting 10 readings for the zero point.'
            else:
                status, message = 'live', 'Live USB readings. Uncalibrated ADC counts, not grams.'
            return dict(enabled=bool(self.port), status=status, message=message,
                        port=self.port, unit='counts', zero=self.zero, raw=self.raw,
                        delta=None if self.zero is None or self.raw is None else self.raw-self.zero,
                        age_ms=age, sample_count=self.count,
                        samples=[] if self.zero is None else [dict(seq=seq,
                            elapsed_ms=max(0, int((stamp-self.started_at)*1000)), delta=raw-self.zero)
                            for stamp, seq, raw in self.samples])

    def set_zero(self):
        with self.lock:
            if self.snapshot()['status'] != 'live' or len(self.recent) < 10:
                raise Problem('Wait for 10 fresh readings before setting zero.', 409)
            if self.clock() - self.recent[0][0] > 3:
                raise Problem('Keep the sensor connected until 10 fresh readings arrive.', 409)
            self.zero = sum(value for _, value in self.recent) / 10
            return self.snapshot()

    def start(self):
        if not self.port or self._thread is not None:
            return
        self.started_at = self.clock()
        self._thread = threading.Thread(target=self._capture, name='pantry-usb', daemon=True)
        self._thread.start()

    def _capture(self):
        script = Path(__file__).resolve().parents[1] / 'firmware' / 'live_sensor.py'
        command = [sys.executable, '-u', '-m', 'mpremote', 'connect', 'port:'+self.port,
                   'run', str(script)]
        output = deque(maxlen=5)
        process = None
        try:
            options = dict(stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, encoding='utf-8',
                           errors='replace', bufsize=1)
            if os.name == 'nt':
                options['creationflags'] = subprocess.CREATE_NO_WINDOW
            else:
                options['start_new_session'] = True
            with self.lock:
                if self._stop.is_set():
                    return
                process = self.popen(command, **options)
                self._process = process
            for line in process.stdout:
                if self._stop.is_set():
                    break
                self.accept_line(line)
                if not line.startswith('PANTRY_RAW:') and line.strip():
                    output.append(line.strip()[:250])
            if not self._stop.is_set():
                details = ' | '.join(output)[-600:]
                with self.lock:
                    self.error = ('USB capture ended. Close other REPL windows, check the port, '
                                  'and restart this command. ' + details)
        except Exception as error:
            if not self._stop.is_set():
                with self.lock:
                    self.error = 'Unable to start USB capture: ' + str(error)[:300]
        finally:
            if process is not None:
                self._terminate(process)
                if process.stdout:
                    process.stdout.close()

    @staticmethod
    def _terminate(process):
        if process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
            except ProcessLookupError:
                pass

    def stop(self):
        self._stop.set()
        with self.lock:
            process = self._process
            self.stopped = True
        if process is not None:
            self._terminate(process)
        if self._thread is not None:
            self._thread.join(timeout=3)
