import copy
import json
import logging
import re
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import urlopen

from .gemini import generate_json


METRIC_SPECS = (
    ('resting_hr_bpm', 'Resting HR', 'bpm', 35, 160),
    ('hrv_ms', 'HRV (SDNN)', 'ms', 10, 180),
    ('spo2_pct', 'Blood Oxygen', '%', 85, 100),
    ('wrist_temp_delta_c', 'Wrist Temp Δ', '°C', -2.0, 3.0),
    ('steps', 'Steps', 'steps', 0, 60000),
    ('active_kcal', 'Active Energy', 'kcal', 0, 5000),
    ('weight_kg', 'Body Weight', 'kg', 30, 250),
    ('sleep_hours', 'Sleep', 'h', 0, 16),
)

HEALTH_PRESETS = {
    'balanced': {
        'label': 'Balanced baseline',
        'description': 'Typical rested day near your 7-day wearable averages.',
        'baseline_7d': {
            'resting_hr_bpm': 62,
            'hrv_ms': 56,
            'spo2_pct': 98,
            'wrist_temp_delta_c': 0.0,
            'steps': 7800,
            'active_kcal': 380,
            'weight_kg': 68.5,
            'sleep_hours': 7.4,
        },
        'today': {
            'resting_hr_bpm': 63,
            'hrv_ms': 55,
            'spo2_pct': 98,
            'wrist_temp_delta_c': 0.05,
            'steps': 8150,
            'active_kcal': 405,
            'weight_kg': 68.4,
            'sleep_hours': 7.5,
        },
    },
    'caffeine_stress': {
        'label': 'Caffeine spike · HR↑ HRV↓',
        'description': 'Elevated resting heart rate, suppressed HRV, and short sleep after stimulants.',
        'baseline_7d': {
            'resting_hr_bpm': 62,
            'hrv_ms': 56,
            'spo2_pct': 98,
            'wrist_temp_delta_c': 0.0,
            'steps': 7800,
            'active_kcal': 380,
            'weight_kg': 68.5,
            'sleep_hours': 7.4,
        },
        'today': {
            'resting_hr_bpm': 71,
            'hrv_ms': 38,
            'spo2_pct': 97,
            'wrist_temp_delta_c': 0.35,
            'steps': 5100,
            'active_kcal': 240,
            'weight_kg': 68.6,
            'sleep_hours': 5.8,
        },
    },
    'active_deficit': {
        'label': 'Active workout · Deficit',
        'description': 'High step & active energy burn with strong recovery HRV.',
        'baseline_7d': {
            'resting_hr_bpm': 62,
            'hrv_ms': 56,
            'spo2_pct': 98,
            'wrist_temp_delta_c': 0.0,
            'steps': 7800,
            'active_kcal': 380,
            'weight_kg': 68.5,
            'sleep_hours': 7.4,
        },
        'today': {
            'resting_hr_bpm': 59,
            'hrv_ms': 64,
            'spo2_pct': 99,
            'wrist_temp_delta_c': -0.05,
            'steps': 13400,
            'active_kcal': 790,
            'weight_kg': 68.1,
            'sleep_hours': 7.8,
        },
    },
}

DEFAULT_DEMO_INTAKE_BASELINE = {
    'days': 7,
    'calories': 350.0,
    'sugar_g': 16.0,
    'caffeine_mg': 140.0,
    'source': 'local_demo_7d_baseline',
}

COACH_SCHEMA = {
    'type': 'object',
    'properties': {
        'status': {'type': 'string', 'enum': ['optimal', 'watch', 'alert']},
        'headline': {'type': 'string'},
        'metabolism_signal': {'type': 'string'},
        'trend_summary': {'type': 'string'},
        'key_drivers': {'type': 'array', 'items': {'type': 'string'}},
        'recommendations': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': [
        'status',
        'headline',
        'metabolism_signal',
        'trend_summary',
        'key_drivers',
        'recommendations',
    ],
    'additionalProperties': False,
}

ASK_SCHEMA = {
    'type': 'object',
    'properties': {
        'answer': {'type': 'string'},
        'recommended_slot': {'type': ['string', 'null']},
        'tone': {'type': 'string', 'enum': ['good', 'caution', 'info']},
    },
    'required': ['answer', 'recommended_slot', 'tone'],
    'additionalProperties': False,
}


def _utc_now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def default_health_context():
    preset = HEALTH_PRESETS['balanced']
    return {
        'preset': 'balanced',
        'label': preset['label'],
        'description': preset['description'],
        'source': 'local_demo',
        'updated_at': _utc_now(),
        'baseline_7d': copy.deepcopy(preset['baseline_7d']),
        'today': copy.deepcopy(preset['today']),
    }


