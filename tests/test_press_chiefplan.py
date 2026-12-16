"""Exercise the editor's decisions with synthetic cards and no gateway calls."""
from copy import deepcopy
from datetime import datetime
import json
from unittest import TestCase

from hotrank.press import chiefplan, copydesk, gateway


CUTOFF = datetime.fromisoformat('2026-12-16T01:15:00-08:00')


def card(i, **fields):
    return dict(id=i, section='交通', source='bbc', hot_label=f'新铁路第{i}站',
                article_kind='article', hot_url=f'https://example.org/{i}',
                content='列车从新车站驶出。' * 250) | fields


def edition(count=8):
    articles = [dict(id=str(i), title=f'已刊标题{i}', packet=[i], section='交通')
                for i in range(1, count + 1)]
    articles[-1]['section'] = '最后一页'
    cards = [card(i) for i in range(1, count + 4)]
    cards[1]['content'] = '短讯' * 300
    for i in (count, count + 3):
        cards[i-1].update(closing_pool=True, hot_label='孩子们的舞蹈学校',
                          content='A dance teacher leads a group of children at the school. ' * 45)
    selection = dict(closing=dict(considered=[count + 3]))
    screening = [dict(id=c['id'], decision='new') for c in cards]
    return cards, dict(articles=articles), selection, screening


def proposal(ids):
    return dict(angle='先看沿途车站，再看放学后的生活。', cover_art='站台上驶来的火车',
                inside_art='铁轨向远处延伸', closing_art='舞鞋放在教室门口',
                sections=[dict(name='沿线城市', ids=ids[:-1]), dict(name='最后一页', ids=ids[-1:])])


