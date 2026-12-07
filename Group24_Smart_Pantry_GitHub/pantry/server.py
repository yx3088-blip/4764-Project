import argparse
import hmac
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, unquote
from .domain import Store, Problem, encode
from .health_coach import HealthCoach
from .intake_insights import IntakeAdvisor
from .notifications import NotificationWorker, Ntfy
from .simulator import Simulator
from .vision import LabelReader
from .usb_live import UsbLive
from .usb_inventory import UsbInventory

ROOT = Path(__file__).resolve().parent.parent
MAX_BODY = 1450000


class App:
    def __init__(self, db, demo, token, usb_port=None):
        self.ntfy = Ntfy.from_env()
        self.store = Store(db,demo,notification_target=self.ntfy.target if self.ntfy else None)
        self.vision = LabelReader(os.getenv('GEMINI_API_KEY',''),os.getenv('GEMINI_MODEL','gemini-3.5-flash-lite'))
        self.coach = HealthCoach(self.vision.key, self.vision.model)
        self.notifications = (NotificationWorker(self.store,self.ntfy,IntakeAdvisor(self.vision.key,self.vision.model))
                              if self.ntfy else None)
        self.store.seed_demo()
        self.sim = Simulator(self.store) if demo else None
        self.token = token
        self.lock = threading.RLock()
        self.usb_live = UsbLive(usb_port, calibration_path=Path(db).parent/'usb_calibration.json')
        self.usb_inventory = UsbInventory(self.store, self.usb_live, self.lock)

    def state(self, day=None):
        state = self.store.snapshot(day)
        state['simulation'] = self.sim.status() if self.sim else None
        state['label_extraction'] = bool(self.vision.key)
        state['health_context'] = self.store.get_health_context(state['day'])
        state['apple_health'] = self.store.apple_health_meta()
        state['trend_7d'] = self.store.trend_days(state['day'], 7)
        state['rules'] = self.store.evaluate_rules(state['day'])
        state['ai_coach'] = dict(gemini_enabled=bool(self.vision.key), model=self.vision.model)
        state['notifications'] = self.store.notification_status() if self.ntfy else dict(enabled=False)
        return state

    def post(self, path, body):
        if path == '/api/usb-inventory':
            with self.lock:
                if body.get('enabled') and self.sim and self.sim.queue.pending:
                    raise Problem('请先恢复模拟连接并清空待传队列，再启用真实称重联动。', 409)
                return self.usb_inventory.configure(body)
        if path in ('/api/usb-live/zero', '/api/usb-live/calibrate', '/api/usb-live/calibration/reset'):
            with self.lock:
                self.usb_inventory.assert_unbound()
                if path.endswith('/zero'):
                    return self.usb_live.set_zero()
                if path.endswith('/reset'):
                    return self.usb_live.reset_calibration()
                return self.usb_live.calibrate(body)
        if path == '/api/labels/extract':
            return self.vision.extract(body)
        if path == '/api/notifications/test':
            if not self.ntfy:
                raise Problem('Set NTFY_TOPIC on the server to enable phone reminders.',503)
            self.ntfy.publish('Smart Pantry test', 'Phone reminders are connected to Smart Pantry.')
            return dict(ok=True)
        if path == '/api/insights/analyze':
            with self.lock:
                snap = self.store.snapshot(body.get('day'))
                health_ctx = self.store.get_health_context(snap['day'])
                baseline = self.store.baseline_intake(snap['day'])
            return self.coach.analyze(snap, health_ctx, baseline)
        if path == '/api/insights/ask':
            with self.lock:
                snap = self.store.snapshot(body.get('day'))
                health_ctx = self.store.get_health_context(snap['day'])
                baseline = self.store.baseline_intake(snap['day'])
            return self.coach.ask(body.get('question'), snap, health_ctx, baseline)
        with self.lock:
            if path == '/api/health-context':
                return self.store.set_health_context(body)
            if path == '/api/manual-intake':
                return self.store.add_manual_intake(body)
            if path.startswith('/api/manual-intake/') and path.endswith('/delete'):
                return self.store.delete_manual_intake(path.split('/')[3])
            if path == '/api/demo/reset' and self.store.demo:
                self.usb_inventory.assert_unbound()
                result = self.store.reset_demo()
                db_path = Path(self.store.path)
                for p in db_path.parent.glob(db_path.stem + '.simstate*'):
                    try:
                        p.unlink()
                    except OSError:
                        pass
                self.sim = Simulator(self.store)
                return result
            if path == '/api/events':
                self.usb_inventory.assert_unbound(body.get('lane_id'))
                return self.store.ingest(body)
            if path.startswith('/api/events/') and path.endswith('/resolve'):
                return self.store.resolve(path.split('/')[3],body)
            if path.startswith('/api/lanes/'):
                if self.sim and self.sim.queue.pending:
                    raise Problem('Reconnect and flush the queue before changing products',409)
                try:
                    lane_id = int(path.rsplit('/',1)[1])
                except ValueError:
                    raise Problem('Invalid lane') from None
                self.usb_inventory.assert_unbound(lane_id)
                return self.store.configure_lane(lane_id,body)
            if path == '/api/settings':
                return self.store.settings(body)
            if path == '/api/rules':
                return self.store.save_rule(body)
            if path.startswith('/api/rules/') and path.endswith('/toggle'):
                return self.store.toggle_rule(path.split('/')[3], body.get('enabled') if isinstance(body, dict) else None)
            if path.startswith('/api/rules/') and path.endswith('/delete'):
                return self.store.delete_rule(path.split('/')[3])
            if path == '/api/simulate' and self.store.demo:
                if body.get('action') in ('remove', 'add', 'noise'):
                    self.usb_inventory.assert_unbound(body.get('lane_id'))
                return self.sim.action(body)
        raise Problem('Endpoint not found',404)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'Pantry/1.0'
    sys_version = ''

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, format, *args):
        pass

    def reply(self, status, data, content_type='application/json; charset=utf-8'):
        raw = encode(data).encode('utf-8') if not isinstance(data,bytes) else data
        self.send_response(status)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(raw)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' blob: data:; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header('Connection','close')
        self.end_headers()
        self.close_connection = True
        self.wfile.write(raw)

    def authorize(self):
        token = self.server.app.token
        if token and not hmac.compare_digest(self.headers.get('Authorization',''), 'Bearer '+token):
            raise Problem('Enter the rack access token',401)

    def do_GET(self):
        try:
            self.check_host()
            parsed = urlsplit(self.path)
            path = unquote(parsed.path)
            if path == '/api/health':
                return self.reply(200,dict(ok=True))
            if path.startswith('/api/'):
                self.authorize()
                if path == '/api/usb-inventory':
                    return self.reply(200,self.server.app.usb_inventory.snapshot())
                if path == '/api/usb-live':
                    return self.reply(200,self.server.app.usb_live.snapshot())
                if path == '/api/state':
                    day = parse_qs(parsed.query).get('day',[None])[0]
                    with self.server.app.lock:
                        return self.reply(200,self.server.app.state(day))
                if path == '/api/calendar':
                    qs = parse_qs(parsed.query)
                    start = qs.get('start', [None])[0]
                    end = qs.get('end', [None])[0]
                    with self.server.app.lock:
                        return self.reply(200, self.server.app.store.calendar_range(start, end))
                if path == '/api/device-config':
                    state = self.server.app.store.snapshot()
                    return self.reply(200,dict(lanes=[dict(id=l['id'],revision=l['revision'],baseline_g=l['weight_g'],
                        unit_g=l['product']['unit_g']) for l in state['lanes'] if l['product']]))
                if path == '/api/export':
                    with self.server.app.store.connection() as c:
                        export = {table:[dict(r) for r in c.execute('SELECT * FROM '+table)] for table in ('lanes','events','intake','devices','meta')}
                    return self.reply(200,export)
                raise Problem('Endpoint not found',404)
            assets = {'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),
                      '/catalog.js':('catalog.js','text/javascript; charset=utf-8'),
                      '/live_sensor.js':('live_sensor.js','text/javascript; charset=utf-8'),
                      '/ui_state.js':('ui_state.js','text/javascript; charset=utf-8'),
                      '/style.css':('style.css','text/css; charset=utf-8')}
            if path not in assets:
                raise Problem('Not found',404)
            filename,mime = assets[path]
            return self.reply(200,(ROOT/'web'/filename).read_bytes(),mime)
        except Problem as error:
            self.reply(error.status,dict(error=str(error)))
        except (BrokenPipeError,ConnectionResetError):
            pass

    def do_POST(self):
        try:
            self.check_host()
            self.authorize()
            origin = self.headers.get('Origin')
            if origin and (urlsplit(origin).netloc != self.headers.get('Host') or urlsplit(origin).scheme not in ('http','https')):
                raise Problem('Cross-origin requests are not allowed',403)
            if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length',[])) != 1:
                raise Problem('A single Content-Length is required',411)
            try:
                length = int(self.headers['Content-Length'])
            except ValueError:
                raise Problem('Invalid Content-Length') from None
            if not 1 <= length <= MAX_BODY:
                raise Problem('Request exceeds the size limit',413)
            if self.headers.get_content_type() != 'application/json':
                raise Problem('Content-Type must be application/json',415)
            raw = self.rfile.read(length)
            try:
                body = json.loads(raw,parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
            except (ValueError,UnicodeDecodeError):
                raise Problem('Invalid JSON') from None
            if not isinstance(body,dict):
                raise Problem('JSON body must be an object')
            result = self.server.app.post(unquote(urlsplit(self.path).path),body)
            self.reply(200,result)
        except Problem as error:
            self.reply(error.status,dict(error=str(error)))
        except (BrokenPipeError,ConnectionResetError,TimeoutError):
            pass
        except Exception:
            self.reply(500,dict(error='The operation failed; no acknowledgement was issued. Retry or inspect server state.'))


    def check_host(self):
        hosts=self.headers.get_all('Host',[])
        if len(hosts)!=1:
            raise Problem('A single Host header is required',403)
        if not self.server.app.token:
            try:
                target=urlsplit('http://'+hosts[0])
                valid=(target.hostname in ('127.0.0.1','localhost','::1')
                       and (target.port or 80)==self.server.server_port and not target.username
                       and not target.path and not target.query and not target.fragment)
            except ValueError:
                valid=False
            if not valid:
                raise Problem('Tokenless access requires the local server hostname and port',403)


def make_server(host, port, db, demo=True, token='', usb_port=None):
    if host not in ('127.0.0.1','localhost','::1') and len(token)<16:
        raise Problem('LAN binding requires PANTRY_TOKEN with at least 16 characters')
    server = ThreadingHTTPServer((host,port),Handler)
    server.daemon_threads = True
    try:
        server.app = App(db,demo,token,usb_port)
    except Exception:
        server.server_close()
        raise
    return server


def main():
    import signal
    parser = argparse.ArgumentParser(description='Smart Pantry Rack')
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,default=8764)
    parser.add_argument('--mode',choices=['demo','hardware'],default='demo')
    parser.add_argument('--db',type=Path)
    parser.add_argument('--usb-port',help='Read HX711 A/B over USB and optionally link calibrated weight to inventory')
    args = parser.parse_args()
    db = args.db or ROOT/'data'/(args.mode+'.db')
    try:
        server = make_server(args.host,args.port,db,args.mode=='demo',os.getenv('PANTRY_TOKEN',''),args.usb_port)
    except Problem as error:
        parser.error(str(error))
    print('Smart Pantry: http://%s:%s (%s)'%(args.host,args.port,args.mode),flush=True)
    print('Database: '+str(db),flush=True)
    def stop_on_signal(signum, frame):
        raise KeyboardInterrupt
    previous_signals = {}
    notifications_started = False
    try:
        for signum in (signal.SIGTERM, getattr(signal, 'SIGHUP', signal.SIGTERM)):
            if signum not in previous_signals:
                previous_signals[signum] = signal.getsignal(signum)
                signal.signal(signum, stop_on_signal)
        server.app.usb_live.start()
        server.app.usb_inventory.start()
        if server.app.notifications:
            server.app.notifications.start()
            notifications_started = True
        if args.usb_port:
            print('USB live: '+args.usb_port+' | HX711 A + B | A0/GPIO18 DATA, A1/GPIO17 SCK | calibrate in Today',flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.app.usb_inventory.stop()
        if notifications_started:
            server.app.notifications.stop()
        server.app.usb_live.stop()
        server.server_close()
        for signum, handler in previous_signals.items():
            signal.signal(signum, handler)


if __name__ == '__main__':
    main()