def normalize_health_context(body, current=None):
    from .domain import Problem, number

    if not isinstance(body, dict):
        raise Problem('Health context payload must be a JSON object')

    base = copy.deepcopy(current) if isinstance(current, dict) else default_health_context()
    preset_name = body.get('preset')
    if preset_name is not None:
        if preset_name not in HEALTH_PRESETS:
            raise Problem('Unknown wearable preset')
        preset = HEALTH_PRESETS[preset_name]
        base['preset'] = preset_name
        base['label'] = preset['label']
        base['description'] = preset['description']
        base['baseline_7d'] = copy.deepcopy(preset['baseline_7d'])
        base['today'] = copy.deepcopy(preset['today'])

    today_overrides = body.get('today')
    if today_overrides is not None:
        if not isinstance(today_overrides, dict):
            raise Problem('Wearable today metrics must be an object')
        unknown = set(today_overrides) - {key for key, *_ in METRIC_SPECS}
        if unknown:
            raise Problem('Unsupported wearable metric: ' + sorted(unknown)[0])
        changed = False
        for key, label, _, low, high in METRIC_SPECS:
            if key in today_overrides:
                val = number(today_overrides[key], label, low, high)
                if key == 'steps':
                    val = int(round(val))
                else:
                    val = round(val, 2)
                if base['today'].get(key) != val:
                    changed = True
                base['today'][key] = val
        if changed and preset_name is None:
            base['preset'] = 'custom'
            base['label'] = 'Custom local biometrics'
            base['description'] = 'Customized wearable snapshot compared against 7-day baseline.'

    if preset_name is None and today_overrides is None:
        raise Problem('Provide a preset or today biometric metrics')

    base['source'] = 'local_demo'
    base['updated_at'] = _utc_now()
    return base


def compute_health_features(snapshot, health_ctx, baseline_intake=None):
    totals = snapshot['totals']
    settings = snapshot.get('settings', {})
    intake = snapshot.get('intake', [])
    sources = snapshot.get('intake_sources', [])

    if baseline_intake and baseline_intake.get('days', 0) >= 1:
        intake_base = {
            'days': baseline_intake['days'],
            'calories': round(baseline_intake['calories'], 1),
            'sugar_g': round(baseline_intake['sugar_g'], 1),
            'caffeine_mg': round(baseline_intake['caffeine_mg'], 1),
            'source': 'historical_pantry_avg',
        }
    else:
        intake_base = dict(DEFAULT_DEMO_INTAKE_BASELINE)

    today_bio = health_ctx['today']
    base_bio = health_ctx['baseline_7d']

    rhr_delta = round(today_bio['resting_hr_bpm'] - base_bio['resting_hr_bpm'], 1)
    hrv_delta = round(today_bio['hrv_ms'] - base_bio['hrv_ms'], 1)
    temp_delta = round(today_bio['wrist_temp_delta_c'] - base_bio['wrist_temp_delta_c'], 2)
    steps_delta = int(round(today_bio['steps'] - base_bio['steps']))
    active_kcal_delta = round(today_bio['active_kcal'] - base_bio['active_kcal'], 1)
    weight_delta = round(today_bio['weight_kg'] - base_bio['weight_kg'], 2)
    sleep_delta = round(today_bio['sleep_hours'] - base_bio['sleep_hours'], 2)

    caffeine_limit = settings.get('caffeine_limit_mg')
    caffeine_ref = caffeine_limit if caffeine_limit is not None else 400
    calorie_limit = settings.get('calorie_limit_kcal')
    sugar_limit = settings.get('sugar_limit_g')
    sugar_ref = sugar_limit if sugar_limit is not None else 36
    cutoff = settings.get('caffeine_cutoff', '15:00')

    # Find latest caffeinated intake in NY local hour/minute
    from .domain import nytime, timestamp

    late_caffeine_items = []
    for item in intake:
        caff = (item['product']['per_item'].get('caffeine_mg') or 0) * item['units']
        if caff > 0:
            when = nytime(timestamp(item['consumed_at']))
            if when.strftime('%H:%M') >= cutoff:
                late_caffeine_items.append(
                    {'name': item['product']['name'], 'time': when.strftime('%H:%M'), 'caffeine_mg': round(caff, 1)}
                )

    caffeine_delta = round(totals['caffeine_mg'] - intake_base['caffeine_mg'], 1)
    calories_delta = round(totals['calories'] - intake_base['calories'], 1)
    sugar_delta = round(totals['sugar_g'] - intake_base['sugar_g'], 1)

    pantry_vs_active = round(totals['calories'] - today_bio['active_kcal'], 1)
    if today_bio['active_kcal'] >= base_bio['active_kcal'] + 150 or today_bio['steps'] >= base_bio['steps'] + 2500:
        metabolism_signal = 'Elevated burn / active energy demand'
    elif rhr_delta >= 5 and hrv_delta <= -8:
        metabolism_signal = 'Elevated sympathetic load (HR↑ / HRV↓)'
    elif totals['calories'] > intake_base['calories'] + 200 and active_kcal_delta <= -50:
        metabolism_signal = 'Energy surplus vs low activity'
    else:
        metabolism_signal = 'Balanced metabolic trend'

    return {
        'day': snapshot.get('day'),
        'auto_log': bool(settings.get('auto_log')),
        'intake_totals': {
            'calories': totals['calories'],
            'sugar_g': totals['sugar_g'],
            'caffeine_mg': totals['caffeine_mg'],
        },
        'intake_baseline': intake_base,
        'intake_deltas': {
            'calories': calories_delta,
            'sugar_g': sugar_delta,
            'caffeine_mg': caffeine_delta,
        },
        'standards': {
            'caffeine_ref_mg': caffeine_ref,
            'caffeine_is_user_limit': caffeine_limit is not None,
            'sugar_ref_g': sugar_ref,
            'sugar_is_user_limit': sugar_limit is not None,
            'calorie_limit_kcal': calorie_limit,
            'caffeine_cutoff': cutoff,
        },
        'late_caffeine_items': late_caffeine_items,
        'sources': [
            {
                'name': s['name'],
                'units': s['units'],
                'calories': s['totals']['calories'],
                'sugar_g': s['totals']['sugar_g'],
                'caffeine_mg': s['totals']['caffeine_mg'],
            }
            for s in sources
        ],
        'wearable_today': dict(today_bio),
        'wearable_baseline_7d': dict(base_bio),
        'wearable_deltas': {
            'resting_hr_bpm': rhr_delta,
            'hrv_ms': hrv_delta,
            'spo2_pct': round(today_bio['spo2_pct'] - base_bio['spo2_pct'], 1),
            'wrist_temp_delta_c': temp_delta,
            'steps': steps_delta,
            'active_kcal': active_kcal_delta,
            'weight_kg': weight_delta,
            'sleep_hours': sleep_delta,
        },
        'pantry_minus_active_kcal': pantry_vs_active,
        'metabolism_signal': metabolism_signal,
    }


