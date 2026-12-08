try:
    import ujson as json
except ImportError:
    import json
import os
import hashlib
try:
    import ubinascii as binascii
except ImportError:
    import binascii


class Detector:
    def __init__(self, baseline, threshold=8, spread=2.5, window=5, settle_ms=0, diff=None):
        self.baseline = baseline
        self.threshold = threshold
        self.spread = spread
        self.window = window
        self.settle_ms = settle_ms
        self.diff = diff or (lambda a, b: a - b)
        self.samples = []
        self.times = []
        self.stable_since_ms = None

    def feed(self, grams, now_ms=None):
        if not 0 <= grams <= 5000:
            self.samples = []
            self.times = []
            self.stable_since_ms = None
            return None
        self.samples.append(grams)
        self.times.append(now_ms)
        self.samples = self.samples[-self.window:]
        self.times = self.times[-self.window:]
        if len(self.samples) < self.window or max(self.samples) - min(self.samples) > self.spread:
            self.stable_since_ms = None
            return None
        weight = round(sorted(self.samples)[self.window // 2], 2)
        if abs(weight - self.baseline) < self.threshold:
            self.stable_since_ms = None
            return None
        if self.settle_ms > 0 and now_ms is not None:
            if self.stable_since_ms is None:
                self.stable_since_ms = self.times[0] if self.times[0] is not None else now_ms
            if self.diff(now_ms, self.stable_since_ms) < self.settle_ms:
                return None
        return self.baseline, weight

    def accept(self, grams):
        self.baseline = grams
        self.samples = []
        self.times = []
        self.stable_since_ms = None


def digest(text):
    return binascii.hexlify(hashlib.sha256(text.encode()).digest()).decode()


class SensorWatchdog:
    def __init__(self, started_ms, timeout_ms=3000, diff=None):
        self.last=started_ms
        self.timeout=timeout_ms
        self.diff=diff or (lambda a,b:a-b)

    def observe(self, now_ms):
        self.last=now_ms

    def check(self, now_ms):
        if self.diff(now_ms,self.last)>self.timeout:
            raise OSError('HX711 has not produced a sample; inspect power and DATA wiring')


def positive_int(value):
    return type(value) is int and value>=1


def valid_weight(value):
    return type(value) in (int,float) and 0<=value<=5000


def valid_state(state, device_id):
    if not isinstance(state,dict) or state.get('device_id')!=device_id or not positive_int(state.get('next_seq')):
        return False
    pending,weights=state.get('pending'),state.get('weights')
    if not isinstance(pending,list) or not isinstance(weights,dict) or len(pending)>=state['next_seq']:
        return False
    for key,value in weights.items():
        parts=key.split(':') if isinstance(key,str) else []
        if len(parts)!=2 or parts[0] not in ('1','2','3') or not parts[1].isdigit() or int(parts[1])<1 or not valid_weight(value):
            return False
    last={}
    for index,event in enumerate(pending):
        seq=state['next_seq']-len(pending)+index
        if (not isinstance(event,dict) or event.get('device_id')!=device_id or event.get('sequence')!=seq
                or type(event.get('sequence')) is not int or event.get('event_id')!=device_id+':'+str(seq)
                or event.get('lane_id') not in (1,2,3) or type(event.get('lane_id')) is not int
                or not positive_int(event.get('revision')) or event.get('source') not in ('sensor','simulator')
                or not isinstance(event.get('captured_at'),str) or not 20<=len(event['captured_at'])<=35
                or not event['captured_at'].endswith('Z')
                or not valid_weight(event.get('before_g')) or not valid_weight(event.get('after_g'))):
            return False
        key=str(event['lane_id'])+':'+str(event['revision'])
        if key in last and abs(last[key]-event['before_g'])>.01:
            return False
        last[key]=event['after_g']
    return all(key in weights and abs(weights[key]-value)<.01 for key,value in last.items())


class Outbox:
    def __init__(self, path, device_id, limit=200):
        self.path, self.device_id, self.limit = path, device_id, limit
        self.generation = 0
        self.state = dict(device_id=device_id, next_seq=1, pending=[], weights={})
        existed = False
        valid = []
        for suffix in ('.0', '.1'):
            try:
                with open(path+suffix) as f:
                    text = f.read()
                existed = True
            except OSError as error:
                if error.args and error.args[0]==2:
                    continue
                raise
            try:
                env = json.loads(text)
                if not positive_int(env['generation']) or digest(str(env['generation'])+':'+env['payload']) != env['checksum']:
                    continue
                state = json.loads(env['payload'])
                if not valid_state(state,device_id):
                    continue
                valid.append((env['generation'], state))
            except (KeyError, ValueError, TypeError):
                continue
        if existed and not valid:
            raise ValueError('Queue state is unreadable; preserve both files for recovery')
        if valid:
            self.generation, self.state = max(valid, key=lambda x:x[0])

    @property
    def pending(self):
        return self.state['pending']

    def save(self, state):
        generation = self.generation + 1
        payload = json.dumps(state)
        env = dict(generation=generation, payload=payload, checksum=digest(str(generation)+':'+payload))
        with open(self.path+'.'+str(generation % 2), 'w') as f:
            f.write(json.dumps(env))
            f.flush()
            if hasattr(os, 'fsync') and hasattr(f, 'fileno'):
                os.fsync(f.fileno())
        if hasattr(os, 'sync'):
            os.sync()
        self.state, self.generation = state, generation

    def weight(self, lane_id, revision, default):
        return self.state['weights'].get(str(lane_id)+':'+str(revision), default)

    def validate_lanes(self, lanes):
        revisions={lane['id']:lane['revision'] for lane in lanes}
        if any(revisions.get(event['lane_id'])!=event['revision'] for event in self.pending):
            raise ValueError('Queued lane revisions differ from config; restore matching config before sampling')

    def enqueue(self, lane_id, revision, before, after, captured_at, source):
        if len(self.pending) >= self.limit:
            raise OverflowError('Queue full; stop rack use and reconnect')
        state = json.loads(json.dumps(self.state))
        seq = state['next_seq']
        event = dict(event_id=self.device_id+':'+str(seq), device_id=self.device_id, sequence=seq,
                     lane_id=lane_id, revision=revision, before_g=before, after_g=after,
                     captured_at=captured_at, source=source)
        state['pending'].append(event)
        state['weights'][str(lane_id)+':'+str(revision)] = after
        state['next_seq'] += 1
        self.save(state)
        return event

    def ack(self, event_id):
        if not self.pending or self.pending[0]['event_id'] != event_id:
            raise ValueError('Only the oldest event can be acknowledged')
        state = json.loads(json.dumps(self.state))
        state['pending'].pop(0)
        self.save(state)

    def reconcile(self, active_revisions, server_seq=None, drop_lanes=None):
        drop_set = set(drop_lanes or ())
        old_pending = self.state['pending']
        raw_base = (
            int(server_seq) + 1
            if server_seq is not None
            else (old_pending[0]['sequence'] if old_pending else self.state['next_seq'])
        )
        base_seq = raw_base if raw_base >= 1 else 1

        kept = []
        dropped_lanes = set()
        for event in old_pending:
            lid = event['lane_id']
            if lid in drop_set or (
                active_revisions.get(lid) is not None and event['revision'] != active_revisions[lid]
            ):
                dropped_lanes.add(lid)
                continue
            kept.append(dict(event))

        new_weights = dict(self.state['weights'])
        stale_lids = set(drop_set) | dropped_lanes
        for key in list(new_weights.keys()):
            parts = key.split(':')
            if len(parts) != 2 or not parts[0].isdigit():
                continue
            klid = int(parts[0])
            if klid in stale_lids:
                del new_weights[key]
            elif klid in active_revisions and key != str(klid) + ':' + str(active_revisions[klid]):
                del new_weights[key]

        renumbered = False
        for idx, event in enumerate(kept):
            seq = base_seq + idx
            eid = self.device_id + ':' + str(seq)
            if event['sequence'] != seq or event['event_id'] != eid:
                renumbered = True
            event['sequence'] = seq
            event['event_id'] = eid

        new_next_seq = base_seq + len(kept)
        if (
            len(kept) == len(old_pending)
            and not renumbered
            and new_next_seq == self.state['next_seq']
            and new_weights == self.state['weights']
        ):
            return dict(changed=False, dropped=0, next_seq=self.state['next_seq'])

        new_state = dict(
            device_id=self.device_id,
            next_seq=new_next_seq,
            pending=kept,
            weights=new_weights,
        )
        if not valid_state(new_state, self.device_id):
            raise ValueError('Reconciled queue state is invalid')
        self.save(new_state)
        return dict(changed=True, dropped=len(old_pending) - len(kept), next_seq=new_next_seq)
