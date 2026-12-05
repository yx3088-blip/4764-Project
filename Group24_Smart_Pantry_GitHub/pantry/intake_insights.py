import json
import logging
import re
import time
from urllib.error import HTTPError
from urllib.request import urlopen

from .gemini import generate_json


DAILY_LIMITS = (
    ('caffeine_mg', 'caffeine_limit_mg', 'Caffeine', 'mg', 10000),
    ('calories', 'calorie_limit_kcal', 'Calorie', 'kcal', 100000),
    ('sugar_g', 'sugar_limit_g', 'Sugar', 'g', 10000),
)
NUTRIENTS = (
    ('caffeine_mg', 'mg', 'caffeine', 'unknown_caffeine_items', 'CAFFEINE_SOURCE'),
    ('calories', 'kcal', 'energy', 'unknown_calories_items', 'ENERGY_SOURCE'),
    ('sugar_g', 'g', 'sugar', 'unknown_sugar_items', 'SUGAR_SOURCE'),
)
NARRATIVE_SLOT = re.compile(r'\[([A-Z_]+)\]')
CONNECTING_WORDS = set('also and as because for in it means overall plus same since so that the then this time today while which with'.split())


def display(value):
    return f'{value:.2f}'.rstrip('0').rstrip('.')


def limit_overages(totals, settings):
    for metric, key, label, unit, _ in DAILY_LIMITS:
        limit = settings.get(key)
        if limit is not None and totals[metric] > limit:
            yield metric, label, unit, limit, totals[metric] - limit


def build_intake_notification(when, record, previous_totals, totals, sources, settings, demo):
    name = ' '.join(record['product']['name'].split())
    units = record['units']
    per_item = record['product']['per_item']
    caffeine = totals['caffeine_mg']
    lines = [f'{when.date().isoformat()} confirmed intake (New York time)',
             f'Known totals: {display(caffeine)} mg caffeine, {display(totals["calories"])} kcal, '
             f'{display(totals["sugar_g"])} g sugar.']

    crossed = []
    primary_limit = None
    for metric, label, unit, limit, overage in limit_overages(totals, settings):
        lines.append(f'{label} total is {display(overage)} {unit} over your configured {limit} {unit} limit.')
        if previous_totals[metric] <= limit:
            crossed.append(label.lower())
            if primary_limit is None:
                primary_limit = metric,unit,limit,overage

    added = (per_item['caffeine_mg'] or 0) * units
    cutoff = settings['caffeine_cutoff']
    after_cutoff = added > 0 and when.strftime('%H:%M') >= cutoff
    if after_cutoff:
        lines.append(f'Caffeine confirmed at {when:%H:%M}, at or after your {cutoff} cutoff.')

    alert = 'confirmed intake'
    if len(crossed) == 1:
        alert = f'{crossed[0]} limit exceeded'
    elif crossed:
        alert = 'intake limits exceeded'
    elif after_cutoff:
        alert = 'caffeine after cutoff'
    title = f'Smart Pantry{" demo" if demo else ""} - {alert}'

    fragments = {'ACTION': f'you confirmed {display(units)} item{"" if units == 1 else "s"} of {name}'}
    source_slots = []
    source_values = {}
    for key, unit, label, missing, slot in NUTRIENTS:
        if totals[missing]:
            lines.append(f'{label.capitalize()} unlisted for {display(totals[missing])} item equivalent(s).')
        if totals[key] > 0:
            source = max(sources,key=lambda item: item['totals'][key])
            source_name = ' '.join(source['name'].split())
            source_amount = display(source['totals'][key])
            fragments[slot] = (f'{source_name} supplied {source_amount} of the {display(totals[key])} '
                               f'{unit} of known {label} that day')
            source_slots.append(slot)
            source_values[slot] = dict(amount=source['totals'][key],total=totals[key],unit=unit)

    if after_cutoff:
        fragments['CUTOFF'] = f'you confirmed caffeine at {when:%H:%M} New York time, at or after your {cutoff} cutoff'
    if primary_limit:
        metric,unit,limit,overage = primary_limit
        label = next(label for key,_,label,_,_ in NUTRIENTS if key == metric)
        dose = display(per_item[metric] * units)
        fragments.update(ACTION=f'{name} added {dose} {unit} of {label}',
                         CHANGE=(f'your known {label} total rose from {display(previous_totals[metric])} to '
                                 f'{display(totals[metric])} {unit}'),
                         LIMIT=f'that is {display(overage)} {unit} over your {limit} {unit} limit')
        template = '[ACTION], so [CHANGE] and [LIMIT].'
        required = ['ACTION', 'CHANGE', 'LIMIT']
    elif after_cutoff:
        template = '[ACTION], and [CUTOFF].'
        required = ['ACTION', 'CUTOFF']
    else:
        template = f'[ACTION], and [{source_slots[0]}].' if source_slots else '[ACTION].'
        required = ['ACTION']

    return title, '\n'.join(lines), dict(fragments=fragments, required=required, fallback=template,
                                         source_slots=source_slots if alert == 'confirmed intake' else [],
                                         source_values=source_values)