def _fmt(val):
    return f'{val:.1f}'.rstrip('0').rstrip('.')


def build_insight_evidence(features, status):
    totals = features['intake_totals']
    deltas = features['intake_deltas']
    std = features['standards']
    bio = features['wearable_today']
    bio_d = features['wearable_deltas']
    sources = features['sources']
    base = features['intake_baseline']

    score = 92
    if totals['caffeine_mg'] > std['caffeine_ref_mg']:
        score -= 22
    elif deltas['caffeine_mg'] >= 60:
        score -= 10
    if features['late_caffeine_items']:
        score -= 12
    if bio_d['resting_hr_bpm'] >= 5:
        score -= 14
    elif bio_d['resting_hr_bpm'] >= 3:
        score -= 6
    if bio_d['hrv_ms'] <= -8:
        score -= 14
    elif bio_d['hrv_ms'] <= -4:
        score -= 6
    if totals['sugar_g'] > std['sugar_ref_g']:
        score -= 10
    cal_limit = std.get('calorie_limit_kcal')
    if cal_limit is not None and totals['calories'] > cal_limit:
        score -= 12
    if bio['sleep_hours'] < 6.5:
        score -= 10
    if bio['spo2_pct'] < 95:
        score -= 8
    if bio_d['active_kcal'] >= 150 and bio_d['hrv_ms'] >= 0:
        score += 4
    if status == 'optimal' and score < 80:
        score = 84
    elif status == 'watch' and score >= 85:
        score = 74
    elif status == 'alert' and score >= 70:
        score = 56
    score = max(25, min(98, int(round(score))))

    top_caff = max(sources, key=lambda s: s['caffeine_mg'], default=None)
    top_cal = max(sources, key=lambda s: s['calories'], default=None)
    no_intake = (totals['calories'] == 0 and totals['caffeine_mg'] == 0 and totals['sugar_g'] == 0 and not sources)
    if no_intake:
        shelf_val = 'Awaiting first grab'
        shelf_detail = (
            'Passive Auto-Log is ON — grab or add via Calendar'
            if features.get('auto_log')
            else 'Grab from rack or log via Calendar'
        )
    elif top_caff and top_caff['caffeine_mg'] > 0 and (
        totals['caffeine_mg'] >= std['caffeine_ref_mg'] * 0.6 or deltas['caffeine_mg'] >= 40
    ):
        shelf_val = f"{_fmt(totals['caffeine_mg'])} mg caffeine"
        shelf_detail = (
            f"{top_caff['name']} ({_fmt(top_caff['caffeine_mg'])} mg) · "
            f"{'+' if deltas['caffeine_mg'] >= 0 else ''}{_fmt(deltas['caffeine_mg'])} mg vs 7d"
        )
    elif top_cal and top_cal['calories'] > 0:
        shelf_val = f"{_fmt(totals['calories'])} kcal · {_fmt(totals['sugar_g'])} g sugar"
        shelf_detail = f"Top pick: {top_cal['name']} ({_fmt(top_cal['calories'])} kcal)"
    else:
        shelf_val = f"{len(sources)} item(s) logged"
        shelf_detail = 'Check Calendar or Pantry for unlisted nutrients'

    rhr_sign = '+' if bio_d['resting_hr_bpm'] >= 0 else ''
    hrv_sign = '+' if bio_d['hrv_ms'] >= 0 else ''
    if abs(bio_d['resting_hr_bpm']) >= 4 or abs(bio_d['hrv_ms']) >= 6:
        body_val = f"HR {rhr_sign}{_fmt(bio_d['resting_hr_bpm'])} bpm · HRV {hrv_sign}{_fmt(bio_d['hrv_ms'])} ms"
        body_detail = f"Sleep {bio['sleep_hours']}h · Wrist Δ {bio['wrist_temp_delta_c']:+.2f}°C"
    elif bio_d['active_kcal'] >= 150 or bio_d['steps'] >= 2500:
        body_val = f"{bio['steps']:,} steps · {_fmt(bio['active_kcal'])} kcal"
        body_detail = f"+{_fmt(bio_d['active_kcal'])} active kcal vs 7d · HRV {hrv_sign}{_fmt(bio_d['hrv_ms'])} ms"
    else:
        body_val = f"HR {bio['resting_hr_bpm']} bpm · HRV {bio['hrv_ms']} ms"
        body_detail = f"SpO2 {bio['spo2_pct']}% · Sleep {bio['sleep_hours']}h (steady)"

    if no_intake and status == 'optimal':
        verdict_val = 'Ready to Track'
        verdict_detail = 'Wearable baseline looks rested'
    elif no_intake and status == 'watch':
        verdict_val = 'Recovery Baseline Watch'
        verdict_detail = 'Go easy on caffeine & sugar today'
    elif status == 'alert':
        verdict_val = 'Stimulant / Load Alert' if totals['caffeine_mg'] > std['caffeine_ref_mg'] or bio_d['resting_hr_bpm'] >= 5 else 'Over-Limit Strain'
        verdict_detail = 'Switch to water & pause stimulants'
    elif status == 'watch':
        verdict_val = 'Recovery Watch'
        verdict_detail = 'Ease evening sugar & caffeine timing'
    elif bio_d['active_kcal'] >= 150:
        verdict_val = 'High Burn Demand'
        verdict_detail = 'Strong recovery — refuel with protein'
    else:
        verdict_val = 'Balanced Alignment'
        verdict_detail = 'Intake aligns with 7-day baseline'

    cal_ref = std.get('calorie_limit_kcal') or 2000
    comparisons = [
        {
            'key': 'calories',
            'label': 'Energy',
            'unit': 'kcal',
            'today': totals['calories'],
            'baseline': base['calories'],
            'ref': cal_ref,
            'pct_of_ref': min(150, round(totals['calories'] / max(1, cal_ref) * 100)),
        },
        {
            'key': 'caffeine_mg',
            'label': 'Caffeine',
            'unit': 'mg',
            'today': totals['caffeine_mg'],
            'baseline': base['caffeine_mg'],
            'ref': std['caffeine_ref_mg'],
            'pct_of_ref': min(150, round(totals['caffeine_mg'] / max(1, std['caffeine_ref_mg']) * 100)),
        },
        {
            'key': 'sugar_g',
            'label': 'Sugar',
            'unit': 'g',
            'today': totals['sugar_g'],
            'baseline': base['sugar_g'],
            'ref': std['sugar_ref_g'],
            'pct_of_ref': min(150, round(totals['sugar_g'] / max(1, std['sugar_ref_g']) * 100)),
        },
    ]

    return {
        'score': score,
        'bridge': {
            'shelf': {'tag': 'SHELF TRIGGER', 'value': shelf_val, 'detail': shelf_detail},
            'body': {'tag': 'BODY RESPONSE', 'value': body_val, 'detail': body_detail},
            'verdict': {'tag': 'METABOLIC CALL', 'value': verdict_val, 'detail': verdict_detail},
        },
        'comparisons': comparisons,
    }


