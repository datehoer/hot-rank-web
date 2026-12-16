"""Offline checks for the chief's editable copy and its frozen sources."""
from copy import deepcopy
from datetime import datetime
import json
from unittest import TestCase

from hotrank.press import chiefcopy, copydesk, gateway


CUTOFF = datetime.fromisoformat('2026-12-16T01:15:00-08:00')
ROWS = [
    dict(id=87, source='ons', hot_url='https://example.org/ons', section='商业',
         content='11月，西区公交客流增长3.6%，东区增长2.4%。\n'
                 '新线经过医院和学校，工人上下班不用再到市中心转车。'),
    dict(id=26, source='bbc', hot_url='https://example.org/bbc',
         content='李师傅每天乘首班车上班，还把原来的换乘票放在抽屉里。'),
]
CHART = dict(kind='bar', title='公交客流增幅', unit='%', note='11月',
             rows=[dict(label='西区', value='3.6', ref=1), dict(label='东区', value='2.4', ref=1)])
HEAD = '十一月，西区公交客流增长3.6%'
LEAD = '11月，西区的公交客流增长了3.6%，东区的增幅是2.4%。新开的公交线路一路经过医院和学校，沿途的工人上下班不用再到市中心换车。'
TAIL = '李师傅每天都坐第一班公交车去上班。家里的抽屉里，至今还放着他以前坐车用的换乘票。'
DECK = '公交车经过医院和学校，沿线的工人上下班省去了一趟换乘。'


def response(*, both=True):
    return dict(title=HEAD, paragraphs=[dict(text=LEAD, refs=[1, 2]),
                                        dict(text=TAIL if both else LEAD[:45], refs=[3 if both else 1])])


def printed(*, both=True):
    data = response(both=both)
    data.update(title='公交客流增长', chart=CHART)
    article = copydesk.checked_story(ROWS, data)
    copydesk.finish_chart(article, ROWS)
    return dict(article, packet=[87, 26], region='europe', country='GB', image='artwork/sample.png',
                tags=['公交'])


