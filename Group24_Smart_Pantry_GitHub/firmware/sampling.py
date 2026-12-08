try:
    from device_core import Detector, SensorWatchdog
except ImportError:
    from .device_core import Detector, SensorWatchdog


def _median(values):
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def resolve_lane_cal(calibration, lane_id):
    """Resolve either dual_ab_v1 or legacy single-channel calibration for a lane."""
    key = str(lane_id)
    if calibration.get('format') == 'dual_ab_v1' or 'bins' in calibration:
        rec = calibration.get('bins', {}).get(key)
        if not isinstance(rec, dict):
            raise ValueError('Missing dual_ab calibration for lane %s' % lane_id)
        channels = rec.get('channels', {})
        resolved = {}
        for ch in ('A', 'B'):
            entry = channels.get(ch)
            if not isinstance(entry, dict) or abs(float(entry['counts_per_g'])) < 0.01:
                raise ValueError('Invalid calibration on lane %s channel %s' % (lane_id, ch))
            resolved[ch] = dict(entry)
        return {
            'mode': 'dual_ab',
            'channels': resolved,
            'data_pin': rec.get('data_pin'),
            'clock_pin': rec.get('clock_pin'),
            'tared': rec.get('tared', False),
            'tare_box_g': rec.get('tare_box_g', 0.0),
            'settle_reads': rec.get('settle_reads', 4),
            'samples_per_channel': rec.get('samples_per_channel', 3),
        }

    cal = calibration[key]
    if abs(float(cal['counts_per_g'])) < 0.01:
        raise ValueError('Invalid calibration')
    return cal


class DualChannelReader:
    """Non-blocking A/B multiplexer state machine for a single HX711."""

    def __init__(self, sensor, cal_a, cal_b, settle_reads=4, samples_per_channel=3, max_sat_streak=6):
        self.sensor = sensor
        self.cal_a = cal_a
        self.cal_b = cal_b
        self.settle_reads = settle_reads
        self.samples_per_channel = samples_per_channel
        self.max_sat_streak = max_sat_streak
        self.sat_streak = {'A': 0, 'B': 0}
        self.phase = 'init'
        self.discard_left = 0
        self.buf = []
        self.last_a_raw = None
        self.last_grams_a = None
        self.last_grams_b = None

    def _handle_saturation(self, ch):
        self.sat_streak[ch] += 1
        if self.sat_streak[ch] >= self.max_sat_streak:
            raise ValueError('ADC saturated on channel %s' % ch)
        # Re-synchronize MUX and settling after a transient conversion-boundary glitch.
        self.buf = []
        self.discard_left = 0
        self.phase = 'init'
        return ('sample', None)

    def _read_now(self, extra_pulses):
        if hasattr(self.sensor, 'try_read_raw'):
            return self.sensor.try_read_raw(extra_pulses=extra_pulses)
        if not self.sensor.ready():
            return None
        try:
            return self.sensor.read_raw(0, extra_pulses=extra_pulses)
        except OSError:
            return None

    def poll(self):
        if self.phase == 'init':
            if self._read_now(1) is None:
                return None
            self.discard_left = self.settle_reads
            self.buf = []
            self.phase = 'settle_A' if self.discard_left > 0 else 'collect_A'
            return ('sample', None)

        if self.phase == 'settle_A':
            if self._read_now(1) is None:
                return None
            self.discard_left -= 1
            if self.discard_left <= 0:
                self.phase = 'collect_A'
                self.buf = []
            return ('sample', None)

        if self.phase == 'collect_A':
            is_last = len(self.buf) + 1 >= self.samples_per_channel
            raw = self._read_now(2 if is_last else 1)
            if raw is None:
                return None
            if raw in (-8388608, 8388607):
                return self._handle_saturation('A')
            self.sat_streak['A'] = 0
            self.buf.append(raw)
            if is_last:
                self.last_a_raw = _median(self.buf)
                self.buf = []
                self.discard_left = self.settle_reads
                self.phase = 'settle_B' if self.discard_left > 0 else 'collect_B'
            return ('sample', None)

        if self.phase == 'settle_B':
            if self._read_now(2) is None:
                return None
            self.discard_left -= 1
            if self.discard_left <= 0:
                self.phase = 'collect_B'
                self.buf = []
            return ('sample', None)

        # collect_B
        is_last = len(self.buf) + 1 >= self.samples_per_channel
        raw = self._read_now(1 if is_last else 2)
        if raw is None:
            return None
        if raw in (-8388608, 8388607):
            return self._handle_saturation('B')
        self.sat_streak['B'] = 0
        self.buf.append(raw)
        if is_last:
            b_raw = _median(self.buf)
            self.buf = []
            self.discard_left = self.settle_reads
            self.phase = 'settle_A' if self.discard_left > 0 else 'collect_A'
            grams_a = (self.last_a_raw - float(self.cal_a['zero'])) / float(self.cal_a['counts_per_g'])
            grams_b = (b_raw - float(self.cal_b['zero'])) / float(self.cal_b['counts_per_g'])
            self.last_grams_a = grams_a
            self.last_grams_b = grams_b
            return ('weight', grams_a + grams_b)
        return ('sample', None)


