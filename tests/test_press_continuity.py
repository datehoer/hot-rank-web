"""No network needed. Test previously published topics through backup and proofing."""
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from hotrank.press import charts, continuity, copydesk, gateway
from hotrank.press.pipeline import Incomplete, produce, review_story
from hotrank.press.records import read, write


def decision(i, action='new', prev='', reason='', proof=''):
    return dict(id=i, region='africa', country='KE', decision=action, previous=prev, reason=reason, proof=proof)


class ContinuityTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.cards = [dict(id=i, source='techcrunch', article_date='2026-12-14',
                           hot_url=f'https://example.com/{i}', hot_label=f'新稿第{i}条新闻的标题',
                           content=f'材料{i}。电网扩建项目今日正式投产。' + '相关数据和项目进度。' * 21,
                           excerpt='电网扩建项目今日正式投产。') for i in range(1, 5)]
        self.history = [dict(key='002-1', title='电网扩建计划获批', lead='工程预计明年完工')]
        self.options = dict(cutoff=datetime.fromisoformat('2026-12-14T07:00-08:00'),
                            slot='morning', number='005', recent=self.history, count=2, reserves=2,
                            select_only=True)

    def test_multiple_issues_and_legacy_links(self):
        issue = dict(number='003', date='2026-12-13', articles=[dict(title='测试标题', paragraphs=['导语' * 90],
                     sources=[{'url': 'https://example.com/1'}])])
        old, other, legacy = (self.base / n for n in ('first.json', 'other.json', 'legacy.json'))
        write(old, issue)
        write(other, issue | {'number': '004'})
        write(legacy, ['https://example.com/2'])
        urls, recent = continuity.history([old, other, legacy])
        self.assertEqual(len(urls), 2)
        self.assertEqual([c['key'] for c in recent], ['003-1', '004-1'])
        self.assertEqual(len(recent[0]['lead']), 135)
        with self.assertRaises(ValueError):
            continuity.history([old, old])

    def test_archive_limits_history_to_three_earlier_verified_issues(self):
        for number in range(1, 10):
            run = self.base / f'issue-{number}' / 'run'
            day = '2026-12-17' if number == 6 else '2026-12-14'
            write(run/'issue.json', dict(date=day, number=str(number)))
            if number != 5:
                write(run/'report.json', dict(status='draft' if number == 4 else 'verified'))
        paths = continuity.published(self.base, '008', date(2026, 12, 14))
        self.assertEqual([read(p)['number'] for p in paths], ['7', '3', '2'])
        with self.assertRaisesRegex(ValueError, 'missing'):
            continuity.published(self.base/'typo', '008', date(2026, 12, 14))

    def test_no_backfill_of_repeat_missing_or_unconfirmed(self):
        def client(**job):
            self.assertIn('电网扩建计划获批', job['prompt'])
            if 'items' in job['schema']['properties']:
                data = {'items': [decision(1, 'repeat', '002-1', '同一公告'),
                                  decision(2, 'update', '002-1', '此前只获批，现已投产', '扩建项目今日正式投产'),
                                  decision(3)]}
            else:
                data = {'ids': [1, 2, 3, 4], 'exclude': [], 'confirmed': []}
            return dict(model='cheap', data=data)
        result = produce(self.cards, self.base, **self.options, client=client)
        self.assertEqual(result['selected'], [3])
        self.assertFalse(result['reserves'])
        self.assertEqual(result['history']['excluded_on_review'], [2])
        self.assertEqual(result['history']['decisions'], dict(new=1, repeat=1, update=1, unchecked=1))
        with self.assertRaisesRegex(ValueError, 'snapshot'):
            produce(self.cards, self.base, **(self.options | {'recent': []}), client=client)

    def test_verified_update_stays_and_current_duplicates_leave(self):
        def client(**job):
            if 'items' in job['schema']['properties']:
                data = {'items': [decision(1, 'update', '002-1', '此前只获批，现已投产', '扩建项目今日正式投产'),
                                  decision(2), decision(3), decision(4)]}
            else:
                data = {'ids': [1, 2, 3, 4], 'exclude': [2], 'confirmed': [1]}
            return dict(model='cheap', data=data)
        result = produce(self.cards, self.base, **self.options, client=client)
        self.assertEqual(result['selected'], [1, 3])
        self.assertEqual(result['history']['updates'], [1])
        self.assertEqual(result['reserves'], [4])

    def test_false_match_requires_two_quotes_and_independent_selection(self):
        pair = dict(id=1, verdict='different', past_quote='电网扩建计划获批',
                    current_quote='国际油价下跌', reason='不同对象和事件')
        self.cards[0]['hot_label'] = '国际油价下跌'

        def client(**job):
            fields = job['schema']['properties']
            if 'items' in fields:
                data = {'items': [decision(1, 'repeat', '002-1', '相关事件'),
                                  decision(2), decision(3), decision(4)]}
            elif 'pairs' in fields:
                self.assertNotIn('相关事件', job['prompt'])
                data = {'pairs': [pair]}
            else:
                data = {'ids': [1, 2], 'exclude': [], 'confirmed': []}
            return dict(model='cheap', data=data)

        result = produce(self.cards, self.base, **self.options, client=client)
        self.assertEqual(result['selected'], [1, 2])
        self.assertEqual(result['history']['reconsidered'], [1])
        bundle = continuity.pairs(self.cards, self.history, [decision(1, 'repeat', '002-1')])
        for bad in [dict(past_quote='错引旧稿内容'), dict(current_quote='没有这个原句'), dict(verdict='unsure')]:
            self.assertFalse(continuity.distinct(bundle, {'pairs': [pair | bad]}))
        self.assertFalse(continuity.distinct(bundle, {'pairs': [pair, pair]}))

    def test_unverified_pair_does_not_reach_reserve_on_review_timeout(self):
        def client(**job):
            fields = job['schema']['properties']
            if 'items' in fields:
                data = {'items': [decision(1, 'repeat', '002-1', '同一公告'), decision(2)]}
            elif 'pairs' in fields:
                raise gateway.ModelError('timeout')
            else:
                data = {'ids': [1, 2]}
            return dict(model='cheap', data=data)

        result = produce(self.cards, self.base, **self.options, client=client)
        self.assertEqual(result['selected'], [2])
        self.assertFalse(result['reserves'])
        self.assertEqual(result['failures'], {'pair-1': 'timeout'})

    def test_failed_batch_cannot_be_picked_even_when_ranking_fails(self):
        cards = [dict(self.cards[0], hot_url=f'https://example.com/unique/{i}',
                      hot_label=f'Technology company number {i}', content=f'{i} ' + self.cards[0]['content'])
                 for i in range(43)]
        calls = []

        def client(**job):
            calls.append(job)
            # Screening batches run concurrently. Identify the second batch by its candidates.
            if 'items' in job['schema']['properties'] and '"id":41,' in job['prompt']:
                data = dict(items=[decision(41), decision(42), decision(43)])
                return dict(model='cheap', data=data)
            raise gateway.ModelError('timeout')

        selection = produce(cards, self.base, **self.options, client=client)
        self.assertEqual(len(calls), 3)
        self.assertEqual(selection['history']['decisions'], {'unchecked': 40, 'new': 3})
        self.assertEqual(selection['selected'] + selection['reserves'], [41, 42, 43])
        self.assertEqual(selection['failures'], {'history-1': 'timeout', 'selection': 'timeout'})

    def test_repeated_mixed_name_goes_to_reserve(self):
        def client(**job):
            invalid = 'https://example.com/1"' in job['prompt']
            text = ('韩国企业阿델与奥斯科텍。' if invalid else '两家韩国公司。') + '双方商定由被授权方承担后续工作。' * 10
            return dict(model='writer', data=dict(title='研究安排', paragraphs=[dict(text=text, refs=[1])]))

        options = self.options | dict(select_only=False, draft_only=True, recommend=False, count=1)
        result = produce(self.cards, self.base, **options, client=client)
        self.assertEqual(result['included'], ['2'])
        self.assertEqual(result['reserves_tried'], 1)
        self.assertEqual(result['checks']['actions'], {'rejected': 1, 'original': 1})

    def test_update_requires_source_and_unambiguous_id(self):
        for key, quote in [('002-2', '电网扩建项目今日正式投产'), ('002-1', '已经宣布改建另一条线路')]:
            row = decision(1, 'update', key, '项目已经正式投产', quote)
            passed, audit = continuity.adjudicate(self.cards, self.history,
                {'items': [row, decision(2), decision(2), decision(3), decision(True)]})
            self.assertEqual([c['id'] for c in passed], [3])
            self.assertEqual(audit[0]['decision'], 'unverified')
            self.assertEqual((passed[0]['region'], passed[0]['country']), ('africa', 'KE'))
        with self.assertRaises(Incomplete):
            produce(self.cards, self.base, **self.options, client=lambda **kw: dict(model='m', data={}))
        self.assertEqual(len(read(self.base/'screening.json')), 4)

    def test_korean_names_checked_in_headline_body_and_quotes(self):
        issue = dict(title='阿델和奥斯科텍公布计划', paragraphs=['“奥斯科텍”答复了记者。', 'ADEL 和 Oscotec 均未回复。'])
        result = review_story(issue, None, date.today())
        self.assertEqual([(a['position'], a['level']) for a in result], [(0, 'block'), (1, 'block')])

    def test_verified_spelling_needs_the_right_company_context(self):
        material = '제논은 기업용 생성형 AI 플랫폼 제노스를 개발한 기업이에요.'
        story = dict(title='企业 AI 平台开发商 Xenon 调低发行价', paragraphs=['市场需求不及预期。'], refs=[[1]])
        findings = review_story(story, [{'text': material}], date.today())
        self.assertTrue(any(x['label'] == '专名拼写' and x['level'] == 'block' for x in findings))
        self.assertFalse(review_story(story, [{'text': '제논'}], date.today()))
        row = dict(self.cards[0], content=material, category='business')
        job = copydesk.writing([row], False, 'long', 'short')
        self.assertIn('GenON', job['system'])
        self.assertNotIn('Dabeeo', job['system'])


