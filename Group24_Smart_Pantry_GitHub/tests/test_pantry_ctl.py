import ipaddress
import json
import tempfile
import unittest
from pathlib import Path

from firmware.device_core import Outbox
from tools.pantry_ctl import (
    DEPLOY_FILES,
    build_deploy_command,
    build_resynced_outbox_payload,
    detect_lan_ip,
    ensure_token,
    fetch_device_seq,
    parse_mpremote_ports,
    sync_device_config,
)


class PantryCtlTests(unittest.TestCase):
    def test_parse_mpremote_ports_prioritizes_espressif_and_adafruit(self):
        sample = (
            "COM1 None 0000:0000 Standard Serial\n"
            "COM3 34b7da010203 303a:1001 USB JTAG/serial debug unit\n"
            "/dev/cu.usbmodem1301 abc123 239a:8112 Adafruit QT Py ESP32-S3\n"
            "no devices found\n"
        )
        parsed = parse_mpremote_ports(sample)
        self.assertEqual([p['port'] for p in parsed], ['/dev/cu.usbmodem1301', 'COM3', 'COM1'])
        self.assertTrue(parsed[0]['preferred'])
        self.assertTrue(parsed[1]['preferred'])
        self.assertFalse(parsed[2]['preferred'])
        self.assertEqual(parse_mpremote_ports(''), [])

    def test_ensure_token_generates_for_placeholder_and_preserves_valid(self):
        cfg = {'token': 'REPLACE_WITH_PANTRY_TOKEN'}
        tok, generated = ensure_token(cfg)
        self.assertTrue(generated)
        self.assertEqual(len(tok), 24)
        self.assertEqual(cfg['token'], tok)

        short_cfg = {'token': 'short'}
        tok2, gen2 = ensure_token(short_cfg)
        self.assertTrue(gen2)
        self.assertEqual(len(tok2), 24)

        valid_cfg = {'token': 'smart-pantry-2026-token'}
        tok3, gen3 = ensure_token(valid_cfg)
        self.assertFalse(gen3)
        self.assertEqual(tok3, 'smart-pantry-2026-token')

    def test_sync_device_config_preserves_wifi_updates_ip_and_applies_cal_pins(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            example_path = root / 'config.example.json'
            config_path = root / 'config.json'
            cal_backup_path = root / 'calibration_backup.json'

            example_path.write_text(json.dumps({
                'device_id': 'rack24',
                'wifi_ssid': 'YOUR_2_4_GHZ_WIFI',
                'wifi_password': 'YOUR_WIFI_PASSWORD',
                'base_url': 'http://192.168.1.100:8765',
                'token': 'REPLACE_WITH_PANTRY_TOKEN',
                'allow_http': True,
                'ca_file': 'ca.der',
                'max_pending': 64,
                'lanes': [
                    {'id': 1, 'data_pin': 99, 'clock_pin': 98, 'revision': 1, 'baseline_g': 0, 'unit_g': 382},
                    {'id': 2, 'data_pin': 8, 'clock_pin': 9, 'revision': 1, 'baseline_g': 0, 'unit_g': 382},
                ],
            }), encoding='utf-8')

            config_path.write_text(json.dumps({
                'device_id': 'rack24',
                'wifi_ssid': 'MyHome24G',
                'wifi_password': 'secret-password',
                'base_url': 'http://10.0.0.5:8765',
                'token': 'existing-valid-token-1234',
                'allow_http': True,
                'ca_file': 'ca.der',
                'max_pending': 64,
                'lanes': [
                    {'id': 1, 'data_pin': 18, 'clock_pin': 17, 'revision': 1, 'baseline_g': 0, 'unit_g': 200},
                ],
            }), encoding='utf-8')

            cal_backup_path.write_text(json.dumps({
                'format': 'dual_ab_v1',
                'bins': {
                    '1': {'data_pin': 17, 'clock_pin': 18, 'channels': {}},
                    '2': {'data_pin': 8, 'clock_pin': 9, 'channels': {}},
                },
            }), encoding='utf-8')

            def fake_fetcher(url, token):
                self.assertEqual(url, 'http://127.0.0.1:8765/api/device-config')
                self.assertEqual(token, 'existing-valid-token-1234')
                return {
                    'lanes': [
                        {'id': 1, 'revision': 3, 'baseline_g': 382.0, 'unit_g': 382.0},
                        {'id': 2, 'revision': 2, 'baseline_g': 0.0, 'unit_g': 200.0},
                    ]
                }

            cfg, ip, count = sync_device_config(
                'http://127.0.0.1:8765',
                config_path=config_path,
                example_path=example_path,
                cal_backup_path=cal_backup_path,
                lan_ip='192.168.50.42',
                port=8765,
                fetcher=fake_fetcher,
            )

            self.assertEqual(count, 2)
            self.assertEqual(ip, '192.168.50.42')
            self.assertEqual(cfg['base_url'], 'http://192.168.50.42:8765')
            self.assertEqual(cfg['wifi_ssid'], 'MyHome24G')
            self.assertEqual(cfg['wifi_password'], 'secret-password')
            # Lane 1 pins corrected to match calibration_backup.json
            self.assertEqual(cfg['lanes'][0]['data_pin'], 17)
            self.assertEqual(cfg['lanes'][0]['clock_pin'], 18)
            self.assertEqual(cfg['lanes'][0]['revision'], 3)
            self.assertEqual(cfg['lanes'][1]['data_pin'], 8)
            self.assertEqual(cfg['lanes'][1]['clock_pin'], 9)

    def test_build_deploy_command_preserves_calibration_json(self):
        cmd = build_deploy_command('COM3', firmware_dir=Path('/fw'), python_exe='py.exe')
        self.assertEqual(cmd[:6], ['py.exe', '-m', 'mpremote', 'connect', 'COM3', 'fs'])
        self.assertEqual(cmd[6], 'cp')
        self.assertEqual(cmd[-1], ':')
        uploaded_names = [Path(p).name for p in cmd[7:-1]]
        self.assertEqual(tuple(uploaded_names), DEPLOY_FILES)
        self.assertNotIn('calibration.json', uploaded_names)

    def test_detect_lan_ip_returns_valid_ipv4(self):
        ip = detect_lan_ip()
        addr = ipaddress.ip_address(ip)
        self.assertEqual(addr.version, 4)

    def test_resynced_outbox_payload_matches_server_sequence(self):
        def fake_fetcher(url, token):
            self.assertTrue(url.endswith('/api/export'))
            self.assertEqual(token, 'tok')
            return {'devices': [{'id': 'rack24', 'seq': 21}]}

        self.assertEqual(fetch_device_seq('http://127.0.0.1:8765', 'tok', 'rack24', fetcher=fake_fetcher), 21)
        self.assertEqual(fetch_device_seq('http://127.0.0.1:8765', 'tok', 'other', fetcher=fake_fetcher), 0)
        self.assertIsNone(build_resynced_outbox_payload('rack24', 0))

        payload = build_resynced_outbox_payload('rack24', 21)
        self.assertIsNotNone(payload)
        with tempfile.TemporaryDirectory() as tmp_dir:
            base = Path(tmp_dir) / 'state.json'
            Path(str(base) + '.1').write_text(payload, encoding='utf-8')
            box = Outbox(str(base), 'rack24')
            self.assertEqual(box.pending, [])
            self.assertEqual(box.state['next_seq'], 22)
            event = box.enqueue(1, 2, 3306.99, 2949.5, '2026-12-08T04:00:00Z', 'scale')
            self.assertEqual(event['sequence'], 22)
            self.assertEqual(event['event_id'], 'rack24:22')
