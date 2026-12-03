import asyncio
import tempfile
import threading
import unittest
from pathlib import Path

from firmware.transport import Client
from pantry.server import make_server


class TransportTests(unittest.TestCase):
    def test_firmware_http_client_roundtrip_and_error(self):
        with tempfile.TemporaryDirectory() as folder:
            server=make_server('127.0.0.1',0,Path(folder)/'demo.db',True,'test-token-123456')
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                url='http://127.0.0.1:'+str(server.server_port)
                client=Client(url,'test-token-123456',allow_http=True)
                result=asyncio.run(client.request('/api/device-config'))
                self.assertEqual(len(result['lanes']),3)
                with self.assertRaises(OSError):
                    asyncio.run(Client(url,'wrong',allow_http=True).request('/api/device-config'))
                with self.assertRaises(ValueError):
                    Client(url,'token')
            finally:
                server.shutdown();server.server_close();thread.join()

    def test_transport_rejects_header_injection(self):
        for url,token in [('http://localhost\r\nx: 1','token'),('http://localhost','bad\r\nvalue')]:
            with self.assertRaises(ValueError):
                Client(url,token,allow_http=True)
