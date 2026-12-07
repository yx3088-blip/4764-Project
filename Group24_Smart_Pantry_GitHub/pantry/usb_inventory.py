"""Calibrated USB samples -> inventory, with restart checks and a durable event journal."""
from collections import deque
import json
import math
import statistics
import threading
import uuid
from .domain import Problem, encode, integer, item_count, utcnow


class UsbInventory:
    KEY = 'usb_inventory_v1'

    def __init__(self, store, live, operation_lock=None):
        self.store, self.live = store, live
        self.operation_lock = operation_lock or threading.RLock()
        self.lock = threading.RLock()
        self.samples = deque(maxlen=5)
        self.last_count = self.sample_revision = None
        self.armed = False
        self.physical_baseline = None
        self.status = 'disabled'
        self.message = '尚未启用真实称重联动。先在 My Pantry 配置商品毛重和当前件数。'
        self._stop = threading.Event()
        self._thread = None
        self.state = dict(enabled=False, lane_id=None, pending=None, last_event_id=None)
        with store.connection() as c:
            row = c.execute('SELECT value FROM meta WHERE key=?', (self.KEY,)).fetchone()
        if row:
            try:
                data = json.loads(row[0])
                if not isinstance(data, dict) or type(data.get('enabled')) is not bool:
                    raise ValueError('Invalid binding')
                if data['enabled']:
                    integer(data.get('lane_id'), 'Lane', 1, 3)
                    integer(data.get('revision'), 'Revision')
                    if not isinstance(data.get('calibration_revision'), str) or not isinstance(data.get('device_id'), str):
                        raise ValueError('Missing identity')
                    weight = data.get('weight_g')
                    if type(weight) not in (int, float) or not math.isfinite(weight) or not 0 <= weight <= 5000:
                        raise ValueError('Invalid stored weight')
                self.state = data
                if data['enabled']:
                    self.status = 'paused' if data.get('paused') else 'waiting'
                    self.message = data.get('reason') or '已恢复联动设置，正在核对当前重量和保存的库存。'
            except (ValueError, TypeError, Problem):
                self.status = 'paused'
                self.message = '保存的联动设置损坏，未启用。请核对库存后重新启用。'

    def _save(self):
        with self.store.connection() as c:
            c.execute('INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (self.KEY, encode(self.state)))

    def snapshot(self):
        with self.lock:
            return dict(enabled=bool(self.state['enabled']), lane_id=self.state.get('lane_id'),
                        status=self.status, message=self.message,
                        last_event_id=self.state.get('last_event_id'),
                        notification_enabled=bool(self.store.notification_target),
                        stable_ready=self._stable() is not None)

    def assert_unbound(self, lane_id=None):
        with self.lock:
            if self.state['enabled'] and (lane_id is None or lane_id == self.state['lane_id']):
                raise Problem('请先暂停 USB 库存联动，再修改校准、商品或模拟该货道的取放。', 409)

    def _lane(self, lane_id):
        with self.store.connection() as c:
            row = c.execute('SELECT * FROM lanes WHERE id=?', (lane_id,)).fetchone()
            reviews = c.execute("SELECT 1 FROM events WHERE lane=? AND status='review'", (lane_id,)).fetchone()
        if not row or not row['product']:
            raise Problem('请先在 My Pantry 配置这条货道的商品、整件毛重和当前件数。', 409)
        if reviews:
            raise Problem('这条货道有待检查的重量事件，请先处理再启用。', 409)
        lane = dict(row)
        lane['product'] = json.loads(lane['product'])
        return lane

    @staticmethod
    def _tolerance(lane):
        return max(5, lane['product']['unit_g'] * .12)

    def _stable(self):
        if len(self.samples) < 5 or max(self.samples)-min(self.samples) > 2.5:
            return None
        return round(statistics.median(self.samples), 2)

    def _pause(self, message):
        self.armed = False
        self.physical_baseline = None
        self.samples.clear()
        self.status, self.message = 'paused', message
        if self.state['enabled']:
            self.state.update(paused=True, reason=message)
            self._save()

    def _flush_pending(self):
        event = self.state.get('pending')
        if not event:
            return
        # Ensure the event is durable even if an earlier journal write failed.
        self._save()
        result = self.store.ingest(event)
        if not result.get('ok') or result.get('event_id') != event['event_id']:
            raise Problem('USB 库存事件未确认，已保留原事件等待重试。', 409)
        with self.store.connection() as c:
            row = c.execute('SELECT status FROM events WHERE id=?', (event['event_id'],)).fetchone()
        previous = dict(self.state)
        self.state.update(weight_g=event['after_g'], last_event_id=event['event_id'], pending=None)
        if row['status'] == 'review':
            self.state.update(paused=True, reason='重量变化不能可靠对应整件商品，已记录并发送检查提醒；请处理后重新启用。')
        try:
            self._save()
        except Exception:
            self.state = previous
            raise
        if self.state.get('paused'):
            self.status, self.message = 'paused', self.state['reason']
            self.armed = False
            self.samples.clear()

    def configure(self, body):
        enabled = body.get('enabled')
        if type(enabled) is not bool:
            raise Problem('enabled must be true or false')
        with self.operation_lock, self.lock:
            self._flush_pending()
            if not enabled:
                self.state.update(enabled=False, paused=False, reason='')
                self._save()
                self.armed = False
                self.status, self.message = 'disabled', '真实称重联动已暂停；校准和重量显示仍可使用。'
                return self.snapshot()
            self.step()
            snap = self.live.snapshot()
            cal = snap.get('calibration', {})
            if snap.get('status') != 'live' or not snap.get('dual') or not cal.get('ready') or not cal.get('revision'):
                raise Problem('请先完成并保存双路校准，等待实时重量稳定。', 409)
            weight = self._stable()
            if weight is None:
                raise Problem('请保持托盘不动，等待连续 5 组稳定重量（约 6 秒）后再启用。', 409)
            lane_id = integer(body.get('lane_id'), 'Lane', 1, 3)
            lane = self._lane(lane_id)
            if item_count(lane['weight'], lane['product']['unit_g']) is None:
                raise Problem('保存的库存重量不能对应整件数量，请先核对并重设货道基线。', 409)
            if abs(weight-lane['weight']) > self._tolerance(lane):
                raise Problem('当前稳定重量 %.1f g 与货道库存 %.1f g 不符。请在 My Pantry 填入实际商品毛重和当前件数，或调整托盘上的商品后再启用。' % (weight,lane['weight']), 409)
            self.state.update(enabled=True, lane_id=lane_id, revision=lane['revision'],
                calibration_revision=cal['revision'], weight_g=lane['weight'],
                device_id=self.state.get('device_id') or 'usb-'+uuid.uuid4().hex,
                paused=False, reason='', pending=None)
            self._save()
            self.armed = True
            self.physical_baseline = weight
            self.status, self.message = 'active', '真实称重联动已启用。每次取放后保持稳定约 6 秒。'
            self.samples.clear()
            return self.snapshot()

    def step(self):
        with self.operation_lock, self.lock:
            try:
                self._flush_pending()
                snap = self.live.snapshot()
                cal = snap.get('calibration', {})
                revision = cal.get('revision')
                weight = snap.get('weight_g')
                valid = (snap.get('status') == 'live' and snap.get('dual') and cal.get('ready')
                         and revision and type(weight) in (int,float) and math.isfinite(weight)
                         and -5 < weight <= 5000)
                if not valid:
                    self.samples.clear()
                    self.armed = False
                    self.last_count = None
                    if self.state['enabled'] and not self.state.get('paused'):
                        self.status, self.message = 'fault', '等待有效的实时双路重量；恢复后会重新核对库存基线。'
                    return
                if revision != self.sample_revision:
                    self.samples.clear()
                    self.sample_revision = revision
                if self.state['enabled'] and revision != self.state['calibration_revision']:
                    if not self.state.get('paused'):
                        self._pause('校准参数已改变，联动已暂停。核对重量和库存后重新启用。')
                count = snap.get('sample_count')
                if type(count) is not int or count <= 0 or count == self.last_count:
                    return
                if self.last_count is not None and count != self.last_count + 1:
                    # Missing frames break the stability window. Recheck baseline
                    # before trusting any change that may span a capture gap.
                    self.samples.clear()
                    self.armed = False
                self.last_count = count
                self.samples.append(max(0.0, weight))
                stable = self._stable()
                if not self.state['enabled'] or self.state.get('paused') or stable is None:
                    return
                lane = self._lane(self.state['lane_id'])
                if lane['revision'] != self.state['revision'] or abs(lane['weight']-self.state['weight_g']) > .001:
                    self._pause('货道配置或库存已被其他操作改变。请核对实际库存后重新启用。')
                    return
                if not self.armed:
                    if abs(stable-lane['weight']) > self._tolerance(lane):
                        self._pause('恢复后的实际重量与保存的库存不符。未生成补猜事件；请核对商品数量后重新启用。')
                        return
                    self.armed = True
                    self.physical_baseline = stable
                    self.status, self.message = 'active', '基线核对通过，真实称重联动已恢复。'
                    self.samples.clear()
                    return
                if abs(stable-self.physical_baseline) < max(8, lane['product']['unit_g']*.1):
                    return
                with self.store.connection() as c:
                    row = c.execute('SELECT seq FROM devices WHERE id=?', (self.state['device_id'],)).fetchone()
                sequence = row['seq']+1 if row else 1
                event = dict(event_id=self.state['device_id']+':'+str(sequence),
                    device_id=self.state['device_id'], sequence=sequence, lane_id=lane['id'],
                    revision=lane['revision'], before_g=lane['weight'], after_g=stable,
                    captured_at=utcnow(), source='sensor')
                self.state['pending'] = event
                self._save()
                self._flush_pending()
                self.physical_baseline = stable
                self.samples.clear()
                if not self.state.get('paused'):
                    self.status, self.message = 'active', '已记录真实取放事件；已配置 ntfy 时通过现有通知队列发送。'
            except Problem as error:
                self._pause(str(error))
            except Exception:
                self.armed = False
                self.samples.clear()
                self.status, self.message = 'fault', '库存写入未完成；已保留事件重试。请暂时不要继续取放。'

    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name='pantry-usb-inventory', daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.wait(.2):
            try:
                self.step()
            except Exception:
                # Storage failure while persisting an error must not silently
                # kill the worker. Preserve the journal and retry next cycle.
                with self.lock:
                    self.armed = False
                    self.samples.clear()
                    self.status, self.message = 'fault', '无法访问库存存储，正在重试；请暂停取放。'

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
