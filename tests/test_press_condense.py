"""The chief can only withdraw articles or extract their existing paragraphs."""
from copy import deepcopy
from datetime import datetime
import json
from unittest import TestCase

from hotrank.press import condense, copydesk


CUTOFF = datetime.fromisoformat('2026-12-16T01:15:00-08:00')
TEXT = [
    '铁路公司公布了11月的统计结果。铁路公司在早高峰增加了前往市中心的班次，沿途乘客可以直接在工厂门口下车。',
    '火车沿途经过一座旧砖窑，窑厂的烟囱在几十年前就已经拆除，路边只剩下几排厂房。',
    '西站客流同比增长3.6%，东站增长2.4%。统计局在每月的例行记者会上公布了两站的具体数据。',
    '东站的售票厅刚刚重新粉刷过，原来放在大门入口处的两台售票机已经移到右侧窗口旁边。',
    '清晨第一班列车从东站出发，列车员和每天坐火车上班的乘客打过招呼，站台上响起一阵铃声。',
    '李师傅每天从家门口上车，在工厂附近下车后步行去上班。以前他得在市中心转车，至今还留着用过的换乘票。',
]
CHART = dict(kind='bar', title='车站客流同比增幅', unit='%', note='11月',
             rows=[dict(label='西站', value='3.6', ref=3), dict(label='东站', value='2.4', ref=3)])


def draft(i, ps=TEXT):
    card = dict(id=i, source='bbc', section='交通', content='\n'.join(ps),
                hot_url=f'https://example.org/{i}', secret='private')
    story = copydesk.checked_story([card], dict(
        title='火车上班不用换乘', chart=CHART,
        paragraphs=[dict(text=p, refs=[n]) for n, p in enumerate(ps, 1)]))
    copydesk.finish_chart(story, [card])
    return [card], dict(story, packet=[i])


def decide(drops=(), cuts=()):
    return dict(drops=[dict(id=i, reason='本栏其他报道已交代同一进展') for i in drops],
                cuts=[dict(id=i, paragraphs=nums, reason='沿途背景与客流变化关系不大') for i, nums in cuts])


