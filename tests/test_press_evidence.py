"""Frozen source, table citation and offline replay checks. No collector or model I/O."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from hotrank.press import copydesk
from hotrank.press.records import fingerprint


def paper():
    return dict(source='nature_research', hot_url='https://example.org/article', id=1,
                section='论文', category='tech', hot_label='Paper', content='First line\nSecond line',
                article_date='2026-12-01', reason='test', excerpt='First',
                tables=[{'caption': 'test', 'rows': [['test', 'baseline'], ['7', '25']]}],
                fulltext_version='submittedVersion', fulltext_url='https://arxiv.org/abs/1212.3030v1',
                content_status='preprint')


def dataset():
    return dict(source='bls_data', article_kind='dataset', id=20, hot_label='Unemployment rate',
                hot_url='https://example.org/data', content='Series description',
                period='2026-11', unit='percent', series_id='LNS14000000', seasonally_adjusted=True,
                tables=[dict(caption='Unemployment rate', series_id='LNS14000000', unit='percent',
                             seasonally_adjusted=True, rows=[
                                 dict(period='2026-11', value='4.30', footnotes=[dict(text='Preliminary')]),
                                 dict(period='2026-10', value='4.2', footnotes=[]),
                                 dict(period='2026-09', value=None, footnotes=[dict(text='Unavailable')])])])


def payload(job):
    return json.loads(job['prompt'].splitlines()[-1])


class ManuscriptTest(TestCase):
    def test_citation_points_to_read_version_and_identifies_journal(self):
        for status, version, label in [('preprint', 'submittedVersion', '预印本'),
                                       ('accepted_manuscript', 'acceptedVersion', '作者接收稿')]:
            row = dict(paper(), content_status=status, fulltext_version=version, event_key='doi',
                       version_note='The published abstract has a different sample size.')
            job = copydesk.writing([row], False, 'long', 'short')
            context = payload(job)['sources'][0]
            story = copydesk.checked_story([row], dict(
                title='研究小组公布进展', paragraphs=[dict(text='团队记录了来自不同地点的观测结果。' * 8, refs=[1])]))
            link = story['sources'][0]
            for entry in (link, context):
                self.assertEqual(entry['url'], row['fulltext_url'])
                self.assertEqual(entry['journal_url'], row['hot_url'])
                self.assertEqual(entry['journal_date'], row['article_date'])
                self.assertEqual(entry['date'], '')
                self.assertIn(label, entry['name'])
                for field in ('event_key', 'fulltext_url', 'content_status', 'fulltext_version', 'version_note'):
                    self.assertEqual(entry[field], row[field])
            self.assertIn('版本差异', job['system'])
            self.assertIn('不得补写确认', job['system'])

    def test_ordinary_reference_and_unsafe_manuscript_link(self):
        ordinary = dict(source='bbc', article_date='2026-01-01', hot_url='https://example.org/story',
                        content_status='complete')
        self.assertEqual(copydesk.source(ordinary), dict(name='BBC News', date='2026-01-01',
                                                         url=ordinary['hot_url']))
        for unsafe in ('javascript:evil()', 'https://a:password@example.org',
                       'https://example.org/?access_token=secret', 'https://[bad'):
            link = copydesk.source(dict(paper(), fulltext_url=unsafe))
            self.assertEqual(link['url'], paper()['hot_url'])
            self.assertNotIn('fulltext_url', link)
            self.assertIn('预印本', link['name'])

    def test_classic_checkpoint_prompts_match_pre_table_jobs(self):
        # Hash the prompt only, so future prose-guide edits need not change this test.
        cards = [paper()]
        jobs = [copydesk.selection(cards, 1, 'small', classic=True),
                copydesk.writing(cards, False, 'long', 'short', classic=True),
                copydesk.revision(cards, False, 'long', 'short', None,
                                  dict(title='Test', paragraphs=['abc'], refs=[[1]]),
                                  [dict(position=1, label='issue', level='revise')], classic=True)]
        self.assertEqual([fingerprint(job['prompt']) for job in jobs], [
            'e3aaa73ce100af313a73cf73e1e7f8823ba6f3e3fa6da24cbcc35c7b6acdbadd',
            '73b7b1708365d83987e16aa5d0eae7a9b5b456436b0195dacb09f3cc38bc0ce2',
            'fa63f062e6858fb322a9aa70b2f3234fbb05e4a89678c8f71a2c71b74103c12a'])
        job = copydesk.selection(cards, 1, 'small', recent=[dict(title='旧闻')])
        self.assertIn('迟到', job['prompt'])
        self.assertIn('合辑', job['prompt'])
        self.assertIn('confirmed', job['schema']['required'])


class TableEvidenceTest(TestCase):
    def test_prompt_proof_and_chart_use_same_numbered_observations(self):
        rows = [paper(), dataset()]
        job = copydesk.writing(rows, True, 'long', 'short')
        packet = payload(job)
        material = packet['material']
        self.assertEqual(material, copydesk.evidence(rows))
        self.assertEqual(material[:3], copydesk.evidence(rows, classic=True))
        self.assertEqual([x['id'] for x in material], list(range(1, 8)))
        self.assertEqual([x['source'] for x in material], [0, 0, 1, 0, 1, 1, 1])
        self.assertEqual(packet['sources'][1]['kind'], 'dataset')
        self.assertIn('不能证明本期事件', job['system'])
        self.assertIn('Preliminary', material[4]['text'])
        self.assertIn('2026-10', material[5]['text'])
        self.assertIsNone(json.loads(material[6]['text'])['row']['value'])
        self.assertIn('Unavailable', material[6]['text'])
        chart = dict(kind='bar', title='美国失业率', unit='%', note='季调后', rows=[
            dict(label='11月', value='4.30', ref=5), dict(label='10月', value='4.2', ref=6)])
        draft = dict(title='失业率变动', paragraphs=[dict(text='统计局公布了最新一批月度数据。' * 8,
                                                        refs=[1, 5, 6])], chart=chart)
        story = copydesk.checked_story(rows, draft)
        self.assertEqual(story['chart_check'], 'bar')
        self.assertEqual(story['sources'][1]['url'], rows[1]['hot_url'])
        revision = copydesk.revision(rows, True, 'long', 'short', None, story,
                                     [dict(position=1, label='issue', level='revise')])
        self.assertEqual(payload(revision)['material'], material)
        draft['paragraphs'][0]['refs'] = [5]
        with self.assertRaisesRegex(ValueError, 'primary material'):
            copydesk.checked_story(rows, draft)

    def test_preserve_headers_spans_and_footnotes_without_truncating_cells(self):
        table = dict(caption='Inflation', units='percent', url='https://example.org/series',
                     footnotes='Seasonally adjusted', spans=[[0, 1, '1', '2']],
                     rows=[['', 'Period'], ['City', '2025', '2026']] + [['B', '1.25', '2.77']] * 100)
        row = dict(paper(), tables=[table] * 100)
        entries = copydesk.evidence([row])[2:]
        self.assertEqual(len(entries), 3)
        self.assertLessEqual(sum(len(e['text']) for e in entries), 6600)
        excerpt = json.loads(entries[0]['text'])
        for key in ('caption', 'units', 'footnotes', 'spans', 'url'):
            self.assertEqual(excerpt[key], table[key])
        self.assertEqual(excerpt['rows'], table['rows'][:16])

    def test_malformed_rows_and_private_metadata_are_never_dumped(self):
        row = dataset()
        table = row['tables'][0]
        table.update(url='https://example.org/?api_key=PRIVATE', request={'secret': 'PRIVATE'})
        table['rows'][0].update(registrationkey='PRIVATE', headers={'authorization': 'PRIVATE'})
        row['tables'].extend([{'rows': [['api_key=PRIVATE'], ['PRIVATE']]},
                              {'rows': [['value'], ['123' * 1000]]}])
        data = copydesk.evidence([row])
        self.assertNotIn('PRIVATE', json.dumps(data))
        self.assertEqual(len(data), 4)

    def test_standalone_proof_loads_supplements_and_tracks_exact_ref(self):
        checker = copydesk.SKILL / 'scripts' / 'check_prose.py'
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'candidates.json').write_text(json.dumps([paper()]))
            (folder / 'supplements.json').write_text(json.dumps([dataset()]))
            article = dict(title='失业率', packet=[1, 20], paragraphs=['失业率为4.2%。'], refs=[[6]])
            for ref, result in [(6, '有 0 处'), (5, '数字缺据'), (8, '引用错位')]:
                article['refs'] = [[ref]]
                (folder / 'issue.json').write_text(json.dumps(dict(date='2026-12-12', articles=[article]),
                                                            ensure_ascii=False))
                proc = subprocess.run([sys.executable, str(checker), 'issue.json', '--candidates',
                                       'candidates.json'], cwd=folder, check=True, capture_output=True, text=True)
                self.assertIn(result, proc.stdout)
