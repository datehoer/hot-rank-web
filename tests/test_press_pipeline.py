"""Run without API credentials or network access."""
import base64
import io
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from hotrank.press import copydesk, gateway
from hotrank.press.__main__ import cache_only, history
from hotrank.press.pipeline import Incomplete, produce
from hotrank.press.records import read, write


def story(i):
    return dict(source='techcrunch', hot_label=f'AI model on product line {i}',
                hot_url=f'https://example.org/news/{i}', article_date='2026-12-14',
                content=f'第{i}家公司报告。\n' + '材料充足，说明具体设备和地点。' * 15)


def answer(**job):
    data = {'ids': [3, 2, 1]} if 'ids' in job['schema']['properties'] else {
        'title': '样稿的标题', 'paragraphs': [{'text': '一段有来源的文字。' * 16, 'refs': [1, 2]}]}
    return dict(data=data, model=job['model'], input_tokens=20, output_tokens=10)


def render(proof, output):
    size = len(read(proof)['articles'])
    output.write_bytes(b'proof')
    stats = dict(body_pages=10 * size)
    write(output.with_name('summary.json'), stats)
    return stats


class PipelineTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.rows = [story(i) for i in (1, 2, 3)]
        self.kw = dict(cutoff=datetime.fromisoformat('2026-12-14T08:00:00-08:00'),
                       number='003', slot='morning', count=2, reserves=1, renderer=render)

    def run_issue(self, **kw):
        return produce(self.rows, self.folder, **(self.kw | kw))

    def test_offline_default_snapshot_and_selection_only(self):
        rules = self.run_issue()
        self.assertEqual(rules['selected'], [1, 2])
        self.assertFalse((self.folder / 'responses').exists())
        client = Mock(side_effect=answer)
        plan = self.run_issue(client=client, select_only=True)
        self.assertEqual(plan['selected'], [3, 2])
        self.assertEqual(client.call_count, 1)
        self.assertFalse((self.folder / 'edition.pdf').exists())
        with self.assertRaisesRegex(ValueError, 'snapshot'):
            self.run_issue(client=client, number='004')
        self.assertEqual(client.call_count, 1)

    def test_replay_and_history(self):
        client = Mock(side_effect=answer)
        live = self.run_issue(client=client)
        self.assertEqual(client.call_count, 3)
        self.assertEqual(live['status'], 'verified')
        self.assertEqual(live, self.run_issue(client=cache_only))
        urls = history(self.folder / 'issue.json')
        self.assertEqual(urls, [self.rows[2]['hot_url'], self.rows[1]['hot_url']])
        with self.assertRaisesRegex(Incomplete, 'no saved'):
            self.run_issue(client=cache_only, brief='another-model')

    def test_time_review_reports_only_included_stories(self):
        for row in self.rows:
            row.update(article_published_at='2026-12-14T14:30:00Z', feed_published_at='2026-12-14T11:30:00Z',
                       fetched_at='2026-12-14T12:00:00Z')
        report = self.run_issue(client=answer)
        self.assertEqual(report['timing']['publication_after_fetch'], 3)
        review = report['quality']['time_review']
        self.assertEqual([item['id'] for item in review], report['included'])
        self.assertEqual(len(review), 2)
        self.assertEqual(review[0]['article_feed_delta_seconds'], 10800)
        self.assertIn('publication_after_fetch', review[0]['time_flags'])

    def test_chooser_failure_falls_back(self):
        for failure in (gateway.ModelError('timeout'), {'model': 'x', 'data': {'ids': [False, 0, 999]}}):
            plan = self.run_issue(client=Mock(side_effect=[failure]), select_only=True)
            self.assertIn('selection', plan['failures'])
            self.assertEqual(plan['rules'], plan['selected'])

    def test_insufficient_pages_try_reserve_or_keep_last_good(self):
        old = self.folder / 'edition.pdf'
        old.write_bytes(b'old')
        with self.assertRaises(Incomplete):
            self.run_issue(count=1, reserves=0, client=answer)
        self.assertEqual(old.read_bytes(), b'old')
        self.assertEqual(read(self.folder / 'report.json')['status'], 'short')
        result = self.run_issue(count=1, client=answer)
        self.assertEqual(result['included'], ['3', '2'])
        self.assertEqual(result['reserves_tried'], 1)

    def test_invalid_evidence_backfill_and_no_automatic_retry(self):
        def invalid(**job):
            response = answer(**job)
            if self.rows[2]['hot_url'] in job['prompt'] and 'paragraphs' in response['data']:
                response['data']['paragraphs'][0]['refs'] = [True]
            return response
        result = self.run_issue(client=invalid)
        self.assertEqual(result['included'], ['2', '1'])
        self.assertIn('3', result['failures'])
        self.assertEqual(result, self.run_issue(client=cache_only))

    def test_editorial_packet_and_corrections(self):
        self.run_issue()
        fingerprint = read(self.folder / 'snapshot.json')['candidates']
        edit = dict(candidates=fingerprint, order=[1, 2], also={'1': [3]},
                    sections={'1': '经济'}, replace={'1': {'title': '调整后的标题',
                    'paragraphs': [{'text': '两个来源交叉比对。' * 16, 'refs': [1, 3]}]}})
        result = self.run_issue(client=answer, edit=edit, draft_only=True)
        self.assertEqual(result['status'], 'draft')
        story = read(self.folder / 'draft.json')['articles'][0]
        self.assertEqual(story['packet'], [1, 3])
        self.assertEqual(story['section'], '经济')
        self.assertEqual(story['title'], '调整后的标题')
        self.assertEqual(len(story['sources']), 2)
        self.assertEqual(result['quality']['single_source'], 1)
        with self.assertRaisesRegex(ValueError, 'fingerprint'):
            self.run_issue(edit=edit | {'candidates': 'other'})
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            self.run_issue(edit=edit | {'order': [1, 2, 3]})

    def test_chart_counts_include_rejections_and_both_row_results(self):
        def data(**job):
            response = answer(**job)
            response['data']['chart'] = dict(
                title='数量对照', kind='bar', unit='家',
                rows=[dict(label='甲', value='1', ref=1), dict(label='乙', value='4', ref=1)])
            return response
        result = self.run_issue(count=1, client=data, recommend=False, draft_only=True)
        self.assertEqual(result['quality']['charts'], dict(
            proposed=1, initial_passed=0, included=0, rows=0,
            initial_status=dict(unit_or_value=1), final_status=dict(unit_or_value=1)))
        audit = read(self.folder / 'checks.json')['1']
        self.assertEqual([row['status'] for row in audit['chart_final']['rows']], ['ok', 'unit_or_value'])

    def test_one_automatic_revision_and_replay(self):
        def revise(**job):
            result = answer(**job)
            self.assertIn('2026-12-14T08:00:00-08:00', job['system'])
            if '以下是待校样数据' in job['prompt']:
                text = '据早先公告，这款眼镜原定12月10日上市。'
            else:
                text = '这款眼镜将于12月10日上市。'
            result['data']['paragraphs'][0]['text'] = text + '该公司在资料中介绍了产品配置。' * 8
            if 'changes' in job['schema']['properties']:
                result['data'] = dict(changes=[dict(position=1, **result['data']['paragraphs'][0])])
            return result
        client = Mock(side_effect=revise)
        report = self.run_issue(count=1, client=client, recommend=False, draft_only=True)
        self.assertEqual(client.call_count, 2)
        self.assertEqual(report['checks']['actions'], {'revised': 1})
        self.assertEqual(sum(r['requests'] for r in report['usage'].values()), 2)
        self.assertEqual(report, self.run_issue(count=1, client=cache_only, recommend=False, draft_only=True))
        self.assertIn('原定', read(self.folder / 'draft.json')['articles'][0]['paragraphs'][0])

    def test_unresolved_conflict_swaps_once_then_uses_reserve(self):
        def unresolved(**job):
            response = answer(**job)
            if self.rows[0]['hot_url'] in job['prompt']:
                response['data']['title'] = '新服务将于12月10日启动'
            return response
        client = Mock(side_effect=unresolved)
        report = self.run_issue(client=client, recommend=False)
        self.assertFalse(report['has_editorial_input'])
        self.assertEqual(report['included'], ['2', '3'])
        self.assertEqual(report['reserves_tried'], 1)
        self.assertEqual(client.call_count, 4)
        self.assertEqual(report['checks']['actions']['rejected'], 1)
        self.assertEqual(report['checks']['remaining'], {})

    def test_date_leads_reviewed_in_print_order(self):
        def dated(**job):
            a = answer(**job)
            if '以下是待校样数据' not in job['prompt']:
                a['data']['paragraphs'][0]['text'] = '12月11日，' + a['data']['paragraphs'][0]['text']
            else:
                a['data'] = dict(changes=[dict(position=1, **a['data']['paragraphs'][0])])
            return a
        report = self.run_issue(client=dated, recommend=False)
        self.assertEqual(report['checks']['actions'], {'original': 1, 'revised': 1})
        self.assertEqual(read(self.folder / 'checks.json')['2']['initial'][0]['label'], '导语重复')

    def test_style_warning_does_not_lose_valid_draft_on_timeout(self):
        def provisional(**job):
            if '以下是待校样数据' in job['prompt']:
                raise gateway.ModelError('timeout')
            a = answer(**job)
            a['data']['paragraphs'][0]['text'] += '值得注意的是，这里还有一份通知。'
            return a
        report = self.run_issue(client=provisional, recommend=False)
        self.assertEqual(report['checks']['actions'], {'kept_original': 2})
        self.assertEqual(report['checks']['remaining'], {'套话': 2})
        self.assertEqual(report['reserves_tried'], 0)

    def test_art_errors_and_cache(self):
        client = Mock(return_value={'model': 'illustrator', 'data': base64.b64encode(
            b'\x89PNG\r\n\x1a\n').decode()})
        opts = dict(client=answer, illustrator=client, image_model='illustrator', draft_only=True)
        self.run_issue(**opts)
        draft = read(self.folder / 'draft.json')
        self.assertTrue((self.folder / draft['cover']).is_file())
        self.assertIn('image', draft['articles'][1])
        self.run_issue(**(opts | dict(client=cache_only, illustrator=cache_only)))
        result = self.run_issue(**(opts | dict(image_model='disabled',
                                illustrator=Mock(side_effect=gateway.ModelError('timeout')))))
        self.assertIn('art-3', result['failures'])
        self.assertNotIn('cover', read(self.folder / 'draft.json'))
        with self.assertRaises(ValueError):
            self.run_issue(illustrator=client, image_model='live')

    def test_art_does_not_follow_urls(self):
        with patch.object(gateway, '_post', return_value=('fake', {'data': [{'url': 'https://example.org'}]})):
            with self.assertRaisesRegex(gateway.ModelError, 'base64'):
                gateway.illustrate(model='demo', prompt='paper')

    def test_render_error_keeps_last_pdf(self):
        path = self.folder / 'edition.pdf'
        path.write_bytes(b'old')
        with self.assertRaises(RuntimeError):
            self.run_issue(client=answer, renderer=Mock(side_effect=RuntimeError('overflow')))
        self.assertEqual(path.read_bytes(), b'old')
        self.assertEqual(read(self.folder / 'report.json')['status'], 'layout_failed')

    def test_abstract_routing_and_source_integrity(self):
        row = story(1) | dict(id=1, section='论文', category='tech', article_kind='abstract')
        job = copydesk.writing([row], True, 'writer', 'short')
        self.assertEqual(job['model'], 'short')
        data = answer(**job)['data']
        data['sources'] = [{'url': 'http://made.up'}]
        self.assertEqual(copydesk.checked_story([row], data)['sources'][0]['url'], row['hot_url'])
        for bad in ([], [9], [False], [0], [1.0]):
            data['paragraphs'][0]['refs'] = bad
            with self.assertRaises(ValueError):
                copydesk.checked_story([row], data)


