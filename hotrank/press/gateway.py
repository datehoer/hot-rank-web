"""Press model clients. Never forward an API key on a redirect or log a response body."""
import base64
import json
from http.client import HTTPException
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


_BANANA = frozenset({
    'models/gemini-nano-banana-3',
    'models/gemini-nano-banana-2.1',
    'models/nano-banana-pro-preview',
})

# These models use the ordinary project Chat endpoint, never the Gemini override.
_PROJECT_CHAT = frozenset({'kimi-k3', 'kimi-k3.1-pro', 'deepseek-v4.1-flash:1214', 'glm-5.4'})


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


def _credentials(path, model=None):
    base = os.environ.get('PRESS_BASE_URL', '').rstrip('/')
    key = os.environ.get('PRESS_API_KEY', '').strip()
    if path == '/chat/completions' and model not in _PROJECT_CHAT:
        override = os.environ.get('PRESS_GEMINI_BASE_URL', '').rstrip('/')
        dedicated = os.environ.get('PRESS_GEMINI_API_KEY', '').strip()
        if override and override != base and not dedicated:
            raise ModelError('set PRESS_GEMINI_API_KEY for a separate PRESS_GEMINI_BASE_URL')
        base, key = override or base, dedicated or key
    uri = urlsplit(base)
    loopback = uri.scheme == 'http' and uri.hostname in ('localhost', '127.0.0.1', '::1')
    if not key or not uri.hostname or uri.username is not None or uri.query or uri.fragment or (
            uri.scheme != 'https' and not loopback):
        raise ModelError('set PRESS_API_KEY and a secure PRESS_BASE_URL including /v1')
    return base, key


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ModelError('duplicate chat response field')
    return fields


# Installed only by the scheduled single-issue process, shared by its worker threads.
meter = None


def _post(path, payload):
    if meter is None:
        return _exchange(path, payload, {})
    with meter.request(payload) as event:
        return _exchange(path, payload, event)


