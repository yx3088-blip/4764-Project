import base64
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from pantry.server import make_server
from pantry.vision import LabelReader
from pantry.domain import Problem


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server = make_server('127.0.0.1',0,Path(self.tmp.name)/'demo.db',demo=True,token='testing-secret-24')
        self.thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:%s' % self.server.server_port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def request(self, path, body=None, token=True, headers=None):
        h = {'Content-Type':'application/json'}
        if token:
            h['Authorization'] = 'Bearer testing-secret-24'
        h.update(headers or {})
        req = Request(self.url+path, data=json.dumps(body).encode() if body is not None else None, headers=h)
        try:
            r = urlopen(req,timeout=5)
        except HTTPError as error:
            r = error
        return r.status,json.loads(r.read())

    def test_offline_reconnect_replays_exactly_once(self):
        self.request('/api/simulate',dict(action='offline'))
        self.request('/api/simulate',dict(action='remove',lane_id=1))
        _, s = self.request('/api/state')
        self.assertEqual(s['lanes'][0]['count'],4)
        self.assertEqual(s['simulation']['queued'],1)
        self.request('/api/simulate',dict(action='reconnect'))
        self.request('/api/simulate',dict(action='reconnect'))
        _, s = self.request('/api/state')
        self.assertEqual(s['lanes'][0]['count'],3)
        self.assertEqual(len(s['events']),1)
        self.assertEqual(s['totals']['calories'],0)
        event = s['events'][0]
        self.assertEqual(self.request('/api/events/'+event['id']+'/resolve',dict(action='consume',units=1))[0],200)
        self.assertEqual(self.request('/api/state')[1]['totals']['caffeine_mg'],120)

    def test_auth_origin_and_missing_credentials(self):
        self.assertEqual(self.request('/api/state',token=False)[0],401)
        self.assertEqual(self.request('/api/simulate',dict(action='remove',lane_id=1),headers={'Origin':'https://evil.example'})[0],403)
        self.assertEqual(self.request('/api/labels/extract',dict())[0],503)

    def test_malformed_payload_is_400_and_server_survives(self):
        for body in [[],None,'bad']:
            if body is None:
                body = {'lane_id':4,'action':'remove'}
            self.assertEqual(self.request('/api/simulate',body)[0],400)
        self.assertEqual(self.request('/api/state')[0],200)

    def test_real_mode_cannot_use_demo_api(self):
        self.server.app.store.demo = False
        self.assertEqual(self.request('/api/simulate',dict(action='remove',lane_id=1))[0],404)

    def test_tokenless_server_rejects_untrusted_host(self):
        self.server.app.token=''
        self.assertEqual(self.request('/api/state',token=False,headers={'Host':'attacker.example'})[0],403)
        self.assertEqual(self.request('/api/simulate',dict(action='remove',lane_id=1),token=False,
                                     headers={'Host':'attacker.example','Origin':'http://attacker.example'})[0],403)
        self.assertEqual(self.request('/api/state',token=False)[0],200)

    def test_label_endpoint_returns_reviewable_draft_without_changing_stock(self):
        photo = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+yB+0AAAAASUVORK5CYII='
        draft = dict(name='Test drink', basis='per_serving', servings=2, net_weight_text=None,
                     calories=35, sugar_g=7, caffeine_mg=None, warnings=['Caffeine not printed'])

        def fake_gemini(request, timeout):
            sent = json.loads(request.data)
            self.assertEqual(sent['contents'][0]['parts'][1]['inline_data']['data'], photo)
            return io.BytesIO(json.dumps(dict(candidates=[dict(content=dict(parts=[
                dict(text=json.dumps(draft))]))])).encode())

        self.server.app.vision = LabelReader('fake-key', opener=fake_gemini)
        _, before = self.request('/api/state')
        self.assertTrue(before['label_extraction'])
        status, result = self.request('/api/labels/extract',
                                      dict(mime_type='image/png', image_base64=photo))
        self.assertEqual(status, 200)
        self.assertTrue(result['needs_review'])
        self.assertEqual(result['draft'], dict(name='Test drink', basis='per_serving', servings=2,
                         net_g=None, calories=35, sugar_g=7, caffeine_mg=None))
        self.assertEqual(result['warnings'], draft['warnings'])
        _, after = self.request('/api/state')
        self.assertEqual(after['lanes'], before['lanes'])
        self.assertNotIn('fake-key', json.dumps(after))


class VisionTests(unittest.TestCase):
    def test_extraction_is_draft_and_does_not_invent_missing_caffeine(self):
        responses = []
        def open_mock(request,timeout):
            responses.append(json.loads(request.data))
            draft = dict(name='Tea',basis='per_serving',servings=2,net_weight_text='Net Wt. 200 g',
                         calories=10,sugar_g=1,caffeine_mg=None,warnings=['Caffeine not listed'])
            return io.BytesIO(json.dumps(dict(candidates=[dict(content=dict(parts=[dict(text=json.dumps(draft))]))])).encode())
        result = LabelReader('test-key',opener=open_mock).extract(dict(mime_type='image/png',image_base64=base64.b64encode(b'\x89PNG\r\n\x1a\nexample').decode()))
        self.assertTrue(result['needs_review'])
        self.assertIsNone(result['draft']['caffeine_mg'])
        self.assertEqual(result['draft']['net_g'],200)
        self.assertNotIn('unit_g', result['draft'])
        self.assertIn('responseJsonSchema', responses[0]['generationConfig'])

    def test_net_weight_requires_printed_package_weight(self):
        photo = dict(mime_type='image/png', image_base64=base64.b64encode(b'\x89PNG\r\n\x1a\nexample').decode())
        for text, expected in [(None,None), ('Serving size 1 cup (227 g)',None),
                               ('Net Wt. 8 oz (227 g)',227), ('净含量 1.2 kg',1200),
                               ('Net contents 330 mL',None)]:
            with self.subTest(text=text):
                draft = dict(name=None,basis='per_serving',servings=4,net_weight_text=text,
                             calories=280,sugar_g=6,caffeine_mg=None,warnings=[])
                response = dict(candidates=[dict(content=dict(parts=[dict(text=json.dumps(draft))]))])
                reader = LabelReader('test-key',opener=lambda *args, **kwargs: io.BytesIO(json.dumps(response).encode()))
                self.assertEqual(reader.extract(photo)['draft']['net_g'],expected)

    def test_bad_model_json_and_wrong_image_are_rejected(self):
        reader = LabelReader('key',opener=lambda *a,**k:io.BytesIO(b'{"candidates":[]}'))
        with self.assertRaises(Problem):
            reader.extract(dict(mime_type='image/png',image_base64='not base64'))
        with self.assertRaises(Problem):
            reader.extract(dict(mime_type='image/png',image_base64=base64.b64encode(b'\x89PNG\r\n\x1a\nexample').decode()))
