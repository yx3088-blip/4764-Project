"""Dual-channel (A+B) HX711 calibration, assembly tare, and weighing utility.

Pre-configured for QT Py ESP32-S3 with HX711 RATE switch on H (80 SPS):
  - Bin 1 (HX711 #1): SCK = A0 (GPIO 18), DATA = A1 (GPIO 17)
  - Bin 2 (HX711 #2): SCK = A2 (GPIO 9),  DATA = A3 (GPIO 8)
  - Load cell 1 -> HX711 Channel A (Gain 128)
  - Load cell 2 -> HX711 Channel B (Gain 32)

Usage in MicroPython REPL:
    import measure_cal
    measure_cal.start()
"""

import json
import time

ADC_MIN = -8388608
ADC_MAX = 8388607

CAL_FILE = 'calibration.json'
SETTLE_READS = 4
CAL_SAMPLES = 15
CAL_TRIM = 2
TARE_SAMPLES = 15
TARE_TRIM = 2
MONITOR_SAMPLES = 3

CHANNEL_GAINS = {'A': 128, 'B': 32}
MIN_SENSITIVITY_WARN = {'A': 100.0, 'B': 25.0}

DEFAULT_BINS = {
    1: {'name': 'Bin 1', 'data_pin': 17, 'clock_pin': 18, 'sck_label': 'A0', 'data_label': 'A1'},
    2: {'name': 'Bin 2', 'data_pin': 8, 'clock_pin': 9, 'sck_label': 'A2', 'data_label': 'A3'},
}


def _sleep_ms(ms):
    if hasattr(time, 'sleep_ms'):
        time.sleep_ms(ms)
    else:
        time.sleep(ms / 1000.0)


def _format_g(grams):
    if abs(grams) < 0.05:
        grams = 0.0
    return '%7.1f g' % grams


def _normalize_channel(channel):
    if not isinstance(channel, str):
        raise ValueError('Channel must be A or B')
    ch = channel.upper()
    if ch not in ('A', 'B'):
        raise ValueError('Channel must be A or B')
    return ch


def _is_valid_channel_entry(entry):
    if not isinstance(entry, dict):
        return False
    zero = entry.get('zero')
    cpg = entry.get('counts_per_g')
    if zero is None or cpg is None:
        return False
    try:
        return abs(float(cpg)) >= 0.5
    except (TypeError, ValueError):
        return False


