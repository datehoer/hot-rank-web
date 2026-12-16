"""Frozen, synthetic material only. Search returns suggestions for review."""
from copy import deepcopy
from datetime import datetime
from unittest import TestCase

from hotrank.press import chiefresearch, editorial


CUTOFF = datetime.fromisoformat('2026-09-10T10:00:00+00:00')


def report(source, title, text, **extra):
    return dict(source=source, hot_url=f'https://{source}.example/news',
                hot_label=title, article_published_at='2026-09-10T07:00:00Z',
                content=text) | extra


class ChiefSearchTest(TestCase):
    def setUp(self):
        a = report('paper', 'Why the railway inspection was delayed',
                   'The driver described a long wait outside the station. ' * 22
                   + 'Ada Murray visited the hillside railway inspection site near the tunnel.')
        self.lead = dict(editorial.make_card(a, CUTOFF), id=1)
        self.other = report('regional', 'Results of the railway inspection',
                            'Inspectors released their findings from a three-day visit. ' * 18
                            + 'Ada Murray said the hillside tunnel would reopen on schedule.')
        self.unused = dict(editorial.make_card(self.other, CUTOFF), id=2)

    def search(self, *rows, lead=None, cards=None, bundles=None, previous=(), allowed=(), cap=12):
        lead = lead or self.lead
        return chiefresearch.search(list(rows), cards or [lead], bundles or [[lead]], CUTOFF,
                                    previous, allowed_ids=set(allowed), cap=cap)

    def test_recovers_body_names_and_reserves_every_candidate_id(self):
        blocked = dict(self.unused, id=8, hot_url='https://retired.example/item',
                       content='Unrelated and retired. ' * 10)
        frozen = deepcopy((self.lead, self.other, blocked))
        args = dict(cards=[self.lead, blocked])
        pairs = self.search(self.other, **args)
        self.assertEqual([(a['id'], b['id']) for a, b in pairs], [(1, 9)])
        self.assertEqual(self.search(self.other, **args), pairs)
        self.assertEqual(frozen, (self.lead, self.other, blocked))
        self.assertFalse(self.search(self.other | dict(content='A new railway inspection. ' * 12)))
        self.assertFalse(self.search(self.other, cap=0))

    def test_unused_requires_clearance_and_assigned_or_retired_cannot_reenter(self):
        cards = [self.lead, self.unused]
        args = dict(cards=cards, allowed={1, 2})
        pairs = self.search(self.other, **args)
        self.assertEqual([b['id'] for _, b in pairs], [2])
        self.assertFalse(self.search(self.other, cards=cards))
        alias = self.other | dict(hot_url='https://alias.example/item', canonical_url=self.other['hot_url'])
        self.assertFalse(self.search(alias, cards=cards))
        self.assertFalse(self.search(alias, bundles=[[self.lead], [self.unused]], **args))
        self.assertFalse(self.search(self.other, previous=[self.other['hot_url'] + '?utm_source=feed'], **args))
        self.assertFalse(self.search(self.other | dict(event_key='same'),
                                     previous=[[self.other['hot_url'], 'same']]))
        self.assertFalse(self.search(self.other, bundles=[[self.lead] * 4]))
        for field in ('development', 'companion_role'):
            self.assertFalse(self.search(self.other, cards=[self.lead, self.unused | {field: 'old'}],
                                         allowed={2}))

    def test_excludes_bad_clocks_unsuitable_sources_and_syndication(self):
        for fields in (dict(fetched_at='2026-09-10T10:01:00Z'), dict(fetched_at='2026-09-10T05:00:00Z'),
                       dict(article_published_at=CUTOFF.isoformat()), dict(article_published_at=None),
                       dict(article_kind='abstract'), dict(content_status='lead'), dict(content_status='retracted'),
                       dict(content_status='preprint'), dict(article_kind='roundup'),
                       dict(hot_url='https://paper.example/other'), dict(original_url=self.lead['hot_url']),
                       dict(content='New intro\n' + self.lead['content'])):
            self.assertFalse(self.search(self.other | fields), fields)
        self.assertFalse(self.search(self.other | dict(article_credit='Associated Press'),
                                     lead=self.lead | dict(article_credit='AP')))
        older = self.other | dict(article_published_at='2026-09-07T03:00:00Z')
        self.assertTrue(self.search(older))
        self.assertFalse(self.search(older, lead=self.lead | dict(development='Confirmed update')))

    def test_same_publisher_needs_distinct_statistics_and_is_marked_as_context(self):
        lead = self.lead | dict(hot_label='Unions approve rotation 4x3',
                                content='The unions supported the proposal. ' * 8 + 'Rotation 4x3 replaces 6x1.')
        other = report('paper', 'Survey of businesses using rotation 4x3',
                       'Surveyors collected data on staffing by region. ' * 8
                       + 'They compared rotation 4x3 and 6x1.', hot_url='https://paper.example/stats')
        self.assertFalse(self.search(other, lead=lead))
        stats = other | dict(content=other['content'] + ' Of 35,000 employers, 42.5% switched.')
        pairs = self.search(stats, lead=lead)
        self.assertTrue(pairs[0][1]['same_publisher'])
        self.assertNotIn('same_publisher', stats)
        self.assertFalse(self.search(stats | dict(content=lead['content'] + ' 22% vs 34%'), lead=lead))
        self.assertFalse(self.search(stats | dict(article_credit='Reuters'), lead=lead))

    def test_dataset_requires_matching_indicator_and_usable_observations(self):
        lead = self.lead | dict(hot_label='BLS releases monthly CPI-U')
        series = report('bls_data', 'CPI-U', 'Price index measurements', article_kind='dataset',
                        tables=[dict(rows=[dict(period='2026-08', value='160.2')])])
        self.assertEqual(self.search(series, lead=lead)[0][1]['source'], 'bls_data')
        self.assertFalse(self.search(series))
        for fields in (dict(tables=[]), dict(tables=[dict(rows=[dict(note='No data')])]),
                       dict(source='hkexnews'), dict(article_published_at=CUTOFF.isoformat())):
            self.assertFalse(self.search(series | fields, lead=lead))

    def test_one_owner_per_item_and_one_suggestion_per_publisher(self):
        other = self.other | dict(hot_url='https://regional.example/another',
                                  content='A second account. ' + self.other['content'])
        additional = self.other | dict(hot_url='https://third.example/story', source='third',
                                       content='A completely different report of the day. ' * 6
                                       + 'Ada Murray surveyed the railway tunnel on the hillside.')
        second = self.lead | dict(id=2, source='monthly', hot_url='https://monthly.example/rail')
        pairs = self.search(self.other, other, additional, cards=[self.lead, second],
                            bundles=[[self.lead], [second]])
        self.assertEqual(len(pairs), 2)
        self.assertEqual({b['source'] for _, b in pairs}, {'regional', 'third'})
        self.assertEqual(len(self.search(self.other, additional, cap=1)), 1)
        uncredited = other | dict(source='syndicate', hot_url='https://syndicate.example/rail')
        self.assertEqual(len(self.search(self.other, uncredited)), 1)
