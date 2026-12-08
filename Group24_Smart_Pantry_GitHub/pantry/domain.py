import hashlib
import json
import math
import re
import sqlite3
import statistics
import time
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

from .apple_health import get_apple_health_day, load_apple_health_cache, save_apple_health_cache
from .health_coach import default_health_context, normalize_health_context
from .intake_insights import DAILY_LIMITS, build_intake_notification, limit_overages


PRODUCT_ICONS = (
    'coffee', 'tea', 'soda', 'snack', 'protein', 'water',
    'fruit', 'energy', 'milk', 'meal', 'boba', 'juice', 'pantry',
)

RULE_NUTRIENTS = {
    'caffeine_mg': dict(label='Caffeine', unit='mg', default_threshold=400),
    'water_ml': dict(label='Water / Hydration', unit='ml', default_threshold=2000),
    'sugar_g': dict(label='Sugar', unit='g', default_threshold=36),
    'calories': dict(label='Calories', unit='kcal', default_threshold=2000),
    'protein_g': dict(label='Protein', unit='g', default_threshold=90),
}
RULE_WINDOWS = ('hourly', 'daily', 'weekly')
RULE_CONDITIONS = ('max', 'min')
AUTO_RETURN_WINDOW_S = 120
RULE_ACTIONS = ('dashboard', 'push', 'both')

DEFAULT_RULES = [
    dict(
        id='rule-caffeine-daily',
        name='Daily Caffeine Guardrail',
        nutrient='caffeine_mg',
        condition='max',
        threshold=400.0,
        window='daily',
        use_cutoff=True,
        cutoff='15:00',
        action='both',
        enabled=True,
    ),
    dict(
        id='rule-water-daily',
        name='Daily Hydration Goal',
        nutrient='water_ml',
        condition='min',
        threshold=2000.0,
        window='daily',
        use_cutoff=False,
        cutoff='',
        action='dashboard',
        enabled=True,
    ),
    dict(
        id='rule-sugar-daily',
        name='Daily Added Sugar Cap',
        nutrient='sugar_g',
        condition='max',
        threshold=36.0,
        window='daily',
        use_cutoff=False,
        cutoff='',
        action='both',
        enabled=True,
    ),
]


def _extract_intake_metrics(product, units):
    per = product.get('per_item', {}) if isinstance(product, dict) else {}
    u = float(units or 0)
    water = 0.0
    if product.get('unit_kind') == 'liquid' and product.get('amount') is not None:
        water = float(product['amount']) * u
    elif product.get('icon') in ('water', 'tea', 'milk'):
        water = float(product.get('unit_g') or 355) * u
    return dict(
        calories=float(per.get('calories') or 0) * u,
        sugar_g=float(per.get('sugar_g') or 0) * u,
        caffeine_mg=float(per.get('caffeine_mg') or 0) * u,
        protein_g=float(per.get('protein_g') or 0) * u,
        water_ml=water,
    )


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def number(value, name, low=0, high=100000, optional=False):
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Problem(name + ' must be a finite number')
    if not low <= value <= high:
        raise Problem(name + ' is out of range')
    return float(value)


def integer(value, name, low=1, high=1000000000):
    n = number(value, name, low, high)
    if n != int(n):
        raise Problem(name + ' must be an integer')
    return int(n)


def utcnow():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise Problem('Use an ISO 8601 timestamp with timezone')
    try:
        d = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if d.tzinfo is None or not 2020 <= d.year <= 2100:
            raise ValueError()
        return d.astimezone(timezone.utc)
    except ValueError:
        raise Problem('Use an ISO 8601 timestamp with timezone') from None


def nytime(value):
    """US Eastern rules since 2007, without a Windows tzdata dependency."""
    d = timestamp(value) if isinstance(value, str) else value
    d = d.astimezone(timezone.utc)
    march = datetime(d.year, 3, 8, 7, tzinfo=timezone.utc)
    start = march + timedelta(days=(6 - march.weekday()) % 7)
    november = datetime(d.year, 11, 1, 6, tzinfo=timezone.utc)
    end = november + timedelta(days=(6 - november.weekday()) % 7)
    return d.astimezone(timezone(timedelta(hours=-4 if start <= d < end else -5)))


def normalize_nutrition(p):
    if not isinstance(p, dict):
        raise Problem('Product is required')
    name = p.get('name')
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise Problem('Product name must be 1–80 characters')
    unit = number(p.get('unit_g'), 'Packaged item weight (20–5000 g)', 20, 5000)
    basis = p.get('basis')
    if basis not in ('per_serving', 'per_100g', 'per_item'):
        raise Problem('Select the nutrition label basis')
    servings = number(p.get('servings'), 'Servings per item', .01, 100, optional=basis!='per_serving')
    net = number(p.get('net_g'), 'Net food weight', .01, 5000, optional=basis!='per_100g')
    factor = servings if basis == 'per_serving' else net / 100 if basis == 'per_100g' else 1
    out = dict(name=name.strip(), unit_g=unit, basis=basis, servings=servings, net_g=net)
    icon = p.get('icon')
    if icon is not None and icon != '':
        if not isinstance(icon, str) or icon not in PRODUCT_ICONS:
            raise Problem('Select a valid product icon')
        out['icon'] = icon
    out['per_item'] = {}
    for field in ('calories', 'sugar_g', 'caffeine_mg'):
        value = number(p.get(field), field, 0, 10000, optional=True)
        out[field] = value
        out['per_item'][field] = round(value * factor, 4) if value is not None else None
    return out


def item_count(weight, unit):
    count = int(weight / unit + .5)
    return count if abs(weight - count * unit) <= max(5, unit * .12) else None


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def intake_for_day(connection, day):
    return [dict(event_id=row['event_id'],product=json.loads(row['product']),units=row['units'],consumed_at=row['consumed'])
            for row in connection.execute('SELECT * FROM intake ORDER BY consumed DESC')
            if nytime(row['consumed']).date().isoformat() == day]


