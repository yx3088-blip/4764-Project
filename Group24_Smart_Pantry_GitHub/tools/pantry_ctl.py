"""One-stop Smart Pantry control center and CLI automation."""

import argparse
import importlib.util
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from firmware.device_core import digest
from tools.configure_device import merge_lanes

FIRMWARE_DIR = ROOT / 'firmware'
CONFIG_PATH = FIRMWARE_DIR / 'config.json'
EXAMPLE_CONFIG_PATH = FIRMWARE_DIR / 'config.example.json'
CAL_BACKUP_PATH = FIRMWARE_DIR / 'calibration_backup.json'

DEPLOY_FILES = (
    'device_core.py',
    'hx711.py',
    'sampling.py',
    'transport.py',
    'config.json',
    'main.py',
)
CAL_FILES = ('hx711.py', 'measure_cal.py')
DEFAULT_PORT = 8765
PREFERRED_USB_VIDS = ('303a:', '239a:')


def detect_lan_ip():
    """Return the active local LAN IPv4 address using the OS routing table."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(('8.8.8.8', 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith('127.'):
            return ip
    except OSError:
        pass
    finally:
        sock.close()

    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith('127.'):
            return ip
    except OSError:
        pass
    return '127.0.0.1'


def parse_mpremote_ports(output):
    """Parse `mpremote connect list` lines, sorting Espressif/Adafruit VIDs first."""
    ports = []
    for raw_line in (output or '').splitlines():
        line = raw_line.strip()
        if not line:
            continue
        first = line.split()[0]
        if not (first.upper().startswith('COM') or first.startswith('/dev/')):
            continue
        low = line.lower()
        preferred = any(vid in low for vid in PREFERRED_USB_VIDS)
        ports.append({'port': first, 'raw': line, 'preferred': preferred})
    ports.sort(key=lambda item: (0 if item['preferred'] else 1, item['port']))
    return ports


def load_config(config_path=CONFIG_PATH, example_path=EXAMPLE_CONFIG_PATH):
    path = Path(config_path) if Path(config_path).exists() else Path(example_path)
    return json.loads(path.read_text(encoding='utf-8'))


def save_config(config, config_path=CONFIG_PATH):
    Path(config_path).write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')


def ensure_token(config):
    """Ensure config has a valid >=16 char token (generating one if placeholder)."""
    token = str(config.get('token', '')).strip()
    if len(token) < 16 or token == 'REPLACE_WITH_PANTRY_TOKEN':
        token = secrets.token_hex(12)
        config['token'] = token
        return token, True
    return token, False


def check_server_health(port=DEFAULT_PORT):
    url = 'http://127.0.0.1:%d/api/health' % int(port)
    try:
        with urlopen(url, timeout=1.5) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            return bool(data.get('ok'))
    except (OSError, ValueError, URLError):
        return False


def apply_calibration_pins(config, cal_backup_path=CAL_BACKUP_PATH):
    """Keep lane pins aligned with verified dual_ab_v1 pins in calibration_backup.json."""
    cal_path = Path(cal_backup_path)
    if not cal_path.exists():
        return config
    try:
        cal = json.loads(cal_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return config
    if not isinstance(cal, dict) or (cal.get('format') != 'dual_ab_v1' and 'bins' not in cal):
        return config

    pin_map = config.setdefault('pin_map', {})
    bins = cal.get('bins', {})
    for bin_id_str, rec in bins.items():
        if not isinstance(rec, dict):
            continue
        dp, cp = rec.get('data_pin'), rec.get('clock_pin')
        if dp is None or cp is None:
            continue
        dp, cp = int(dp), int(cp)
        pin_map[str(bin_id_str)] = {'data_pin': dp, 'clock_pin': cp}
        for lane in config.get('lanes', []):
            if str(lane.get('id')) == str(bin_id_str):
                lane['data_pin'] = dp
                lane['clock_pin'] = cp
    return config


def sync_device_config(
    server_url,
    config_path=CONFIG_PATH,
    example_path=EXAMPLE_CONFIG_PATH,
    cal_backup_path=CAL_BACKUP_PATH,
    lan_ip=None,
    port=DEFAULT_PORT,
    fetcher=None,
):
    """Fetch active lanes from server, preserve/apply verified pins, and update LAN base_url."""
    config = load_config(config_path=config_path, example_path=example_path)
    defaults = json.loads(Path(example_path).read_text(encoding='utf-8'))
    token, _ = ensure_token(config)

    url = server_url.rstrip('/') + '/api/device-config'
    if fetcher is not None:
        lanes = fetcher(url, token)['lanes']
    else:
        req = Request(url, headers={'Authorization': 'Bearer ' + token})
        with urlopen(req, timeout=10) as resp:
            lanes = json.loads(resp.read().decode('utf-8'))['lanes']

    config = merge_lanes(config, lanes, defaults['lanes'])
    config = apply_calibration_pins(config, cal_backup_path=cal_backup_path)
    ip = lan_ip or detect_lan_ip()
    config['base_url'] = 'http://%s:%d' % (ip, int(port))
    config['token'] = token
    save_config(config, config_path=config_path)
    return config, ip, len(lanes)


def build_deploy_command(port, firmware_dir=FIRMWARE_DIR, python_exe=sys.executable):
    """Build mpremote fs cp command for runtime firmware (never overwriting calibration.json)."""
    files = [str(Path(firmware_dir) / name) for name in DEPLOY_FILES]
    return [python_exe, '-m', 'mpremote', 'connect', port, 'fs', 'cp', *files, ':']


def ensure_mpremote():
    if importlib.util.find_spec('mpremote') is not None:
        return True
    print('[INFO] mpremote is not installed in %s.' % sys.executable)
    ans = input('Install mpremote now via pip? [Y/n]: ').strip().lower()
    if ans in ('', 'y', 'yes'):
        res = subprocess.run([sys.executable, '-m', 'pip', 'install', 'mpremote'])
        return res.returncode == 0
    return False


def discover_ports():
    if importlib.util.find_spec('mpremote') is None:
        return []
    res = subprocess.run(
        [sys.executable, '-m', 'mpremote', 'connect', 'list'],
        capture_output=True,
        text=True,
    )
    return parse_mpremote_ports(res.stdout)


def pick_serial_port(preferred_port=None):
    if preferred_port:
        return preferred_port
    if not ensure_mpremote():
        return None
    ports = discover_ports()
    if not ports:
        print('[ERR] No MicroPython USB device found. Plug in QT Py and close other serial windows.')
        return None
    preferred = [p for p in ports if p['preferred']]
    if len(preferred) == 1:
        print('[AUTO] Selected QT Py port: %s' % preferred[0]['raw'])
        return preferred[0]['port']
    if len(ports) == 1:
        print('[AUTO] Selected port: %s' % ports[0]['raw'])
        return ports[0]['port']

    print('\nAvailable serial ports:')
    for idx, item in enumerate(ports, 1):
        print('  [%d] %s' % (idx, item['raw']))
    choice = input('Select port [1-%d] (default 1): ' % len(ports)).strip()
    if not choice:
        return ports[0]['port']
    try:
        return ports[int(choice) - 1]['port']
    except (ValueError, IndexError):
        print('[ERR] Invalid selection.')
        return None


def _run_mpremote(port, *args):
    cmd = [sys.executable, '-m', 'mpremote', 'connect', port, *args]
    return subprocess.run(cmd).returncode == 0


def cmd_server(port=DEFAULT_PORT):
    config = load_config()
    token, generated = ensure_token(config)
    if generated or not CONFIG_PATH.exists():
        save_config(config)
        print('[OK] Saved generated PANTRY_TOKEN into %s' % CONFIG_PATH)

    url = 'http://127.0.0.1:%d' % int(port)
    if check_server_health(port):
        print('\n[OK] Smart Pantry hardware server is already running at %s' % url)
        print('     Token: %s' % token)
        webbrowser.open(url)
        return True

    env = os.environ.copy()
    env['PANTRY_TOKEN'] = token
    cmd = [sys.executable, str(ROOT / 'run.py'), '--mode', 'hardware', '--host', '0.0.0.0', '--port', str(port)]
    kwargs = {'cwd': str(ROOT), 'env': env}
    if os.name == 'nt':
        kwargs['creationflags'] = subprocess.CREATE_NEW_CONSOLE
    else:
        kwargs['start_new_session'] = True

    subprocess.Popen(cmd, **kwargs)
    print('\nStarting Smart Pantry hardware server on port %d...' % int(port))
    for _ in range(20):
        if check_server_health(port):
            print('[OK] Server is LIVE! Keep the server window open.')
            print('     Local URL : %s' % url)
            print('     LAN URL   : http://%s:%d' % (detect_lan_ip(), int(port)))
            print('     Token     : %s' % token)
            webbrowser.open(url)
            return True
        time.sleep(0.25)

    print('[WARN] Server did not answer /api/health within 5 s; check the new server window.')
    return False


def cmd_edit_settings(port=DEFAULT_PORT):
    config = load_config()
    token, _ = ensure_token(config)
    detected_url = 'http://%s:%d' % (detect_lan_ip(), int(port))

    print('\n=== Wi-Fi & Server Settings (press Enter to keep current) ===')
    ssid = input('2.4 GHz Wi-Fi SSID [%s]: ' % config.get('wifi_ssid', '')).strip()
    if ssid:
        config['wifi_ssid'] = ssid

    cur_pw = config.get('wifi_password', '')
    pw_prompt = 'Wi-Fi Password [%s] (type NONE for open Wi-Fi): ' % ('*' * len(cur_pw) if cur_pw else 'empty')
    pw = input(pw_prompt)
    if pw == 'NONE':
        config['wifi_password'] = ''
    elif pw != '':
        config['wifi_password'] = pw

    cur_url = config.get('base_url', detected_url)
    url = input('Server URL for QT Py [%s] (or "auto" -> %s): ' % (cur_url, detected_url)).strip()
    if url.lower() == 'auto':
        config['base_url'] = detected_url
    elif url:
        config['base_url'] = url

    new_tok = input('PANTRY_TOKEN [%s]: ' % token).strip()
    if new_tok:
        config['token'] = new_tok

    save_config(config)
    print('[OK] Saved %s' % CONFIG_PATH)
    return True


def cmd_sync(port=DEFAULT_PORT):
    if not check_server_health(port):
        print('[ERR] Hardware server is not running on port %d. Run [1] Start Hardware Server first.' % int(port))
        return False

    config, ip, lane_count = sync_device_config('http://127.0.0.1:%d' % int(port), port=port)
    print('\n[OK] Synced %d configured lane(s) into %s' % (lane_count, CONFIG_PATH))
    print('     base_url = %s' % config['base_url'])
    for lane in config['lanes']:
        print('     Lane %s: DATA=%s SCK=%s | baseline=%sg | unit=%sg | rev=%s' % (
            lane['id'], lane['data_pin'], lane['clock_pin'], lane['baseline_g'], lane['unit_g'], lane['revision']
        ))
    if lane_count == 0:
        print('[WARN] No products configured in web UI yet! Open Products & labels and save at least one lane.')
    if config.get('wifi_ssid') in ('', 'YOUR_2_4_GHZ_WIFI'):
        print('[WARN] Wi-Fi SSID is not set yet.')
        cmd_edit_settings(port=port)
    return True


def cmd_backup(com_port=None):
    port = pick_serial_port(com_port)
    if not port:
        return False
    ok = _run_mpremote(port, 'fs', 'cp', ':calibration.json', str(CAL_BACKUP_PATH))
    if ok and CAL_BACKUP_PATH.exists():
        print('[OK] Backed up :calibration.json -> %s' % CAL_BACKUP_PATH)
        return True
    print('[ERR] Failed to back up :calibration.json from board.')
    return False


def cmd_restore(com_port=None):
    if not CAL_BACKUP_PATH.exists():
        print('[ERR] No local backup found at %s' % CAL_BACKUP_PATH)
        return False
    port = pick_serial_port(com_port)
    if not port:
        return False
    ok = _run_mpremote(port, 'fs', 'cp', str(CAL_BACKUP_PATH), ':calibration.json')
    if ok:
        print('[OK] Restored %s -> :calibration.json on %s' % (CAL_BACKUP_PATH, port))
    return ok


def cmd_calibrate(com_port=None):
    port = pick_serial_port(com_port)
    if not port:
        return False
    files = [str(FIRMWARE_DIR / name) for name in CAL_FILES]
    print('Uploading calibration utility to %s...' % port)
    if not _run_mpremote(port, 'fs', 'cp', *files, ':'):
        return False
    print('\n--- Entering QT Py REPL ---')
    print('1. If main.py is running, press Ctrl+C first to get >>>.')
    print('2. Run:  import measure_cal; measure_cal.start()')
    print('3. When done, press Ctrl+X to return here.\n')
    _run_mpremote(port, 'repl')
    ans = input('\nBack up :calibration.json from board to PC now? [Y/n]: ').strip().lower()
    if ans in ('', 'y', 'yes'):
        cmd_backup(port)
    return True


def cmd_deploy(com_port=None, server_port=DEFAULT_PORT):
    port = pick_serial_port(com_port)
    if not port:
        return False

    if check_server_health(server_port):
        print('Syncing latest web baselines & LAN IP before deploy...')
        if not cmd_sync(port=server_port):
            return False
    else:
        print('[WARN] Hardware server is not running on port %d; deploying existing %s.' % (int(server_port), CONFIG_PATH))

    config = load_config()
    if config.get('wifi_ssid') in ('', 'YOUR_2_4_GHZ_WIFI'):
        print('[WARN] Wi-Fi SSID is still placeholder.')
        cmd_edit_settings(port=server_port)

    print('Deploying firmware to %s (calibration.json preserved on board)...' % port)
    res = subprocess.run(build_deploy_command(port))
    if res.returncode != 0:
        print('[ERR] Upload failed. Make sure no other REPL window is using %s.' % port)
        return False

    print('Resetting QT Py and opening live monitor (Ctrl+X to exit)...')
    _run_mpremote(port, 'reset')
    time.sleep(0.6)
    _run_mpremote(port, 'repl')
    return True


def cmd_logs(com_port=None):
    port = pick_serial_port(com_port)
    if not port:
        return False
    print('Opening live monitor on %s (Ctrl+X to exit, Ctrl+C to pause main.py)...' % port)
    return _run_mpremote(port, 'repl')


def fetch_device_seq(server_url, token, device_id, fetcher=None):
    url = server_url.rstrip('/') + '/api/export'
    if fetcher is None:
        req = Request(url, headers={'Authorization': 'Bearer ' + token})
        with urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    else:
        data = fetcher(url, token)
    for dev in data.get('devices', ()):
        if dev.get('id') == device_id:
            return int(dev.get('seq', 0))
    return 0


def build_resynced_outbox_payload(device_id, server_seq):
    seq = int(server_seq)
    if seq <= 0:
        return None
    state = {
        'device_id': device_id,
        'next_seq': seq + 1,
        'pending': [],
        'weights': {},
    }
    payload = json.dumps(state)
    generation = 1
    envelope = {
        'generation': generation,
        'payload': payload,
        'checksum': digest('%d:%s' % (generation, payload)),
    }
    return json.dumps(envelope)


def cmd_reset_queue(com_port=None, server_port=DEFAULT_PORT):
    port = pick_serial_port(com_port)
    if not port:
        return False
    ans = input('Clear offline state.json.0/.1 queue on %s? [y/N]: ' % port).strip().lower()
    if ans != 'y':
        print('Cancelled.')
        return False
    snippet = (
        "import os\n"
        "for f in ('state.json.0','state.json.1'):\n"
        " try: os.remove(f)\n"
        " except OSError: pass"
    )
    if not _run_mpremote(port, 'exec', snippet):
        return False

    server_seq = 0
    device_id = 'rack24'
    if check_server_health(server_port):
        try:
            config = load_config()
            token, _ = ensure_token(config)
            device_id = str(config.get('device_id', 'rack24'))
            server_seq = fetch_device_seq(
                'http://127.0.0.1:%d' % server_port,
                token,
                device_id,
            )
        except (URLError, OSError, ValueError) as exc:
            print('[WARN] Could not query server seq (%s); next_seq will start at 1.' % exc)
            server_seq = 0

    payload_text = build_resynced_outbox_payload(device_id, server_seq)
    if payload_text:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_file = Path(tmp_dir) / 'state.json.1'
            tmp_file.write_text(payload_text, encoding='utf-8')
            if not _run_mpremote(port, 'fs', 'cp', str(tmp_file), ':state.json.1'):
                return False
        print(
            'Board queue cleared and synced to server seq (next_seq=%d). Now press [4] to deploy updated config.'
            % (server_seq + 1)
        )
    else:
        print('Board queue cleared (next_seq=1).')
    return True


def cmd_test():
    res = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v'], cwd=str(ROOT))
    return res.returncode == 0


def menu(server_port=DEFAULT_PORT):
    while True:
        cfg = load_config() if CONFIG_PATH.exists() or EXAMPLE_CONFIG_PATH.exists() else {}
        server_up = check_server_health(server_port)
        ports = discover_ports()
        port_txt = ports[0]['port'] if ports else 'not detected'
        lan_ip = detect_lan_ip()
        ssid = cfg.get('wifi_ssid', '(unset)')
        lanes = cfg.get('lanes', [])
        tok, _ = ensure_token(cfg) if cfg else ('(unset)', False)

        print('\n====================================================================')
        print(' Smart Pantry Control Center (QT Py Dual A+B)')
        print('====================================================================')
        print(' Server : %s (http://127.0.0.1:%d | LAN %s)' % (
            'RUNNING' if server_up else 'stopped', int(server_port), lan_ip
        ))
        print(' Board  : %s | Wi-Fi: %s | Lanes: %d' % (port_txt, ssid, len(lanes)))
        print(' Token  : %s' % tok)
        print('--------------------------------------------------------------------')
        print(' [1] Start Hardware Server + Open Web Dashboard')
        print(' [2] Calibrate / Tare Load Cells on QT Py (measure_cal)')
        print(' [3] Sync Web Products & LAN IP -> firmware/config.json')
        print(' [4] Deploy Firmware to QT Py + Reset + Live Monitor')
        print(' [5] Open Live Board Logs (repl)')
        print(' [6] Backup / Restore calibration.json')
        print(' [7] Clear Board Offline Queue (after resetting web baseline)')
        print(' [8] Edit Wi-Fi / Server URL / Token')
        print(' [9] Run PC Unit Tests')
        print(' [0] Exit')

        try:
            choice = input('\nSelect [0-9]: ').strip()
        except (KeyboardInterrupt, EOFError):
            print('')
            break

        try:
            if choice == '1':
                cmd_server(server_port)
            elif choice == '2':
                cmd_calibrate()
            elif choice == '3':
                cmd_sync(server_port)
            elif choice == '4':
                cmd_deploy(server_port=server_port)
            elif choice == '5':
                cmd_logs()
            elif choice == '6':
                sub = input(' [b] Backup board -> PC  or  [r] Restore PC -> board [b]: ').strip().lower()
                if sub == 'r':
                    cmd_restore()
                else:
                    cmd_backup()
            elif choice == '7':
                cmd_reset_queue(server_port=server_port)
            elif choice == '8':
                cmd_edit_settings(server_port)
            elif choice == '9':
                cmd_test()
            elif choice in ('0', 'q', 'quit'):
                break
            else:
                print('Enter a number from 0 to 9.')
        except KeyboardInterrupt:
            print('\nAction cancelled.')
        except Exception as err:
            print('\n[ERR] %s' % err)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Smart Pantry Control Center')
    parser.add_argument('--port', type=int, default=DEFAULT_PORT, help='Local server port (default 8765)')
    parser.add_argument('--com', help='Serial COM / /dev/cu.* port override')
    sub = parser.add_subparsers(dest='command')
    for name in ('server', 'cal', 'sync', 'deploy', 'logs', 'backup', 'restore', 'reset-queue', 'config', 'test'):
        sub.add_parser(name)

    args = parser.parse_args(argv)
    cmd = args.command
    if not cmd:
        menu(server_port=args.port)
        return 0

    dispatch = {
        'server': lambda: cmd_server(args.port),
        'cal': lambda: cmd_calibrate(args.com),
        'sync': lambda: cmd_sync(args.port),
        'deploy': lambda: cmd_deploy(args.com, args.port),
        'logs': lambda: cmd_logs(args.com),
        'backup': lambda: cmd_backup(args.com),
        'restore': lambda: cmd_restore(args.com),
        'reset-queue': lambda: cmd_reset_queue(args.com, args.port),
        'config': lambda: cmd_edit_settings(args.port),
        'test': cmd_test,
    }
    return 0 if dispatch[cmd]() else 1


if __name__ == '__main__':
    raise SystemExit(main())
