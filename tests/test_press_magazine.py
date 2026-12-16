"""Magazine mode adds a reported ending without modifying older editions."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from hotrank.press import closing, editorial, pipeline, records
from hotrank.press.__main__ import cache_only


CUTOFF = datetime.fromisoformat('2026-12-16T01:15:00-08:00')


def material(i, *, feature=False):
    title = 'A teacher opens a dance school' if feature else 'New railway line'
    return dict(source='bbc', hot_label=f'{title} {i}', hot_url=f'https://example.org/news/{i}',
                article_date='2026-12-15', content=title + f' {i}.\n' + 'An original report. ' * 70)


class MagazineTest(TestCase):
    def test_pool_respects_history_and_rejects_duplicates_and_unsuitable_news(self):
        rows = [material(i, feature=True) for i in range(1, 10)]
        rows[4]['article_kind'] = 'abstract'
        rows[5]['hot_label'] = 'School shooting'
        rows[6]['content'] = 'Short report.'
        cards = [dict(editorial.make_card(rows[0], CUTOFF), id=1)]
        more = closing.expand(rows + rows, cards, CUTOFF, [rows[1]['hot_url']])
        self.assertEqual([x['id'] for x in more], [2, 3, 4, 5])
        self.assertEqual({x['hot_url'] for x in more}, {rows[i]['hot_url'] for i in (2, 3, 7, 8)})
        self.assertEqual(closing.expand(rows, cards, CUTOFF, [], limit=0), [])

    def test_ending_is_optional_and_does_not_displace_cover(self):
        lead, desk, spare, extra = [dict(id=i) for i in range(1, 5)]
        main, backup = [lead, desk], [spare]
        options = main + backup + [extra]
        for invalid in ([True, 1, -1, 22], []):
            self.assertEqual(closing.place(main, backup, options, invalid, 2, 1), (main, backup, None))
        self.assertEqual(closing.place(main, backup, options, [4], 2, 1), ([lead, extra], [desk], 4))
        self.assertEqual(closing.place(main, backup, options, [3], 2, 1), ([lead, spare], [desk], 3))
        self.assertEqual(closing.place(main, backup, options, [2], 2, 1), (main, backup, 2))

    def test_new_issue_replays_without_paid_requests_with_a_distinct_final_slot(self):
        jobs = []

        def client(**job):
            jobs.append(job)
            if 'ids' in job['schema']['properties']:
                data = dict(ids=[3] if '末篇编辑' in job['system'] else [1, 2])
            else:
                data = dict(title='小镇舞蹈学校', paragraphs=[dict(text='孩子们在舞蹈学校排练。' * 12, refs=[1])])
            return dict(model=job['model'], data=data)

        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            rows = [material(1), material(2), material(3, feature=True)]
            opts = dict(cutoff=CUTOFF, slot='morning', number='008', count=2, limit=2, reserves=1,
                        magazine=True, full_window=True, draft_only=True)
            # Supply two ordinary news items first, then a feature clearly outside their ranking.
            rows[-1]['article_date'] = '2026-12-10'
            result = pipeline.produce(rows, folder, client=client, **opts)
            draft = records.read(folder / 'draft.json')
            self.assertEqual(draft['variant'], '自动版')
            self.assertEqual(draft['articles'][-1]['section'], '最后一页')
            self.assertEqual(records.read(folder / 'snapshot.json')['newsroom'], 3)
            self.assertTrue(any('这是本期末篇' in j['system'] for j in jobs))
            self.assertEqual(pipeline.produce(rows, folder, client=cache_only, **opts), result)
            with self.assertRaisesRegex(ValueError, 'snapshot'):
                pipeline.produce(rows, folder, client=cache_only, **(opts | dict(magazine=False)))
