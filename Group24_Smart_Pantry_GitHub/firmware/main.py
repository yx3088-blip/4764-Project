import asyncio
import json
import time
import network
import ntptime
from device_core import Outbox
from sampling import Sampler, resolve_lane_cal
from hx711 import HX711
from transport import Client


def now():
    t=time.gmtime()
    if t[0]<2020:
        raise ValueError('Clock unset; connect Wi-Fi and synchronize time before rack use')
    return '%04d-%02d-%02dT%02d:%02d:%02dZ' % t[:6]


async def connect(wifi,config):
    if wifi.isconnected():
        return True
    try:
        wifi.connect(config['wifi_ssid'],config['wifi_password'])
    except OSError:
        pass
    for _ in range(30):
        if wifi.isconnected():
            return True
        await asyncio.sleep(.5)
    return False


async def sample(sampler,queue):
    last_report=time.ticks_ms()
    announced=False
    fault_shown=False
    while True:
        for event in sampler.step(time.ticks_ms()):
            print('Queued', event['event_id'], 'lane', event['lane_id'], '%s -> %s g' % (event['before_g'], event['after_g']))
        for notice in sampler.pop_notices():
            print(notice)
        if sampler.ready and not announced:
            print('Rack ready. Hold each placement steady for at least one second.')
            announced=True
        if sampler.paused_reason and not fault_shown:
            print('STOP RACK USE:',sampler.paused_reason,'Uploader remains active.')
            fault_shown=True
        if time.ticks_diff(time.ticks_ms(),last_report)>5000:
            print('Pending:', len(queue.pending), 'Sampling:', sampler.paused_reason or 'active', '|', sampler.status_summary())
            last_report=time.ticks_ms()
        await asyncio.sleep(.004)


async def upload(queue,wifi,config,client):
    delay=1
    while True:
        if queue.pending and await connect(wifi,config):
            event=queue.pending[0]
            try:
                result=await client.request('/api/events',event)
                if not result.get('ok') or result.get('event_id')!=event['event_id']:
                    raise OSError('Acknowledgement mismatch')
                queue.ack(event['event_id'])
                delay=1
                print('Synced',event['event_id'])
                continue
            except (OSError,ValueError,asyncio.TimeoutError) as error:
                print('Upload retained:',error)
                delay=min(delay*2,30)
        await asyncio.sleep(delay)


async def run():
    with open('config.json') as f:
        config=json.load(f)
    with open('calibration.json') as f:
        calibration=json.load(f)
    queue=Outbox('state.json',config['device_id'],config.get('max_pending',64))
    lanes=[]
    for lane in config['lanes']:
        cal = resolve_lane_cal(calibration, lane['id'])
        mode = 'dual_ab' if 'channels' in cal else 'single'
        data_pin, clock_pin = lane['data_pin'], lane['clock_pin']
        if mode == 'dual_ab' and cal.get('data_pin') is not None and cal.get('clock_pin') is not None:
            if (cal['data_pin'], cal['clock_pin']) != (data_pin, clock_pin):
                print('Note: Lane %s using verified calibration.json pins DATA=%s SCK=%s (config had %s/%s)' % (
                    lane['id'], cal['data_pin'], cal['clock_pin'], data_pin, clock_pin
                ))
            data_pin, clock_pin = cal['data_pin'], cal['clock_pin']
        if mode == 'dual_ab' and not cal.get('tared', True):
            print('WARNING: Lane %s is not box-tared yet; run measure_cal.tare(%s).' % (lane['id'], lane['id']))
        print('Lane %s: %s DATA=%s SCK=%s baseline=%sg' % (
            lane['id'], mode, data_pin, clock_pin, lane['baseline_g']
        ))
        lanes.append((lane, HX711(data_pin, clock_pin), cal))
    wifi=network.WLAN(network.STA_IF)
    wifi.active(True)
    if await connect(wifi,config):
        try:
            ntptime.settime()
        except OSError:
            print('NTP unavailable; checking RTC')
    now()
    client=Client(config['base_url'],config['token'],config.get('allow_http',False),config.get('ca_file','ca.der'))
    sampler=Sampler(lanes,queue,now,time.ticks_ms(),diff=time.ticks_diff)
    print('Starting rack; waiting for all configured sensors.')
    await asyncio.gather(sample(sampler,queue),upload(queue,wifi,config,client))


try:
    asyncio.run(run())
except Exception as error:
    print('STOP RACK USE:',error)
    raise
