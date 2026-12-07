import json
import os
import statistics
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


ASLEEP_VALUES = {
    'HKCategoryValueSleepAnalysisAsleep',
    'HKCategoryValueSleepAnalysisAsleepCore',
    'HKCategoryValueSleepAnalysisAsleepDeep',
    'HKCategoryValueSleepAnalysisAsleepREM',
    'HKCategoryValueSleepAnalysisAsleepUnspecified',
}

WATCH_TOKENS = ('watch',)


def _is_watch(source_name):
    return 'watch' in (source_name or '').lower()


def _parse_apple_ts(raw):
    # Format: "2026-12-06 04:32:41 -0500"
    if not raw or len(raw) < 19:
        return None
    try:
        if len(raw) >= 25 and (raw[20] in ('+', '-')) and raw[21:25].isdigit():
            iso = f'{raw[:10]}T{raw[11:19]}{raw[20:23]}:{raw[23:25]}'
        else:
            iso = f'{raw[:10]}T{raw[11:19]}'
        return datetime.fromisoformat(iso)
    except ValueError:
        return None


def _merge_intervals_hours(intervals):
    if not intervals:
        return 0.0
    ordered = sorted(intervals)
    merged = [list(ordered[0])]
    for start, end in ordered[1:]:
        if start <= merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1][1] = end
        else:
            merged.append([start, end])
    total_sec = sum(max(0.0, (e - s).total_seconds()) for s, e in merged)
    return round(total_sec / 3600.0, 2)


def _kcal_value(raw_val, unit):
    val = float(raw_val)
    if (unit or '').lower() == 'kj':
        return val / 4.184
    return val


def _kg_value(raw_val, unit):
    val = float(raw_val)
    u = (unit or 'kg').lower()
    if u in ('lb', 'lbs'):
        return val * 0.45359237
    return val


def _open_export_xml(source_path):
    p = Path(source_path)
    if zipfile.is_zipfile(p):
        z = zipfile.ZipFile(p)
        xml_name = next((name for name in z.namelist() if name.endswith('export.xml')), None)
        if not xml_name:
            z.close()
            raise FileNotFoundError('Could not find export.xml inside zip archive')
        return z, z.open(xml_name)
    return None, open(p, 'rb')


