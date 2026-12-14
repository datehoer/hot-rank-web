"""No network. Exercise group validation, fallback, evidence hints and patch boundaries."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock
import base64
import json

from hotrank.press import art, charts, copydesk, coverage, editorial, gateway, packets, pipeline
from hotrank.press.__main__ import cache_only
from hotrank.press.records import read, write


def card(key, text=''):
    text = text or ('The river ferry opened on Monday. ' + ('Officials confirmed £4m in annual costs. ' * 5)
                    if key == 1 else 'The river ferry opened on Monday. ' + 'Reporter interviewed a passenger. ' * 7)
    return dict(id=key, source=f'press{key}', hot_label=f'News about river transport on route {key}',
                article_date='2026-12-14', article_kind='article', excerpt=text[:250], content=text,
                hot_url=f'https://news{key}.example.org/transport', category='business', section='经济与商业')


def suggestion(lead=1, other=2):
    return dict(lead=lead, other=other, lead_quote='The river ferry opened', other_quote='river ferry opened on Monday')


def result(lead=1, other=2):
    return dict(lead=lead, other=other, verdict='reporting', quote='Reporter interviewed a passenger',
                added='记者另行采访了一名乘客。')


class GroupTest(TestCase):
    def test_attachment_requires_both_quotes_and_a_new_contribution(self):
        for proposal, answer, status in (
            (suggestion(), result(), 'attached'),
            (suggestion(), result() | dict(quote='The river ferry opened on Monday'), 'unverified'),
            (suggestion(), result() | dict(verdict='copy'), 'copy'),
            (suggestion(), result() | dict(verdict='different'), 'different'),
            (suggestion(), result() | dict(quote='A completely made up detail'), 'unverified'),
            (suggestion() | dict(other_quote='Unsupported match'), result(), 'unsupported_quote'),
            (suggestion(other=True), result(), 'ineligible'),
            (suggestion(other=7), result(), 'ineligible')):
            with self.subTest(status=status):
                kept, bundles, audit = packets.group([card(1), card(2)], [proposal], lambda _: [answer])
                self.assertEqual(audit[0]['status'], status)
                self.assertEqual(len(kept), 1 if status in ('copy', 'attached') else 2)
                self.assertEqual(bool(bundles), status == 'attached')

    def test_wire_and_reprints_do_not_trigger_paid_review(self):
        for a,b in [(card(1) | dict(article_credit='Reuters staff'), card(2) | dict(article_credit='via Reuters')),
                    (card(1), card(2) | dict(source='press1')),
                    (card(1), card(2) | dict(hot_url='https://www.news1.example.org/different')),
                    (card(1), card(2) | dict(original_url=card(1)['hot_url'] + '?utm_source=rerun')),
                    (card(1), card(2,'Different introduction. ' + card(1)['content']))]:
            kept, groups, checks = packets.group([a,b], [suggestion()], Mock(side_effect=AssertionError))
            self.assertEqual(len(kept),1)
            self.assertFalse(groups)
            self.assertIn(checks[0]['status'], ('same_origin','same_host','near_copy','same_original_url'))

    def test_ambiguous_cycles_and_duplicate_answers_never_attach(self):
        a,b=card(1),card(2)
        for p in ([suggestion(), suggestion()], [suggestion(), suggestion(2,1)]):
            kept, groups, checks = packets.group([a,b], p, Mock(side_effect=AssertionError))
            self.assertFalse(groups)
            self.assertEqual(len(kept),2)
        self.assertFalse(packets.group([a,b], [suggestion()], lambda _: [result(), result()])[1])

    def test_program_writes_one_story_and_only_counts_cited_sources(self):
        cutoff = datetime.fromisoformat('2026-12-14T09:00:00-08:00')
        rows=[card(1), card(2)]
        for use_both in [True,False]:
            def client(**job):
                schema=job['schema']['properties']
                if 'companions' in schema:
                    data=dict(companions=[suggestion()])
                elif 'comparisons' in schema:
                    data=dict(comparisons=[result()])
                elif 'ids' in schema:
                    self.assertIn('support_titles', job['prompt'])
                    data=dict(ids=[1,2],exclude=[])
                else:
                    self.assertIn('reporting',job['prompt'])
                    data=dict(title='渡轮开通',paragraphs=[dict(text='渡轮开通了，乘客可在码头购票。'*10,
                                                       refs=[1,2] if use_both else [1])])
                return dict(data=data,model=job['model'])
            with TemporaryDirectory() as tmp:
                options=dict(cutoff=cutoff,slot='morning',number='011',count=1,reserves=1,draft_only=True)
                report=pipeline.produce(rows,tmp,client=client,**options)
                select=read(Path(tmp)/'selection.json')
                self.assertEqual(select['packets'],[[1,2]])
                self.assertEqual(select['reserve_packets'],[])
                self.assertEqual(report['quality']['multiple_offered'],1)
                self.assertEqual(report['quality']['multiple_cited'],int(use_both))
                self.assertEqual(report,pipeline.produce(rows,tmp,client=cache_only,**options))

    def test_pair_pass_failure_does_not_add_unconfirmed_evidence(self):
        def client(**job):
            schema=job['schema']['properties']
            if 'comparisons' in schema:
                raise gateway.ModelError('timeout')
            return dict(model=job['model'],data=dict(companions=[suggestion()]) if 'companions' in schema
                        else dict(ids=[1], exclude=[2]))
        with TemporaryDirectory() as tmp:
            plan=pipeline.produce([card(1),card(2)],tmp,cutoff=datetime.fromisoformat('2026-12-14T08:00:00-08:00'),
                                  slot='morning',number='010',client=client,select_only=True,count=1)
            self.assertEqual(plan['packets'],[[1]])
            self.assertEqual(plan['companions'][0]['status'],'unverified')
            self.assertIn('companions-1',plan['failures'])

    def test_cleared_supplement_cannot_bring_back_a_repeat(self):
        def client(**job):
            fields=job['schema']['properties']
            if 'items' in fields:
                data=dict(items=[dict(id=n,decision='new' if n==1 else 'repeat',proof='',reason='',
                                      previous='' if n==1 else 'old',country='',region='unknown') for n in (1,2)])
            elif 'pairs' in fields:
                data=dict(pairs=[])
            else:
                self.assertNotIn('companions',fields)
                data=dict(ids=[1],companions=[suggestion()])
            return dict(model='x',data=data)
        with TemporaryDirectory() as tmp:
            plan=pipeline.produce([card(1),card(2)],tmp,cutoff=datetime.fromisoformat('2026-12-14T08:00:00-08:00'),
                                  slot='morning',number='010',client=client,select_only=True,count=1,
                                  recent=[dict(key='old',title='旧报道',lead='之前已刊登',date='2026-12-13')])
            self.assertEqual(plan['packets'],[[1]])
            self.assertEqual(plan['reserves'],[])


class EvidenceTest(TestCase):
    def test_number_groups_do_not_mix_sources_or_scales(self):
        data=copydesk.evidence([card(1,'£4m, £5 million and $4bn. 35 percentage points.'),
                                card(2,'$13bn, 2% and 24 ounces. 21 ounces.')])
        groups=charts.hints(data)
        self.assertEqual({g['unit'] for g in groups},{'百万英镑','盎司'})
        self.assertTrue(all(row['ref']==g['source']+1 for g in groups for row in g['examples']))
        self.assertTrue(charts.supported('3.8','百万桶/日','3.8m \u200cbpd previously expected.'))
        self.assertTrue(charts.supported('2.5','百万桶/日','2.5m barrels per day.'))
        self.assertFalse(charts.supported('2.5','百万桶/日','2.5 billion barrels per day.'))
        self.assertFalse(charts.supported('2.5','百万桶/日','2.5m barrels in total.'))

    def test_revisions_may_only_modify_listed_fields(self):
        story=dict(title='新船首航', paragraphs=['首段','第二段'],refs=[[1],[2]])
        flags=[dict(position=2,label='套话',level='revise')]
        row=dict(position=2,text='修改后',refs=[2])
        merged=copydesk.merge_revision(story,flags,dict(changes=[row]))
        self.assertEqual(merged['paragraphs'][0],dict(text='首段',refs=[1]))
        self.assertEqual(story['paragraphs'][1],'第二段')
        for bad in [dict(changes=[]),dict(changes=[row,row]),dict(changes=[row],title='篡改'),
                    dict(changes=[row|dict(position=1)]),dict(changes=[row|dict(position=True)])]:
            with self.assertRaises(ValueError):
                copydesk.merge_revision(story,flags,bad)

    def test_caption_patch_cannot_change_numbers(self):
        story=dict(title='行业工资',paragraphs=['首段'],refs=[[1]],
                   chart_proposal=dict(rows=[{'ref':1,'value':'44'}],title='去年薪水',note='时期不明'))
        concerns=[dict(label='图表时段',position=0,level='revise')]
        caption=dict(title='月薪',note='统计期间不明')
        merged=copydesk.merge_revision(story,concerns,dict(caption=caption))
        self.assertEqual(merged['chart']['rows'],story['chart_proposal']['rows'])
        with self.assertRaises(ValueError):
            copydesk.merge_revision(story,concerns,dict(caption=caption|dict(rows=[])))

    def test_separate_precision_and_dst_age(self):
        cutoff=datetime.fromisoformat('2026-12-14T13:00:00-08:00')
        self.assertEqual(editorial.age_bucket(dict(article_date='2026-12-14'),cutoff),'date_only')
        self.assertEqual(editorial.age_bucket(dict(article_published_at='broken',feed_published_at='2026-12-14T06:00Z'),cutoff),'12_to_24h')
        self.assertEqual(editorial.age_bucket({},cutoff),'unknown')

    def test_identical_image_requests_are_coalesced_even_with_workers(self):
        answer=Mock(return_value=dict(data=base64.b64encode(b'\x89PNG\r\n\x1a\n').decode()))
        articles=[dict(id=str(i),title='新船',paragraphs=['渡轮开通。']) for i in (1,2,3)]
        with TemporaryDirectory() as tmp:
            issue={}
            self.assertFalse(art.illustrate_issue(Path(tmp),issue,articles,'image',answer,workers=3))
            self.assertEqual(answer.call_count,1)
            self.assertEqual(issue['cover'],articles[2]['image'])
            self.assertEqual(len(read(Path(tmp)/'artwork.json')),3)

    def test_offline_coverage_retains_empty_sources_and_rejects_mismatched_snapshots(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)
            cutoff='2026-12-14T13:00:00-08:00'
            (p/'sources.jsonl').write_text(json.dumps(card(1))+'\n')
            write(p/'sources.report.json',dict(cutoff=cutoff,sources={'press1':dict(article=1),
                 'indianexpress_business':dict(index_SafeFetchError=1),'indianexpress_technology':dict(index_SafeFetchError=1)}))
            write(p/'run/snapshot.json',dict(cutoff=cutoff))
            write(p/'run/candidates.json',[card(1)])
            write(p/'run/selection.json',dict(recommended=[1]))
            write(p/'history.json',dict(previous=[]))
            write(p/'run/issue.json',dict(articles=[dict(id='1',sources=[copydesk.source(card(1))])]))
            rows=coverage.report(p)
            self.assertEqual(rows[0]['索引错误'],2)
            self.assertEqual(rows[1]['原刊实际引用篇数'],1)
            coverage.export(rows,p/'out.csv')
            with self.assertRaises(FileExistsError):
                coverage.export(rows,p/'out.csv')
            write(p/'run/snapshot.json',dict(cutoff='2026-12-14T14:00:00-08:00'))
            with self.assertRaises(ValueError):
                coverage.report(p)
