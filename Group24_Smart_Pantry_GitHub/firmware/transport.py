import asyncio
import json
import ssl


class Client:
    def __init__(self, base_url, token, allow_http=False, ca_file='ca.der'):
        if any(ord(c)<33 or ord(c)>126 for c in base_url+token):
            raise ValueError('Invalid URL or token characters')
        scheme, sep, address = base_url.rstrip('/').partition('://')
        if not sep or scheme not in ('http','https') or '/' in address or '@' in address:
            raise ValueError('Use a base URL without a path')
        if scheme=='http' and not allow_http:
            raise ValueError('HTTP requires allow_http=true for trusted local development')
        self.host = address.split(':')[0]
        self.port = int(address.split(':')[1]) if ':' in address else (443 if scheme=='https' else 80)
        self.authority,self.token,self.context = address,token,None
        if scheme=='https':
            self.context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            self.context.verify_mode=ssl.CERT_REQUIRED
            with open(ca_file,'rb') as f:
                self.context.load_verify_locations(cadata=f.read())

    async def request(self, path, body=None):
        return await asyncio.wait_for(self._request(path,body),10)

    async def _request(self, path, body):
        if not path.startswith('/api/') or any(ord(c)<33 or ord(c)>126 for c in path):
            raise ValueError('Invalid API path')
        reader,writer=await asyncio.open_connection(self.host,self.port,ssl=self.context)
        try:
            raw=json.dumps(body).encode() if body is not None else b''
            method='POST' if body is not None else 'GET'
            headers='%s %s HTTP/1.1\r\nHost: %s\r\nAuthorization: Bearer %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n' % (method,path,self.authority,self.token,len(raw))
            writer.write(headers.encode()+raw)
            await writer.drain()
            response=b''
            while b'\r\n\r\n' not in response:
                chunk=await reader.read(256)
                if not chunk or len(response)+len(chunk)>8192:
                    raise OSError('Missing or oversized HTTP headers')
                response+=chunk
            head,body_data=response.split(b'\r\n\r\n',1)
            lines=head.decode().split('\r\n')
            status=int(lines[0].split()[1])
            fields={}
            for line in lines[1:]:
                key,value=line.split(':',1)
                fields[key.lower()]=value.strip()
            if 'transfer-encoding' in fields:
                raise OSError('Proxy must preserve Content-Length; chunked responses unsupported')
            length=int(fields.get('content-length','-1'))
            if not 0<=length<=16384:
                raise OSError('Missing or oversized response length')
            while len(body_data)<length:
                chunk=await reader.read(min(1024,length-len(body_data)))
                if not chunk:
                    raise OSError('Truncated response')
                body_data+=chunk
            value=json.loads(body_data[:length])
            if status!=200:
                raise OSError('HTTP %s: %s' % (status,value.get('error','Request failed')))
            return value
        finally:
            writer.close()
            await writer.wait_closed()
