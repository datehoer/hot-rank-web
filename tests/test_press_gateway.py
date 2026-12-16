import base64
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from hotrank.press import gateway, records


ENV = dict(PRESS_BASE_URL='https://main.example/v1/', PRESS_API_KEY='main-secret')
GEMINI = dict(PRESS_GEMINI_BASE_URL='https://gemini.example/v1/', PRESS_GEMINI_API_KEY='chat-secret')
JOB = dict(model='models/gemini-3-flash-preview', max_tokens=550, system='系统', prompt='稿件',
           schema=dict(type='object', required=['ids'], additionalProperties=False,
                       properties={'ids': dict(type='array', items={'type': 'integer'})}))


def reply(content='{"ids":[4]}', **extra):
    choice = dict(finish_reason='stop', message=dict(role='assistant', content=content))
    return dict(choices=[choice], usage=dict(prompt_tokens=21, completion_tokens=17, total_tokens=38),
                **extra)


def stream(body, headers=None):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    response = io.BytesIO(raw)
    response.headers = headers or {}
    return response


class PressGatewayTest(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.opener = self.enterContext(patch.object(gateway, 'build_opener'))
        self.open = self.opener.return_value.open

    def test_gemini_request_and_cached_usage(self):
        self.open.return_value = stream(reply(), {'X-Oneapi-Request-Id': 'bill-id', 'X-Request-Id': 'other'})
        with TemporaryDirectory() as temp:
            answer = records.checkpoint(Path(temp), JOB, gateway.call)
            self.assertEqual(answer, dict(data={'ids': [4]}, model=JOB['model'], request_id='bill-id',
                                          input_tokens=21, output_tokens=17))
            self.assertEqual(records.checkpoint(Path(temp), JOB, gateway.call), answer)
        self.open.assert_called_once()
        request = self.open.call_args.args[0]
        self.assertEqual(request.full_url, 'https://main.example/v1/chat/completions')
        self.assertEqual(request.get_header('Authorization'), 'Bearer main-secret')
        self.assertIsNone(self.opener.call_args.args[0].redirect_request())
        self.assertEqual(json.loads(request.data), {
            'model': JOB['model'], 'stream': False, 'reasoning_effort': 'low', 'max_tokens': 3600,
            'messages': [{'role': 'system', 'content': '系统'}, {'role': 'user', 'content': '稿件'}],
            'response_format': {'type': 'json_schema', 'json_schema': {
                'name': 'edition', 'strict': True, 'schema': JOB['schema']}},
        })

    def test_dedicated_key_with_shared_or_dedicated_url(self):
        for base, env in [('main', dict(PRESS_GEMINI_API_KEY='chat-secret')), ('gemini', GEMINI)]:
            with self.subTest(base=base), patch.dict(os.environ, env):
                result = reply()
                del result['usage']
                self.open.return_value = stream(result, {'X-Request-Id': 'trace'})
                answer = gateway.call(**(JOB | dict(max_tokens=7600)))
                request = self.open.call_args.args[0]
                self.assertEqual(request.full_url, f'https://{base}.example/v1/chat/completions')
                self.assertEqual(request.get_header('Authorization'), 'Bearer chat-secret')
                self.assertEqual(json.loads(request.data)['max_tokens'], 7600)
                self.assertIsNone(answer['input_tokens'])
                self.assertIsNone(answer['output_tokens'])
                self.assertEqual(answer['request_id'], 'trace')

    def test_project_chat_models_ignore_gemini_credentials(self):
        for model in ('kimi-k3', 'kimi-k3.1-pro', 'glm-5.4', 'deepseek-v4.1-flash:1214'):
            with self.subTest(model=model), patch.dict(os.environ, GEMINI):
                self.open.return_value = stream(reply())
                result = gateway.call(**dict(JOB, model=model))
                request = self.open.call_args.args[0]
                self.assertEqual(result['model'], model)
                self.assertEqual(request.full_url, 'https://main.example/v1/chat/completions')
                self.assertEqual(request.get_header('Authorization'), 'Bearer main-secret')
                self.assertEqual(json.loads(request.data)['model'], model)

    def test_only_empty_kimi_note_is_ignored(self):
        self.open.return_value = stream(reply('{"ids":[4],"_note":""}'))
        job = dict(JOB, model='kimi-k3.1-pro')
        self.assertEqual(gateway.call(**job)['data'], {'ids': [4]})
        for extra in ('"_note":"extra"', '"note":""', '"other":true'):
            self.open.return_value = stream(reply('{"ids":[4],' + extra + '}'))
            with self.assertRaises(gateway.ModelError):
                gateway.call(**job)

    def test_reject_unsafe_or_unpaired_url_before_opening(self):
        for env in [dict(PRESS_GEMINI_BASE_URL=GEMINI['PRESS_GEMINI_BASE_URL']),
                    *(dict(GEMINI, PRESS_GEMINI_BASE_URL=url) for url in
                      ('http://remote.example/v1', 'https://user:secret@remote.example/v1',
                       'https://remote.example/v1?key=secret', 'https://remote.example/#secret',
                       'https://[secret'))]:
            with self.subTest(env=env), patch.dict(os.environ, env), self.assertRaises(gateway.ModelError) as error:
                gateway.call(**JOB)
            self.assertNotIn('secret', str(error.exception))
        self.open.assert_not_called()

    def test_only_stop_can_be_cached(self):
        for finish in ('length', 'content_filter', 'tool_calls', 'unexpected-secret', None, ''):
            result = reply()
            choice = result['choices'][0]
            if finish is None:
                del choice['finish_reason']
            else:
                choice['finish_reason'] = finish
            with self.subTest(finish=finish), TemporaryDirectory() as temp:
                self.open.return_value = stream(result)
                with self.assertRaises(gateway.ModelError) as error:
                    records.checkpoint(Path(temp), JOB, gateway.call)
                self.assertNotIn('secret', str(error.exception))
                self.assertFalse(list(Path(temp).rglob('*.json')))

    def test_invalid_gemini_name_never_routed_to_another_endpoint(self):
        for model in ('models/gemini-', 'models/gemini-3/other', 'models/gemini-3 '):
            with self.subTest(model=model), self.assertRaises(gateway.ModelError):
                gateway.call(**(JOB | dict(model=model)))
        self.open.assert_not_called()

    def test_malformed_responses_are_private_and_never_retried(self):
        for body in (b'bad secret', {}, None, {'choices': []}, reply(error={'message': 'secret'}),
                     {'choices': [dict(finish_reason='stop', message=dict(refusal='secret', content='{"ids":[]}'))]},
                     reply(None), reply('secret'), reply('[]'), reply('{}'), reply('{"ids":[true]}'),
                     reply('{"ids":[1],"ids":[2]}'), reply() | dict(usage=[]),
                     reply('{"ids":[],"extra":"secret"}'), reply() | dict(usage={'prompt_tokens': 'secret'})):
            self.open.reset_mock()
            self.open.return_value = stream(body)
            with self.subTest(body=body), self.assertRaises(gateway.ModelError) as error:
                gateway.call(**JOB)
            self.assertNotIn('secret', str(error.exception))
            self.open.assert_called_once()

    def test_network_failure_does_not_expose_credentials_or_content(self):
        for exc in (HTTPError('https://example.org/secret', 403, 'secret', {}, None), URLError('secret')):
            self.open.reset_mock()
            self.open.side_effect = exc
            with self.assertRaises(gateway.ModelError) as error:
                gateway.call(**JOB)
            self.assertNotIn('secret', str(error.exception))
            self.open.assert_called_once()

    def test_gpt_still_uses_streaming_responses_and_main_key(self):
        result = dict(status='completed', output=[dict(type='message', content=[
            dict(type='output_text', text='{"ids":[4]}')])], usage=dict(input_tokens=7, output_tokens=5))
        event = dict(type='response.completed', response=result)
        with patch.dict(os.environ, GEMINI):
            self.open.return_value = stream(b'data: ' + json.dumps(event).encode() + b'\n',
                                            {'Content-Type': 'text/event-stream'})
            answer = gateway.call(**(JOB | dict(model='gpt-6-luna')))
        self.assertEqual((answer['input_tokens'], answer['output_tokens']), (7, 5))
        request = self.open.call_args.args[0]
        self.assertEqual(request.full_url, 'https://main.example/v1/responses')
        self.assertEqual(request.get_header('Authorization'), 'Bearer main-secret')
        payload = json.loads(request.data)
        self.assertIs(payload['stream'], True)
        self.assertEqual(payload['max_output_tokens'], 550)
        self.assertEqual(payload['reasoning'], {'effort': 'low'})
        self.assertEqual(payload['text']['format']['schema'], JOB['schema'])


class ProofImageTest(TestCase):
    def test_uses_each_protocols_inline_image_format(self):
        jpeg = 'data:image/jpeg;base64,/9j/2Q=='
        for model, key, text_type, part, result in (
            (JOB['model'], 'messages', 'text', {'type': 'image_url', 'image_url': {'url': jpeg}}, reply()),
            ('gpt', 'input', 'input_text', {'type': 'input_image', 'image_url': jpeg},
             dict(status='completed', output=[dict(type='message', content=[
                 dict(type='output_text', text='{"ids":[4]}')])])),
        ):
            with self.subTest(model=model), patch.object(gateway, '_post', return_value=('id', result)) as post:
                answer = gateway.call(**(JOB | dict(model=model, images=[jpeg] * 3)))
                self.assertEqual(answer['data'], {'ids': [4]})
                self.assertEqual(post.call_args.args[1][key][1]['content'],
                                 [{'type': text_type, 'text': JOB['prompt']}, part, part, part])

    def test_never_forwards_remote_or_malformed_images(self):
        with patch.object(gateway, '_post') as post:
            for image in ('https://example.org/image.jpeg', 'data:image/jpeg;base64,?',
                          'data:image/jpeg;base64,QUJD', 'file:///cover.jpeg'):
                with self.subTest(image=image), self.assertRaises(gateway.ModelError):
                    gateway.call(**JOB, images=[image])
            post.assert_not_called()


class BananaImageTest(TestCase):
    def test_all_restored_models_use_one_multimodal_chat_with_gemini_credentials(self):
        payload = base64.b64encode(b'\xff\xd8\xfftest\xff\xd9').decode()
        for model in ('models/gemini-nano-banana-2.1', 'models/gemini-nano-banana-3',
                      'models/nano-banana-pro-preview'):
            with self.subTest(model=model), patch.dict(os.environ, ENV | GEMINI, clear=True), \
                    patch.object(gateway, 'build_opener') as opener:
                post = opener.return_value.open
                post.return_value = stream(reply(f'![illustration](data:image/jpeg;base64,{payload})'),
                                           {'X-Oneapi-Request-Id': 'image-id'})
                answer = gateway.illustrate(model=model, prompt='石雕')
                self.assertEqual(answer, dict(model=model, request_id='image-id', data=payload))
                post.assert_called_once()
                request = post.call_args.args[0]
                self.assertEqual(request.full_url, 'https://gemini.example/v1/chat/completions')
                self.assertEqual(request.get_header('Authorization'), 'Bearer chat-secret')
                self.assertEqual(json.loads(request.data), dict(model=model, stream=False,
                    modalities=['image', 'text'], messages=[dict(role='user', content='石雕')]))
                self.assertEqual(post.call_args.kwargs['timeout'], 300)

    def test_no_link_fetch_or_retry_for_failed_or_ambiguous_chat_images(self):
        uri = 'data:image/png;base64,iVBORw0KGgo='
        partial = reply(uri)
        partial['choices'][0]['finish_reason'] = 'length'
        for value in (reply('https://example.org/secret'), reply('data:image/png;base64,c2VjcmV0'),
                      reply(uri + ' ' + uri), reply(None), reply('data:image/jpeg;base64,xxx'),
                      reply(uri, error={'message': 'secret'}), partial, {'choices': []}):
            with self.subTest(value=value), patch.object(gateway, '_post', return_value=('id', value)) as post:
                with self.assertRaises(gateway.ModelError) as error:
                    gateway.illustrate(model='models/nano-banana-pro-preview', prompt='stone')
                self.assertNotIn('secret', str(error.exception))
                post.assert_called_once()

    def test_text_routes_and_existing_image_endpoint_are_not_crossed(self):
        with patch.object(gateway, '_post', return_value=('id', {'data': [{'b64_json': 'img'}]})) as post:
            result = gateway.illustrate(model='gpt-image-2', prompt='stone')
            self.assertEqual(result['data'], 'img')
            post.assert_called_once_with('/images/generations', dict(model='gpt-image-2', prompt='stone',
                                                                     size='1024x1024', n=1))
