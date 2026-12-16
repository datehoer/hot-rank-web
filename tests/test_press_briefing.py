import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from hotrank.press import briefing, gateway, records


SENTENCE = '市交通局宣布，市中心公交专线将在下月增加12辆电动客车，优先安排在早晚高峰时段运行，方便市民通勤。'


def article(i):
    return dict(id=str(i), title=f'公交专线增车计划 {i}', section='城市生活' if i % 2 else '交通',
                paragraphs=['市中心多条道路即将施工。', SENTENCE, '较长的正文。' * 130, '不可发送的尾段。'],
                sources=[{'name': '本地报纸', 'url': f'https://example.org/news({i})?v=1&lang=zh'}])


def response(**job):
    batch = json.loads(job['prompt'].splitlines()[-1])
    items = [dict(id=story['id'], paragraph=2, sentence=SENTENCE) for story in batch]
    return dict(model=job['model'], data=dict(items=items), input_tokens=290, output_tokens=90)


class BriefingTest(TestCase):
    def test_spaces_before_units_do_not_make_wan_disappear(self):
        self.assertEqual(briefing._numbers('5,000 万部，约占 5 %'), briefing._numbers('5,000万部，约占5%'))
        self.assertNotEqual(briefing._numbers('5000 万部'), briefing._numbers('5000部'))
        self.assertNotEqual(briefing._numbers('5 6'), briefing._numbers('56'))

    def setUp(self):
        self.run_dir = Path(self.enterContext(TemporaryDirectory()))
        self.folder = self.run_dir / 'briefing'
        self.issue = dict(number='007', date='2026-12-16', slot='evening', articles=[article(1)])
        self.save_issue()

    def save_issue(self):
        records.write(self.run_dir / 'issue.json', self.issue)
        records.write(self.run_dir / 'report.json',
                      dict(status='verified', included=[a['id'] for a in self.issue['articles']]))

    def generate(self, client=None, model='test'):
        return briefing.generate(self.run_dir, model=model, client=client)

    def test_reader_digest_uses_only_approved_body_and_replays_byte_for_byte(self):
        self.issue['articles'] = [article(i) for i in range(1, 10)]
        self.issue['articles'][0]['sources'].append(dict(name='交通局', url='https://bus.example.com/info'))
        self.save_issue()
        records.write(self.run_dir / 'draft.json', {'content': '草稿专有内容'})
        originals = {p: p.read_bytes() for p in self.run_dir.iterdir()}
        client = Mock(side_effect=response)
        digest = self.generate(client)
        self.assertEqual(client.call_count, 2)
        self.assertEqual(digest, records.read(self.folder / 'digest.json'))
        self.assertEqual([i['id'] for i in digest['items']], [str(i) for i in range(1, 10)])
        for call in client.call_args_list:
            prompt = call.kwargs['prompt']
            for hidden in ('不可发送的尾段', '草稿专有内容', 'https://example.org'):
                self.assertNotIn(hidden, prompt)
            for story in json.loads(prompt.splitlines()[-1]):
                self.assertLessEqual(sum(len(p['text']) for p in story['paragraphs']), 600)
        markdown = (self.folder / 'index.md').read_text()
        for text in ('早晚高峰', '007', '2026-12-16', '晚刊', '第 2 段', '公交专线增车计划 1',
                     '[交通局](<https://bus.example.com/info>)', '[本地报纸](<https://example.org/news(1)?v=1&lang=zh>)'):
            self.assertIn(text, markdown)
        self.assertEqual(markdown.count('## 城市生活'), 1)
        self.assertEqual(markdown.count('## 交通'), 1)
        self.assertEqual(markdown.count(SENTENCE), 9)
        outputs = {p: p.read_bytes() for p in self.folder.glob('*.*')}
        for path in outputs:
            path.unlink()
        self.assertEqual(self.generate(), digest)
        for path, data in (originals | outputs).items():
            self.assertEqual(path.read_bytes(), data)
        self.assertFalse((self.run_dir / 'responses').exists())

    def test_invalid_batch_is_not_cached_and_resumes_from_last_good_batch(self):
        self.issue['articles'] = [article(i) for i in range(9)]
        self.save_issue()

        def failed(**job):
            if '"id":"8"' in job['prompt']:
                return dict(data=dict(items=[]))
            return response(**job)

        with self.assertRaisesRegex(ValueError, '第 2 批'):
            self.generate(failed)
        self.assertEqual(len(list((self.folder / 'responses').glob('*.json'))), 1)
        self.assertFalse((self.folder / 'index.md').exists())
        self.assertFalse((self.folder / 'digest.json').exists())
        with self.assertRaisesRegex(ValueError, '第 2 批.*缓存'):
            self.generate()
        client = Mock(side_effect=response)
        self.generate(client)
        client.assert_called_once()
        self.assertIn('"id":"8"', client.call_args.kwargs['prompt'])

    def test_sentence_must_be_a_single_grounded_chinese_sentence(self):
        for change in (dict(id='99'), dict(paragraph=True), dict(paragraph=4), dict(paragraph=1),
                       dict(sentence=SENTENCE.replace('12', '120')), dict(sentence=SENTENCE.replace('12', '12万')),
                       dict(sentence=SENTENCE.replace('12', '三十')),
                       dict(sentence='天文台发现一颗遥远的行星，研究团队从望远镜收集的光谱信号中发现了大气层存在的迹象。'),
                       dict(sentence=SENTENCE.replace('通勤', '乘坐12辆车')),
                       dict(sentence=SENTENCE + '另有其事。'), dict(sentence='a' * 60 + '。'),
                       dict(sentence='太短。'), dict(sentence='[链接](javascript:alert)' + SENTENCE)):
            item = dict(id='1', paragraph=2, sentence=SENTENCE) | change
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.generate(Mock(return_value=dict(data=dict(items=[item]))))
        self.assertFalse(self.folder.exists())

    def test_numbers_keep_sign_decimal_scale_and_repetition(self):
        for value in ('-2.50%', '12.8万', '18.0', '2,500'):
            self.assertEqual(briefing._numbers(value)[value], 1)
        self.assertNotEqual(briefing._numbers('每年增加12人'), briefing._numbers('每年增加12人，每月12人'))

    def test_opt_in_repair_only_resubmits_bad_item_and_checks_before_saving(self):
        self.issue['articles'].append(article(2))
        self.save_issue()

        def write(**job):
            result = response(**job)
            if job['model'] == 'draft':
                row = result['data']['items'][1]
                row['sentence'] = row['sentence'].replace('12辆', '120辆')
            else:
                self.assertEqual(job['model'], 'proof')
                self.assertEqual([i['id'] for i in result['data']['items']], ['2'])
            return result

        client = Mock(side_effect=write)
        result = briefing.generate(self.run_dir, model='draft', client=client,
                                   repair=True, repair_model='proof')
        self.assertEqual(client.call_count, 2)
        self.assertEqual(result['items'][1]['sentence'], SENTENCE)
        self.assertEqual(self.generate(model='draft'), result)

    def test_one_repair_cannot_override_checks(self):
        bad = dict(id='1', paragraph=2, sentence=SENTENCE.replace('12辆', '120辆'))
        client = Mock(return_value=dict(data=dict(items=[bad])))
        with self.assertRaisesRegex(ValueError, '数字'):
            briefing.generate(self.run_dir, model='test', client=client, repair=True)
        self.assertEqual(client.call_count, 2)
        self.assertFalse((self.folder/'digest.json').exists())

    def test_fail_before_payment_if_unverified_or_unsafe(self):
        client = Mock()
        for report in (dict(status='draft'), dict(status='verified', included=['99'])):
            records.write(self.run_dir / 'report.json', report)
            with self.assertRaises(ValueError):
                self.generate(client)
        for url in ('javascript:alert(1)', 'http://127.0.0.1/a', 'http://localhost/x',
                    'https://name:password@example.org/a', 'https://example.org/a>)[x](<https://bad.example)'):
            self.issue['articles'][0]['sources'][0]['url'] = url
            self.save_issue()
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.generate(client)
        client.assert_not_called()

    def test_markdown_treats_names_and_titles_as_text(self):
        story = self.issue['articles'][0]
        story['title'] = '交通\n## 伪造标题 <script>'
        story['sources'][0]['name'] = '报纸](javascript:attack)[x'
        self.save_issue()
        self.generate(response)
        markdown = (self.folder / 'index.md').read_text()
        self.assertNotIn('<script>', markdown)
        self.assertNotIn('\n## 伪造标题', markdown)
        self.assertNotIn('报纸](javascript:attack)', markdown)

    def test_replay_checks_cache_and_model_and_leaves_prior_files_alone(self):
        self.generate(response)
        expected = (self.folder / 'index.md').read_bytes()
        with self.assertRaisesRegex(ValueError, '缓存'):
            self.generate(model='another')
        path = next((self.folder / 'responses').glob('*.json'))
        cache = records.read(path)
        cache['data']['items'][0]['sentence'] = SENTENCE.replace('12', '15')
        records.write(path, cache)
        with self.assertRaisesRegex(ValueError, '数字'):
            self.generate()
        self.assertEqual((self.folder / 'index.md').read_bytes(), expected)

    def test_cli_uses_configured_model_and_offline_replay_never_pays(self):
        argv = ['briefing', '--run', str(self.run_dir)]
        with patch.dict(os.environ, PRESS_BRIEF='custom'), patch('sys.stdout', io.StringIO()), \
                patch.object(gateway, 'call', side_effect=response) as live:
            with patch('sys.argv', argv + ['--live']):
                briefing.main()
            self.assertEqual(live.call_args.kwargs['model'], 'custom')
            with patch('sys.argv', argv + ['--replay']):
                briefing.main()
            live.assert_called_once()