class GatewayTest(TestCase):
    def test_stream_requires_completed_response(self):
        for data in (b'data: [DONE]\n', b'data: {"type":"response.incomplete"}\n'):
            stream = io.BytesIO(data)
            stream.headers = {'Content-Type': 'text/event-stream'}
            with self.assertRaises(gateway.ModelError):
                gateway._read(stream)

    def test_live_protocol_with_in_memory_stream(self):
        event = {'type': 'response.completed', 'response': {'status': 'completed',
                 'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': '{"ids":[3]}'}]}],
                 'usage': {'input_tokens': 12, 'output_tokens': 9}}}
        stream = io.BytesIO(b'event: response.completed\ndata: ' + json.dumps(event).encode() + b'\n\n')
        stream.headers = {'Content-Type': 'text/event-stream', 'X-Oneapi-Request-Id': 'abc'}
        with patch.dict('os.environ', PRESS_BASE_URL='https://api.example.org/v1', PRESS_API_KEY='test'), \
                patch.object(gateway, 'build_opener') as opener:
            opener.return_value.open.return_value = stream
            result = gateway.call(**copydesk.selection([], 1, 'cheap'))
            self.assertEqual(result['request_id'], 'abc')
            self.assertEqual(result['data'], {'ids': [3]})
            self.assertEqual(result['input_tokens'], 12)
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, 'https://api.example.org/v1/responses')

    def test_no_cleartext_credentials(self):
        with patch.dict('os.environ', PRESS_BASE_URL='http://example.org/v1', PRESS_API_KEY='test'):
            with self.assertRaises(gateway.ModelError):
                gateway.call(**copydesk.selection([], 1, 'cheap'))