class Sampler:
    def __init__(self, lanes, queue, clock, started_ms, diff=None, oor_notice_ms=1500):
        self.queue, self.clock, self.paused_reason = queue, clock, ''
        self.diff = diff or (lambda a, b: a - b)
        self.oor_notice_ms = oor_notice_ms
        self._notices = []
        queue.validate_lanes([lane for lane, _, _ in lanes])
        self.channels = []
        for lane, sensor, cal in lanes:
            baseline = queue.weight(lane['id'], lane['revision'], lane['baseline_g'])
            threshold = max(8, lane['unit_g'] * 0.1)
            if isinstance(cal, dict) and 'channels' in cal:
                reader = DualChannelReader(
                    sensor,
                    cal['channels']['A'],
                    cal['channels']['B'],
                    settle_reads=lane.get('settle_reads', cal.get('settle_reads', 4)),
                    samples_per_channel=lane.get('samples_per_channel', cal.get('samples_per_channel', 3)),
                    max_sat_streak=lane.get('max_sat_streak', 6),
                )
                detector = Detector(
                    baseline,
                    threshold=threshold,
                    spread=lane.get('spread_g', 4.0),
                    window=lane.get('window', 3),
                    settle_ms=lane.get('settle_ms', 1200),
                    diff=self.diff,
                )
            else:
                reader = None
                detector = Detector(baseline, threshold=threshold)

            self.channels.append(dict(
                lane=lane,
                sensor=sensor,
                cal=cal,
                reader=reader,
                seen=False,
                detector=detector,
                watchdog=SensorWatchdog(started_ms, diff=self.diff),
                oor_since=None,
                last_g=None,
                state='active',
                applied_revision=int(lane['revision']),
                applied_unit_g=float(lane['unit_g']),
            ))

    def apply_remote_lanes(self, remote_lanes, force_baseline_lanes=None):
        by_id = {}
        for item in remote_lanes:
            by_id[int(item['id'])] = item
        forced = set(force_baseline_lanes or ())
        updated = []
        for channel in self.channels:
            lane = channel['lane']
            lid = int(lane['id'])
            remote = by_id.get(lid)
            if remote is None:
                continue
            new_rev = int(remote['revision'])
            new_unit = float(remote['unit_g'])
            new_base = float(remote['baseline_g'])
            rev_changed = (new_rev != channel['applied_revision'])
            unit_changed = (abs(new_unit - channel['applied_unit_g']) > 0.01)
            force_base = (lid in forced)
            if not (rev_changed or unit_changed or force_base):
                continue
            lane['revision'] = new_rev
            lane['unit_g'] = new_unit
            lane['baseline_g'] = new_base
            channel['applied_revision'] = new_rev
            channel['applied_unit_g'] = new_unit
            channel['detector'].threshold = max(8, new_unit * 0.1)
            if rev_changed or force_base:
                channel['detector'].accept(self.queue.weight(lid, new_rev, new_base))
            updated.append(lid)
        return updated

    @property
    def ready(self):
        return bool(self.channels) and all(c['seen'] for c in self.channels) and not self.paused_reason

    def pop_notices(self):
        out = list(self._notices)
        self._notices = []
        return out

    def status_summary(self):
        parts = []
        for channel in self.channels:
            lane_id = channel['lane']['id']
            last_g = channel['last_g']
            if last_g is None:
                parts.append('Lane %s: waiting' % lane_id)
                continue
            tag = ''
            if channel['state'] == 'box_lifted':
                tag = ' [BOX LIFTED]'
            elif channel['state'] == 'overloaded':
                tag = ' [OVERLOAD]'
            reader = channel['reader']
            if reader is not None and reader.last_grams_a is not None and reader.last_grams_b is not None:
                parts.append('Lane %s: %.1fg (A:%.1f B:%.1f)%s' % (
                    lane_id, last_g, reader.last_grams_a, reader.last_grams_b, tag
                ))
            else:
                parts.append('Lane %s: %.1fg%s' % (lane_id, last_g, tag))
        return ', '.join(parts)

    def step(self, now_ms):
        events = []
        if self.paused_reason:
            return events
        for channel in self.channels:
            lane, sensor, cal = channel['lane'], channel['sensor'], channel['cal']
            reader = channel['reader']
            detector, watchdog = channel['detector'], channel['watchdog']
            try:
                watchdog.check(now_ms)
                if reader is not None:
                    result = reader.poll()
                    if result is None:
                        continue
                    watchdog.observe(now_ms)
                    if result[0] != 'weight':
                        continue
                    grams = result[1]
                else:
                    if hasattr(sensor, 'try_read_raw'):
                        raw = sensor.try_read_raw()
                        if raw is None:
                            continue
                    else:
                        if not sensor.ready():
                            continue
                        try:
                            raw = sensor.read_raw(0)
                        except OSError:
                            continue
                    watchdog.observe(now_ms)
                    if raw in (-8388608, 8388607):
                        raise ValueError('ADC saturated')
                    grams = (raw - cal['zero']) / cal['counts_per_g']

                if -8 < grams < 0:
                    grams = 0
                if not 0 <= grams <= 5000:
                    channel['last_g'] = round(grams, 1)
                    detector.samples = []
                    detector.times = []
                    detector.stable_since_ms = None
                    if channel['oor_since'] is None:
                        channel['oor_since'] = now_ms
                    elif self.diff(now_ms, channel['oor_since']) >= self.oor_notice_ms and channel['state'] == 'active':
                        channel['state'] = 'box_lifted' if grams < 0 else 'overloaded'
                        label = 'Box lifted off tray' if grams < 0 else 'Overloaded (>5kg)'
                        self._notices.append(
                            'Lane %s: %s (%.1fg). Place tray back to auto-resume.' % (lane['id'], label, grams)
                        )
                    continue

                if channel['state'] != 'active':
                    channel['state'] = 'active'
                    self._notices.append(
                        'Lane %s: Tray seated again (%.1fg). Auto-resumed.' % (lane['id'], grams)
                    )
                channel['oor_since'] = None
                channel['seen'] = True
                channel['last_g'] = round(grams, 1)
                change = detector.feed(grams, now_ms)
                if change:
                    event = self.queue.enqueue(lane['id'], lane['revision'], change[0], change[1], self.clock(), 'sensor')
                    detector.accept(change[1])
                    events.append(event)
            except (OSError, ValueError, OverflowError) as error:
                detector.samples = []
                detector.times = []
                detector.stable_since_ms = None
                self.paused_reason = 'Lane %s: %s. Stop rack use; drain queue, reconcile and restart.' % (lane['id'], error)
                break
        return events