def render_explanation(template, fragments):
    sentence = NARRATIVE_SLOT.sub(lambda match: fragments[match[1]], template)
    return sentence[:1].upper() + sentence[1:]


def valid_explanation(template, context):
    if not isinstance(template,str) or len(template) > 220 or not template.endswith('.') or '\n' in template:
        return False
    slots = NARRATIVE_SLOT.findall(template)
    if len(slots) != len(set(slots)) or any(slot not in context['fragments'] for slot in slots):
        return False
    required = context['required']
    if [slot for slot in slots if slot in required] != required:
        return False
    if context['source_slots'] and not set(slots).intersection(context['source_slots']):
        return False
    connectors = NARRATIVE_SLOT.sub('',template[:-1]).lower()
    return (not re.search(r'[^a-z ,\r\t-]', connectors)
            and set(re.findall(r'[a-z]+', connectors)).issubset(CONNECTING_WORDS))


class IntakeAdvisor:
    def __init__(self, key, model, opener=urlopen):
        self.key = key
        self.model = model
        self.opener = opener

    def generate(self, prompt, schema):
        if not self.key or not re.fullmatch(r'[A-Za-z0-9._-]+', self.model):
            return {}
        for attempt in range(2):
            try:
                result = generate_json(self.key, self.model, [dict(text=prompt)], schema,
                                       opener=self.opener, timeout=6)
                return result if isinstance(result,dict) else {}
            except HTTPError as error:
                status = error.code
                error.close()
                if status in (502, 503, 504) and attempt == 0:
                    time.sleep(.5)
                    continue
                logging.warning('Gemini intake analysis returned HTTP %s.', status)
            except (OSError, KeyError, ValueError, TypeError, IndexError) as error:
                logging.warning('Gemini intake analysis failed (%s).', type(error).__name__)
            break
        return {}

    def explain(self, context):
        if 'fragments' not in context:
            facts = context.get('facts',{})
            if not facts:
                return ''
            schema = dict(type='object', properties={'focus': dict(type='string', enum=list(facts))},
                          required=['focus'], additionalProperties=False)
            selected = self.generate('Select the most relevant supplied intake fact.\n'+json.dumps(context),schema).get('focus')
            return 'AI insight: ' + facts[selected] if isinstance(selected,str) and selected in facts else ''

        schema = dict(type='object', properties={'sentence': dict(type='string')},
                      required=['sentence'], additionalProperties=False)
        prompt = ('Join confirmed pantry facts into one plain-English sentence ending with a period. '
                  'The server replaces bracketed tokens with complete factual clauses. '
                  'Use the required tokens in the listed order, starting with [ACTION], which is the latest confirmed intake. '
                  '[CHANGE] is a change in the day’s total, [LIMIT] is how far it exceeded the configured threshold, '
                  'and [CUTOFF] is a confirmation time relative to the cutoff. If there is a source token requirement, '
                  'choose the most informative source token based on the known contribution. '
                  'Write only allowed tokens, linking words from the list, spaces, commas, and a final period. '
                  'Example: [ACTION], so [CHANGE] and [LIMIT].\n' + json.dumps(dict(
                      allowed=list(context['fragments']), required=context['required'],
                      choose_one_if_available=context['source_slots'], source_values=context['source_values'],
                      linking_words=sorted(CONNECTING_WORDS))))
        template = self.generate(prompt,schema).get('sentence')
        if isinstance(template,str):
            template = template.strip()
        if valid_explanation(template,context):
            return 'AI explanation: ' + render_explanation(template,context['fragments'])
        if template is not None:
            logging.warning('Gemini intake explanation did not match the confirmed facts format.')
        return 'Summary: ' + render_explanation(context['fallback'],context['fragments'])
