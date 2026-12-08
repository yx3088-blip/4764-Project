import hashlib
import json
import logging
import os
import re
import sqlite3
from threading import Event, Thread
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .domain import Problem, encode


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_ntfy_target(server, topic=''):
    s = (server or '').strip()
    t = (topic or '').strip()
    if not s:
        s = 'https://ntfy.sh'
    elif '://' not in s:
        s = 'https://' + s
    try:
        parts = urlsplit(s)
        path_seg = parts.path.strip('/')
        if parts.scheme in ('http', 'https') and parts.netloc and path_seg and '/' not in path_seg:
            if re.fullmatch(r'[A-Za-z0-9_-]{1,64}', path_seg):
                if not t or t == path_seg:
                    return f'{parts.scheme}://{parts.netloc}', path_seg
    except ValueError:
        pass
    return s.rstrip('/'), t


class Ntfy:
    def __init__(self, server, topic, token=''):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', topic):
            raise Problem('NTFY_TOPIC must use 1–64 letters, digits, hyphens or underscores', 503)
        try:
            url = urlsplit(server)
            valid_scheme = url.scheme == 'https' or (
                url.scheme == 'http' and url.hostname in ('127.0.0.1', 'localhost', '::1'))
            valid = (valid_scheme and url.hostname and url.username is None and not url.query
                     and not url.fragment and (url.port is None or url.port > 0))
        except ValueError:
            valid = False
        if not valid:
            raise Problem('NTFY_SERVER must be an HTTPS URL without credentials or a query', 503)
        if token and not re.fullmatch(r'[!-~]+', token):
            raise Problem('Invalid NTFY_TOKEN setting', 503)
        self.url = server.rstrip('/') + '/'
        self.topic = topic
        self.token = token
        self.target = hashlib.sha256(encode([self.url, self.topic]).encode()).hexdigest()
        self.opener = build_opener(NoRedirect())

    @classmethod
    def from_env(cls):
        topic = os.getenv('NTFY_TOPIC', '').strip()
        if topic:
            return cls(os.getenv('NTFY_SERVER', 'https://ntfy.sh').strip(), topic,
                       os.getenv('NTFY_TOKEN', '').strip())
        return None

    def publish(self, title, message):
        headers = {'Content-Type': 'application/json'}
        if self.token:
            headers['Authorization'] = 'Bearer ' + self.token
        body = encode(dict(topic=self.topic, title=title, message=message)).encode('utf-8')
        request = Request(self.url, data=body, headers=headers, method='POST')
        try:
            with self.opener.open(request, timeout=5):
                pass
        except HTTPError as error:
            error.close()
            raise Problem(f'ntfy returned HTTP {error.code}. Check the server, topic and access token.', 502) from None
        except (URLError, OSError, ValueError):
            raise Problem('Could not reach ntfy. Check the server and network connection.', 502) from None


class NotificationWorker:
    def __init__(self, store, sender, advisor):
        self.store = store
        self.sender = sender
        self.advisor = advisor
        self.stopped = Event()
        self.thread = Thread(target=self.run, name='ntfy-outbox', daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stopped.set()
        self.thread.join(timeout=18)

    def run(self):
        while not self.stopped.is_set():
            try:
                job = self.store.next_notification()
                if job is None:
                    self.stopped.wait(1)
                    continue
                message = job['message']
                if job['context']:
                    explanation = self.advisor.explain(json.loads(job['context']))
                    if explanation:
                        message += '\n' + explanation
                    self.store.save_intake_notification(job['event_id'], message)
                try:
                    self.sender.publish(job['title'], message)
                except Problem:
                    self.store.finish_notification(job, delivered=False)
                else:
                    self.store.finish_notification(job, delivered=True)
            except sqlite3.Error:
                logging.exception('Could not access the ntfy outbox')
                self.stopped.wait(5)