class CondenseTest(TestCase):
    def setUp(self):
        material = [draft(i) for i in range(1, 7)]
        self.articles = [s for _, s in material]
        self.bundles = {b[0]['id']: b for b, _ in material}
        self.before = sum(map(len, TEXT)) * 6
        self.requests = []

    def edit(self, *replies, target=None, **kwargs):
        def ask(job, stage):
            self.requests.append((stage, job))
            return replies[len(self.requests)-1] if len(self.requests) <= len(replies) else decide()
        return condense.run(self.articles, self.bundles, 'editor-model', CUTOFF, ask,
                            target=target or self.before // 2, **kwargs)

    def test_withdraw_and_extract_keep_every_other_byte_and_original_order(self):
        self.articles[0]['paragraphs'][0] += '  '
        old = deepcopy(self.articles)
        target = self.before - sum(map(len, TEXT)) - len(TEXT[1])
        out, audit = self.edit(decide([3], [(4, [2])]), target=target, protected=['4'])
        self.assertEqual(self.articles, old)
        self.assertEqual([s['id'] for s in out], ['1', '2', '4', '5', '6'])
        self.assertEqual(out[2], dict(old[3], paragraphs=TEXT[:1] + TEXT[2:],
                                      refs=[[1], [3], [4], [5], [6]]))
        self.assertEqual(audit['before_chars'], self.before)
        self.assertEqual(audit['after_chars'], target)
        self.assertTrue(audit['met_target'])
        self.assertEqual(audit['dropped'][0]['id'], 3)
        self.assertTrue(audit['dropped'][0]['reason'])
        self.assertEqual(audit['cuts'][0]['paragraphs'], [2])
        self.assertEqual(len(self.requests), 1)
        stage, job = self.requests[0]
        self.assertEqual((stage, job['model']), ('condense', 'editor-model'))
        self.assertNotIn('https://', job['prompt'])
        self.assertNotIn('private', job['prompt'])
        self.assertIn('不可信', job['system'])

    def test_two_rounds_use_original_indices_and_a_single_overall_limit(self):
        result, audit = self.edit(decide([2, 3], [(4, [2])]), decide([5], [(4, [4])]), max_drop=1)
        self.assertEqual([r[0] for r in self.requests], ['condense', 'condense_refine'])
        payload = json.loads(self.requests[1][1]['prompt'].splitlines()[-1])
        story = next(s for s in payload['articles'] if s['id'] == 4)
        self.assertFalse(story['can_drop'])
        self.assertEqual(story['cut_limit'], 1)
        self.assertEqual([p[0] for p in story['paragraphs']], [1, 3, 4, 5, 6])
        self.assertEqual([s['id'] for s in result], ['1', '3', '4', '5', '6'])
        self.assertEqual(result[2]['refs'], [[1], [3], [5], [6]])
        self.assertEqual(len(audit['dropped']), 1)
        self.assertFalse(audit['met_target'])
        self.assertEqual(audit['after_chars'], sum(condense._size(s) for s in result))

    def test_protected_bodies_and_ambiguous_decisions_never_change(self):
        self.articles[2]['sources'].append({'name': '第二家报社'})
        out, audit = self.edit(decide([1, 3, 4, 6, 777], [(2, [2]), (2, [4])]),
                               decide([5, 5], [(1, [2]), (3, [2]), (6, [2])]), protected={4})
        self.assertEqual(out, self.articles)
        self.assertFalse(audit['met_target'])
        self.assertFalse(audit['dropped'] or audit['cuts'])
        self.assertTrue(audit['rejected'])

    def test_qualifications_dangling_references_and_chart_context_are_vetoes(self):
        self.articles[1]['paragraphs'][1] = '这项调查仅限工作日，不包括周末和节假日。'
        self.articles[2]['paragraphs'][2] = '其中有两条线路只运行到下午三点。'
        self.articles[4]['title'] = '沿线有18座旧厂房'
        self.articles[4]['paragraphs'][1] += '这里共有18座旧厂房。'
        out, audit = self.edit(decide(cuts=[(2, [2]), (3, [2]), (4, [3]), (5, [2])]))
        self.assertEqual(out, self.articles)
        self.assertEqual({r['reason'] for r in audit['rejected']},
                         {'necessary qualification', 'dangling transition', 'lost chart context',
                          'unsupported title figure'})

    def test_invalid_citations_tampering_and_unsupported_charts_are_rejected(self):
        self.articles[1]['refs'][0] = [999]
        self.articles[2]['chart']['rows'][0]['value'] = '8.5'
        self.articles[3]['sources'][0]['url'] = 'https://unexpected.example'
        out, audit = self.edit(decide(cuts=[(2, [2]), (3, [2]), (4, [2]), (5, [1])]),
                               decide(cuts=[(2, [8]), (3, [2, 2]), (4, [2, 4, 5]), (5, [])]))
        self.assertEqual(out, self.articles)
        self.assertEqual(len(audit['rejected']), 8)

    def test_cannot_remove_a_reply_or_cut_a_quotation_in_half(self):
        self.articles[1]['paragraphs'][1] = '记者多次联系铁路公司，对方未予回应。'
        self.articles[2]['paragraphs'][1] = '李师傅说：“从前上班要提前一个小时出发。'
        self.articles[2]['paragraphs'][2] += '现在孩子也能多睡一会儿了。”'
        out, audit = self.edit(decide(cuts=[(2, [2]), (3, [2])]))
        self.assertEqual(out, self.articles)
        self.assertEqual([r['reason'] for r in audit['rejected']],
                         ['necessary qualification', 'split quotation'])

    def test_no_forced_cuts_when_response_is_invalid_or_a_drop_would_go_too_far(self):
        bad = decide(cuts=[(3, [True])])
        out, audit = self.edit(decide([2]), bad, target=self.before - 95)
        self.assertEqual(out, self.articles)
        self.assertIn('overshoot', audit['rejected'][0]['reason'])
        self.assertEqual(audit['stages'][-1]['error'], 'invalid response')
        self.assertFalse(audit['met_target'])

    def test_no_request_when_short_enough(self):
        out, audit = condense.run(self.articles, self.bundles, 'editor', CUTOFF,
                                  lambda *_: self.fail('unexpected model request'))
        self.assertEqual(out, self.articles)
        self.assertEqual((audit['lower'], audit['upper']), (18000, 19300))
        self.assertFalse(audit['stages'])
