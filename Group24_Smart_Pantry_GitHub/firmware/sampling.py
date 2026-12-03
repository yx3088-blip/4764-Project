try:
    from device_core import Detector, SensorWatchdog
except ImportError:
    from .device_core import Detector, SensorWatchdog


class Sampler:
    def __init__(self, lanes, queue, clock, started_ms, diff=None):
        self.queue,self.clock,self.paused_reason=queue,clock,''
        queue.validate_lanes([lane for lane,_,_ in lanes])
        self.channels=[]
        for lane,sensor,cal in lanes:
            self.channels.append(dict(lane=lane,sensor=sensor,cal=cal,seen=False,
                detector=Detector(queue.weight(lane['id'],lane['revision'],lane['baseline_g']),threshold=max(8,lane['unit_g']*.1)),
                watchdog=SensorWatchdog(started_ms,diff=diff)))

    @property
    def ready(self):
        return bool(self.channels) and all(c['seen'] for c in self.channels) and not self.paused_reason

    def step(self, now_ms):
        events=[]
        if self.paused_reason:
            return events
        for channel in self.channels:
            lane,sensor,cal=channel['lane'],channel['sensor'],channel['cal']
            detector,watchdog=channel['detector'],channel['watchdog']
            try:
                watchdog.check(now_ms)
                if not sensor.ready():
                    continue
                raw=sensor.read_raw(0)
                watchdog.observe(now_ms)
                if raw in (-8388608,8388607):
                    raise ValueError('ADC saturated')
                grams=(raw-cal['zero'])/cal['counts_per_g']
                if -5<grams<0:
                    grams=0
                if not 0<=grams<=5000:
                    raise ValueError('Invalid load; inspect calibration and tray')
                channel['seen']=True
                change=detector.feed(grams)
                if change:
                    event=self.queue.enqueue(lane['id'],lane['revision'],change[0],change[1],self.clock(),'sensor')
                    detector.accept(change[1])
                    events.append(event)
            except (OSError,ValueError,OverflowError) as error:
                detector.samples=[]
                self.paused_reason='Lane %s: %s. Stop rack use; drain queue, reconcile and restart.' % (lane['id'],error)
                break
        return events
