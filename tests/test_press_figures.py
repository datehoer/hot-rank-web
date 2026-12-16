"""Regression examples use synthetic amounts in the publication formats at issue."""
import unittest
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from hotrank.press import audit, charts, copydesk, editorial, pipeline
from hotrank.press.quantities import numeric, amount_findings, flow_difference
from hotrank.press.records import write, read


def graph(values, unit='例', kind='bar', title='确认的病例', note=''):
    return dict(kind=kind, title=title, note=note, unit=unit,
                rows=[dict(label=label, value=value, ref=ref) for label, value, ref in values])


class CurrencyTest(unittest.TestCase):
    def test_incompatible_survey_measures_are_not_comparison_bars(self):
        table = graph([('学校', '65', 1), ('土地', '72', 2)], unit='%',
                      title='受访者对不同问题的回答', note='各项口径不一，不作排名')
        data = [dict(source=0, text=text) for text in ['学校65%', '土地72%']]
        figure, audit_log = charts.inspect(table, data, {0})
        self.assertIsNone(figure)
        self.assertEqual(audit_log['status'], 'not_comparable')

    def test_explicit_units_and_scales(self):
        for unit, value, text in [('百万英镑','163','£163m'), ('百万美元','315','roughly $315m'),
                                  ('十亿欧元','55.6','€55.6 billion'), ('十亿美元','4','USD 4bn'),
                                  ('十亿肯尼亚先令','3','KES 3 billion'), ('奈拉','418916','₦418,916'),
                                  ('件','23722','23,722 cases'), ('美元','1250.6','US$1,250.60'),
                                  ('例','3258','3\u202f258 cases'), ('美元','-7','-$7')]:
            self.assertTrue(charts.supported(value, unit, text), (unit, value, text))

    def test_wrong_currency_scale_truncation_and_sign(self):
        for unit, value, text in [('美元','163','£163m'), ('百万美元','163','£163m'),
                                  ('美元','315','$315m'), ('十亿欧元','55.6','€55.6 million'),
                                  ('十亿欧元','55.6','€55.6bnx'), ('美元','3','KES 3 billion'),
                                  ('奈拉','916','₦418,916'), ('件','722','23,722 cases'),
                                  ('例','258','3 258 cases'), ('美元','7','-$7'),
                                  ('百万美元','5','A$5m'), ('百万美元','5','$5.2m')]:
            self.assertFalse(charts.supported(value, unit, text), (unit, value, text))
        for token in ['1,23', '1,00,000', '2 123 4', '2 31', '3 0 9 4', True, 'NaN', '1e3', '2\n345']:
            self.assertIsNone(numeric(token))

    def test_recheck_headline_against_exact_converted_amount(self):
        lines = [dict(text='Households sent €55.6 billion, up from €53.4 billion.')]
        article = dict(title='汇款增至556亿欧元', paragraphs=['汇款达555.6亿欧元。'], refs=[[1]])
        flags = amount_findings(article, lines)
        self.assertEqual([(f['position'], f['level']) for f in flags], [(1, 'block')])
        article['paragraphs'] = ['汇款从534亿欧元增至556亿欧元。']
        self.assertEqual(amount_findings(article, lines), [])
        article['paragraphs'] = ['汇款约为560亿欧元。']
        self.assertEqual(amount_findings(article, lines)[0]['level'], 'note')
        article['paragraphs'] = ['汇款达5556亿欧元。']
        self.assertEqual(amount_findings(article, lines)[0]['level'], 'block')
        article['paragraphs'] = ['汇款达556亿美元。']
        self.assertEqual(amount_findings(article, lines)[0]['label'], '金额币种')

    def test_two_real_values_with_swapped_years_are_rejected(self):
        chart = graph([('2023年','23',1), ('2024年','17',1)], unit='百万英镑')
        approved, audit = charts.inspect(chart, [dict(source=0,text='£23m in 2024, up from £17m in 2023.')], {0})
        self.assertIsNone(approved)
        self.assertEqual([r['status'] for r in audit['rows']], ['year_conflict']*2)

    def test_balance_note_needs_a_reported_small_difference(self):
        chart = graph([('流出2023年','67.7',1),('流入2023年','14.5',1)], unit='十亿欧元', kind='table')
        story = dict(chart=chart, refs=[[2]], paragraphs=['2023年逆差为533亿欧元。'])
        facts = [dict(text='€67.7 billion and €14.5 billion.'),
                 dict(text='The balance was €53.3 billion in 2023.')]
        self.assertEqual(flow_difference(story, facts)['source'], '€53.3 billion')
        self.assertIsNone(flow_difference(story | dict(refs=[[1]]), facts))
        for value in ('53.2','53.7'):
            facts[1]['text'] = f'The balance was €{value} billion in 2023.'
            story['paragraphs'] = [f'2023年逆差为{value}十亿欧元。']
            self.assertIsNone(flow_difference(story, facts))

    def test_cases_must_be_in_the_same_sentence_and_year(self):
        chart = graph([('2021年', '3 094', 1), ('2022年', '3 258', 1), ('2023年', '3 309', 1)])
        text = 'The figures for 2021 (3 094 cases), 2022 (3 258) and 2023 (3 309) increased.'
        approved, report = charts.inspect(chart, [dict(source=0,text=text)], {0})
        self.assertEqual(approved['kind'], 'line')
        self.assertEqual([r['value'] for r in approved['rows']], ['3094','3258','3309'])
        self.assertEqual([r['mode'] for r in report['rows']], ['literal','parallel_cases','parallel_cases'])
        for bad in [text.replace('2022', '2018'), text.replace('cases),', 'cases).'),
                    text.replace('cases),', 'cases), deaths in')]:
            check, report = charts.inspect(chart, [dict(source=0,text=bad)], {0})
            self.assertIsNone(check)
            self.assertEqual(len(report['rows']),3)
            self.assertEqual(report['rows'][1]['status'], 'unit_or_value')

    def test_shared_vote_unit_needs_outcome_and_order(self):
        chart = graph([('赞成','113',1),('反对','162',1)], unit='票')
        def test(text):
            return charts.verify(chart, [dict(source=0,text=text)], {0})[1]
        self.assertEqual(test('Der Antrag scheiterte mit 113 zu 162 Stimmen.'),'bar')
        self.assertEqual(test('Mit 113 zu 162 Stimmen.'),'unit_or_value')
        self.assertEqual(test('Der Antrag scheiterte mit 162 zu 113 Stimmen.'),'unit_or_value')

    def test_no_omission_of_statistical_period_conflict(self):
        chart = graph([('行业甲','431221',1),('行业乙','203456',1)], unit='奈拉',
                      title='2026年前三季行业薪资', note='报告未注明统计期间')
        material = [dict(source=0,text='Salary: ₦431,221 and ₦203,456.')]
        checked, report = charts.inspect(chart, material, {0})
        self.assertIsNone(checked)
        self.assertEqual(report['status'],'period_conflict')
        self.assertTrue(all(r['status']=='ok' for r in report['rows']))

    def test_irregular_dates_are_not_a_regular_trend(self):
        chart = graph([('2021年','140',1),('2022年','150',1),('2025年','160',1)])
        material = [dict(source=0,text='140 cases, 150 cases and 160 cases.')]
        self.assertEqual(charts.verify(chart,material,{0})[1], 'bar')
        self.assertEqual(charts.verify(chart | dict(kind='line'),material,{0})[1], 'irregular_periods')

    def test_diagnose_every_row(self):
        chart = graph([('甲','2',0),('乙','3',1),('丙','4',2)], unit='百万英镑')
        material = [dict(source=0,text='£3m'),dict(source=0,text='$4 million')]
        checked, report = charts.inspect(chart,material,{0})
        self.assertIsNone(checked)
        self.assertEqual([r['status'] for r in report['rows']],['reference','ok','unit_or_value'])


