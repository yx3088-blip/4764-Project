import json
from urllib.request import Request, urlopen


def generate_json(key, model, parts, schema, *, opener=urlopen, timeout=35):
    body = dict(contents=[dict(parts=parts)], generationConfig=dict(
        responseMimeType='application/json', responseJsonSchema=schema, temperature=0))
    request = Request(f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
                      data=json.dumps(body).encode('utf-8'),
                      headers={'Content-Type': 'application/json', 'x-goog-api-key': key})
    with opener(request, timeout=timeout) as response:
        result = json.loads(response.read(1000000))
    reply = result['candidates'][0]['content']['parts']
    if not isinstance(reply, list) or any(not isinstance(part, dict) for part in reply):
        raise ValueError('Invalid Gemini response parts')
    return json.loads(''.join(part.get('text', '') for part in reply if not part.get('thought')))
