"""Full-window nominations, editorial roles and exact offline replay, without a gateway."""
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from hotrank.press import continuity, editorial, gateway, pipeline, research
from hotrank.press.__main__ import cache_only
from hotrank.press.records import fingerprint, read, write


CUTOFF = datetime.fromisoformat('2026-12-15T23:00:00-08:00')
FLASH = 'models/gemini-3.8-flash'


def article(index, **fields):
    return dict(dict(source=f'news{index}', hot_label=f'Newsroom coverage {index}',
                     hot_url=f'https://site{index}.example.org/story', article_kind='article',
                     article_published_at='2026-12-15T18:00:00-08:00',
                     content=(f'Reporter {index} has interviewed a local resident about a new project. ' * 5)),
                **fields)


def material():
    a = article(1, hot_label='Skydive 可以边听指令边操作电脑',
                content='记者实测了 Skydive 在应用中的表现。' + '在操作桌面时也可以切换输入方式。' * 20)
    b = article(2, hot_label='Meet Skydive', source='openai',
                content='Skydive is available on the desktop. ' + 'This preview requires a paid plan. ' * 10)
    return a, b


def confirm(pairs):
    return [dict(lead=a['id'], other=b['id'], verdict='document',
                 quote='This preview requires a paid plan.', added='官方公告说明了试用资格。') for a, b in pairs]


