"""An edition can be produced and replayed without a gateway or browser in unit tests."""
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from hotrank.press import chief, copydesk, editorial, gateway, pipeline, records


CUT = datetime.fromisoformat('2026-12-16T01:15:22-08:00')


def fixture(path):
    articles, cards, rows = [], [], []
    for index, name in enumerate(['早班车', '图书馆', '舞蹈学校'], 1):
        para = (name + '的窗户开着，小朋友正要从门口走进去。') * 8
        original = dict(source='bbc', hot_label=name, hot_url=f'https://example.org/{index}',
                        article_date='2026-12-15', content=(para + '\n') * 20)
        rows.append(original)
        card = dict(editorial.make_card(original, CUT), id=index, section='见闻',
                    article_kind='article', content=original['content'])
        cards.append(card)
        story = copydesk.checked_story([card], dict(title=name, paragraphs=[dict(text=para, refs=[1])]))
        copydesk.finish_chart(story, [card])
        articles.append(dict(story, packet=[index], region='europe', country='GB'))
    articles[-1]['section'] = '最后一页'
    issue = dict(date='2026-12-16', slot='morning', number='008', variant='自动版', articles=articles)
    snap = dict(newsroom=3, cutoff=CUT.isoformat(), window=records.fingerprint(
        [editorial.resolve_publication(r) for r in rows]), candidates=records.fingerprint(cards))
    for key, value in dict(issue=issue, snapshot=snap, report=dict(status='verified', has_editorial_input=False,
                            included=['1', '2', '3']), candidates=cards, checks={}, previous_urls=[],
                            selection=dict(closing=dict(considered=[3]))).items():
        records.write(path / (key + '.json'), value)
    return rows


def model(**job):
    fields = job['schema']['properties']
    if 'angle' in fields:
        data = dict(angle='从早班车写起', sections=[dict(name='日常', ids=[1, 2, 3])],
                    cover_art='车厢', inside_art='一本书', closing_art='舞台')
    elif 'edits' in fields:
        data = dict(edits=[dict(id=2, title='走进图书馆', drop=[])], focus=2, source=999, reason='无效线索')
    else:
        data = json.loads(job['prompt'].splitlines()[-1])['draft']
        if 'deck' in fields:
            data['deck'] = '小朋友正从门口走进去。'
    return dict(model=job['model'], data=data, request_id='test-id')


def layout_stub(path, output):
    output.write_bytes(b'fake')
    return dict(toc=[dict(id=s['id'], start=i, end=i) for i, s in
                     enumerate(records.read(path)['articles'], 1)], body_pages=3, total_pages=6, toc_pages=1)


class ChiefTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base, self.edition, self.shared = [self.root / name for name in ('A', 'C', 'shared')]
        self.rows = fixture(self.base)
        self.src = chief.source(self.base, self.rows)
        self.config = dict(editor='editor', variant='C1 · Test', image_model='', visual=False, rounds=1)

    def run_edition(self, desk, **kwargs):
        return chief.produce(self.src, self.edition, self.shared, desk, **(self.config | kwargs))

    def test_different_snapshot_missing_history_and_changed_model_stop_before_requests(self):
        with self.assertRaisesRegex(ValueError, 'window'):
            chief.source(self.base, self.rows[::-1])
        path = self.base / 'snapshot.json'
        records.write(path, dict(records.read(path), history='lost history file'))
        with self.assertRaisesRegex(ValueError, 'history'):
            chief.source(self.base, self.rows)
        desk = chief.Desk(model)
        self.assertEqual(self.run_edition(desk, plan_only=True)['status'], 'planned')
        with self.assertRaisesRegex(ValueError, 'different inputs'):
            self.run_edition(desk, editor='new')
        self.assertEqual(desk.used, 1)

    def test_cache_only_no_network_and_no_shared_directory_overlap(self):
        with self.assertRaisesRegex(pipeline.Incomplete, 'no cached result'):
            self.run_edition(chief.Desk(None))
        with self.assertRaisesRegex(ValueError, 'separate'):
            chief.produce(self.src, self.base / 'nested', self.shared, chief.Desk(None), **self.config)
        with self.assertRaisesRegex(ValueError, 'print label'):
            self.run_edition(chief.Desk(None), variant='自动版')

    def test_limit_includes_both_text_and_image_even_for_failed_attempts(self):
        def fail(**job):
            raise gateway.ModelError('HTTP 400')
        desk = chief.Desk(fail, illustrator=model, calls=1)
        with self.assertRaises(gateway.ModelError):
            desk.request('plan')(model='m')
        with self.assertRaises(chief.BudgetExceeded):
            desk.request('art', image=True)(model='p')
        self.assertEqual(desk.events[0]['error'], 'HTTP 400')
        self.assertIn('end', desk.events[0])

    def test_invalid_cached_or_live_answers_fail_closed(self):
        job = dict(model='editor', schema={'type': 'integer'})
        desk = chief.Desk(lambda **kw: dict(model='editor', data=False))
        with self.assertRaises(gateway.ModelError):
            desk.ask(self.edition, job, 'plan')
        path = self.edition / 'responses' / (records.fingerprint(job) + '.json')
        self.assertFalse(path.exists())
        records.write(path, dict(model='unrelated', data=1))
        with self.assertRaises(gateway.ModelError):
            chief.Desk(None).ask(self.edition, job, 'plan')

    @patch('hotrank.press.chief.layout.render', side_effect=layout_stub)
    def test_full_copy_replay_rejects_invalid_focus_and_keeps_short_closing(self, mock):
        before = (self.base / 'issue.json').read_bytes()
        desk = chief.Desk(model)
        printed = self.run_edition(desk)
        self.assertEqual(printed['status'], 'verified')
        self.assertEqual(desk.used, 4)
        audit = records.read(self.edition / 'editor.json')
        self.assertEqual([(r['role'], r['action']) for r in audit['rewrites']],
                         [('cover', 'accepted'), ('closing', 'fallback')])
        self.assertEqual(records.read(self.edition / 'supplements.json'), [])
        self.assertEqual(records.read(self.edition / 'issue.json')['articles'][1]['title'], '走进图书馆')
        self.assertEqual(self.run_edition(chief.Desk(None)), printed)
        self.assertEqual((self.base / 'issue.json').read_bytes(), before)