class ChiefPlanTest(TestCase):
    def test_only_screened_unused_articles_enter_the_ballot(self):
        cards, issue, selection, screening = edition()
        cards += [card(i) for i in range(12, 21)]
        issue['articles'][0]['packet'].append(12)
        selection.update(companions=[dict(other=i, status=status) for i, status in
                                     enumerate(('same_origin', 'copy', 'attached'), 13)], excluded=[16])
        screening += [dict(id=i, decision='new') for i in range(12, 19)]
        screening.append(dict(id=19, decision='repeat'))
        cards[16]['article_kind'] = 'abstract'
        cards[17]['hot_label'] = 'Daily news roundup'
        opt = chiefplan.options(cards, issue, selection, screening)
        self.assertEqual(opt['allowed'], {9, 10, 11})
        self.assertEqual(opt['endings'], {8, 11})
        self.assertEqual(opt['covers'], {1, 3, 4, 5, 6, 7, 9, 10})
        job = chiefplan.plan_job(opt, 'editor', CUTOFF)
        ballot = json.loads(job['prompt'].splitlines()[-1])
        self.assertEqual([item[0] for item in ballot], list(range(1, 12)))
        self.assertEqual(ballot[0][-1], '已刊标题1')
        self.assertEqual(ballot[8][-1], cards[8]['hot_label'])
        self.assertNotIn('https://', job['prompt'])
        self.assertTrue(gateway._matches(proposal(list(range(1, 9))), job['schema']))

    def test_missing_base_card_or_no_eligible_ending_or_cover_is_rejected(self):
        cards, issue, selection, screening = edition()
        with self.assertRaisesRegex(ValueError, 'shortlist'):
            chiefplan.options(cards[1:], issue, selection, screening)
        with self.assertRaisesRegex(ValueError, 'eligible cover'):
            chiefplan.options([dict(c, content='短讯') for c in cards], issue, selection, screening)
        issue['articles'][-1]['section'] = '新闻'
        with self.assertRaisesRegex(ValueError, 'closing'):
            chiefplan.options(cards, issue, dict(closing=dict(considered=[1, 2])), screening)

    def test_cover_and_closing_promotions_count_toward_the_same_cap(self):
        opt = chiefplan.options(*edition())
        ids = [9, 1, 2, 3, 4, 5, 6, 11]
        plan = chiefplan.select(opt, proposal(ids))
        self.assertEqual(plan['order'], ids)
        self.assertFalse(plan['normalized'])
        self.assertEqual(plan['added'], [9, 11])
        self.assertEqual(plan['dropped'], [7, 8])
        self.assertEqual(plan['sections']['11'], '最后一页')
        self.assertEqual(set(plan['art']), {'9', '4', '11'})
        over = chiefplan.select(opt, proposal([9, 10, 1, 2, 3, 4, 5, 11]))
        self.assertEqual(over['order'], ids)
        self.assertTrue(over['normalized'])
        self.assertEqual(set(over['art']), {'9', '11'})
        for size, cap in ((3, 0), (4, 1), (8, 2), (32, 5)):
            self.assertEqual(chiefplan.options(*edition(size))['swaps'], cap)
        with self.assertRaisesRegex(ValueError, 'too many new leads'):
            chiefplan.select(chiefplan.options(*edition(4)), proposal([5, 1, 2, 7]))

    def test_normalizing_short_or_invalid_lists_recovers_the_original_order_and_ending(self):
        opt = chiefplan.options(*edition())
        plan = chiefplan.select(opt, proposal([2, 3, 4, 5, False, 3, 777, '7']))
        self.assertEqual(plan['ignored'], [False, 3, 777, '7'])
        self.assertEqual(plan['order'], [3, 2, 4, 5, 1, 6, 7, 8])
        self.assertEqual(plan['art'], {})
        self.assertEqual(list(plan['sections'].values()).count('最后一页'), 1)
        with self.assertRaisesRegex(ValueError, 'insufficient valid'):
            chiefplan.select(opt, proposal([2, 2, True, 3, 4, 777]))
        with self.assertRaisesRegex(ValueError, 'distinct lead'):
            chiefplan.select(dict(opt, covers={8}), proposal([1, 2, 3, 8]))

    def test_art_uses_the_actual_three_subjects_and_validates_each_instruction(self):
        opt = chiefplan.options(*edition())
        draft = dict(proposal([1, 2, 3, 4, 5, 6, 7, 8]), cover_art='<script>')
        plan = chiefplan.select(opt, draft)
        self.assertNotIn('1', plan['art'])
        cards = opt['available']
        job = chiefplan.artwork_job(plan, cards, 'editor')
        subjects = json.loads(job['prompt'][job['prompt'].index('[{'):])
        self.assertEqual([s['id'] for s in subjects], [1, 5, 8])
        self.assertEqual([s['sketch'] for s in subjects], ['', draft['inside_art'], draft['closing_art']])
        topics = chiefplan.picture_topics(plan, cards)
        self.assertEqual([s['id'] for s in topics], [str(i) for i in plan['order']])
        self.assertEqual(topics[0]['title'], cards[1]['hot_label'])
        self.assertNotIn('https://', job['prompt'])

        def pictures(ids, text='站台上的背影'):
            return dict(pictures=[dict(id=i, direction=text) for i in ids])

        self.assertEqual(chiefplan.directions(plan, pictures([8, 1, 5])),
                         {str(i): '站台上的背影' for i in (1, 5, 8)})
        for ids in ([1, 5], [1, 8, 8], [1, 5, 7], [1, 5, 8, 9], [True, 5, 8]):
            with self.subTest(ids=ids), self.assertRaisesRegex(ValueError, 'picture IDs'):
                chiefplan.directions(plan, pictures(ids))
        for text in (' ', '字' * 331, 'https://example.org', '标题\n正文', 'token=private'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                chiefplan.directions(plan, pictures([1, 5, 8], text))

    def test_discarded_ids_cannot_redirect_art_to_other_stories(self):
        opt = chiefplan.options(*edition())
        ids = list(range(1, 9))
        for raw, expected in (([999, *ids], {'8'}), ([1, *ids], {'1', '8'}),
                              ([*ids, 999], {'1', '5'})):
            with self.subTest(raw=raw):
                plan = chiefplan.select(opt, proposal(raw))
                self.assertEqual(plan['order'], ids)
                self.assertTrue(plan['normalized'])
                self.assertEqual(set(plan['art']), expected)


class ChiefTrimTest(TestCase):
    def setUp(self):
        a = '铁路公司公布了11月的统计结果，西站客流同比增长3.6%，东站增长2.4%。铁路公司还在早高峰时段增加了前往市中心的班次。'
        b = '这条铁路沿途经过学校和医院，工人可以坐车到工厂附近的车站。'
        c = '李师傅每天从家门口的车站上车，到工厂附近后步行去上班。以前他得在市中心转车，至今仍在抽屉里保留着过去用的换乘票。'
        self.packet = [card(1, content=a + '\n' + b), card(2, source='guardian', content=c)]
        chart = dict(kind='bar', title='车站客流同比增幅', unit='%', note='11月',
                     rows=[dict(label='西站', value='3.6', ref=1), dict(label='东站', value='2.4', ref=1)])
        data = dict(title='铁路沿线的变化', chart=chart,
                    paragraphs=[dict(text=t, refs=[i]) for i, t in enumerate((a, b, c), 1)])
        self.story = copydesk.checked_story(self.packet, data)
        copydesk.finish_chart(self.story, self.packet)
        self.story.update(packet=[1, 2], image='station.png')

    def trim(self, drop, title=''):
        return chiefplan.trim(self.story, self.packet, dict(drop=drop, title=title), CUTOFF, ())

    def test_review_uses_print_order_and_preserves_paragraph_positions(self):
        articles = [dict(self.story, id=str(i)) for i in (8, 1, 4)]
        other = card(9, same_publisher=True, content='站点统计 https://example.org/table')
        job = chiefplan.review_job(articles, [(self.packet[0], other)], 'editor', CUTOFF)
        extras, summaries = job['prompt'].splitlines()[-2:]
        self.assertEqual(json.loads(extras.split('：', 1)[1]),
                         [[1, 9, 'bbc', True, other['hot_label'], '站点统计']])
        printed = json.loads(summaries.split('：', 1)[1])
        self.assertEqual([s[0] for s in printed], [8, 1, 4])
        self.assertEqual(printed[1][2], [p[:42] for p in self.story['paragraphs']])
        edit = dict(id=1, title='', drop=[2])
        answer = dict(edits=[edit], focus=1, source=9, reason='补充沿线站点数据')
        self.assertTrue(gateway._matches(answer, job['schema']))
        edit['drop'] = [True]
        self.assertFalse(gateway._matches(answer, job['schema']))

    def test_removal_keeps_exact_source_lines_chart_and_untouched_paragraphs(self):
        saved = deepcopy(self.story)
        title = '西站11月客流同比增长3.6%'
        result = self.trim([2], title)
        self.assertEqual(result, dict(saved, title=title, paragraphs=saved['paragraphs'][::2], refs=[[1], [3]]))
        self.assertEqual(self.trim([]), saved)
        self.assertEqual(self.story, saved)

    def test_no_first_paragraph_out_of_range_large_cut_or_loss_of_source(self):
        for drop in ([1], [0], [4], [2, 3], [True], ['2'], 2):
            with self.subTest(drop=drop), self.assertRaisesRegex(ValueError, 'invalid deletion'):
                self.trim(drop)
        with self.assertRaisesRegex(ValueError, 'loses source'):
            self.trim([3])
        self.story['paragraphs'][0] = '高峰时段增开班次。'
        with self.assertRaisesRegex(ValueError, 'too much material'):
            self.trim([2])

    def test_cut_cannot_remove_the_only_support_for_an_existing_headline_number(self):
        self.story['title'] = '沿线新设37个站点'
        self.story['paragraphs'][1] += '铁路公司沿线新设37个站点。'
        self.packet[0]['content'] += '铁路公司沿线新设37个站点。'
        self.assertEqual(self.trim([], '新设37个站点')['title'], '新设37个站点')
        for title in ('', '新设37个站点'):
            with self.subTest(title=title), self.assertRaisesRegex(ValueError, 'unsupported title figure'):
                self.trim([2], title)
        self.assertEqual(self.trim([2], '沿线增开班次')['title'], '沿线增开班次')

    def test_title_cannot_introduce_figures_markup_or_expired_announcements(self):
        for title in ('客流增长8.9%', '一天来了37万人'):
            with self.assertRaisesRegex(ValueError, 'unsupported title figure'):
                self.trim([], title)
        for title in ('站台' * 23, '<b>车站</b>', 'https://example.org', '购票\n指南'):
            with self.assertRaisesRegex(ValueError, 'invalid editorial text'):
                self.trim([], title)
        self.story['paragraphs'][0] += '铁路公司原定12月10日开通线路。'
        with self.assertRaisesRegex(ValueError, 'copy check failed'):
            self.trim([], '铁路公司将于12月10日开通线路')