class ChartTest(TestCase):
    def test_unit_scale_sign(self):
        for value, unit, text in [('2', '%', '2 percentage points'), ('2', '%', '2%p'),
                                  ('8', '%', '18%'), ('8', '%', '0.8%'), ('2', '%', '-2%'),
                                  ('42', '美元', '$42 million'), ('42', '美元', '42万美元'),
                                  ('1', '美元', 'A$1'), ('3', '人', '3亿元人民币')]:
            self.assertFalse(charts.supported(value, unit, text), text)
        for value, unit, text in [('-2.5', '%', '−2.5％'), ('3', '%', '3 per cent'),
                                  ('4240', '万美元', '4240만달러'), ('42', '百万美元', 'US$42 million'),
                                  ('3', '美元', '$3.'), ('1600', '人', '1,600 people')]:
            self.assertTrue(charts.supported(value, unit, text), text)

    def test_no_missing_rows_or_unrelated_citations(self):
        lines = [dict(source=0, text='入选率为12%。'), dict(source=1, text='入选率为25%。')]
        rows = [dict(label='去年', value='12', ref=1), dict(label='今年', value='25', ref=2)]
        chart = dict(kind='bar', title='入选率', unit='%', note='', rows=rows)
        self.assertEqual(charts.verify(chart, lines, {0, 1})[0], chart)
        self.assertIsNone(charts.verify(chart, lines, {0})[0])
        for change in [dict(label='阿델'), dict(label='去年'), dict(ref=True), dict(ref=1),
                       dict(value='2.5'), dict(value='25%')]:
            invalid = chart | dict(rows=[rows[0], rows[1] | change])
            self.assertIsNone(charts.verify(invalid, lines, {0, 1})[0])
