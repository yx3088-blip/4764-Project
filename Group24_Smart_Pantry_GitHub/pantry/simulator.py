from pathlib import Path
from firmware.device_core import Detector, Outbox
from .domain import Problem, integer, utcnow


class Simulator:
    def __init__(self, store):
        self.store = store
        self.queue = Outbox(str(Path(store.path).with_suffix('.simstate')), 'simulator')
        self.offline = False

    def status(self):
        return dict(offline=self.offline,queued=len(self.queue.pending))

    def flush(self):
        if not self.offline:
            while self.queue.pending:
                e = self.queue.pending[0]
                result = self.store.ingest(e)
                if result.get('event_id') == e['event_id'] and result.get('ok'):
                    self.queue.ack(e['event_id'])
                else:
                    raise Problem('Unexpected event acknowledgement', 502)

    def action(self, body):
        action = body.get('action')
        if action in ('offline','reconnect'):
            self.offline = action == 'offline'
            self.flush()
            return self.status()
        if action not in ('remove','add','noise'):
            raise Problem('Unknown simulation action')
        lane_id = integer(body.get('lane_id'), 'Lane',1,3)
        lane = self.store.snapshot()['lanes'][lane_id-1]
        if not lane['product']:
            raise Problem('Configure a product first')
        unit = lane['product']['unit_g']
        before = self.queue.weight(lane_id,lane['revision'],lane['weight_g'])
        after = before + (-unit if action == 'remove' else unit if action == 'add' else 0)
        if not 0 <= after <= 5000:
            raise Problem('Simulated tray is empty or exceeds 5 kg')
        detector = Detector(before, threshold=max(8,unit*.1))
        for offset in [0,.2,-.2,.1,0,.1,-.1,0,0,0]:
            change = detector.feed(max(0,after+offset))
            if change:
                self.queue.enqueue(lane_id,lane['revision'],*change,utcnow(),'simulator')
                detector.accept(change[1])
        self.flush()
        return self.status()
