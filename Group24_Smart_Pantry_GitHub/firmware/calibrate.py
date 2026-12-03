import json
from hx711 import HX711


def run(lane_id, known_grams):
    if not 10<=known_grams<=5000:
        raise ValueError('Use a known mass between 10 and 5000 g')
    with open('config.json') as f:
        config=json.load(f)
    lane=next(l for l in config['lanes'] if l['id']==lane_id)
    sensor=HX711(lane['data_pin'],lane['clock_pin'])
    input('Lane %s: empty the tray, keep tray hardware installed, then press Enter. ' % lane_id)
    zero=sensor.average(30)
    input('Place exactly %s g on the tray, then press Enter. ' % known_grams)
    loaded=sensor.average(30)
    scale=(loaded-zero)/known_grams
    if abs(scale)<.01:
        raise ValueError('No usable signal change; check mounting/wiring')
    try:
        with open('calibration.json') as f:
            calibration=json.load(f)
    except OSError:
        calibration={}
    calibration[str(lane_id)]=dict(zero=zero,counts_per_g=scale)
    with open('calibration.json','w') as f:
        json.dump(calibration,f)
    print('Saved lane',lane_id,'zero',zero,'counts_per_g',scale)
    print('Verify several known masses before running main.py.')


def monitor(lane_id):
    from time import sleep_ms
    with open('config.json') as f:
        lane=next(l for l in json.load(f)['lanes'] if l['id']==lane_id)
    with open('calibration.json') as f:
        cal=json.load(f)[str(lane_id)]
    sensor=HX711(lane['data_pin'],lane['clock_pin'])
    while True:
        print(round((sensor.read_raw()-cal['zero'])/cal['counts_per_g'],2),'g')
        sleep_ms(200)