def build_local_analysis(features):
    totals = features['intake_totals']
    deltas = features['intake_deltas']
    std = features['standards']
    bio = features['wearable_today']
    bio_d = features['wearable_deltas']
    sources = features['sources']
    late_caff = features['late_caffeine_items']

    top_caff = max(sources, key=lambda s: s['caffeine_mg'], default=None)
    top_cal = max(sources, key=lambda s: s['calories'], default=None)
    top_sugar = max(sources, key=lambda s: s['sugar_g'], default=None)

    drivers = []
    recs = []
    severity = 0  # 0=optimal, 1=watch, 2=alert

    caff_over_ref = totals['caffeine_mg'] > std['caffeine_ref_mg']
    caff_over_base = deltas['caffeine_mg'] >= 60
    rhr_up = bio_d['resting_hr_bpm'] >= 5
    hrv_down = bio_d['hrv_ms'] <= -8
    temp_up = bio_d['wrist_temp_delta_c'] >= 0.25

    if caff_over_ref or (caff_over_base and (rhr_up or hrv_down)):
        severity = max(severity, 2 if (caff_over_ref or (rhr_up and hrv_down)) else 1)
        src_note = (
            f" primarily from {top_caff['name']} ({_fmt(top_caff['caffeine_mg'])} mg)"
            if top_caff and top_caff['caffeine_mg'] > 0
            else ''
        )
        bio_note = ''
        if rhr_up or hrv_down:
            bio_note = (
                f", coinciding with Resting HR {'+' if bio_d['resting_hr_bpm'] >= 0 else ''}{_fmt(bio_d['resting_hr_bpm'])} bpm "
                f"and HRV {'+' if bio_d['hrv_ms'] >= 0 else ''}{_fmt(bio_d['hrv_ms'])} ms vs your 7-day average"
            )
        drivers.append(
            f"Caffeine reached {_fmt(totals['caffeine_mg'])} mg ({_fmt(deltas['caffeine_mg'])} mg vs baseline, "
            f"ref {std['caffeine_ref_mg']} mg){src_note}{bio_note}."
        )
        recs.append('Pause additional caffeinated drinks today and switch to water or decaf herbal tea.')
    elif totals['caffeine_mg'] > 0:
        drivers.append(
            f"Caffeine is at {_fmt(totals['caffeine_mg'])} mg against the {std['caffeine_ref_mg']} mg daily threshold."
        )

    if late_caff:
        severity = max(severity, 1)
        latest = late_caff[0]
        drivers.append(
            f"{latest['name']} was taken at {latest['time']} NY time, after your {std['caffeine_cutoff']} caffeine cutoff."
        )
        recs.append(f"Move caffeinated pantry picks earlier than {std['caffeine_cutoff']} to protect sleep recovery.")

    if totals['sugar_g'] > std['sugar_ref_g'] or deltas['sugar_g'] >= 15:
        severity = max(severity, 1)
        src_note = f" led by {top_sugar['name']} ({_fmt(top_sugar['sugar_g'])} g)" if top_sugar and top_sugar['sugar_g'] > 0 else ''
        drivers.append(
            f"Added pantry sugar is {_fmt(totals['sugar_g'])} g ({'+' if deltas['sugar_g'] >= 0 else ''}{_fmt(deltas['sugar_g'])} g vs 7-day average, "
            f"ref {std['sugar_ref_g']} g){src_note}."
        )
        recs.append('Pair higher-sugar pantry snacks with protein or fiber to blunt post-snack glucose swings.')

    cal_limit = std.get('calorie_limit_kcal')
    if cal_limit is not None and totals['calories'] > cal_limit:
        severity = max(severity, 2)
        src_note = f" (top source: {top_cal['name']})" if top_cal and top_cal['calories'] > 0 else ''
        drivers.append(f"Pantry energy reached {_fmt(totals['calories'])} kcal, exceeding your {cal_limit} kcal limit{src_note}.")
        recs.append('Keep remaining snacks light today or add a brisk walk to balance energy surplus.')
    elif bio_d['active_kcal'] >= 150 or bio_d['steps'] >= 2500:
        drivers.append(
            f"High movement today ({bio['steps']:,} steps, {_fmt(bio['active_kcal'])} active kcal; "
            f"+{_fmt(bio_d['active_kcal'])} kcal above 7-day average) increases metabolic demand."
        )
        if totals['calories'] < bio['active_kcal'] * 0.6:
            recs.append('You have a notable active energy burn — prioritize a nutrient-dense snack or meal for recovery.')
    elif rhr_up or hrv_down or temp_up:
        severity = max(severity, 1)
        drivers.append(
            f"Wearable recovery strain detected: Resting HR {bio['resting_hr_bpm']} bpm ({'+' if bio_d['resting_hr_bpm'] >= 0 else ''}{_fmt(bio_d['resting_hr_bpm'])}), "
            f"HRV {bio['hrv_ms']} ms ({'+' if bio_d['hrv_ms'] >= 0 else ''}{_fmt(bio_d['hrv_ms'])}), wrist temp Δ {bio['wrist_temp_delta_c']:+.2f}°C."
        )
        recs.append('Favor hydration and an earlier wind-down tonight while HRV recovers toward baseline.')

    if bio['spo2_pct'] < 95:
        severity = max(severity, 1)
        drivers.append(f"SpO2 reading is {bio['spo2_pct']}% (below typical 95–100% resting range).")

    if not drivers:
        if no_intake := (totals['calories'] == 0 and totals['caffeine_mg'] == 0 and totals['sugar_g'] == 0 and not sources):
            drivers.append(
                f"No drinks or snacks logged yet today. Wearable recovery shows Resting HR {bio['resting_hr_bpm']} bpm, "
                f"HRV {bio['hrv_ms']} ms, and {bio['sleep_hours']}h sleep."
            )
        else:
            drivers.append(
                f"Tracked intake ({_fmt(totals['calories'])} kcal, {_fmt(totals['caffeine_mg'])} mg caffeine) and wearable biometrics "
                f"(HR {bio['resting_hr_bpm']} bpm, HRV {bio['hrv_ms']} ms) sit close to your 7-day baseline."
            )
    if not recs:
        if totals['calories'] == 0 and totals['caffeine_mg'] == 0 and not sources:
            recs.append('Grab an item from your Smart Pantry or tap Calendar to log a drink/meal anytime.')
            recs.append(f"Keep caffeinated drinks before your {std['caffeine_cutoff']} cutoff to protect tonight’s sleep.")
        else:
            recs.append('Maintain your current pacing and keep pantry restocks tagged with complete nutrition labels.')
            recs.append('Review evening caffeine timing if you notice resting heart rate drifting upward.')

    status = ('optimal', 'watch', 'alert')[severity]
    no_intake = (totals['calories'] == 0 and totals['caffeine_mg'] == 0 and totals['sugar_g'] == 0 and not sources)
    if status == 'alert' and caff_over_ref:
        headline = 'Caffeine spike aligns with elevated heart rate & lower HRV'
    elif status == 'alert':
        headline = 'Intake limit exceeded with physiological strain signals'
    elif no_intake and status == 'watch':
        headline = 'Wearable signals show recovery strain before your first intake'
    elif no_intake:
        headline = 'Rested baseline — ready to track today’s intake'
    elif status == 'watch' and late_caff:
        headline = 'Late caffeine intake may delay tonight’s recovery'
    elif status == 'watch':
        headline = 'Moderate deviation from your 7-day nutrition & biometric trend'
    elif bio_d['active_kcal'] >= 150:
        headline = 'Active energy burn is high; recovery biometrics look strong'
    else:
        headline = 'Intake and wearable biometrics are well aligned today'

    basal = bio.get('basal_kcal')
    burn_note = f", {round(bio['active_kcal'] + basal):,} kcal total burn" if basal else ''
    if no_intake:
        trend_summary = (
            f"Nothing logged yet for today (7-day average: {_fmt(features['intake_baseline']['calories'])} kcal / "
            f"{_fmt(features['intake_baseline']['caffeine_mg'])} mg caffeine). "
            f"Apple Watch shows Resting HR {bio['resting_hr_bpm']} bpm ({bio_d['resting_hr_bpm']:+.1f}), "
            f"HRV {bio['hrv_ms']} ms ({bio_d['hrv_ms']:+.1f}), SpO2 {bio['spo2_pct']}%, "
            f"{bio['steps']:,} steps{burn_note}."
        )
    else:
        trend_summary = (
            f"Today's tracked intake is {_fmt(totals['calories'])} kcal, {_fmt(totals['sugar_g'])} g sugar, and "
            f"{_fmt(totals['caffeine_mg'])} mg caffeine (vs {_fmt(features['intake_baseline']['calories'])} kcal / "
            f"{_fmt(features['intake_baseline']['caffeine_mg'])} mg 7-day baseline). "
            f"Wearable metrics show Resting HR {bio['resting_hr_bpm']} bpm ({bio_d['resting_hr_bpm']:+.1f}), "
            f"HRV {bio['hrv_ms']} ms ({bio_d['hrv_ms']:+.1f}), SpO2 {bio['spo2_pct']}%, {bio['steps']:,} steps{burn_note}."
        )

    return {
        'status': status,
        'headline': headline,
        'metabolism_signal': features['metabolism_signal'],
        'trend_summary': trend_summary,
        'key_drivers': drivers[:4],
        'recommendations': recs[:3],
        'evidence': build_insight_evidence(features, status),
        'engine': 'local_rules',
        'baseline_source': features['intake_baseline']['source'],
        'generated_at': _utc_now(),
    }


