import hashlib
import json
import math
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path

from .intake_insights import DAILY_LIMITS, build_intake_notification, limit_overages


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
            c.execute("INSERT OR IGNORE INTO meta VALUES('settings',?)", (encode(dict(caffeine_cutoff='15:00', low_stock=1)),))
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
            c.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)',
                      (e['event_id'],e['device_id'],seq,fingerprint,encode(e),row['product'],lane,kind,status,units,utcnow()))
            c.execute('UPDATE lanes SET weight=? WHERE id=?', (after,lane))
            c.execute('INSERT INTO devices VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET seq=excluded.seq,seen=excluded.seen',
                      (e['device_id'],seq,utcnow()))
            if self.notification_target and (kind == 'removal' or status == 'review'):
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
            for _,key,label,unit,maximum in DAILY_LIMITS:
                limit = body.get(key,current.get(key))
                value[key] = None if limit is None else integer(limit,f'Daily {label.lower()} limit ({unit})',0,maximum)
            c.execute("UPDATE meta SET value=? WHERE key='settings'", (encode(value),))
        return value

    def snapshot(self, day=None):
        today = nytime(datetime.now(timezone.utc)).date().isoformat()
        day = day or today
        try:
            datetime.strptime(day, '%Y-%m-%d')
        except (TypeError, ValueError):
            raise Problem('Date must be YYYY-MM-DD') from None
        with self.connection() as c:
            settings = json.loads(c.execute("SELECT value FROM meta WHERE key='settings'").fetchone()[0])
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
        for lane, name, weight, calories, sugar, caffeine, count in [
            (1,'Cold brew',250,15,0,120,4), (2,'Oat bar',45,180,7,0,6), (3,'Sparkling tea',330,35,6,None,3)]:
            self.configure_lane(lane,dict(product=dict(name=name,unit_g=weight,basis='per_item',
                calories=calories,sugar_g=sugar,caffeine_mg=caffeine),count=count))