class Calibrator:
    """Manages dual-channel A+B calibration, box taring, and JSON persistence."""

    def __init__(self, cal_file=CAL_FILE, bins=None, sensor_factory=None, input_fn=None):
        self.cal_file = cal_file
        self.bins = bins if bins is not None else {k: dict(v) for k, v in DEFAULT_BINS.items()}
        self._sensor_factory = sensor_factory
        self._input = input_fn if input_fn is not None else input
        self._sensors = {}
        self.data = self._default_payload()
        self.load()

    def _default_payload(self):
        return {
            'format': 'dual_ab_v1',
            'board': 'qtpy_esp32s3',
            'rate': 'H',
            'bins': {},
        }

    def _validate_bin_id(self, bin_id):
        if bin_id not in self.bins:
            raise ValueError('Unknown bin_id: %s (available: %s)' % (bin_id, sorted(self.bins)))

    def _bin_record(self, bin_id, create=False):
        self._validate_bin_id(bin_id)
        key = str(bin_id)
        bins_map = self.data.setdefault('bins', {})
        rec = bins_map.get(key)
        if rec is None and create:
            cfg = self.bins[bin_id]
            rec = {
                'data_pin': cfg['data_pin'],
                'clock_pin': cfg['clock_pin'],
                'channels': {},
                'tared': False,
                'tare_box_g': 0.0,
            }
            bins_map[key] = rec
        return rec

    def load(self):
        try:
            with open(self.cal_file, 'r') as f:
                loaded = json.load(f)
        except OSError:
            return False
        except ValueError:
            print('[WARN] %s is corrupted; ignoring.' % self.cal_file)
            return False

        if not isinstance(loaded, dict) or not isinstance(loaded.get('bins'), dict):
            print('[WARN] %s has unexpected format; ignoring.' % self.cal_file)
            return False

        payload = self._default_payload()
        payload.update(loaded)
        self.data = payload
        return True

    def save(self):
        self.data['rate'] = 'H'
        with open(self.cal_file, 'w') as f:
            json.dump(self.data, f)

    def get_sensor(self, bin_id):
        self._validate_bin_id(bin_id)
        if bin_id not in self._sensors:
            cfg = self.bins[bin_id]
            if self._sensor_factory is not None:
                sensor = self._sensor_factory(cfg['data_pin'], cfg['clock_pin'])
            else:
                try:
                    from hx711 import HX711
                except ImportError:
                    from .hx711 import HX711
                sensor = HX711(cfg['data_pin'], cfg['clock_pin'])
            self._sensors[bin_id] = sensor
        return self._sensors[bin_id]

    def is_bin_calibrated(self, bin_id):
        rec = self._bin_record(bin_id, create=False)
        if not rec:
            return False
        channels = rec.get('channels', {})
        return _is_valid_channel_entry(channels.get('A')) and _is_valid_channel_entry(channels.get('B'))

    def _ask_known_grams(self):
        while True:
            raw_text = self._input(
                'Enter known calibration mass in grams (remove phone case; 10..5000, or q to cancel): '
            ).strip()
            if raw_text.lower() in ('q', 'quit', 'cancel', ''):
                return None
            try:
                mass = float(raw_text)
            except ValueError:
                print('Invalid number. Enter grams like 187.0 or q to cancel.')
                continue
            if not 10.0 <= mass <= 5000.0:
                print('Use a known mass between 10 g and 5000 g.')
                continue
            return mass

    def diagnose(self, bin_id=1, samples=6):
        """Check HX711 wiring and noise on both Channel A (128) and Channel B (32)."""
        self._validate_bin_id(bin_id)
        cfg = self.bins[bin_id]
        print(
            '\n--- %s Diagnostics (SCK=%s/GPIO%d, DATA=%s/GPIO%d, RATE=H) ---'
            % (cfg['name'], cfg['sck_label'], cfg['clock_pin'], cfg['data_label'], cfg['data_pin'])
        )
        print('Check wiring: VIN->3V, VIO->3V, GND->GND, RATE=H')

        sensor = self.get_sensor(bin_id)
        try:
            sensor.reset()
        except Exception as err:
            print('[FAIL] Sensor reset failed: %s' % err)
            return {'ok': False, 'bin_id': bin_id, 'error': str(err), 'channels': {}}

        rec = self._bin_record(bin_id, create=False) or {}
        saved_channels = rec.get('channels', {})
        results = {}
        overall_ok = True

        for ch in ('A', 'B'):
            try:
                stats = sensor.read_stats(
                    channel=ch,
                    samples=samples,
                    trim=1,
                    settle_reads=SETTLE_READS,
                    checked=False,
                )
            except Exception as err:
                print('[FAIL] Channel %s (Gain %d): %s' % (ch, CHANNEL_GAINS[ch], err))
                results[ch] = {'ok': False, 'error': str(err)}
                overall_ok = False
                continue

            values = stats['values']
            saturated = any(v == ADC_MIN or v == ADC_MAX for v in values)
            stuck = (
                stats['spread'] == 0
                or all(v == 0 for v in values)
                or all(v == -1 for v in values)
            )
            print(
                'Channel %s (Gain %3d): mean=%.1f | min=%d | max=%d | spread=%d | std=%.1f'
                % (ch, CHANNEL_GAINS[ch], stats['mean'], stats['min'], stats['max'], stats['spread'], stats['std'])
            )

            cal_entry = saved_channels.get(ch)
            if _is_valid_channel_entry(cal_entry):
                noise_g = abs(stats['std'] / float(cal_entry['counts_per_g']))
                print('  Est. noise: %.2f g' % noise_g)

            if saturated:
                print('  [FAIL] ADC saturated (%d/%d)! Check E+/E-/%s+/%s- wiring.' % (ADC_MIN, ADC_MAX, ch, ch))
                results[ch] = {'ok': False, 'reason': 'saturated', 'stats': stats}
                overall_ok = False
            elif stuck:
                print('  [FAIL] Readings stuck at %d! Verify VIO->3V and DATA/SCK pins.' % values[0])
                results[ch] = {'ok': False, 'reason': 'stuck', 'stats': stats}
                overall_ok = False
            else:
                print('  [OK] Channel %s healthy.' % ch)
                results[ch] = {'ok': True, 'stats': stats}

        return {'ok': overall_ok, 'bin_id': bin_id, 'channels': results}

    def calibrate_channel(self, bin_id=1, channel='A', known_grams=None, samples=CAL_SAMPLES):
        """Calibrate one load cell channel (A or B) individually and save to calibration.json."""
        self._validate_bin_id(bin_id)
        ch = _normalize_channel(channel)
        cfg = self.bins[bin_id]

        if known_grams is None:
            known_grams = self._ask_known_grams()
            if known_grams is None:
                print('Calibration cancelled.')
                return None
        else:
            known_grams = float(known_grams)
            if not 10.0 <= known_grams <= 5000.0:
                raise ValueError('known_grams must be between 10 and 5000 g')

        sensor = self.get_sensor(bin_id)
        print('\n=== Calibrate %s - Channel %s (Gain %d) ===' % (cfg['name'], ch, CHANNEL_GAINS[ch]))
        resp = self._input(
            '%s Module %s: keep cradle & spacer on, EMPTY this load cell, hands off, press Enter (q=cancel): '
            % (cfg['name'], ch)
        ).strip().lower()
        if resp == 'q':
            print('Calibration cancelled.')
            return None

        print('Measuring empty Module %s (%d samples, RATE=H)...' % (ch, samples))
        empty_stats = sensor.read_stats(
            channel=ch,
            samples=samples,
            trim=CAL_TRIM,
            settle_reads=SETTLE_READS,
            checked=True,
        )
        module_zero = empty_stats['mean']
        print('  Module %s empty raw = %.1f (spread %d)' % (ch, module_zero, empty_stats['trimmed_spread']))

        resp = self._input(
            'Place %.2f g (bare phone) at CENTER of Module %s, hands off, press Enter (q=cancel): '
            % (known_grams, ch)
        ).strip().lower()
        if resp == 'q':
            print('Calibration cancelled.')
            return None

        print('Measuring loaded Module %s (%d samples, RATE=H)...' % (ch, samples))
        loaded_stats = sensor.read_stats(
            channel=ch,
            samples=samples,
            trim=CAL_TRIM,
            settle_reads=SETTLE_READS,
            checked=True,
        )
        loaded_raw = loaded_stats['mean']
        cpg = (loaded_raw - module_zero) / float(known_grams)

        if abs(cpg) < 0.5:
            print('\n[FAIL] Signal change too small (%.4f counts/g). Calibration NOT saved.' % cpg)
            print('       Check 2.5 mm gap, screw bottoming, and %s+/%s- wiring.' % (ch, ch))
            return None

        if abs(cpg) < MIN_SENSITIVITY_WARN[ch]:
            print(
                '\n[WARN] Low sensitivity on Channel %s: %.2f counts/g (expected ~%s counts/g).'
                % (ch, abs(cpg), '350-450' if ch == 'A' else '88-112')
            )
            print('       Check for screws or printed cradle rubbing/binding.')

        if cpg < 0:
            print('[INFO] Negative slope detected on Channel %s; automatically compensated.' % ch)

        rec = self._bin_record(bin_id, create=True)
        rec['data_pin'] = cfg['data_pin']
        rec['clock_pin'] = cfg['clock_pin']
        rec['channels'][ch] = {
            'gain': CHANNEL_GAINS[ch],
            'module_zero': module_zero,
            'zero': module_zero,
            'counts_per_g': cpg,
            'known_grams': known_grams,
        }
        rec['tared'] = False
        rec['tare_box_g'] = 0.0
        self.save()

        verify_stats = sensor.read_stats(
            channel=ch,
            samples=5,
            trim=1,
            settle_reads=0,
            checked=True,
        )
        verify_g = (verify_stats['median'] - module_zero) / cpg
        print('\n[OK] Saved %s Channel %s -> %s' % (cfg['name'], ch, self.cal_file))
        print('     module_zero=%.2f | counts_per_g=%.4f' % (module_zero, cpg))
        print('     Immediate check: %s (target %.2f g, err %+.2f g)' % (_format_g(verify_g), known_grams, verify_g - known_grams))
        if self.is_bin_calibrated(bin_id):
            print('     Next: assemble empty pantry box on A+B and run tare(%d).' % bin_id)
        else:
            other = 'B' if ch == 'A' else 'A'
            print('     Next: calibrate Channel %s for %s.' % (other, cfg['name']))

        return {
            'bin_id': bin_id,
            'channel': ch,
            'module_zero': module_zero,
            'counts_per_g': cpg,
            'known_grams': known_grams,
            'verify_g': verify_g,
        }

    def tare_bin(self, bin_id=1, samples=TARE_SAMPLES):
        """Zero both A and B channels with the empty pantry box assembled on the bin."""
        self._validate_bin_id(bin_id)
        if not self.is_bin_calibrated(bin_id):
            raise ValueError('Calibrate both Channel A and Channel B for Bin %s before taring.' % bin_id)

        cfg = self.bins[bin_id]
        resp = self._input(
            '\n%s: seat the EMPTY pantry box onto modules A & B, hands off, press Enter (q=cancel): ' % cfg['name']
        ).strip().lower()
        if resp == 'q':
            print('Tare cancelled.')
            return None

        sensor = self.get_sensor(bin_id)
        print('Taring %s Channel A & B (%d samples each, RATE=H)...' % (cfg['name'], samples))
        stats_a = sensor.read_stats(
            channel='A',
            samples=samples,
            trim=TARE_TRIM,
            settle_reads=SETTLE_READS,
            checked=True,
        )
        stats_b = sensor.read_stats(
            channel='B',
            samples=samples,
            trim=TARE_TRIM,
            settle_reads=SETTLE_READS,
            checked=True,
        )

        rec = self._bin_record(bin_id, create=False)
        ch_a = rec['channels']['A']
        ch_b = rec['channels']['B']
        zero_a = stats_a['mean']
        zero_b = stats_b['mean']

        box_a = (zero_a - float(ch_a['module_zero'])) / float(ch_a['counts_per_g'])
        box_b = (zero_b - float(ch_b['module_zero'])) / float(ch_b['counts_per_g'])
        tare_box_g = round(box_a + box_b, 2)

        ch_a['zero'] = zero_a
        ch_b['zero'] = zero_b
        rec['tared'] = True
        rec['tare_box_g'] = tare_box_g
        self.save()

        print('[OK] %s tared & saved to %s' % (cfg['name'], self.cal_file))
        print('     Empty box load: A=%s | B=%s | Total=%.2f g' % (_format_g(box_a), _format_g(box_b), tare_box_g))
        return {
            'bin_id': bin_id,
            'zero_a': zero_a,
            'zero_b': zero_b,
            'box_a_g': box_a,
            'box_b_g': box_b,
            'tare_box_g': tare_box_g,
        }

    def read_bin_grams(self, bin_id=1, samples=MONITOR_SAMPLES):
        """Read settled Channel A and Channel B weights and return their sum."""
        if not self.is_bin_calibrated(bin_id):
            raise ValueError('Bin %s requires both Channel A and Channel B calibrated first.' % bin_id)

        rec = self._bin_record(bin_id, create=False)
        ch_a = rec['channels']['A']
        ch_b = rec['channels']['B']
        sensor = self.get_sensor(bin_id)

        stats_a = sensor.read_stats(
            channel='A',
            samples=samples,
            trim=0,
            settle_reads=SETTLE_READS,
            checked=True,
        )
        stats_b = sensor.read_stats(
            channel='B',
            samples=samples,
            trim=0,
            settle_reads=SETTLE_READS,
            checked=True,
        )

        raw_a = stats_a['median']
        raw_b = stats_b['median']
        grams_a = (raw_a - float(ch_a['zero'])) / float(ch_a['counts_per_g'])
        grams_b = (raw_b - float(ch_b['zero'])) / float(ch_b['counts_per_g'])
        return {
            'bin_id': bin_id,
            'grams_a': grams_a,
            'grams_b': grams_b,
            'total_g': grams_a + grams_b,
            'raw_a': raw_a,
            'raw_b': raw_b,
        }

    def weigh(self, bin_id=1, samples=MONITOR_SAMPLES):
        """Continuously display A, B, and summed Total weight for one bin until Ctrl+C."""
        self._validate_bin_id(bin_id)
        if not self.is_bin_calibrated(bin_id):
            print('[ERR] %s is not calibrated on both A and B yet.' % self.bins[bin_id]['name'])
            return
        rec = self._bin_record(bin_id, create=False)
        if not rec.get('tared'):
            print('[WARN] Empty box tare has not been run yet; reading relative to single-module zeros.')
        print('\n=== Live Weigh: %s (A + B -> Total) | Ctrl+C to stop ===' % self.bins[bin_id]['name'])
        try:
            while True:
                try:
                    reading = self.read_bin_grams(bin_id, samples=samples)
                    print(
                        '%s | A:%s | B:%s | TOTAL:%s'
                        % (
                            self.bins[bin_id]['name'],
                            _format_g(reading['grams_a']),
                            _format_g(reading['grams_b']),
                            _format_g(reading['total_g']),
                        )
                    )
                except Exception as err:
                    print('[ERR] %s' % err)
                    _sleep_ms(300)
        except KeyboardInterrupt:
            print('\nStopped live weigh.')

    def weigh_all(self, samples=MONITOR_SAMPLES):
        """Continuously display summed weight for every calibrated bin until Ctrl+C."""
        ready_bins = [bid for bid in sorted(self.bins) if self.is_bin_calibrated(bid)]
        if not ready_bins:
            print('[ERR] No bin has both Channel A and Channel B calibrated yet.')
            return
        print('\n=== Live Weigh All Calibrated Bins (%s) | Ctrl+C to stop ===' % ready_bins)
        try:
            while True:
                parts = []
                for bid in ready_bins:
                    try:
                        r = self.read_bin_grams(bid, samples=samples)
                        parts.append('Bin %d:%s (A:%s B:%s)' % (
                            bid, _format_g(r['total_g']), _format_g(r['grams_a']), _format_g(r['grams_b'])
                        ))
                    except Exception as err:
                        parts.append('Bin %d: [ERR %s]' % (bid, err))
                print(' | '.join(parts))
        except KeyboardInterrupt:
            print('\nStopped live weigh_all.')

    def raw_monitor(self, bin_id=1):
        """Continuously print settled raw counts and delta for Channel A & B until Ctrl+C."""
        self._validate_bin_id(bin_id)
        sensor = self.get_sensor(bin_id)
        cfg = self.bins[bin_id]
        print('\n=== Raw Monitor: %s (Channel A & B) | Ctrl+C to stop ===' % cfg['name'])
        ref = {}
        try:
            while True:
                try:
                    sa = sensor.read_stats(channel='A', samples=3, trim=0, settle_reads=SETTLE_READS, checked=False)
                    sb = sensor.read_stats(channel='B', samples=3, trim=0, settle_reads=SETTLE_READS, checked=False)
                    raw_a, raw_b = sa['median'], sb['median']
                    if 'A' not in ref:
                        ref['A'] = raw_a
                        ref['B'] = raw_b
                    print(
                        'A: %9.1f (d %+9.1f) | B: %9.1f (d %+9.1f)'
                        % (raw_a, raw_a - ref['A'], raw_b, raw_b - ref['B'])
                    )
                except Exception as err:
                    print('[ERR] %s' % err)
                    _sleep_ms(300)
        except KeyboardInterrupt:
            print('\nStopped raw monitor.')

    def show(self):
        print('\n--- Saved Calibration (%s) ---' % self.cal_file)
        bins_map = self.data.get('bins', {})
        if not bins_map:
            print('No saved calibration yet.')
        for bid in sorted(self.bins):
            cfg = self.bins[bid]
            rec = bins_map.get(str(bid))
            if not rec:
                print('%s (SCK=%s/GPIO%d, DATA=%s/GPIO%d): not calibrated' % (
                    cfg['name'], cfg['sck_label'], cfg['clock_pin'], cfg['data_label'], cfg['data_pin']
                ))
                continue
            print('%s (SCK=%s/GPIO%d, DATA=%s/GPIO%d) | tared=%s | box=%.2f g' % (
                cfg['name'], cfg['sck_label'], cfg['clock_pin'], cfg['data_label'], cfg['data_pin'],
                bool(rec.get('tared')), float(rec.get('tare_box_g', 0.0))
            ))
            for ch in ('A', 'B'):
                entry = rec.get('channels', {}).get(ch)
                if not entry:
                    print('  Ch %s: not calibrated' % ch)
                else:
                    print('  Ch %s (Gain %3d): module_zero=%.2f | active_zero=%.2f | counts_per_g=%.4f | ref=%.1f g' % (
                        ch, entry.get('gain', CHANNEL_GAINS[ch]), float(entry.get('module_zero', entry['zero'])),
                        float(entry['zero']), float(entry['counts_per_g']), float(entry.get('known_grams', 0.0))
                    ))
        print('JSON: %s' % json.dumps(self.data))

    def clear_bin(self, bin_id):
        self._validate_bin_id(bin_id)
        bins_map = self.data.get('bins', {})
        if str(bin_id) in bins_map:
            del bins_map[str(bin_id)]
            self.save()
            print('Cleared calibration for %s.' % self.bins[bin_id]['name'])
        else:
            print('No saved calibration for %s.' % self.bins[bin_id]['name'])

    def menu(self, active_bin=1):
        self._validate_bin_id(active_bin)
        while True:
            cfg = self.bins[active_bin]
            rec = self._bin_record(active_bin, create=False) or {}
            chs = rec.get('channels', {})
            status_a = '%.1f c/g' % chs['A']['counts_per_g'] if _is_valid_channel_entry(chs.get('A')) else 'uncal'
            status_b = '%.1f c/g' % chs['B']['counts_per_g'] if _is_valid_channel_entry(chs.get('B')) else 'uncal'
            tare_txt = 'TARED (box %.1fg)' % rec.get('tare_box_g', 0.0) if rec.get('tared') else 'NOT tared'

            print('\n======================================================')
            print(' Smart Pantry Dual A+B Calibrator | Active: %s' % cfg['name'])
            print(' Pins: SCK=%s(GPIO%d), DATA=%s(GPIO%d) | RATE=H' % (
                cfg['sck_label'], cfg['clock_pin'], cfg['data_label'], cfg['data_pin']
            ))
            print(' State: A[%s] | B[%s] | %s' % (status_a, status_b, tare_txt))
            print('======================================================')
            print(' [1] Hardware Diagnostics (check A & B wiring/noise)')
            print(' [2] Calibrate Channel A (Module 1, Gain 128)')
            print(' [3] Calibrate Channel B (Module 2, Gain 32)')
            print(' [4] Assemble Empty Box & Tare (zero A + B together)')
            print(' [5] Live Weigh Active Bin (A + B = Total g)')
            print(' [6] Live Weigh All Calibrated Bins')
            print(' [7] Raw Monitor (Channel A & B counts)')
            print(' [8] Switch Active Bin (1 <-> 2)')
            print(' [9] Show Saved calibration.json')
            print(' [c] Clear Active Bin Calibration')
            print(' [0] Quit to REPL')

            try:
                choice = self._input('\nSelect [0-9/c]: ').strip().lower()
            except KeyboardInterrupt:
                print('\nReturning to REPL.')
                break

            try:
                if choice == '1':
                    self.diagnose(active_bin)
                elif choice == '2':
                    self.calibrate_channel(active_bin, 'A')
                elif choice == '3':
                    self.calibrate_channel(active_bin, 'B')
                elif choice == '4':
                    self.tare_bin(active_bin)
                elif choice == '5':
                    self.weigh(active_bin)
                elif choice == '6':
                    self.weigh_all()
                elif choice == '7':
                    self.raw_monitor(active_bin)
                elif choice == '8':
                    active_bin = 2 if active_bin == 1 else 1
                elif choice == '9':
                    self.show()
                elif choice == 'c':
                    ans = self._input('Clear saved calibration for %s? [y/N]: ' % cfg['name']).strip().lower()
                    if ans == 'y':
                        self.clear_bin(active_bin)
                elif choice in ('0', 'q', 'quit'):
                    print('Bye! Run measure_cal.start() anytime to reopen.')
                    break
                else:
                    print('Enter 0-9 or c.')
            except KeyboardInterrupt:
                print('\nAction cancelled.')
            except Exception as err:
                print('\n[ERROR] %s' % err)


_default_calibrator = None


def get_calibrator(cal_file=CAL_FILE):
    global _default_calibrator
    if _default_calibrator is None or _default_calibrator.cal_file != cal_file:
        _default_calibrator = Calibrator(cal_file=cal_file)
    return _default_calibrator


def start(bin_id=1, cal_file=CAL_FILE):
    cal = get_calibrator(cal_file=cal_file)
    cal.menu(active_bin=bin_id)
    return cal


def diagnose(bin_id=1):
    return get_calibrator().diagnose(bin_id=bin_id)


def cal_a(bin_id=1, known_grams=None):
    return get_calibrator().calibrate_channel(bin_id=bin_id, channel='A', known_grams=known_grams)


def cal_b(bin_id=1, known_grams=None):
    return get_calibrator().calibrate_channel(bin_id=bin_id, channel='B', known_grams=known_grams)


def tare(bin_id=1):
    return get_calibrator().tare_bin(bin_id=bin_id)


def weigh(bin_id=1):
    return get_calibrator().weigh(bin_id=bin_id)


def weigh_all():
    return get_calibrator().weigh_all()


def raw(bin_id=1):
    return get_calibrator().raw_monitor(bin_id=bin_id)


def show():
    return get_calibrator().show()
