"""USB A/B sampling with optional persistent calibration."""
from collections import deque
from pathlib import Path
import math
import os
import re
import subprocess
import sys
import threading
import time

from .domain import Problem, number
from .usb_calibration import load_profile, save_profile


class UsbLive:
    def __init__(self, port=None, *, clock=time.monotonic, popen=subprocess.Popen, calibration_path=None):
        self.port, self.clock, self.popen = port, clock, popen
        self.lock = threading.RLock()
        self.samples = deque(maxlen=300)
        self.recent = deque(maxlen=10)
        self.zero = self.raw = self.zero_b = self.raw_b = self.last = None
        self.dual = False
        self.count = 0
        self.reference = None
        self.coefficients = None
        self.started_at = clock()
        self.error = ''
        self.stopped = False
        self._stop = threading.Event()
        self._thread = self._process = None
        self.calibration_path = Path(calibration_path) if calibration_path is not None else None
        self.calibration_revision = None
        self.calibration_saved = False
        self.calibration_loaded = False
        self.calibration_error = ''
        self.auto_zero = True
        if self.calibration_path is not None:
            try:
                profile = load_profile(self.calibration_path)
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError, KeyError) as error:
                self.calibration_error = '保存的校准文件无法读取，请重新校准：' + str(error)
                self.auto_zero = False
            else:
                self.zero, self.zero_b = profile['zero'], profile['zero_b']
                self.coefficients = tuple(profile['coefficients'])
                self.calibration_revision = profile['revision']
                self.calibration_saved = self.calibration_loaded = self.dual = True
                self.auto_zero = False

    def _save_calibration(self, zero, zero_b, coefficients):
        try:
            profile = save_profile(self.calibration_path, zero, zero_b, coefficients)
        except (OSError, ValueError) as error:
            self.calibration_error = '校准保存失败，原参数仍保留：' + str(error)
            raise Problem(self.calibration_error, 503) from None
        self.zero, self.zero_b = zero, zero_b
        self.coefficients = tuple(coefficients)
        self.calibration_revision = profile['revision']
        self.calibration_saved = self.calibration_path is not None
        self.calibration_loaded = False
        self.calibration_error = ''
        self.auto_zero = False

    def reset_calibration(self):
        with self.lock:
            if self.calibration_path is not None:
                try:
                    self.calibration_path.unlink(missing_ok=True)
                except OSError as error:
                    raise Problem('无法清除保存的校准：' + str(error), 503) from None
            self.zero = self.zero_b = None
            self.coefficients = self.reference = None
            self.calibration_revision = None
            self.calibration_saved = self.calibration_loaded = False
            self.calibration_error = ''
            self.auto_zero = True
            self.recent.clear()
            self.samples.clear()
            return self.snapshot()

    def accept_line(self, line):
        line = line.strip()
        if line.startswith('PANTRY_ERROR:'):
            with self.lock:
                self.error = line.partition(':')[2][:300] or 'HX711 read failed'
                self.recent.clear()
            return
        pair = re.fullmatch(r'PANTRY_AB:(-?\d{1,8}),(-?\d{1,8})', line)
        single = re.fullmatch(r'PANTRY_RAW:(-?\d{1,8})', line)
        if not pair and not single:
            return
        a = int(pair[1] if pair else single[1])
        b = int(pair[2]) if pair else None
        values = (a, b) if pair else (a,)
        if any(not -8388608 <= v <= 8388607 for v in values):
            return
        with self.lock:
            if not pair and self.coefficients is not None:
                # A legacy stream must not destroy a valid saved dual profile.
                self.error = '收到旧版单路数据。校准已保留，请更新双通道采样程序后重启采集。'
                self.recent.clear()
                return
            if any(v in (-8388608, 8388607) for v in values):
                bad = 'A' if a in (-8388608, 8388607) else 'B'
                self.error = 'Channel %s ADC range limit reached. Check load and wiring.' % bad
                self.recent.clear()
                return
            if self.dual != bool(pair):
                self.dual = bool(pair)
                self.zero = self.zero_b = None
                self.reference = self.coefficients = None
                self.calibration_revision = None
                self.calibration_saved = self.calibration_loaded = False
                self.recent.clear()
                self.samples.clear()
            now = self.clock()
            if self.last is not None and now - self.last > 3:
                self.recent.clear()
            self.raw, self.raw_b, self.last = a, b, now
            self.count += 1
            self.error = ''
            self.recent.append((now, a, b))
            self.samples.append((now, self.count, a, b))
            if self.auto_zero and self.zero is None and len(self.recent) == 10:
                self.zero = sum(v[1] for v in self.recent) / 10
                self.zero_b = sum(v[2] for v in self.recent) / 10 if self.dual else None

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
                status, message = 'stale', '超过 3 秒没有完整读数。检查 USB，并重启采集。'
            elif self.last is None:
                status = 'error' if now - self.started_at > 20 else 'connecting'
                message = ('20 秒内未收到读数，请检查端口和驱动。' if status == 'error' else
                           '正在连接 MicroPython，请关闭其他串口 / REPL 窗口。')
            elif self.calibration_error and self.zero is None:
                status, message = 'calibration_error', self.calibration_error
            elif self.zero is None:
                status, message = 'zeroing', '保持空托盘，等待 10 组读数建立零点（双通道约 12 秒）。'
            else:
                status = 'live'
                message = ('A/B 顺序采样，约每 1.2 秒一组；放置后等待 12 秒再归零或校准。' if self.dual else
                           '当前只有 A 通道。请上传新版 hx711.py 并重启双通道采集。')
            da = None if self.zero is None or self.raw is None else self.raw-self.zero
            db = None if self.zero_b is None or self.raw_b is None else self.raw_b-self.zero_b
            result = dict(enabled=bool(self.port), status=status, message=message,
                          port=self.port, unit='counts', zero=self.zero, raw=self.raw, delta=da,
                          dual=self.dual, raw_b=self.raw_b, zero_b=self.zero_b, delta_b=db,
                          age_ms=age, sample_count=self.count, recent_count=len(self.recent),
                          calibration=dict(ready=self.coefficients is not None,
                              reference_saved=self.reference is not None,
                              reference_mass_g=None if self.reference is None else self.reference[2],
                              session_only=self.calibration_path is None,
                              saved=self.calibration_saved, loaded=self.calibration_loaded,
                              revision=self.calibration_revision, error=self.calibration_error),
                          samples=[] if self.zero is None else [dict(seq=seq,
                              elapsed_ms=max(0, int((stamp-self.started_at)*1000)), delta=a-self.zero,
                              delta_b=None if b is None or self.zero_b is None else b-self.zero_b)
                              for stamp, seq, a, b in self.samples])
            if self.coefficients is not None:
                result['weight_g'] = (self.coefficients[0]*da + self.coefficients[1]*db
                                      if status == 'live' else None)
            return result

    def _fresh_mean(self):
        if self.snapshot()['status'] != 'live' or len(self.recent) < 10:
            raise Problem('请等待 10 组新读数，再归零或校准。', 409)
        # Ten sequential A/B pairs take about 12 seconds at RATE=L.
        if self.clock()-self.recent[0][0] > (15 if self.dual else 3):
            raise Problem('样本间隔过长，请保持连接并等待新读数。', 409)
        return (sum(v[1] for v in self.recent)/10,
                sum(v[2] for v in self.recent)/10 if self.dual else None)

    def set_zero(self):
        with self.lock:
            zero, zero_b = self._fresh_mean()
            if self.coefficients is not None:
                # Tare only updates offsets; the independently measured sensitivities remain valid.
                self._save_calibration(zero, zero_b, self.coefficients)
            else:
                self.zero, self.zero_b = zero, zero_b
            self.reference = None
            return self.snapshot()

    def calibrate(self, body):
        with self.lock:
            if not self.dual:
                raise Problem('校准需要 A 和 B 两路完整读数。', 409)
            if self.coefficients is not None:
                raise Problem('请先点击重新校准；仅调整空载零点可使用空托盘归零。', 409)
            mass = number(body.get('mass_g'), '已知质量 (10–5000 g)', 10, 5000)
            stage = body.get('stage')
            if stage not in ('left', 'right'):
                raise Problem('请选择左侧或右侧校准。')
            a, b = self._fresh_mean()
            da, db = a-self.zero, b-self.zero_b
            amplitude = math.hypot(da, db)
            if amplitude < 50:
                raise Problem('载荷信号过小，请确认已放上参考物，且没有带载归零。', 409)
            spread_a = max(v[1] for v in self.recent)-min(v[1] for v in self.recent)
            spread_b = max(v[2] for v in self.recent)-min(v[2] for v in self.recent)
            if math.hypot(spread_a, spread_b) > amplitude * .02:
                raise Problem('最近 10 组读数还不稳定，请手离开并再等待 12 秒。', 409)
            if stage == 'left':
                self.reference = (da, db, mass)
                self.coefficients = None
            else:
                if self.reference is None:
                    raise Problem('请先保存左侧参考点。', 409)
                a1, b1, m1 = self.reference
                det = a1*db-da*b1
                # Nearly identical load shares cannot determine two sensitivities.
                if abs(det) < .1*math.hypot(a1, b1)*amplitude:
                    raise Problem('两个位置的受力比例太接近，请把参考物移到另一侧；检查两路是否响应。', 409)
                ka, kb = (m1*db-mass*b1)/det, (a1*mass-da*m1)/det
                if not all(math.isfinite(v) and abs(v)>1e-12 for v in (ka, kb)):
                    raise Problem('无法求得有效的两路系数，请检查接线和安装。', 409)
                # With both supports under compression, neither should require
                # large negative or cancelling contributions to fit the mass.
                for x, y, m in ((a1,b1,m1),(da,db,mass)):
                    if not (-.1*m <= ka*x <= 1.1*m and -.1*m <= kb*y <= 1.1*m):
                        raise Problem('校准得到异常受力分配，请检查托盘碰框、安装方向或零点。', 409)
                self._save_calibration(self.zero, self.zero_b, (ka, kb))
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
                if not line.startswith(('PANTRY_RAW:', 'PANTRY_AB:')) and line.strip():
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