def reconcile_remote_config(remote, config, queue, sampler=None, conflict_lane=None, conflict_error=''):
    remote_lanes = remote.get('lanes') if isinstance(remote, dict) else None
    if not isinstance(remote_lanes, list):
        return dict(
            changed=False,
            config_changed=False,
            updated_lanes=[],
            dropped=0,
            next_seq=queue.state['next_seq'],
            summary='',
        )
    by_id = {}
    active_revisions = {}
    for item in remote_lanes:
        lid = int(item['id'])
        by_id[lid] = item
        active_revisions[lid] = int(item['revision'])

    devices = remote.get('devices')
    device_id = config.get('device_id') if isinstance(config, dict) else None
    if isinstance(devices, dict) and device_id is not None:
        server_seq = int(devices.get(device_id, 0))
    else:
        server_seq = None

    drop_lanes = set()
    force_baseline_lanes = set()
    err_lower = (conflict_error or '').lower()
    if conflict_lane is not None and ('baseline mismatch' in err_lower or 'configuration changed' in err_lower):
        drop_lanes.add(int(conflict_lane))
        force_baseline_lanes.add(int(conflict_lane))

    q_res = queue.reconcile(active_revisions, server_seq=server_seq, drop_lanes=drop_lanes)

    config_changed = False
    updated_lanes = []
    details = []
    for lane in config.get('lanes', []):
        lid = int(lane['id'])
        r = by_id.get(lid)
        if r is None:
            continue
        old_rev = int(lane.get('revision', 0))
        old_unit = float(lane.get('unit_g', 0.0))
        old_base = float(lane.get('baseline_g', 0.0))
        new_rev = int(r['revision'])
        new_unit = float(r['unit_g'])
        new_base = float(r['baseline_g'])
        rev_changed = (new_rev != old_rev)
        unit_changed = (abs(new_unit - old_unit) > 0.01)
        base_changed = (abs(new_base - old_base) > 0.01)
        if rev_changed or unit_changed or (lid in force_baseline_lanes and base_changed):
            lane['revision'] = new_rev
            lane['unit_g'] = new_unit
            lane['baseline_g'] = new_base
            config_changed = True
            updated_lanes.append(lid)
            details.append('Lane %s rev %s->%s (unit=%.1fg base=%.1fg)' % (
                lid, old_rev, new_rev, new_unit, new_base
            ))

    if sampler is not None:
        sampler.apply_remote_lanes(list(by_id.values()), force_baseline_lanes=force_baseline_lanes)

    if q_res['changed']:
        details.append('queue dropped=%s next_seq=%s' % (q_res['dropped'], q_res['next_seq']))

    return dict(
        changed=bool(config_changed or q_res['changed']),
        config_changed=config_changed,
        updated_lanes=updated_lanes,
        dropped=q_res['dropped'],
        next_seq=q_res['next_seq'],
        summary='; '.join(details),
    )
