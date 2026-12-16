"""Verify stored editorial packets without fetching or rerunning selection."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from hotrank.press import audit, copydesk, coverage
from hotrank.press.records import read, write


class SupplementReportTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.issue = Path(folder.name) / 'issue'
        self.run = self.issue / 'run'
        self.output = Path(folder.name) / 'inspection'
        self.lead = dict(id=1, source='nature_research', section='科学研究',
                         hot_label='Employment and remote work', hot_url='https://nature.example/report',
                         content='Researchers compared interviews with household surveys. ' * 4,
                         fulltext_url='https://arxiv.org/abs/2601.12345v2', fulltext_version='submittedVersion',
                         content_status='preprint', event_key='study')
        self.extra = dict(id=42, source='bls_data', article_kind='dataset', hot_label='Unemployment rate',
                          hot_url='https://data.example/rate', series_id='UNEMP', unit='percent',
                          content='The survey is conducted every month.',
                          tables=[dict(rows=[dict(period='2026-11', value='4.30')])])
        self.text = '研究人员将逐户访问得到的记录与劳工统计部门发布的月度调查结果进行对照。' * 4
        self.article = dict(id='1', packet=[1, 42], title='就业调查', section='科学研究',
                            paragraphs=[self.text], refs=[[1, 3]],
                            sources=[copydesk.source(c) for c in (self.lead, self.extra)])
        self.cutoff = '2026-12-16T08:00:00-08:00'
        write(self.run / 'snapshot.json', dict(cutoff=self.cutoff, newsroom=2))
        write(self.run / 'candidates.json', [self.lead])
        write(self.run / 'supplements.json', [self.extra])
        write(self.run / 'selection.json', dict(recommended=[1]))
        write(self.run / 'issue.json', dict(articles=[self.article]))
        write(self.issue / 'sources.report.json', dict(cutoff=self.cutoff, sources={}))
        (self.issue / 'sources.jsonl').write_text(json.dumps(self.lead) + '\n', encoding='utf-8')

    def test_preprint_and_supplemental_observation_count_once_each(self):
        results = {r['来源']: r for r in coverage.report(self.issue)}
        self.assertEqual(set(results), {'nature_research', 'bls_data'})
        for key, expected in [('nature_research', (1, 0, 1, 1)), ('bls_data', (0, 1, 0, 0))]:
            summary = results[key]
            self.assertEqual(tuple(summary[k] for k in ('原候选', '补充材料', '原推荐', '原刊主稿')), expected)
            self.assertEqual(summary['原刊实际引用篇数'], 1)
        report = audit.examine(self.run, self.output)
        self.assertEqual((report['candidates'], report['supplements']), (1, 1))
        self.assertEqual(read(self.output / 'audit.json')[0]['packet'], [1, 42])
        write(self.run / 'supplements.json', [dict(self.extra, content='A different description')])
        with self.assertRaisesRegex(ValueError, 'inputs changed'):
            audit.examine(self.run, self.output)

    def test_legacy_version_keeps_journal_citation_and_prose_only(self):
        write(self.run / 'snapshot.json', dict(cutoff=self.cutoff))
        (self.run / 'supplements.json').unlink()
        old = dict(self.article, refs=[[1]], packet=[1], sources=[copydesk.source(self.lead, classic=True)])
        write(self.run / 'issue.json', dict(articles=[old]))
        [summary] = coverage.report(self.issue)
        self.assertEqual((summary['补充材料'], summary['原刊实际引用篇数']), (0, 1))
        self.assertEqual(audit.examine(self.run, self.output)['articles'], 1)
        with patch.object(audit.pipeline, '_proof', return_value=(
                None, None, dict(action='rejected', final=[]))) as proof:
            with self.assertRaises(audit.pipeline.Incomplete):
                audit.examine(self.run, self.output, client=lambda **kw: self.fail('unexpected request'))
            self.assertTrue(proof.call_args.kwargs['classic'])

    def assert_rejected(self):
        with self.assertRaises(ValueError):
            coverage.report(self.issue)
        with self.assertRaises(ValueError):
            audit.examine(self.run, self.output)

    def test_no_silent_overwrite_or_duplicate_packet_ids(self):
        for extras in [[self.lead], [self.extra] * 2, [dict(self.extra, id=True)], [dict(self.extra, id='42')]]:
            with self.subTest(extras=extras):
                write(self.run / 'supplements.json', extras)
                self.assert_rejected()
        write(self.run / 'supplements.json', [self.extra])
        for packet in ([1, 42, 42], [1, 9], [42, 1], [True, 42], []):
            with self.subTest(packet=packet):
                write(self.run / 'issue.json', dict(articles=[dict(self.article, packet=packet)]))
                self.assert_rejected()
        write(self.run / 'issue.json', dict(articles=[self.article, self.article]))
        self.assert_rejected()

    def test_cited_journal_and_manuscript_must_belong_to_the_same_source(self):
        for bad in [dict(journal_url=self.extra['hot_url']),
                    dict(fulltext_url=self.lead['fulltext_url'].replace('v2', 'v1'))]:
            with self.subTest(bad=bad):
                self.article['sources'][0] = copydesk.source(self.lead) | bad
                write(self.run / 'issue.json', dict(articles=[self.article]))
                self.assert_rejected()