def _valid_coach_payload(data):
    if not isinstance(data, dict):
        return False
    if data.get('status') not in ('optimal', 'watch', 'alert'):
        return False
    for field in ('headline', 'metabolism_signal', 'trend_summary'):
        val = data.get(field)
        if not isinstance(val, str) or not val.strip() or len(val) > 500:
            return False
    for list_field in ('key_drivers', 'recommendations'):
        items = data.get(list_field)
        if (not isinstance(items, list) or not 1 <= len(items) <= 5
                or any(not isinstance(item, str) or not item.strip() or len(item) > 300 for item in items)):
            return False
    return True


def build_local_answer(question, features, snapshot):
    from .domain import nytime

    q = question.lower()
    totals = features['intake_totals']
    std = features['standards']
    bio = features['wearable_today']
    bio_d = features['wearable_deltas']
    now_ny = nytime(datetime.now(timezone.utc)).strftime('%H:%M')
    slots = [
        {
            'id': l['id'],
            'name': l['product']['name'],
            'count': l['count'],
            'calories': l['product']['per_item'].get('calories'),
            'sugar_g': l['product']['per_item'].get('sugar_g'),
            'caffeine_mg': l['product']['per_item'].get('caffeine_mg'),
        }
        for l in snapshot.get('lanes', [])
        if l.get('product') and (l.get('count') or 0) > 0
    ]

    if any(w in q for w in ('coffee', 'caffeine', 'cold brew', 'tea', 'espresso', 'energy', 'drink', 'now')):
        past_cutoff = now_ny >= std['caffeine_cutoff']
        caff_left = round(std['caffeine_ref_mg'] - totals['caffeine_mg'], 1)
        rhr_high = bio_d['resting_hr_bpm'] >= 5
        hrv_low = bio_d['hrv_ms'] <= -8
        low_caff = [s for s in slots if (s['caffeine_mg'] or 0) == 0]
        if past_cutoff or caff_left <= 0 or (rhr_high and hrv_low):
            reason = []
            if past_cutoff:
                reason.append(f"it is {now_ny} NY time (past your {std['caffeine_cutoff']} cutoff)")
            if caff_left <= 0:
                reason.append(f"you're already at {_fmt(totals['caffeine_mg'])} mg against {std['caffeine_ref_mg']} mg")
            if rhr_high or hrv_low:
                reason.append(f"HR is {bio_d['resting_hr_bpm']:+.1f} bpm / HRV {bio_d['hrv_ms']:+.1f} ms")
            alt = (
                f"Pick Slot {low_caff[0]['id']} ({low_caff[0]['name']}, {low_caff[0]['count']} left) or water instead."
                if low_caff
                else 'Choose water or caffeine-free tea instead.'
            )
            return {
                'answer': f"Better to skip caffeine right now — {' and '.join(reason)}. {alt}",
                'recommended_slot': f"Slot {low_caff[0]['id']} · {low_caff[0]['name']}" if low_caff else None,
                'tone': 'caution',
                'engine': 'local_rules',
            }

    if any(w in q for w in ('best', 'pick', 'eat', 'snack', 'grab', 'recommend', 'should i', 'what')):
        if not slots:
            return {
                'answer': 'All pantry slots are currently empty or unconfigured. Restock a slot or log from Calendar.',
                'recommended_slot': None,
                'tone': 'info',
                'engine': 'local_rules',
            }
        past_cutoff = now_ny >= std['caffeine_cutoff']
        candidates = sorted(
            slots,
            key=lambda s: (
                1 if (past_cutoff and (s['caffeine_mg'] or 0) > 20) else 0,
                1 if (totals['caffeine_mg'] + (s['caffeine_mg'] or 0) > std['caffeine_ref_mg']) else 0,
                s['sugar_g'] if s['sugar_g'] is not None else 10,
            ),
        )
        best = candidates[0]
        caff_txt = f"{_fmt(best['caffeine_mg'])} mg caffeine" if best['caffeine_mg'] is not None else 'caffeine unlisted'
        cal_txt = f"{_fmt(best['calories'])} kcal" if best['calories'] is not None else 'kcal unlisted'
        return {
            'answer': (
                f"Best match on your shelf right now is Slot {best['id']} ({best['name']}, {best['count']} left · "
                f"{cal_txt}, {caff_txt}), fitting your {now_ny} NY timing and {bio['steps']:,} steps today."
            ),
            'recommended_slot': f"Slot {best['id']} · {best['name']}",
            'tone': 'good',
            'engine': 'local_rules',
        }

    if any(w in q for w in ('hrv', 'heart', 'rhr', 'sleep', 'temp', 'recovery', 'metabolism', 'burn')):
        basal = bio.get('basal_kcal')
        total_burn = round(bio['active_kcal'] + basal) if basal else None
        burn_str = f" (~{total_burn:,} kcal total daily burn incl. basal)" if total_burn else ''
        return {
            'answer': (
                f"Resting HR is {bio['resting_hr_bpm']} bpm ({bio_d['resting_hr_bpm']:+.1f} vs 7d), "
                f"HRV is {bio['hrv_ms']} ms ({bio_d['hrv_ms']:+.1f}), Wrist Temp Δ is {bio['wrist_temp_delta_c']:+.2f}°C, "
                f"and active burn is {_fmt(bio['active_kcal'])} kcal{burn_str}. "
                f"Tracked intake today is {_fmt(totals['calories'])} kcal and {_fmt(totals['caffeine_mg'])} mg caffeine."
            ),
            'recommended_slot': None,
            'tone': 'caution' if (bio_d['resting_hr_bpm'] >= 5 or bio_d['hrv_ms'] <= -8) else 'info',
            'engine': 'local_rules',
        }

    return {
        'answer': (
            f"Today ({now_ny} NY): {_fmt(totals['calories'])} kcal, {_fmt(totals['sugar_g'])} g sugar, "
            f"{_fmt(totals['caffeine_mg'])} mg caffeine logged. Wearable: HR {bio['resting_hr_bpm']} bpm, "
            f"HRV {bio['hrv_ms']} ms, {bio['steps']:,} steps. "
            + (f"{len(slots)} slot(s) currently stocked on your shelf." if slots else 'No items currently on the shelf.')
        ),
        'recommended_slot': f"Slot {slots[0]['id']} · {slots[0]['name']}" if slots else None,
        'tone': 'info',
        'engine': 'local_rules',
    }