def intake_totals(intake):
    totals = dict(calories=0,sugar_g=0,caffeine_mg=0,unknown_calories_items=0,unknown_sugar_items=0,unknown_caffeine_items=0)
    for record in intake:
        for key, missing in [('calories','unknown_calories_items'),('sugar_g','unknown_sugar_items'),('caffeine_mg','unknown_caffeine_items')]:
            value = record['product']['per_item'][key]
            totals[missing if value is None else key] += record['units'] if value is None else value*record['units']
    return {key: round(value,2) for key,value in totals.items()}


def intake_sources(intake):
    groups = {}
    for record in intake:
        groups.setdefault(record['product']['name'], []).append(record)
    return [dict(name=name,units=round(sum(record['units'] for record in groups[name]),2),
                 totals=intake_totals(groups[name])) for name in sorted(groups,key=str.casefold)]


class Store:
    def __init__(self, path, demo=False, notification_target=None):
        self.path = str(path)
        self.demo = demo
        self.notification_target = notification_target
        self.apple_health_path = Path(path).parent / 'apple_health.json'
        self._ah_stat = None
        self._ah_data = None
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as c:
            c.executescript('''
                CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS lanes(id INTEGER PRIMARY KEY,revision INTEGER NOT NULL,
                    product TEXT,weight REAL NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY,seq INTEGER NOT NULL,seen TEXT);
                CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,device TEXT NOT NULL,seq INTEGER NOT NULL,
                    fingerprint TEXT NOT NULL,payload TEXT NOT NULL,product TEXT NOT NULL,
                    lane INTEGER NOT NULL,kind TEXT NOT NULL,status TEXT NOT NULL,units INTEGER,
                    received TEXT NOT NULL,related TEXT, UNIQUE(device,seq));
                CREATE TABLE IF NOT EXISTS intake(event_id TEXT PRIMARY KEY,product TEXT NOT NULL,
                    units REAL NOT NULL,consumed TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS notification_outbox(event_id TEXT PRIMARY KEY REFERENCES events(id),
                    target TEXT NOT NULL,title TEXT NOT NULL,message TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,send_after REAL NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS intake_outbox(event_id TEXT PRIMARY KEY REFERENCES intake(event_id),
                    target TEXT NOT NULL,title TEXT NOT NULL,message TEXT NOT NULL,context TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0,send_after REAL NOT NULL DEFAULT 0);
            ''')
            mode = c.execute("SELECT value FROM meta WHERE key='mode'").fetchone()
            if mode and mode[0] != ('demo' if demo else 'hardware'):
                raise Problem('Database mode differs; use a separate database', 409)
            c.execute("INSERT OR IGNORE INTO meta VALUES('mode',?)", ('demo' if demo else 'hardware',))
            c.execute("INSERT OR IGNORE INTO meta VALUES('settings',?)", (encode(dict(caffeine_cutoff='15:00', low_stock=1, auto_log=False)),))
            c.execute("INSERT OR IGNORE INTO meta VALUES('health_context',?)", (encode(default_health_context()),))
            for lane in range(1, 4):
                c.execute('INSERT OR IGNORE INTO lanes(id,revision) VALUES(?,0)', (lane,))

    @contextmanager
    def connection(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            c.execute('PRAGMA foreign_keys=ON')
            c.execute('BEGIN IMMEDIATE')
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def configure_lane(self, lane_id, body):
        lane_id = integer(lane_id, 'Lane', 1, 3)
        p = normalize_nutrition(body.get('product'))
        count = integer(body.get('count'), 'Item count', 0, 100)
        if count * p['unit_g'] > 5000:
            raise Problem('Lane load exceeds 5 kg')
        with self.connection() as c:
            if c.execute("SELECT 1 FROM events WHERE lane=? AND status IN ('pending','review')", (lane_id,)).fetchone():
                raise Problem('Resolve this lane’s pending changes before resetting its baseline', 409)
            c.execute('UPDATE lanes SET product=?,weight=?,revision=revision+1 WHERE id=?',
                      (encode(p), count * p['unit_g'], lane_id))
        return dict(ok=True)

    def ingest(self, e):
        if not isinstance(e, dict):
            raise Problem('Event must be an object')
        for key in ('event_id', 'device_id'):
            if not isinstance(e.get(key), str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}', e[key]):
                raise Problem('Invalid ' + key)
        seq = integer(e.get('sequence'), 'Sequence')
        lane = integer(e.get('lane_id'), 'Lane', 1, 3)
        revision = integer(e.get('revision'), 'Revision')
        before = number(e.get('before_g'), 'Before weight', 0, 5000)
        after = number(e.get('after_g'), 'After weight', 0, 5000)
        if abs(after-before) < 1:
            raise Problem('Weight change is too small')
        timestamp(e.get('captured_at'))
        if e.get('source') not in ('sensor', 'simulator') or (not self.demo and e['source'] != 'sensor'):
            raise Problem('Event source does not match server mode')
        fingerprint = hashlib.sha256(encode(e).encode()).hexdigest()
        with self.connection() as c:
            old = c.execute('SELECT fingerprint FROM events WHERE id=?', (e['event_id'],)).fetchone()
            if old:
                if old[0] != fingerprint:
                    raise Problem('Event ID reused with different content', 409)
                return dict(ok=True, event_id=e['event_id'], duplicate=True)
            device = c.execute('SELECT seq FROM devices WHERE id=?', (e['device_id'],)).fetchone()
            if seq != (device[0] + 1 if device else 1):
                raise Problem('Sequence gap or stale sequence; upload queued events in order', 409)
            row = c.execute('SELECT * FROM lanes WHERE id=?', (lane,)).fetchone()
            if not row['product'] or revision != row['revision']:
                raise Problem('Lane configuration changed; preserve queue and reconcile configuration', 409)
            if abs(row['weight'] - before) > 1:
                raise Problem('Weight baseline mismatch; preserve queue and reconcile', 409)
            p = json.loads(row['product'])
            units = item_count(abs(after-before), p['unit_g'])
            units = units if units and item_count(after, p['unit_g']) is not None else None
            kind = 'removal' if after < before else 'addition'
            status = 'pending' if units else 'review'
            settings = json.loads(c.execute("SELECT value FROM meta WHERE key='settings'").fetchone()[0])
            auto_mode = bool(settings.get('auto_log'))
            auto_consume = (kind == 'removal' and status == 'pending' and auto_mode)
            matched_removal = None
            event_status = status
            if auto_consume:
                event_status = 'consumed'
            elif kind == 'addition' and status == 'pending' and auto_mode:
                cand = c.execute('''SELECT * FROM events
                    WHERE lane=? AND kind='removal' AND status IN ('pending','consumed')
                      AND units=? AND product=? AND related IS NULL
                    ORDER BY rowid DESC LIMIT 1''', (lane, units, row['product'])).fetchone()
                if cand:
                    orig = json.loads(cand['payload'])
                    earlier = (orig['sequence'] < seq if orig['device_id'] == e['device_id']
                               else timestamp(orig['captured_at']) < timestamp(e['captured_at']))
                    elapsed_s = (timestamp(e['captured_at']) - timestamp(orig['captured_at'])).total_seconds()
                    if orig['revision'] == revision and earlier and 0 <= elapsed_s <= AUTO_RETURN_WINDOW_S:
                        matched_removal = cand
                event_status = 'returned' if matched_removal else 'refill'
            related_id = matched_removal['id'] if matched_removal else None
            c.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                      (e['event_id'],e['device_id'],seq,fingerprint,encode(e),row['product'],lane,kind,event_status,units,utcnow(),related_id))
            if matched_removal:
                c.execute("UPDATE events SET status='returned',related=? WHERE id=?", (e['event_id'], matched_removal['id']))
                if matched_removal['status'] == 'consumed':
                    c.execute('DELETE FROM intake WHERE event_id=?', (matched_removal['id'],))
                    c.execute('DELETE FROM intake_outbox WHERE event_id=?', (matched_removal['id'],))
            c.execute('UPDATE lanes SET weight=? WHERE id=?', (after,lane))
            c.execute('INSERT INTO devices VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET seq=excluded.seq,seen=excluded.seen',
                      (e['device_id'],seq,utcnow()))
            if auto_consume:
                consumed_at = e['captured_at']
                c.execute('INSERT INTO intake VALUES(?,?,?,?)', (e['event_id'], row['product'], units, consumed_at))
                if self.notification_target:
                    when = nytime(timestamp(consumed_at))
                    day_intake = intake_for_day(c, when.date().isoformat())
                    totals = intake_totals(day_intake)
                    previous = intake_totals(record for record in day_intake if record['event_id'] != e['event_id'])
                    record = dict(units=units, product=p)
                    title, message, context = build_intake_notification(
                        when, record, previous, totals, intake_sources(day_intake), settings, self.demo)
                    c.execute('INSERT INTO intake_outbox(event_id,target,title,message,context) VALUES(?,?,?,?,?)',
                              (e['event_id'], self.notification_target, title, message, encode(context)))
            elif self.notification_target and (kind == 'removal' or status == 'review'):
                self.queue_stock_notification(c, e['event_id'], lane, units, item_count(after, p['unit_g']))
        return dict(ok=True,event_id=e['event_id'],duplicate=False)

    def queue_stock_notification(self, c, event_id, lane, units, remaining):
        title = 'Smart Pantry demo' if self.demo else 'Smart Pantry'
        if units is None:
            message = f'Lane {lane}: unexpected weight change. Open Smart Pantry to check the tray.'
        else:
            settings = json.loads(c.execute("SELECT value FROM meta WHERE key='settings'").fetchone()[0])
            item = 'item' if units == 1 else 'items'
            message = f'Lane {lane}: {units} {item} removed. Remaining: {remaining}.'
            if remaining <= settings['low_stock']:
                message += ' Low stock.'
            message += ' Open Smart Pantry to review.'
        c.execute('INSERT INTO notification_outbox(event_id,target,title,message) VALUES(?,?,?,?)',
                  (event_id,self.notification_target,title,message))

    def next_notification(self):
        with self.connection() as c:
            args = (self.notification_target,time.time())
            stock = c.execute('''SELECT event_id,title,message,attempts,NULL AS context,0 AS intake
                FROM notification_outbox WHERE target=? AND send_after<=? ORDER BY rowid LIMIT 1''',args).fetchone()
            return stock or c.execute('''SELECT event_id,title,message,attempts,context,1 AS intake
                FROM intake_outbox WHERE target=? AND send_after<=? ORDER BY rowid LIMIT 1''',args).fetchone()

    def save_intake_notification(self, event_id, message):
        with self.connection() as c:
            c.execute('UPDATE intake_outbox SET message=?,context=NULL WHERE event_id=?', (message,event_id))

    def finish_notification(self, job, delivered):
        table = 'intake_outbox' if job['intake'] else 'notification_outbox'
        with self.connection() as c:
            if delivered:
                c.execute(f'DELETE FROM {table} WHERE event_id=?', (job['event_id'],))
            else:
                delay = min(300, 5 * 2 ** min(job['attempts'], 6))
                c.execute(f'UPDATE {table} SET attempts=attempts+1,send_after=? WHERE event_id=?',
                          (time.time()+delay,job['event_id']))

    def notification_status(self):
        with self.connection() as c:
            pending, retrying = c.execute('''SELECT count(*),coalesce(max(attempts),0)>0
                FROM (SELECT attempts FROM notification_outbox WHERE target=?
                      UNION ALL SELECT attempts FROM intake_outbox WHERE target=?)''',
                (self.notification_target,self.notification_target)).fetchone()
        return dict(enabled=True,pending=pending,retrying=bool(retrying))

    def resolve(self, event_id, body):
        action = body.get('action')
        with self.connection() as c:
            e = c.execute('SELECT * FROM events WHERE id=?', (event_id,)).fetchone()
            if not e:
                raise Problem('Event not found', 404)
            if action == 'undo':
                if e['status'] != 'consumed':
                    raise Problem('Only consumed events can be undone', 409)
                c.execute('DELETE FROM intake WHERE event_id=?', (event_id,))
                c.execute('DELETE FROM intake_outbox WHERE event_id=?', (event_id,))
                c.execute("UPDATE events SET status='dismissed' WHERE id=?", (event_id,))
                return dict(ok=True)
            if e['status'] not in ('pending', 'review'):
                raise Problem('This change is already resolved', 409)
            if action == 'review':
                if e['status'] != 'review':
                    raise Problem('This change does not need a count review')
                units = integer(body.get('units'), 'Actual changed items', 1, 100)
                c.execute("UPDATE events SET status='pending',units=? WHERE id=?", (units,event_id))
                return dict(ok=True)
            if action == 'dismiss':
                status = 'dismissed'
            elif e['status'] == 'review':
                raise Problem('Review the item count first')
            elif action == 'consume' and e['kind'] == 'removal':
                units = number(body.get('units'), 'Consumed items', .01, e['units'])
                consumed = body.get('consumed_at') or utcnow()
                when = nytime(timestamp(consumed))
                c.execute('INSERT INTO intake VALUES(?,?,?,?)', (event_id,e['product'],units,consumed))
                if self.notification_target:
                    settings = json.loads(c.execute("SELECT value FROM meta WHERE key='settings'").fetchone()[0])
                    day_intake = intake_for_day(c,when.date().isoformat())
                    totals = intake_totals(day_intake)
                    previous = intake_totals(record for record in day_intake if record['event_id'] != event_id)
                    record = dict(units=units,product=json.loads(e['product']))
                    title,message,context = build_intake_notification(
                        when,record,previous,totals,intake_sources(day_intake),settings,self.demo)
                    c.execute('INSERT INTO intake_outbox(event_id,target,title,message,context) VALUES(?,?,?,?,?)',
                              (event_id,self.notification_target,title,message,encode(context)))
                status = 'consumed'
            elif action == 'refill' and e['kind'] == 'addition':
                status = 'refill'
            elif action == 'return' and e['kind'] == 'addition':
                other = c.execute('SELECT * FROM events WHERE id=?', (body.get('removal_id'),)).fetchone()
                if (not other or other['kind'] != 'removal' or other['status'] != 'pending'
                        or other['lane'] != e['lane'] or other['product'] != e['product'] or other['units'] != e['units']):
                    raise Problem('Select an unconsumed removal of the same product and item count')
                original,addition=json.loads(other['payload']),json.loads(e['payload'])
                earlier=(original['sequence']<addition['sequence'] if original['device_id']==addition['device_id']
                         else timestamp(original['captured_at'])<timestamp(addition['captured_at']))
                if original['revision']!=addition['revision'] or not earlier:
                    raise Problem('A return must follow its original removal in the same lane revision')
                c.execute("UPDATE events SET status='returned',related=? WHERE id=?", (event_id,other['id']))
                c.execute('UPDATE events SET related=? WHERE id=?', (other['id'],event_id))
                status = 'returned'
            else:
                raise Problem('Action is not valid for this change')
            c.execute('UPDATE events SET status=? WHERE id=?', (status,event_id))
        return dict(ok=True)

    def settings(self, body):
        cutoff = body.get('caffeine_cutoff')
        if not isinstance(cutoff, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', cutoff):
            raise Problem('Cutoff must be HH:MM')
        value = dict(caffeine_cutoff=cutoff,low_stock=integer(body.get('low_stock'), 'Low-stock threshold',0,20))
        with self.connection() as c:
            current = json.loads(c.execute("SELECT value FROM meta WHERE key='settings'").fetchone()[0])
            auto_log = body.get('auto_log', current.get('auto_log', False))
            if not isinstance(auto_log, bool):
                raise Problem('Auto-log setting must be true or false')
            value['auto_log'] = auto_log
            for _,key,label,unit,maximum in DAILY_LIMITS:
                limit = body.get(key,current.get(key))
                value[key] = None if limit is None else integer(limit,f'Daily {label.lower()} limit ({unit})',0,maximum)
            c.execute("UPDATE meta SET value=? WHERE key='settings'", (encode(value),))
        return value

    def _apple_health_cache(self):
        p = self.apple_health_path
        if not p.exists():
            self._ah_stat = None
            self._ah_data = None
            return None
        try:
            st = p.stat()
            sig = (st.st_mtime_ns, st.st_size)
            if sig != self._ah_stat:
                self._ah_data = load_apple_health_cache(p)
                self._ah_stat = sig
            return self._ah_data
        except OSError:
            return None

    def apple_health_meta(self):
        cache = self._apple_health_cache()
        if not cache:
            return dict(available=False)
        return dict(
            available=True,
            source_name=cache.get('source_name', 'Apple Watch'),
            date_range=cache.get('date_range', []),
            days_count=cache.get('days_count', 0),
        )

    def get_health_context(self, day=None):
        today = day or nytime(datetime.now(timezone.utc)).date().isoformat()
        with self.connection() as c:
            row = c.execute("SELECT value FROM meta WHERE key='health_context'").fetchone()
            stored = json.loads(row[0]) if row else default_health_context()
        cache = self._apple_health_cache()
        if cache and (stored.get('preset') == 'apple_health' or not stored.get('user_selected')):
            real = get_apple_health_day(cache, today)
            if real:
                return real
        return stored

    def set_health_context(self, body):
        if isinstance(body, dict) and body.get('preset') == 'apple_health':
            cache = self._apple_health_cache()
            if not cache:
                raise Problem('No Apple Health cache found. Run tools/import_apple_health.py first.')
            with self.connection() as c:
                c.execute(
                    "INSERT INTO meta(key,value) VALUES('health_context',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (encode(dict(preset='apple_health', user_selected=True)),),
                )
            today = nytime(datetime.now(timezone.utc)).date().isoformat()
            return get_apple_health_day(cache, today)

        with self.connection() as c:
            row = c.execute("SELECT value FROM meta WHERE key='health_context'").fetchone()
            current = json.loads(row[0]) if row else default_health_context()
            if current.get('preset') == 'apple_health':
                current = default_health_context()
            updated = normalize_health_context(body, current)
            updated['user_selected'] = True
            c.execute("INSERT INTO meta(key,value) VALUES('health_context',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (encode(updated),))
        return updated

    def get_ntfy_config(self):
        with self.connection() as c:
            row = c.execute("SELECT value FROM meta WHERE key='ntfy_config'").fetchone()
        return json.loads(row[0]) if row else None

    def save_ntfy_config(self, cfg):
        with self.connection() as c:
            c.execute(
                "INSERT INTO meta(key,value) VALUES('ntfy_config',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (encode(cfg),),
            )
        return dict(cfg)

    def sync_apple_health_push(self, body):
        if not isinstance(body, dict):
            raise Problem('Apple Health payload must be a JSON object')
        now_ny = nytime(datetime.now(timezone.utc))
        day = body.get('day') or now_ny.date().isoformat()
        if not isinstance(day, str):
            raise Problem('Date must be YYYY-MM-DD')
        try:
            datetime.strptime(day, '%Y-%m-%d')
        except ValueError:
            raise Problem('Date must be YYYY-MM-DD') from None

        source_name = None
        if body.get('source_name') is not None:
            raw_src = body.get('source_name')
            if not isinstance(raw_src, str) or not raw_src.strip() or len(raw_src.strip()) > 60:
                raise Problem('source_name must be 1–60 characters')
            source_name = raw_src.strip()

        bounds = {
            'resting_hr_bpm': (35, 160),
            'hrv_ms': (10, 180),
            'spo2_pct': (70, 100),
            'wrist_temp_delta_c': (-3, 3),
            'steps': (0, 100000),
            'active_kcal': (0, 10000),
            'basal_kcal': (0, 10000),
            'weight_kg': (20, 300),
            'sleep_hours': (0, 24),
        }
        metric_updates = {}
        for key, (low, high) in bounds.items():
            if body.get(key) is not None:
                val = number(body[key], key, low, high)
                metric_updates[key] = int(round(val)) if key == 'steps' else round(val, 2 if key in ('wrist_temp_delta_c', 'weight_kg', 'sleep_hours') else 1)

        hr_updates = {}
        if body.get('hourly_hr') is not None:
            raw_hr_map = body['hourly_hr']
            if not isinstance(raw_hr_map, dict):
                raise Problem('hourly_hr must be an object mapping hour to bpm')
            for raw_hh, raw_bpm in raw_hr_map.items():
                try:
                    hh_int = int(str(raw_hh).strip())
                except ValueError:
                    raise Problem('hourly_hr hour keys must be 00–23') from None
                if not 0 <= hh_int <= 23:
                    raise Problem('hourly_hr hour keys must be 00–23')
                hr_updates[f'{hh_int:02d}'] = int(round(number(raw_bpm, 'heart_rate_bpm', 30, 230)))

        if body.get('heart_rate_bpm') is not None:
            bpm = int(round(number(body['heart_rate_bpm'], 'heart_rate_bpm', 30, 230)))
            raw_hour = body.get('hour')
            if raw_hour is None or raw_hour == '':
                hh_int = now_ny.hour
            else:
                try:
                    hh_int = int(str(raw_hour).strip())
                except ValueError:
                    raise Problem('hour must be 0–23') from None
                if not 0 <= hh_int <= 23:
                    raise Problem('hour must be 0–23')
            hr_updates[f'{hh_int:02d}'] = bpm

        if not metric_updates and not hr_updates:
            raise Problem('Provide at least one health metric or heart_rate_bpm')

        cache = load_apple_health_cache(self.apple_health_path)
        if not cache or not isinstance(cache.get('days'), dict):
            cache = {
                'source_name': source_name or 'iPhone Shortcuts',
                'imported_at': utcnow(),
                'date_range': [day, day],
                'days_count': 0,
                'days': {},
            }

        days_map = cache['days']
        existing = days_map.get(day)
        if existing and isinstance(existing.get('today'), dict):
            defaults = dict(existing['today'])
        else:
            sorted_days = sorted(days_map)
            prior = [d for d in sorted_days if d < day]
            ref_day = prior[-1] if prior else (sorted_days[-1] if sorted_days else None)
            if ref_day and isinstance(days_map[ref_day].get('today'), dict):
                defaults = dict(days_map[ref_day]['today'])
            else:
                defaults = {
                    'resting_hr_bpm': 62.0,
                    'hrv_ms': 50.0,
                    'spo2_pct': 97.5,
                    'wrist_temp_delta_c': 0.0,
                    'steps': 0,
                    'active_kcal': 0.0,
                    'basal_kcal': 2200.0,
                    'weight_kg': 68.5,
                    'sleep_hours': 7.0,
                }

        today_metrics = dict(defaults)
        today_metrics.update(metric_updates)

        hourly_map = dict(existing.get('hourly_hr', {})) if existing else {}
        hourly_map.update(hr_updates)

        prior_keys = [d for d in sorted(days_map) if d < day][-7:]
        if prior_keys:
            baseline_7d = {}
            for key in bounds:
                vals = [float(days_map[pd]['today'].get(key, today_metrics[key])) for pd in prior_keys]
                avg = statistics.mean(vals)
                if key == 'steps':
                    baseline_7d[key] = int(round(avg))
                elif key == 'wrist_temp_delta_c':
                    baseline_7d[key] = round(avg, 2)
                else:
                    baseline_7d[key] = round(avg, 1)
        else:
            baseline_7d = dict(today_metrics)

        days_map[day] = {
            'today': today_metrics,
            'baseline_7d': baseline_7d,
            'hourly_hr': dict(sorted(hourly_map.items())),
        }

        day_keys = sorted(days_map)
        cache['date_range'] = [day_keys[0], day_keys[-1]]
        cache['days_count'] = len(day_keys)
        cache['imported_at'] = utcnow()
        if source_name:
            cache['source_name'] = source_name

        save_apple_health_cache(self.apple_health_path, cache)
        self._ah_stat = None
        self._ah_data = None
        return dict(ok=True, day=day, today=today_metrics, hourly_hr_count=len(hourly_map))

    def add_manual_intake(self, body):
        if not isinstance(body, dict):
            raise Problem('Manual intake payload must be a JSON object')
        name = body.get('name')
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            raise Problem('Item name must be 1–80 characters')
        icon = body.get('icon') or 'pantry'
        if not isinstance(icon, str) or icon not in PRODUCT_ICONS:
            raise Problem('Select a valid icon')
        consumed = body.get('consumed_at') or utcnow()
        timestamp(consumed)
        portion_label = body.get('portion_label') or '1 serving'
        if not isinstance(portion_label, str) or len(portion_label.strip()) == 0 or len(portion_label) > 80:
            raise Problem('Portion label must be 1–80 characters')
        unit_kind = body.get('unit_kind') or 'liquid'
        if unit_kind not in ('liquid', 'solid', 'shelf'):
            raise Problem('Unit kind must be liquid, solid, or shelf')
        amount = number(body.get('amount'), 'Amount', 0, 5000, optional=True)
        calories = number(body.get('calories'), 'Calories', 0, 5000, optional=True)
        sugar_g = number(body.get('sugar_g'), 'Sugar (g)', 0, 500, optional=True)
        caffeine_mg = number(body.get('caffeine_mg'), 'Caffeine (mg)', 0, 2000, optional=True)
        protein_g = number(body.get('protein_g'), 'Protein (g)', 0, 500, optional=True)
        product = dict(
            name=name.strip(),
            icon=icon,
            source='calendar',
            portion_label=portion_label.strip(),
            unit_kind=unit_kind,
            amount=amount,
            per_item=dict(
                calories=round(calories, 2) if calories is not None else None,
                sugar_g=round(sugar_g, 2) if sugar_g is not None else None,
                caffeine_mg=round(caffeine_mg, 2) if caffeine_mg is not None else None,
                protein_g=round(protein_g, 2) if protein_g is not None else None,
            ),
        )
        event_id = 'cal-' + uuid.uuid4().hex[:12]
        with self.connection() as c:
            c.execute('INSERT INTO intake VALUES(?,?,?,?)', (event_id, encode(product), 1.0, consumed))
        return dict(ok=True, event_id=event_id)

    def delete_manual_intake(self, event_id):
        if not isinstance(event_id, str) or not event_id.startswith('cal-'):
            raise Problem('Only calendar manual entries can be deleted here', 409)
        with self.connection() as c:
            cur = c.execute('DELETE FROM intake WHERE event_id=?', (event_id,))
            if cur.rowcount == 0:
                raise Problem('Calendar entry not found', 404)
        return dict(ok=True)

    def calendar_range(self, start_day, end_day):
        try:
            d0 = date.fromisoformat(start_day)
            d1 = date.fromisoformat(end_day)
        except (TypeError, ValueError):
            raise Problem('Dates must be YYYY-MM-DD') from None
        if d1 < d0 or (d1 - d0).days > 45:
            raise Problem('Calendar range must be 1–46 days')
        with self.connection() as c:
            rows = c.execute('SELECT * FROM intake ORDER BY consumed ASC').fetchall()
        events_by_day = {}
        for row in rows:
            when = nytime(timestamp(row['consumed']))
            day_str = when.date().isoformat()
            if not (start_day <= day_str <= end_day):
                continue
            p = json.loads(row['product'])
            per = p.get('per_item', {})
            units = float(row['units'])
            cal = round(per['calories'] * units, 1) if per.get('calories') is not None else None
            sug = round(per['sugar_g'] * units, 1) if per.get('sugar_g') is not None else None
            caf = round(per['caffeine_mg'] * units, 1) if per.get('caffeine_mg') is not None else None
            pro = round(per['protein_g'] * units, 1) if per.get('protein_g') is not None else None
            entry = dict(
                event_id=row['event_id'],
                day=day_str,
                hour=when.hour,
                minute=when.minute,
                time_label=when.strftime('%H:%M'),
                consumed_at=row['consumed'],
                source='calendar' if row['event_id'].startswith('cal-') else 'shelf',
                name=p['name'],
                icon=p.get('icon', 'pantry'),
                portion_label=p.get('portion_label') or (f"{units:g}× item"),
                units=units,
                calories=cal,
                sugar_g=sug,
                caffeine_mg=caf,
                protein_g=pro,
            )
            events_by_day.setdefault(day_str, []).append(entry)

        cache = self._apple_health_cache()
        days_out = {}
        cur = d0
        while cur <= d1:
            ds = cur.isoformat()
            day_entries = events_by_day.get(ds, [])
            totals = dict(
                calories=round(sum(e['calories'] or 0 for e in day_entries), 1),
                sugar_g=round(sum(e['sugar_g'] or 0 for e in day_entries), 1),
                caffeine_mg=round(sum(e['caffeine_mg'] or 0 for e in day_entries), 1),
            )
            ah_entry = cache['days'].get(ds) if (cache and cache.get('days')) else None
            days_out[ds] = dict(
                events=day_entries,
                totals=totals,
                apple_health=ah_entry['today'] if ah_entry else None,
                hourly_hr=ah_entry.get('hourly_hr', {}) if ah_entry else {},
            )
            cur += timedelta(days=1)
        return dict(start=start_day, end=end_day, days=days_out)

    def trend_days(self, end_day, count=7):
        d_end = date.fromisoformat(end_day)
        d_start = d_end - timedelta(days=count - 1)
        cal = self.calendar_range(d_start.isoformat(), end_day)['days']
        out = []
        for ds in sorted(cal):
            d_obj = date.fromisoformat(ds)
            ah = cal[ds]['apple_health']
            out.append(dict(
                day=ds,
                label=d_obj.strftime('%b ') + str(d_obj.day),
                calories=cal[ds]['totals']['calories'],
                sugar_g=cal[ds]['totals']['sugar_g'],
                caffeine_mg=cal[ds]['totals']['caffeine_mg'],
                resting_hr_bpm=ah['resting_hr_bpm'] if ah else None,
                hrv_ms=ah['hrv_ms'] if ah else None,
                active_kcal=ah['active_kcal'] if ah else None,
            ))
        return out

    def get_rules(self):
        with self.connection() as c:
            row = c.execute("SELECT value FROM meta WHERE key='rules'").fetchone()
            if not row:
                rules = [dict(r) for r in DEFAULT_RULES]
                c.execute(
                    "INSERT INTO meta(key,value) VALUES('rules',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (encode(rules),),
                )
                return rules
            loaded = json.loads(row[0])
            return [dict(r) for r in loaded] if isinstance(loaded, list) else [dict(r) for r in DEFAULT_RULES]

    def _write_rules(self, c, rules):
        c.execute(
            "INSERT INTO meta(key,value) VALUES('rules',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (encode(rules),),
        )

    def save_rule(self, body):
        if not isinstance(body, dict):
            raise Problem('Rule payload must be a JSON object')
        name = body.get('name')
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 60:
            raise Problem('Rule name must be 1–60 characters')
        nutrient = body.get('nutrient')
        if nutrient not in RULE_NUTRIENTS:
            raise Problem('Unsupported rule nutrient')
        condition = body.get('condition') or 'max'
        if condition not in RULE_CONDITIONS:
            raise Problem('Condition must be max or min')
        window = body.get('window') or 'daily'
        if window not in RULE_WINDOWS:
            raise Problem('Window must be hourly, daily, or weekly')
        threshold = number(body.get('threshold'), 'Threshold', 0, 100000)
        use_cutoff = bool(body.get('use_cutoff', False))
        cutoff = (body.get('cutoff') or '').strip() if use_cutoff else ''
        if use_cutoff:
            if not re.match(r'^([01]\d|2[0-3]):[0-5]\d$', cutoff):
                raise Problem('Cutoff time must be HH:MM (24-hour)')
        action = body.get('action') or 'dashboard'
        if action not in RULE_ACTIONS:
            raise Problem('Action must be dashboard, push, or both')
        enabled = bool(body.get('enabled', True))
        rule_id = body.get('id')
        if rule_id is not None and (not isinstance(rule_id, str) or not rule_id.strip()):
            raise Problem('Invalid rule id')

        rules = self.get_rules()
        new_rule = dict(
            id=rule_id.strip() if rule_id else 'rule-' + uuid.uuid4().hex[:10],
            name=name.strip(),
            nutrient=nutrient,
            condition=condition,
            threshold=round(float(threshold), 1),
            window=window,
            use_cutoff=use_cutoff,
            cutoff=cutoff,
            action=action,
            enabled=enabled,
        )
        idx = next((i for i, r in enumerate(rules) if r['id'] == new_rule['id']), None)
        if idx is not None:
            rules[idx] = new_rule
        else:
            rules.append(new_rule)
        with self.connection() as c:
            self._write_rules(c, rules)
        return new_rule

    def toggle_rule(self, rule_id, enabled=None):
        rules = self.get_rules()
        for r in rules:
            if r['id'] == rule_id:
                r['enabled'] = (not r.get('enabled', True)) if enabled is None else bool(enabled)
                with self.connection() as c:
                    self._write_rules(c, rules)
                return r
        raise Problem('Rule not found', 404)

    def delete_rule(self, rule_id):
        rules = self.get_rules()
        filtered = [r for r in rules if r['id'] != rule_id]
        if len(filtered) == len(rules):
            raise Problem('Rule not found', 404)
        with self.connection() as c:
            self._write_rules(c, filtered)
        return dict(ok=True)

    def evaluate_rules(self, day=None):
        today = nytime(datetime.now(timezone.utc)).date().isoformat()
        target_day = day or today
        target_d = date.fromisoformat(target_day)
        week_start = (target_d - timedelta(days=6)).isoformat()
        rules = self.get_rules()

        with self.connection() as c:
            rows = c.execute('SELECT * FROM intake ORDER BY consumed ASC').fetchall()

        parsed = []
        for row in rows:
            when = nytime(timestamp(row['consumed']))
            ds = when.date().isoformat()
            if ds < week_start or ds > target_day:
                continue
            product = json.loads(row['product'])
            metrics = _extract_intake_metrics(product, row['units'])
            parsed.append(dict(day=ds, when=when, hhmm=when.strftime('%H:%M'), metrics=metrics))

        day_rows = [p for p in parsed if p['day'] == target_day]
        out = []
        for r in rules:
            nut = r['nutrient']
            meta = RULE_NUTRIENTS[nut]
            win = r.get('window', 'daily')
            if win == 'daily':
                current = sum(p['metrics'][nut] for p in day_rows)
            elif win == 'weekly':
                current = sum(p['metrics'][nut] for p in parsed)
            else:
                # Peak 60-minute burst on target_day
                current = 0.0
                for i, anchor in enumerate(day_rows):
                    t0 = anchor['when']
                    burst = sum(
                        p['metrics'][nut] for p in day_rows[i:]
                        if (p['when'] - t0).total_seconds() <= 3600
                    )
                    if burst > current:
                        current = burst

            current = round(current, 1)
            threshold = float(r['threshold'])
            pct = min(100, round((current / threshold) * 100)) if threshold > 0 else 0

            cutoff_hit = False
            cutoff_events = 0
            if r.get('use_cutoff') and r.get('cutoff'):
                cutoff_events = sum(
                    1 for p in day_rows
                    if p['metrics'][nut] > 0 and p['hhmm'] >= r['cutoff']
                )
                cutoff_hit = cutoff_events > 0

            enabled = bool(r.get('enabled', True))
            triggered = False
            status = 'paused'
            status_label = 'Paused'
            if enabled:
                if r['condition'] == 'max':
                    over = current > threshold if threshold > 0 else current > 0
                    triggered = over or cutoff_hit
                    if over and cutoff_hit:
                        status = 'triggered'
                        status_label = f'Over cap & after {r["cutoff"]}'
                    elif over:
                        status = 'triggered'
                        status_label = 'Over limit'
                    elif cutoff_hit:
                        status = 'triggered'
                        status_label = f'Logged after {r["cutoff"]}'
                    elif threshold > 0 and pct >= 80:
                        status = 'near'
                        status_label = 'Approaching cap'
                    else:
                        status = 'ok'
                        status_label = 'Within limit'
                else:
                    met = current >= threshold
                    status = 'met' if met else 'pending'
                    status_label = 'Goal met' if met else f'{round(max(0.0, threshold - current), 1):g} {meta["unit"]} to go'

            out.append({
                **r,
                'nutrient_label': meta['label'],
                'unit': meta['unit'],
                'current': current,
                'progress_pct': pct,
                'triggered': triggered,
                'cutoff_triggered': cutoff_hit,
                'status': status,
                'status_label': status_label,
            })
        return out

    def reset_demo(self):
        if not self.demo:
            raise Problem('Reset is only available in demo mode', 403)
        with self.connection() as c:
            c.executescript('''
                DELETE FROM intake_outbox;
                DELETE FROM notification_outbox;
                DELETE FROM intake;
                DELETE FROM events;
                DELETE FROM devices;
                UPDATE lanes SET product=NULL, weight=0, revision=0;
            ''')
            c.execute("UPDATE meta SET value=? WHERE key='settings'",
                      (encode(dict(caffeine_cutoff='15:00', low_stock=1, auto_log=False)),))
            c.execute("DELETE FROM meta WHERE key='health_context'")
            c.execute("DELETE FROM meta WHERE key='rules'")
        self.seed_demo()
        return dict(ok=True)

    def baseline_intake(self, exclude_day):
        with self.connection() as c:
            rows = c.execute('SELECT * FROM intake ORDER BY consumed DESC').fetchall()
        by_day = {}
        for row in rows:
            day = nytime(row['consumed']).date().isoformat()
            if day == exclude_day:
                continue
            by_day.setdefault(day, []).append(
                dict(event_id=row['event_id'], product=json.loads(row['product']),
                     units=row['units'], consumed_at=row['consumed'])
            )
        if not by_day:
            return None
        recent_days = sorted(by_day.keys(), reverse=True)[:7]
        day_totals = [intake_totals(by_day[d]) for d in recent_days]
        n = len(day_totals)
        return dict(
            days=n,
            calories=round(sum(t['calories'] for t in day_totals) / n, 1),
            sugar_g=round(sum(t['sugar_g'] for t in day_totals) / n, 1),
            caffeine_mg=round(sum(t['caffeine_mg'] for t in day_totals) / n, 1),
        )

    def snapshot(self, day=None):
        today = nytime(datetime.now(timezone.utc)).date().isoformat()
        day = day or today
        try:
            datetime.strptime(day, '%Y-%m-%d')
        except (TypeError, ValueError):
            raise Problem('Date must be YYYY-MM-DD') from None
        with self.connection() as c:
            settings = json.loads(c.execute("SELECT value FROM meta WHERE key='settings'").fetchone()[0])
            settings.setdefault('auto_log', False)
            for _,key,_,_,_ in DAILY_LIMITS:
                settings.setdefault(key,None)
            lanes = []
            for row in c.execute('SELECT * FROM lanes ORDER BY id'):
                p = json.loads(row['product']) if row['product'] else None
                lanes.append(dict(id=row['id'],revision=row['revision'],product=p,weight_g=row['weight'],
                                  count=item_count(row['weight'],p['unit_g']) if p else None))
            events = []
            for row in c.execute("SELECT * FROM events WHERE status IN ('pending','review') OR rowid IN (SELECT rowid FROM events ORDER BY rowid DESC LIMIT 500) ORDER BY rowid DESC"):
                events.append(dict(id=row['id'],lane_id=row['lane'],kind=row['kind'],status=row['status'],
                    units=row['units'],product=json.loads(row['product']),payload=json.loads(row['payload']),
                    received_at=row['received'],related=row['related']))
            intake = intake_for_day(c,day)
            devices = [dict(r) for r in c.execute('SELECT * FROM devices')]
        totals = intake_totals(intake)
        notices = []
        for lane in lanes:
            if lane['product'] and lane['count'] is not None and lane['count'] <= settings['low_stock']:
                notices.append(lane['product']['name'] + ': low stock')
            if lane['product'] and lane['count'] is None:
                notices.append('Lane %s: weight does not match whole items; inspect the tray' % lane['id'])
        if nytime(datetime.now(timezone.utc)).strftime('%H:%M') >= settings['caffeine_cutoff']:
            notices.append('Past your caffeine cutoff (' + settings['caffeine_cutoff'] + ', New York time)')
        for _,label,unit,limit,_ in limit_overages(totals,settings):
            notices.append(f'Confirmed {label.lower()} total is above your {limit} {unit} daily limit.')
        return dict(mode='demo' if self.demo else 'hardware',day=day,today=today,timezone='America/New_York',
                    lanes=lanes,events=events,intake=intake,intake_sources=intake_sources(intake),
                    totals=totals,settings=settings,notices=notices,devices=devices)

    def seed_demo(self):
        if not self.demo or any(x['product'] for x in self.snapshot()['lanes']):
            return
        for lane, name, weight, calories, sugar, caffeine, count, icon in [
            (1,'Cold brew',250,15,0,120,4,'coffee'), (2,'Oat bar',45,180,7,0,6,'snack'), (3,'Sparkling tea',330,35,6,None,3,'tea')]:
            self.configure_lane(lane,dict(product=dict(name=name,unit_g=weight,basis='per_item',
                calories=calories,sugar_g=sugar,caffeine_mg=caffeine,icon=icon),count=count))
