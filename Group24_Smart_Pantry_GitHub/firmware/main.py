import asyncio
import json
import os
import time
import network
import ntptime
from device_core import Outbox
from sampling import Sampler, reconcile_remote_config, resolve_lane_cal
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


def save_json(path, data):
    tmp = path + '.tmp'
    raw = json.dumps(data)
    try:
        with open(tmp, 'w') as f:
            f.write(raw)
            f.flush()
            if hasattr(os, 'fsync') and hasattr(f, 'fileno'):
                os.fsync(f.fileno())
        try:
            os.rename(tmp, path)
        except OSError:
            try:
                os.remove(path)
            except OSError:
                pass
            os.rename(tmp, path)
    except OSError:
        with open(path, 'w') as f:
            f.write(raw)
            f.flush()
    if hasattr(os, 'sync'):
        os.sync()


async def upload_and_sync(queue, wifi, config, client, sampler, config_path='config.json', poll_interval_s=3):
    delay = 1
    last_sync_ms = time.ticks_ms()
    while True:
        if queue.pending:
            if await connect(wifi, config):
                event = queue.pending[0]
                try:
                    result = await client.request('/api/events', event)
                    if not result.get('ok') or result.get('event_id') != event['event_id']:
                        raise OSError('Acknowledgement mismatch')
                    queue.ack(event['event_id'])
                    delay = 1
                    print('Synced', event['event_id'])
                    continue
                except (OSError, ValueError, asyncio.TimeoutError) as error:
                    err_text = str(error)
                    if err_text.startswith('HTTP 409:'):
                        try:
                            remote = await client.request('/api/device-config')
                            res = reconcile_remote_config(
                                remote,
                                config,
                                queue,
                                sampler=sampler,
                                conflict_lane=event['lane_id'],
                                conflict_error=err_text,
                            )
                            if res['config_changed']:
                                save_json(config_path, config)
                            if res['changed']:
                                print('OTA reconciled 409:', res['summary'])
                                delay = 1
                                last_sync_ms = time.ticks_ms()
                                continue
                        except (OSError, ValueError, asyncio.TimeoutError):
                            pass
                    print('Upload retained:', error)
                    delay = min(delay * 2, 30)
            await asyncio.sleep(delay)
            continue

        if time.ticks_diff(time.ticks_ms(), last_sync_ms) >= poll_interval_s * 1000:
            if await connect(wifi, config):
                last_sync_ms = time.ticks_ms()
                try:
                    remote = await client.request('/api/device-config')
                    res = reconcile_remote_config(remote, config, queue, sampler=sampler)
                    if res['config_changed']:
                        save_json(config_path, config)
                    if res['changed']:
                        print('OTA config synced:', res['summary'])
                except (OSError, ValueError, asyncio.TimeoutError):
                    pass
        await asyncio.sleep(0.5)


async def run():
    with open('config.json') as f:
        config=json.load(f)
    with open('calibration.json') as f:
        calibration=json.load(f)
    queue=Outbox('state.json',config['device_id'],config.get('max_pending',64))
    wifi=network.WLAN(network.STA_IF)
    wifi.active(True)
    if await connect(wifi,config):
        try:
            ntptime.settime()
        except OSError:
            print('NTP unavailable; checking RTC')
    now()
    client=Client(config['base_url'],config['token'],config.get('allow_http',False),config.get('ca_file','ca.der'))
    if wifi.isconnected():
        try:
            remote = await client.request('/api/device-config')
            res = reconcile_remote_config(remote, config, queue)
            if res['config_changed']:
                save_json('config.json', config)
            if res['changed']:
                print('OTA boot sync:', res['summary'])
        except (OSError, ValueError, asyncio.TimeoutError) as error:
            print('OTA boot sync skipped (offline):', error)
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
    sampler=Sampler(lanes,queue,now,time.ticks_ms(),diff=time.ticks_diff)
    print('Starting rack; waiting for all configured sensors.')
    await asyncio.gather(sample(sampler,queue),upload_and_sync(queue,wifi,config,client,sampler))


try:
    asyncio.run(run())
except Exception as error:
    print('STOP RACK USE:',error)
    raise