class ResearchTest(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.a, self.b = material()
        self.lead = dict(editorial.make_card(self.a, CUTOFF), id=1)
        self.kw = dict(slot='evening', number='007', count=1, reserves=0,
                       cutoff=CUTOFF, limit=1, select_only=True, full_window=True)

    def propose(self, b, **kw):
        return research.propose([self.a, b], [self.lead], [[self.lead]], CUTOFF, kw.get('previous', []))

    def test_rare_product_name_finds_official_copy_outside_the_180(self):
        pairs = self.propose(self.b)
        self.assertEqual([(a['id'], b['id']) for a, b in pairs], [(1, 2)])
        bundle = [self.lead]
        cards, checks = research.combine([bundle], pairs, confirm)
        self.assertEqual(checks[0]['status'], 'attached')
        self.assertIn('skydive', checks[0]['terms'])
        self.assertEqual(cards[0]['companion_role'], 'document')
        self.assertEqual(bundle[1]['hot_url'], self.b['hot_url'])

    def test_cannot_rescue_prior_future_same_origin_roundup_or_screened_out_material(self):
        for update in [dict(article_kind='abstract'), dict(article_kind='lead'), dict(source='news1'),
                       dict(hot_label='早报｜Skydive、市场指数和天气'), dict(content_status='retracted'),
                       dict(fetched_at='2026-12-16T00:00:00-08:00'),
                       dict(article_published_at=CUTOFF.isoformat()), dict(content=self.a['content'])]:
            self.assertEqual(self.propose(self.b | update), [], update)
        self.assertFalse(self.propose(self.b, previous=[self.b['hot_url']]))
        other = dict(editorial.make_card(self.b, CUTOFF), id=2)
        self.assertFalse(research.propose([self.a, self.b], [self.lead, other], [[self.lead]], CUTOFF, []))

    def test_quote_or_unique_decision_required_and_packet_capped(self):
        pairs = self.propose(self.b)
        for reply in ([], confirm(pairs)*2, [confirm(pairs)[0] | dict(quote='This is not there')]):
            bundle = [self.lead]
            cards, checks = research.combine([bundle], pairs, lambda pairs: reply)
            self.assertEqual((cards, checks[0]['status'], len(bundle)), ([], 'unverified', 1))
        self.assertFalse(research.propose([self.b], [self.lead], [[self.lead] * 4], CUTOFF, []))
        self.assertFalse(research.propose([self.b], [self.lead], [[self.lead | dict(development='x')]], CUTOFF, []))

    def test_only_related_dataset_can_be_reviewed_and_never_leads(self):
        lead = self.lead | dict(hot_label='BLS releases CPI-U for November')
        data = article(2, source='bls_data', article_kind='dataset', hot_label='CPI-U',
                       content='November CPI-U was 108.4, seasonally adjusted.',
                       tables=[{'rows': [{'period': '2026-11', 'value': '108.4'}]}])
        self.assertFalse(editorial.prepare([data], cutoff=CUTOFF))
        self.assertFalse(self.propose(data))
        pairs = research.propose([data], [lead], [[lead]], CUTOFF, [])
        self.assertEqual(pairs[0][1]['article_kind'], 'dataset')
        for fields in (dict(tables=[]), dict(source='hkexnews'), dict(article_published_at=CUTOFF.isoformat())):
            self.assertFalse(research.propose([data | fields], [lead], [[lead]], CUTOFF, []))

    def test_whole_window_frozen_and_no_unreviewed_screen_leak(self):
        def answer(**job):
            self.assertEqual(job['model'], FLASH)
            fields = job['schema']['properties']
            if 'items' in fields:
                c = json.loads(job['prompt'].splitlines()[-1])['candidates'][0]
                verdict = 'new' if c['id'] == 1 else 'repeat'
                data = dict(items=[dict(id=c['id'], decision=verdict, proof='', country='',
                                        previous='', region='unknown', reason='')])
            else:
                self.assertIn('ids', fields)
                data = dict(ids=[1], exclude=[], confirmed=[])
            return dict(model=job['model'], data=data)
        recent = [dict(key='006-1', title='其他文章', date='2026-12-15', lead='已刊内容')]
        # Make the document older to ensure the lead remains first with a one-card limit.
        b = self.b | dict(article_published_at='2026-12-11T12:00:00+00:00')
        plan = pipeline.produce([self.a, b], self.folder, client=answer, chooser=FLASH, recent=recent, **self.kw)
        self.assertEqual(plan['packets'], [[1]])
        self.assertEqual(plan['research'][0]['status'], 'not_cleared')
        self.assertEqual(read(self.folder/'supplements.json'), [])
        with self.assertRaisesRegex(ValueError, 'snapshot'):
            pipeline.produce([self.a, b | dict(content='changed' * 60)], self.folder, client=answer,
                             chooser=FLASH, recent=recent, **self.kw)

    def test_review_role_attached_and_frozen_replay(self):
        b = self.b | dict(article_published_at='2026-12-11T12:00:00+00:00')
        def answer(**job):
            if 'ids' in job['schema']['properties']:
                self.assertEqual(job['model'], FLASH)
                data = dict(ids=[1], exclude=[])
            else:
                self.assertEqual(job['model'], 'sol')
                self.assertIn('comparisons', job['schema']['properties'])
                data = dict(comparisons=confirm([(dict(id=1), dict(id=2))]))
            return dict(model=job['model'], data=data)
        kwargs = self.kw | dict(chooser=FLASH, reviewer='sol')
        plan = pipeline.produce([self.a, b], self.folder, client=answer, **kwargs)
        self.assertEqual(plan['packets'], [[1, 2]])
        self.assertEqual(read(self.folder/'supplements.json')[0]['id'], 2)
        self.assertEqual(plan, pipeline.produce([self.a, b], self.folder, client=cache_only, **kwargs))

    def test_paid_fallback_is_scoped_to_chooser_and_replays_without_retry(self):
        client = Mock(side_effect=[gateway.ModelError('HTTP 404'),
                                   dict(model='backup', data=dict(ids=[1], exclude=[]))])
        kwargs = self.kw | dict(chooser=FLASH, fallback='backup')
        plan = pipeline.produce([self.a], self.folder, client=client, **kwargs)
        self.assertEqual([c.kwargs['model'] for c in client.call_args_list], [FLASH, 'backup'])
        self.assertEqual(plan['fallbacks'][0]['error'], 'HTTP 404')
        self.assertEqual(plan, pipeline.produce([self.a], self.folder, client=cache_only, **kwargs))
        with self.assertRaises(pipeline.Incomplete):
            pipeline.produce([self.a], self.folder, client=cache_only, **(kwargs | dict(fallback='different')))

    def test_historical_replay_uses_frozen_cards_without_new_calls(self):
        old = dict(self.lead, reason='original time string')
        write(self.folder/'candidates.json', [old])
        write(self.folder/'snapshot.json', dict(number='007', date=CUTOFF.date().isoformat(),
              cutoff=CUTOFF.isoformat(), slot='evening', candidates=fingerprint([old])))
        kwargs = self.kw | dict(full_window=False)
        with patch.object(editorial, 'prepare', side_effect=AssertionError('historical re-ranking')):
            result = pipeline.produce([self.a], self.folder, **kwargs)
            self.assertEqual(result['packets'], [[1]])
        self.assertNotIn('newsroom', read(self.folder/'snapshot.json'))
        with self.assertRaisesRegex(ValueError, 'snapshot source changed'):
            pipeline.produce([self.a | dict(content='changed')], self.folder, **kwargs)

    def test_both_paper_addresses_prevent_republication(self):
        write(self.folder/'issue.json', dict(number='006', articles=[dict(title='报道', paragraphs=['正文'],
            sources=[dict(url='https://arxiv.org/abs/1234.56789v1', journal_url='https://journal.org/doi')])]))
        prev, _ = continuity.history([self.folder/'issue.json'])
        self.assertEqual(len(prev), 2)
        for url in ['https://arxiv.org/abs/1234.56789v2', 'https://journal.org/doi']:
            self.assertFalse(editorial.prepare([self.a | dict(hot_url=url)], cutoff=CUTOFF, previous=prev))


class SecondPassTest(TestCase):
    """Exercise independent history clearance and same-event review without a model."""

    def setUp(self):
        self.lead = dict(editorial.make_card(article(
            54, hot_label="UK's CMA orders WhatsApp to allow other AI agents",
            content='A business owner described losing access to a messaging app. ' * 6
                    + 'The CMA ordered access for third-party assistants on WhatsApp.'), CUTOFF), id=54)
        self.document = dict(editorial.make_card(article(
            157, source='uk_cma', hot_label='Investigation into WhatsApp third-party assistants',
            article_published_at='2026-12-09T09:00:00Z',
            content='The CMA is investigating access to WhatsApp. '
                    + 'Case timetable and earlier regulatory action. ' * 5
                    + 'The order specifies a fee benchmark for December.'), CUTOFF), id=157)

    def propose(self, *, lead=None, other=None, allowed=(157,), previous=(), bundles=None, extra=()):
        lead = lead or self.lead
        other = other or self.document
        return research.propose_v3([lead, other, *extra], [lead, other], bundles or [[lead]],
                                   CUTOFF, previous, allowed_ids=allowed)

    def test_cleared_unused_document_keeps_its_id_and_still_needs_a_quote(self):
        pairs = self.propose()
        self.assertEqual([(a['id'], b['id']) for a, b in pairs], [(54, 157)])
        bundle = [self.lead]
        saved, checks = research.combine([bundle], pairs, lambda batch: [], pool_ids={54, 157})
        self.assertFalse(saved)
        self.assertEqual((checks[0]['origin'], checks[0]['status']), ('candidate', 'unverified'))
        self.assertEqual(len(bundle), 1)
        reply = dict(lead=54, other=157, verdict='document', added='监管原件列出收费基准。',
                     quote='The order specifies a fee benchmark for December.')
        saved, checks = research.combine([bundle], pairs, lambda batch: [reply], pool_ids={54, 157})
        self.assertEqual([r['id'] for r in saved], [157])
        self.assertEqual(checks[0]['status'], 'attached')
        self.assertIn('cma', checks[0]['terms'])

    def test_no_reintroduction_through_window_or_reuse_of_reserved_cards(self):
        alias = dict(self.document, hot_url='https://other.example/item', original_url=self.document['hot_url'])
        self.assertFalse(self.propose(allowed=(), extra=[alias]))
        self.assertFalse(self.propose(previous=[self.document['hot_url']]))
        self.assertFalse(self.propose(bundles=[[self.lead], [self.document]], allowed=[54, 157]))
        self.assertFalse(self.propose(bundles=[[self.lead, self.document]]))
        for fields in (dict(content_status='retracted'), dict(article_kind='abstract'),
                       dict(companion_role='document'), dict(development='not a new item'),
                       dict(source=self.lead['source']), dict(content=self.lead['content']),
                       dict(fetched_at='2026-12-16T19:00:00Z')):
            self.assertFalse(self.propose(other=self.document | fields), fields)
        for fields in (dict(content_status='preprint'), dict(content_status='accepted_manuscript'),
                       dict(article_kind='abstract')):
            self.assertFalse(self.propose(lead=self.lead | fields))

    def test_confirmed_update_finds_only_recent_document_specific_response(self):
        lead = self.lead | dict(hot_label='Closing day of G20 discussions', development='Doral Declaration',
                                content='Leaders ended two days of discussions. ' * 8
                                        + 'They adopted the Doral Declaration.')
        response = article(9, source='agenciabrasil', hot_label='Brasil não assina documento final do G20',
                           content='O texto final foi publicado após a reunião. ' * 8
                                   + 'O Itamaraty não reconhece a Declaração de Doral.')
        def nominations(row):
            return research.propose_v3([row], [lead], [[lead]], CUTOFF, [], allowed_ids=set())

        pairs = nominations(response)
        self.assertEqual([(a['id'], b['source']) for a, b in pairs], [(54, 'agenciabrasil')])
        self.assertGreater(pairs[0][1]['id'], lead['id'])
        for fields in (dict(article_published_at='2026-12-14T23:00:00-08:00'),
                       dict(article_published_at=None, article_date='2026-12-15'),
                       dict(article_published_at=CUTOFF.isoformat()),
                       dict(content='O encontro de ministros terminou ontem. ' * 6)):
            self.assertFalse(nominations(response | fields), fields)
        self.assertFalse(self.propose(lead=self.lead | dict(development='confirmed')))

    def test_generic_overlap_cannot_displace_a_specific_model_number(self):
        lead = self.lead | dict(hot_label='Kuda Bank opens Branch in Brazil',
                                content='The bank introduced its regional team. ' * 10 + 'Model Broad-X9000.')
        generic = self.document | dict(source='rbi', hot_label='Bank Branch regulations for Brazil',
                                       content='Apply the updated filing requirements for each branch. ' * 5)
        self.assertFalse(self.propose(lead=lead, other=generic))
        release = article(11, source='openai', hot_label='Introducing Broad-X9000',
                          content='Hardware specifications and instructions for researchers. ' * 4)
        pairs = self.propose(lead=lead, other=generic, extra=[release])
        self.assertEqual([(a['id'], b['source']) for a, b in pairs], [(54, 'openai')])

    def test_related_dataset_and_global_limits_survive_v3(self):
        lead = self.lead | dict(hot_label='BLS releases CPI-U for November')
        data = article(4, source='bls_data', article_kind='dataset', hot_label='CPI-U',
                       content='US price index series', tables=[dict(rows=[dict(value='110.7')])])
        pairs = self.propose(lead=lead, extra=[data], allowed=())
        self.assertEqual([b['source'] for _, b in pairs], ['bls_data'])
        self.assertFalse(self.propose(extra=[data], allowed=()))
        self.assertFalse(self.propose(bundles=[[self.lead] * 4]))
        self.assertFalse(research.propose_v3([], [self.lead, self.document], [[self.lead]],
                                             CUTOFF, [], allowed_ids={157}, cap=0))

    def test_document_and_direct_reply_win_equal_matches_without_reuse(self):
        lead, original = material()
        lead = dict(editorial.make_card(lead, CUTOFF), id=1)
        reporting = article(3, hot_label='Skydive preview', content='Before trying Skydive check compatibility. ' * 6)
        response = article(4, hot_label='Developer responds to Skydive preview',
                           content='The team answered questions about Skydive. ' * 6)
        rows = [reporting, response, original]
        pairs = research.propose_v3(rows, [lead], [[lead]], CUTOFF, [], allowed_ids=set(), cap=2)
        self.assertEqual([other['source'] for _, other in pairs], ['openai', 'news4'])
        second = dict(lead, id=5, source='review', hot_url='https://review.example/post')
        pairs = research.propose_v3(rows, [lead, second], [[lead], [second]], CUTOFF, [], allowed_ids=set())
        self.assertEqual(len({b['id'] for _, b in pairs}), len(pairs))