def _valid_ask_payload(data):
    return (
        isinstance(data, dict)
        and isinstance(data.get('answer'), str)
        and bool(data['answer'].strip())
        and len(data['answer']) <= 600
        and data.get('tone') in ('good', 'caution', 'info')
        and (data.get('recommended_slot') is None or isinstance(data.get('recommended_slot'), str))
    )


class HealthCoach:
    def __init__(self, key='', model='gemini-3.5-flash-lite', opener=urlopen):
        self.key = key
        self.model = model
        self.opener = opener

    def analyze(self, snapshot, health_ctx, baseline_intake=None):
        features = compute_health_features(snapshot, health_ctx, baseline_intake)
        fallback = build_local_analysis(features)
        if not self.key or not re.fullmatch(r'[A-Za-z0-9._-]+', self.model):
            return fallback

        prompt = (
            'You are an AIoT Smart Pantry health & nutrition trend analyst. '
            'Compare the user\'s shelf-tracked nutrition intake today against their 7-day baseline, '
            'configured limits/standards (e.g. 400 mg caffeine, 36 g added sugar), and wearable biometric trends '
            '(resting HR, HRV, SpO2, wrist temp delta, steps, active kcal, weight, sleep). '
            'Explain clearly what the user\'s trend is, how it differs from baseline/standards, which pantry product(s) drove it, '
            'and practical lifestyle adjustments. Do not diagnose medical conditions or invent unlisted numbers. '
            'Return JSON matching the schema.\n'
            + json.dumps(features, ensure_ascii=False)
        )
        for attempt in range(2):
            try:
                result = generate_json(
                    self.key,
                    self.model,
                    [{'text': prompt}],
                    COACH_SCHEMA,
                    opener=self.opener,
                    timeout=8,
                )
                if _valid_coach_payload(result):
                    result['evidence'] = build_insight_evidence(features, result['status'])
                    result['engine'] = 'gemini'
                    result['baseline_source'] = features['intake_baseline']['source']
                    result['generated_at'] = _utc_now()
                    return result
                logging.warning('Gemini health coach response failed schema/bounds validation; falling back.')
                break
            except HTTPError as error:
                status = error.code
                error.close()
                if status in (502, 503, 504) and attempt == 0:
                    time.sleep(0.5)
                    continue
                logging.warning('Gemini health coach returned HTTP %s.', status)
            except (OSError, KeyError, ValueError, TypeError, IndexError) as error:
                logging.warning('Gemini health coach failed (%s).', type(error).__name__)
            break
        return fallback

    def ask(self, question, snapshot, health_ctx, baseline_intake=None):
        from .domain import Problem, nytime

        if not isinstance(question, str) or not question.strip() or len(question) > 300:
            raise Problem('Enter a question (1–300 characters)')
        q_clean = ' '.join(question.split())
        features = compute_health_features(snapshot, health_ctx, baseline_intake)
        fallback = build_local_answer(q_clean, features, snapshot)
        if not self.key or not re.fullmatch(r'[A-Za-z0-9._-]+', self.model):
            return fallback

        slots = [
            {
                'slot': l['id'],
                'name': l['product']['name'],
                'remaining': l['count'],
                'per_item': l['product']['per_item'],
            }
            for l in snapshot.get('lanes', [])
            if l.get('product')
        ]
        payload = {
            'question': q_clean,
            'current_ny_time': nytime(datetime.now(timezone.utc)).strftime('%H:%M'),
            'stocked_shelf_slots': slots,
            'today_features': features,
        }
        prompt = (
            'You are the Smart Pantry shelf decision assistant. Answer the user\'s question concisely (2-3 sentences max) '
            'using ONLY the supplied shelf inventory, nutrition totals, cutoff/limits, and Apple Watch wearable metrics. '
            'Recommend a specific stocked slot if helpful, or advise water/skipping if past cutoff or biometrics show strain. '
            'Return JSON matching the schema.\n' + json.dumps(payload, ensure_ascii=False)
        )
        try:
            result = generate_json(
                self.key,
                self.model,
                [{'text': prompt}],
                ASK_SCHEMA,
                opener=self.opener,
                timeout=8,
            )
            if _valid_ask_payload(result):
                result['engine'] = 'gemini'
                return result
        except (HTTPError, OSError, KeyError, ValueError, TypeError, IndexError) as error:
            logging.warning('Gemini ask-shelf failed (%s).', type(error).__name__)
        return fallback