def parse_apple_health(source_path, days=90, reference_date=None):
    cutoff_date = (reference_date or date.today()) - timedelta(days=days + 14)
    cutoff_str = cutoff_date.isoformat()

    rhr_by_day = defaultdict(list)
    hr_by_day = defaultdict(list)
    hr_by_day_hour = defaultdict(lambda: defaultdict(list))
    hrv_by_day = defaultdict(list)
    spo2_by_day = defaultdict(list)
    temp_by_day = defaultdict(list)
    steps_watch = defaultdict(float)
    steps_all = defaultdict(float)
    active_watch = defaultdict(float)
    active_all = defaultdict(float)
    basal_watch = defaultdict(float)
    basal_all = defaultdict(float)
    sleep_by_day = defaultdict(list)
    weights = []
    source_counter = defaultdict(int)
    max_seen_day = ''

    z_handle, xml_stream = _open_export_xml(source_path)
    try:
        for _, elem in ET.iterparse(xml_stream, events=('end',)):
            tag = elem.tag
            if tag == 'Record':
                attr = elem.attrib
                rec_type = attr.get('type', '')
                sd = attr.get('startDate', '')
                day = sd[:10]

                if rec_type == 'HKQuantityTypeIdentifierBodyMass':
                    raw_v = attr.get('value')
                    if raw_v:
                        try:
                            weights.append((day, round(_kg_value(raw_v, attr.get('unit')), 2)))
                        except ValueError:
                            pass
                elif day >= cutoff_str:
                    if day > max_seen_day:
                        max_seen_day = day
                    src = attr.get('sourceName', '')
                    is_watch = _is_watch(src)
                    raw_v = attr.get('value')

                    if rec_type == 'HKQuantityTypeIdentifierRestingHeartRate' and raw_v:
                        try:
                            rhr_by_day[day].append(float(raw_v))
                            source_counter[src] += 1
                        except ValueError:
                            pass
                    elif rec_type == 'HKQuantityTypeIdentifierHeartRate' and raw_v:
                        try:
                            val = float(raw_v)
                            hr_by_day[day].append(val)
                            hr_by_day_hour[day][sd[11:13]].append(val)
                            source_counter[src] += 1
                        except ValueError:
                            pass
                    elif rec_type == 'HKQuantityTypeIdentifierHeartRateVariabilitySDNN' and raw_v:
                        try:
                            hrv_by_day[day].append(float(raw_v))
                        except ValueError:
                            pass
                    elif rec_type == 'HKQuantityTypeIdentifierOxygenSaturation' and raw_v:
                        try:
                            val = float(raw_v)
                            if val <= 1.5:
                                val *= 100.0
                            if 70.0 <= val <= 100.0:
                                spo2_by_day[day].append(val)
                        except ValueError:
                            pass
                    elif rec_type == 'HKQuantityTypeIdentifierAppleSleepingWristTemperature' and raw_v:
                        try:
                            temp_by_day[day].append(float(raw_v))
                        except ValueError:
                            pass
                    elif rec_type == 'HKQuantityTypeIdentifierStepCount' and raw_v:
                        try:
                            val = float(raw_v)
                            steps_all[day] += val
                            if is_watch:
                                steps_watch[day] += val
                            source_counter[src] += 1
                        except ValueError:
                            pass
                    elif rec_type == 'HKQuantityTypeIdentifierActiveEnergyBurned' and raw_v:
                        try:
                            val = _kcal_value(raw_v, attr.get('unit'))
                            active_all[day] += val
                            if is_watch:
                                active_watch[day] += val
                        except ValueError:
                            pass
                    elif rec_type == 'HKQuantityTypeIdentifierBasalEnergyBurned' and raw_v:
                        try:
                            val = _kcal_value(raw_v, attr.get('unit'))
                            basal_all[day] += val
                            if is_watch:
                                basal_watch[day] += val
                        except ValueError:
                            pass
                    elif rec_type == 'HKCategoryTypeIdentifierSleepAnalysis' and raw_v in ASLEEP_VALUES:
                        ts_s = _parse_apple_ts(sd)
                        ts_e = _parse_apple_ts(attr.get('endDate', ''))
                        if ts_s and ts_e and ts_e > ts_s:
                            wake_day = attr['endDate'][:10]
                            sleep_by_day[wake_day].append((ts_s, ts_e))
                elem.clear()
            elif tag in ('Workout', 'ActivitySummary', 'Correlation'):
                elem.clear()
    finally:
        xml_stream.close()
        if z_handle is not None:
            z_handle.close()

    all_days = sorted(
        set(rhr_by_day) | set(hr_by_day) | set(hrv_by_day) | set(steps_all) | set(active_all) | set(sleep_by_day)
    )
    if not all_days:
        raise ValueError('No recent Apple Health records found in export')

    end_anchor = date.fromisoformat(max_seen_day or all_days[-1])
    window_start = (end_anchor - timedelta(days=days - 1)).isoformat()

    weights.sort(key=lambda item: item[0])
    latest_weight = weights[-1][1] if weights else 68.5

    # Build raw daily metrics first across all collected days (including extra 14-day buffer for baselines)
    raw_daily = {}
    temp_daily_avg = {d: statistics.mean(vals) for d, vals in temp_by_day.items() if vals}

    for idx, d in enumerate(all_days):
        # Prior 14 days median sleeping wrist temp for accurate delta
        prior_temps = [temp_daily_avg[pd] for pd in all_days[max(0, idx - 14):idx] if pd in temp_daily_avg]
        if d in temp_daily_avg:
            ref_temp = statistics.median(prior_temps) if prior_temps else statistics.median(temp_daily_avg.values())
            temp_delta = round(temp_daily_avg[d] - ref_temp, 2)
        else:
            temp_delta = 0.0

        if d in rhr_by_day and rhr_by_day[d]:
            rhr = round(statistics.mean(rhr_by_day[d]), 1)
        elif d in hr_by_day and hr_by_day[d]:
            ordered_hr = sorted(hr_by_day[d])
            rhr = round(ordered_hr[max(0, int(len(ordered_hr) * 0.1) - 1)], 1)
        else:
            rhr = 62.0

        hrv = round(statistics.mean(hrv_by_day[d]), 1) if hrv_by_day[d] else 50.0
        spo2 = round(statistics.median(spo2_by_day[d]), 1) if spo2_by_day[d] else 97.5
        steps = int(round(steps_watch[d] if steps_watch[d] > 0 else steps_all[d]))
        active_kcal = round(active_watch[d] if active_watch[d] > 0 else active_all[d], 1)
        basal_kcal = round(basal_watch[d] if basal_watch[d] > 0 else basal_all[d], 1)
        sleep_hours = _merge_intervals_hours(sleep_by_day[d]) if sleep_by_day[d] else 7.0

        day_weight = latest_weight
        for wd, wval in weights:
            if wd <= d:
                day_weight = wval
            else:
                break

        hourly_hr = {}
        for hh, vals in sorted(hr_by_day_hour[d].items()):
            if vals and hh.isdigit():
                hourly_hr[hh] = round(statistics.mean(vals))

        raw_daily[d] = {
            'today': {
                'resting_hr_bpm': rhr,
                'hrv_ms': hrv,
                'spo2_pct': spo2,
                'wrist_temp_delta_c': temp_delta,
                'steps': steps,
                'active_kcal': active_kcal,
                'basal_kcal': basal_kcal,
                'weight_kg': day_weight,
                'sleep_hours': sleep_hours,
            },
            'hourly_hr': hourly_hr,
        }

    # Compute rolling 7-day baseline for each day inside [window_start, ...]
    out_days = {}
    metric_keys = (
        'resting_hr_bpm', 'hrv_ms', 'spo2_pct', 'wrist_temp_delta_c',
        'steps', 'active_kcal', 'basal_kcal', 'weight_kg', 'sleep_hours',
    )
    for idx, d in enumerate(all_days):
        if d < window_start:
            continue
        prior_days = all_days[max(0, idx - 7):idx]
        if not prior_days:
            prior_days = all_days[:min(len(all_days), 7)]
        baseline = {}
        for k in metric_keys:
            vals = [raw_daily[pd]['today'][k] for pd in prior_days]
            avg = statistics.mean(vals)
            baseline[k] = int(round(avg)) if k == 'steps' else round(avg, 2 if k == 'wrist_temp_delta_c' else 1)

        out_days[d] = {
            'today': raw_daily[d]['today'],
            'baseline_7d': baseline,
            'hourly_hr': raw_daily[d]['hourly_hr'],
        }

    watch_sources = [s for s in source_counter if _is_watch(s)]
    primary_source = max(watch_sources, key=lambda s: source_counter[s]) if watch_sources else 'Apple Health'
    day_keys = sorted(out_days)
    return {
        'source_name': primary_source.replace('\xa0', ' '),
        'imported_at': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
        'date_range': [day_keys[0], day_keys[-1]],
        'days_count': len(day_keys),
        'days': out_days,
    }


def load_apple_health_cache(path):
    p = Path(path)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def save_apple_health_cache(path, data):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    os.replace(tmp, p)


def get_apple_health_day(cache, day):
    if not cache or not cache.get('days'):
        return None
    days_map = cache['days']
    matched_day = day
    if matched_day not in days_map:
        prior = [d for d in sorted(days_map) if d <= day]
        matched_day = prior[-1] if prior else sorted(days_map)[-1]
    entry = days_map[matched_day]
    src_label = cache.get('source_name') or 'Apple Watch'
    return {
        'preset': 'apple_health',
        'label': f'{src_label} · {matched_day}',
        'description': f'Real wearable data imported from {src_label} ({cache["date_range"][0]} to {cache["date_range"][1]}).',
        'source': 'apple_health',
        'day': matched_day,
        'updated_at': cache.get('imported_at'),
        'baseline_7d': dict(entry['baseline_7d']),
        'today': dict(entry['today']),
        'hourly_hr': dict(entry.get('hourly_hr', {})),
    }