class EditionReviewTest(unittest.TestCase):
    def test_proposal_match_preserves_identity_after_print_normalization(self):
        key = audit._key('报道', ['GPT\u20116 模型 '], [[1]])
        self.assertEqual(key, audit._key('报道', ['GPT-6 模型'], [[1]]))
        self.assertNotEqual(key, audit._key('报道', ['GPT-6 模型'], [[2]]))
        self.assertNotEqual(key, audit._key('报道', ['GPT-7 模型'], [[1]]))

    def test_scarce_source_preference_ends_before_it_crowds_out_regions(self):
        rows = [dict(id=1, source='large', region='europe'),
                dict(id=2, source='large', region='south_asia'),
                dict(id=3, source='rare', region='europe'),
                dict(id=4, source='rare', region='europe')]
        chosen = {1: rows[0]}
        self.assertEqual([r['id'] for r in editorial._rotate(rows, chosen)], [2,3,4])
        self.assertEqual([r['id'] for r in editorial._rotate(rows, chosen, source_floor=1)], [3,2,4])

    def test_revision_cannot_trade_amount_errors_for_style_or_replace_art(self):
        card = dict(id=1, source='eurostat', hot_url='https://example.org/1', hot_label='Transfer',
                    section='经济与数据', category='business',content='The amount was €55.6 billion.\nOther information.')
        rest = '公布的数字包含境内家庭汇给境外家庭的转账金额。' * 5
        def revised(amount):
            return dict(title='汇款增至556亿欧元', paragraphs=[
                dict(text=f'当年汇款共计{amount}亿欧元。', refs=[1]), dict(text=rest, refs=[2])])
        story = copydesk.checked_story([card], revised('555.6'))
        story.update(packet=[1], image='file.png', deck='一项统计', region='europe', country='')
        def check(amount):
            reply = dict(changes=[dict(position=1, **revised(amount)['paragraphs'][0])])
            with TemporaryDirectory() as tmp:
                return pipeline._proof(Path(tmp), [card], story, cutoff=datetime(2026,12,14),
                    previous=[], feature=False, writer='writer', brief='brief',
                    client=lambda **kw: dict(data=reply), fixed=False)
        result, _, record = check('5556')
        self.assertIsNone(result)
        self.assertEqual(record['action'], 'rejected')
        result, _, record = check('556')
        self.assertEqual(record['action'], 'revised')
        for name in ('image', 'deck', 'region', 'country', 'refs'):
            self.assertEqual(result[name],story[name])
        self.assertEqual(result['paragraphs'][1], rest)

    def test_article_before_outlet(self):
        for source,title,lead,section in [
            ('techcabal', 'Bank employee costs rise', 'Banks face pressure on salaries.', '金融与市场'),
            ('bbc','Are bank customers safe?', 'Payments', '金融与市场'),
            ('techeu','A new platform', 'Opening accounts at banks is difficult.', '金融与市场'),
            ('techcabal','Search results change', 'Customers use AI Mode to find places.', '人工智能'),
            ('tecnoblog','Laboratório restringe IA', 'Ferramentas.', '人工智能'),
            ('eurostat','Occupational cancer cases in 2025', '', '健康与社会'),
            ('eurostat','Costs and expenses', '', '经济与数据'),
            ('techcrunch','New chip for data centres','Banks may eventually buy it.','科技与工程')]:
            self.assertEqual(editorial.classify(dict(source=source,hot_label=title,content=lead))[1],section)

    def test_editorial_tail_and_caveats(self):
        for tail,expect in [('公司计划明年完成验证，报道没有确认客户已经采用这项技术。',True),
                            ('如果需要厂商协助，相关支出将另计。',False),
                            ('融资金额未披露。',False)]:
            values=copydesk.PROSE['review_story'](dict(title='初创公司筹资',paragraphs=[tail]),None,date.today())
            self.assertEqual(any(v['label']=='编者式收尾' for v in values),expect)

    def test_separate_audit_never_changes_the_source(self):
        with TemporaryDirectory() as tmp:
            src, dest = Path(tmp)/'source', Path(tmp)/'results'
            card = dict(id=9,source='techcabal',hot_url='https://example.org/a',
                        hot_label='Bank salaries rise',content='Figures include £3m and £7m.')
            text = '有资料可供核实。'*18
            article = dict(id='9',packet=[9],title='两项支出',section='科技与工程',
                           paragraphs=[text],refs=[[1]],sources=[copydesk.source(card)],chart_check='unit_or_value')
            write(src/'issue.json',dict(articles=[article]))
            write(src/'snapshot.json',dict(cutoff='2026-12-14T10:00:00+00:00'))
            write(src/'candidates.json',[card])
            with self.assertRaisesRegex(ValueError,'ambiguous'):
                audit.examine(src,dest)
            with self.assertRaisesRegex(ValueError,'independent'):
                audit.examine(src,src)
            answer = dict(title=article['title'],paragraphs=[dict(text=text, refs=[1])],
                          chart=graph([('甲','3',1),('乙','7',1)],unit='百万英镑'))
            write(src/'responses/one.json',dict(data=answer))
            report = audit.examine(src,dest)
            self.assertEqual(report['initial_chart'],dict(bar=1))
            self.assertEqual(report['sections_changed'],1)
            self.assertEqual(read(src/'issue.json')['articles'][0],article)
            self.assertFalse((dest/'issue.json').exists())