class ChiefCopyTest(TestCase):
    def test_jobs_contain_only_source_text_and_prose_with_the_original_line_ids(self):
        rows = deepcopy(ROWS)
        rows[0].update(api_key='do-not-send', raw={'request': 'do-not-send'},
                       hot_url='https://do-not-send.example')
        rows[1]['content'] += '\nAuthorization: do-not-send\n班车开往医院。'
        story = printed()
        for role in ('focus', 'cover', 'closing'):
            job = chiefcopy.job(rows, story, role, 'test-model', CUTOFF)
            self.assertEqual(set(job), {'model', 'system', 'prompt', 'schema', 'max_tokens'})
            self.assertEqual(job['model'], 'test-model')
            self.assertIn(CUTOFF.isoformat(), job['system'])
            self.assertNotIn('do-not-send', job['prompt'])
            self.assertNotIn('https://', job['prompt'])
            self.assertNotIn('artwork', job['prompt'])
            payload = json.loads(job['prompt'].splitlines()[-1])
            self.assertEqual([(l['id'], l['source']) for l in payload['material']],
                             [(1, 0), (2, 0), (3, 1), (5, 1)])
            self.assertEqual(payload['draft']['paragraphs'][1], dict(text=TAIL, refs=[3]))
            self.assertEqual('deck' in job['schema']['required'], role == 'cover')
            self.assertNotIn('chart', job['schema']['properties'])
            if role == 'closing':
                self.assertIn('450 至 610', job['prompt'])
                self.assertIn('不虚构', job['prompt'])
        with self.assertRaises(ValueError):
            chiefcopy.job(ROWS, story, 'other', 'test', CUTOFF)

    def test_cover_can_reorder_copy_without_mutating_the_printed_story_or_chart(self):
        story = printed()
        saved = deepcopy(story)
        data = dict(response(), deck=DECK)
        data['paragraphs'].reverse()
        self.assertTrue(gateway._matches(data, chiefcopy.job(ROWS, story, 'cover', 'test', CUTOFF)['schema']))
        revised, audit = chiefcopy.apply(ROWS, story, 'cover', data, CUTOFF)
        self.assertEqual(audit['action'], 'accepted', audit)
        self.assertEqual(audit['chart_final']['status'], 'bar')
        self.assertEqual(revised, dict(story, title=HEAD, deck=DECK, paragraphs=[TAIL, LEAD], refs=[[3], [1, 2]]))
        self.assertEqual(story, saved)

    def test_focus_must_use_both_even_if_draft_only_cited_one(self):
        story = printed(both=False)
        story['packet'] = [87]  # A companion was found after the first printing.
        revised, audit = chiefcopy.apply(ROWS, story, 'focus', response(both=False), CUTOFF)
        self.assertIs(revised, story)
        self.assertEqual(audit['reason'], 'missing second source')
        revised, audit = chiefcopy.apply(ROWS, story, 'focus', response(), CUTOFF)
        self.assertEqual(audit['action'], 'accepted', audit)
        self.assertEqual(revised['sources'], printed()['sources'])
        self.assertEqual(revised['refs'], [[1, 2], [3]])
        self.assertEqual(revised['packet'], [87, 26])
        self.assertEqual(story['packet'], [87])

    def test_extension_cannot_renumber_original_table_evidence(self):
        story = printed(both=False)
        story['packet'] = [87]
        rows = deepcopy(ROWS)
        rows[0]['tables'] = [dict(rows=[['地区', '客流增幅'], ['西区', '3.6%']])]
        story['refs'][0].append(3)
        with self.assertRaisesRegex(ValueError, 'shift evidence'):
            chiefcopy.job(rows, story, 'focus', 'test', CUTOFF)
        final, audit = chiefcopy.apply(rows, story, 'focus', response(), CUTOFF)
        self.assertIs(final, story)
        self.assertIn('shift evidence', audit['reason'])

    def test_invalid_responses_fall_back_without_publishing_any_edits(self):
        story = printed()
        rows = deepcopy(ROWS)
        rows[1]['content'] += '\npassword=private'
        invalid = [None, {}, response(), dict(response(), deck=' '), dict(response(), deck='x'*61),
                   dict(response(), deck='<script>'), dict(response(), deck='有87万人搭了公交车。'),
                   dict(response(), deck=DECK, chart=CHART), dict(response(both=False), deck=DECK)]
        for refs in ([], [False], [1.0], ['1'], [0], [-2], [4], [5], [87], [26]):
            data = dict(response(), deck=DECK)
            data['paragraphs'][1]['refs'] = refs
            invalid.append(data)
        for data in invalid:
            with self.subTest(data=data):
                final, audit = chiefcopy.apply(rows, story, 'cover', data, CUTOFF)
                self.assertIs(final, story)
                self.assertEqual(audit['action'], 'fallback')
                self.assertTrue(audit['reason'])

    def test_body_deck_and_previous_article_are_checked(self):
        story = printed()
        for field, sentence, label in (
            ('deck', '公交公司将于2026年12月10日正式开通线路。', '预告已过期'),
            ('body', '报道没有说明路线，因此不能据此补写最终结果。', '写稿指令'),
            ('body', '客流增长了7.3%。', '数字缺据'),
            ('body', '12月10日，公交公司发布统计结果。', '导语重复'),
        ):
            data = dict(response(), deck=DECK)
            if field == 'deck':
                data['deck'] = sentence
            else:
                data['paragraphs'][0]['text'] = sentence + LEAD
            previous = [dict(paragraphs=['12月12日，首批乘客上车。'])]
            final, audit = chiefcopy.apply(ROWS, story, 'cover', data, CUTOFF, previous)
            self.assertIs(final, story)
            self.assertIn(label, [f['label'] for f in audit['findings']])

    def test_closing_length_is_measured_on_body_alone(self):
        story = printed()
        for length in (449, 450, 610, 611):
            data = response()
            data['paragraphs'][0]['text'] += '甲' * (length - len(LEAD) - len(TAIL))
            final, audit = chiefcopy.apply(ROWS, story, 'closing', data, CUTOFF)
            if 450 <= length <= 610:
                self.assertEqual(audit['action'], 'accepted', audit)
                self.assertEqual(final['image'], story['image'])
            else:
                self.assertIs(final, story)
                self.assertEqual(audit['action'], 'fallback')
