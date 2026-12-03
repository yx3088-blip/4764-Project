import argparse
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

def merge_lanes(config, active, defaults):
    pins={str(l['id']):dict(data_pin=l['data_pin'],clock_pin=l['clock_pin']) for l in defaults}
    pins.update(config.get('pin_map',{}))
    for lane in config.get('lanes',[]):
        pins[str(lane['id'])]=dict(data_pin=lane['data_pin'],clock_pin=lane['clock_pin'])
    return dict(config,pin_map=pins,lanes=[dict(pins[str(l['id'])],**l) for l in active])


def main():
    parser=argparse.ArgumentParser(description='Copy current server lane baselines into device config')
    parser.add_argument('--url',default='http://127.0.0.1:8764')
    parser.add_argument('--config',type=Path,default=Path('firmware/config.json'))
    args=parser.parse_args()
    defaults=json.loads(Path('firmware/config.example.json').read_text())
    config=json.loads(args.config.read_text()) if args.config.exists() else defaults
    token=os.getenv('PANTRY_TOKEN','')
    request=Request(args.url+'/api/device-config',headers={'Authorization':'Bearer '+token})
    with urlopen(request,timeout=10) as response:
        lanes=json.load(response)['lanes']
    config=merge_lanes(config,lanes,defaults['lanes'])
    if token:
        config['token']=token
    args.config.write_text(json.dumps(config,indent=2)+'\n',encoding='utf-8')
    print('Updated',args.config,'with',len(lanes),'lanes. Set base_url and Wi-Fi; drain device queue before changing revisions.')


if __name__=='__main__':
    main()