def _exchange(path, payload, event):
    try:
        base, key = _credentials(path, payload.get('model'))
        request = Request(base + path, json.dumps(payload, ensure_ascii=False).encode(),
                          headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
        timeout = 300 if path == '/images/generations' or payload.get('model') in _BANANA else 120
        with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
            request_id = response.headers.get('X-Oneapi-Request-Id') or response.headers.get('X-Request-Id', '')
            event['request_id'] = request_id
            if path == '/chat/completions':
                return request_id, json.load(response, object_pairs_hook=_unique_fields)
            return request_id, _read(response)
    except HTTPError as exc:
        event['request_id'] = (exc.headers or {}).get('X-Oneapi-Request-Id', '')
        event['http'] = exc.code
        exc.close()
        raise ModelError(f'HTTP {exc.code}') from None
    except (HTTPException, URLError, OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise ModelError(type(exc).__name__) from None


def _matches(value, schema):
    """Check the subset used by press jobs before caching a structured Chat reply."""
    kind = schema.get('type')
    if 'enum' in schema and value not in schema['enum']:
        return False
    if kind == 'object':
        fields = schema.get('properties', {})
        return (isinstance(value, dict) and value.keys() >= set(schema.get('required', ()))
                and (schema.get('additionalProperties', True) or value.keys() <= fields.keys())
                and all(_matches(value[k], fields[k]) for k in value.keys() & fields.keys()))
    if kind == 'array':
        return isinstance(value, list) and all(_matches(item, schema['items']) for item in value)
    return kind is None or type(value) is {'string': str, 'integer': int, 'boolean': bool}.get(kind)


def _chat(model, messages, schema, max_tokens):
    payload = {
        'model': model, 'stream': False, 'messages': messages,
        'reasoning_effort': 'low', 'max_tokens': max(3600, max_tokens),
        'response_format': {'type': 'json_schema', 'json_schema': {
            'name': 'edition', 'strict': True, 'schema': schema}},
    }
    request_id, result = _post('/chat/completions', payload)
    try:
        choices = result['choices']
        if result.get('error') is not None or not isinstance(choices, list) or len(choices) != 1:
            raise ModelError('invalid chat response')
        choice = choices[0]
        if choice.get('finish_reason') != 'stop':
            raise ModelError('incomplete chat response')
        message = choice['message']
        if message.get('refusal') or message.get('tool_calls') or message.get('role', 'assistant') != 'assistant':
            raise ModelError('unexpected chat message')
        data = json.loads(message['content'], object_pairs_hook=_unique_fields)
        # K3.1 may append an empty transport note even in strict structured mode.
        if (model == 'kimi-k3.1-pro' and isinstance(data, dict) and data.get('_note') == ''
                and '_note' not in schema.get('properties', {})):
            del data['_note']
        if not isinstance(data, dict) or not _matches(data, schema):
            raise ModelError('invalid chat output')
        usage = result.get('usage')
        if usage is None:
            usage = {}
        counts = usage.get('prompt_tokens'), usage.get('completion_tokens')
        if any(n is not None and (type(n) is not int or n < 0) for n in counts):
            raise ModelError('invalid chat usage')
        return {'data': data, 'model': model, 'request_id': request_id,
                'input_tokens': counts[0], 'output_tokens': counts[1]}
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise ModelError('invalid chat response') from None


def _content(prompt, images, chat):
    if not images:
        return prompt
    if not isinstance(images, (list, tuple)) or len(images) > 3:
        raise ModelError('expected up to three proof images')
    parts = [{'type': 'text' if chat else 'input_text', 'text': prompt}]
    prefix = 'data:image/jpeg;base64,'
    for image in images:
        if not isinstance(image, str) or not image.startswith(prefix) or len(image) > 2_000_000:
            raise ModelError('expected a small inline JPEG')
        try:
            raw = base64.b64decode(image[len(prefix):], validate=True)
        except ValueError:
            raise ModelError('invalid proof image encoding') from None
        if not raw.startswith(b'\xff\xd8\xff') or not raw.endswith(b'\xff\xd9'):
            raise ModelError('invalid proof JPEG')
        if chat:
            parts.append({'type': 'image_url', 'image_url': {'url': image}})
        else:
            parts.append({'type': 'input_image', 'image_url': image})
    return parts


def call(*, model, system, prompt, schema, max_tokens, images=()):
    chat = model.startswith('models/gemini-') or model in _PROJECT_CHAT
    messages = [{'role': 'system', 'content': system},
                {'role': 'user', 'content': _content(prompt, images, chat)}]
    if chat:
        if model not in _PROJECT_CHAT and not re.fullmatch(r'models/gemini-[A-Za-z0-9][A-Za-z0-9._-]*', model):
            raise ModelError('invalid Gemini model name')
        return _chat(model, messages, schema, max_tokens)
    payload = {
        'model': model, 'store': False, 'stream': True,
        'input': messages,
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


def _banana(model, prompt):
    """This gateway returns one inline data URI in the assistant's Chat message."""
    request_id, result = _post('/chat/completions', {
        'model': model, 'stream': False, 'modalities': ['image', 'text'],
        'messages': [{'role': 'user', 'content': prompt}],
    })
    try:
        choice, = result['choices']
        message = choice['message']
        if (result.get('error') is not None or choice['finish_reason'] != 'stop'
                or message.get('role', 'assistant') != 'assistant'
                or message.get('refusal') or message.get('tool_calls')):
            raise ModelError('incomplete image response')
        # No link fetching. The URI may be bare or embedded in Markdown.
        match, = re.findall(r'data:image/(?:png|jpe?g);base64,([A-Za-z0-9+/=]+)',
                            message['content'], re.I)
        raw = base64.b64decode(match, validate=True)
        if not (raw.startswith(b'\x89PNG\r\n\x1a\n') or raw.startswith(b'\xff\xd8\xff')):
            raise ModelError('expected a PNG or JPEG')
        return {'model': model, 'data': match, 'request_id': request_id}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ModelError('expected one inline Banana image') from None


def illustrate(*, model, prompt):
    if model in _BANANA:
        return _banana(model, prompt)
    request_id, result = _post('/images/generations', dict(model=model, prompt=prompt,
                                                          size='1024x1024', n=1))
    try:
        return {'model': model, 'data': result['data'][0]['b64_json'], 'request_id': request_id}
    except (TypeError, IndexError, KeyError):
        raise ModelError('image gateway must return base64 data') from None
