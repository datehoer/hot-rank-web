"""Small Responses client. Never forward an API key on a redirect or log a response body."""
import json
from http.client import HTTPException
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class ModelError(RuntimeError):
    """A failed or incomplete request. Retrying could incur an additional charge."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _read(stream):
    if 'text/event-stream' not in stream.headers.get('Content-Type', ''):
        return json.load(stream)
    for line in stream:
        if not line.startswith(b'data:'):
            continue
        data = line[5:].strip()
        if data == b'[DONE]':
            break
        event = json.loads(data)
        if event.get('type') == 'response.completed':
            return event['response']
        if event.get('type') in {'error', 'response.failed', 'response.incomplete'}:
            break
    raise ModelError('missing complete response')


def _post(path, payload):
    base = os.environ.get('PRESS_BASE_URL', '').rstrip('/')
    key = os.environ.get('PRESS_API_KEY', '').strip()
    uri = urlsplit(base)
    loopback = uri.scheme == 'http' and uri.hostname in ('localhost', '127.0.0.1', '::1')
    if not key or not uri.hostname or uri.username or uri.query or uri.fragment or (
            uri.scheme != 'https' and not loopback):
        raise ModelError('set PRESS_API_KEY and a secure PRESS_BASE_URL including /v1')
    request = Request(base + path, json.dumps(payload, ensure_ascii=False).encode(),
                      headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
    try:
        timeout = 300 if path == '/images/generations' else 120
        with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
            request_id = response.headers.get('X-Oneapi-Request-Id', '')
            return request_id, _read(response)
    except HTTPError as exc:
        raise ModelError(f'HTTP {exc.code}') from None
    except (HTTPException, URLError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ModelError(type(exc).__name__) from None


def call(*, model, system, prompt, schema, max_tokens):
    payload = {
        'model': model, 'store': False, 'stream': True,
        'input': [{'role': 'system', 'content': system}, {'role': 'user', 'content': prompt}],
        'reasoning': {'effort': 'low'}, 'max_output_tokens': max_tokens,
        'text': {'format': {'type': 'json_schema', 'strict': True, 'name': 'edition', 'schema': schema}},
    }
    request_id, result = _post('/responses', payload)
    try:
        if result.get('status') != 'completed':
            raise ModelError('incomplete response')
        text = ''.join(entry['text'] for item in result['output'] if item['type'] == 'message'
                       for entry in item['content'] if entry['type'] == 'output_text')
        usage = result.get('usage') or {}
        return {'data': json.loads(text), 'model': model, 'request_id': request_id,
                'input_tokens': usage.get('input_tokens'), 'output_tokens': usage.get('output_tokens')}
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ModelError(type(exc).__name__) from None


def illustrate(*, model, prompt):
    request_id, result = _post('/images/generations', dict(model=model, prompt=prompt,
                                                          size='1024x1024', n=1))
    try:
        return {'model': model, 'data': result['data'][0]['b64_json'], 'request_id': request_id}
    except (TypeError, IndexError, KeyError):
        raise ModelError('image gateway must return base64 data') from None
