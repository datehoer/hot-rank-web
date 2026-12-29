"""One source manuscript, a single image order and two independently verified outputs."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from hotrank.press import artdesk, chief, copydesk, editorial, gateway, recut, records


class RecutTest(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.base, self.output = self.root / 'C1', self.root / 'recut'
        cutoff = datetime.fromisoformat('2026-12-16T01:15:22-08:00')
        cards, self.stories = [], []
        for i in range(1, 7):
            para = f'第{i}班车从总站开出，街边的店铺刚开门。' * 8
            row = dict(source='bbc', hot_label='街景', hot_url=f'https://example.org/{i}',
                       article_date='2026-12-15', content=(para + '\n') * 12)
            card = dict(editorial.make_card(row, cutoff), id=i, section='见闻',
                        article_kind='article', content=row['content'])
            cards.append(card)
            story = copydesk.checked_story([card], dict(title=f'街头见闻{i}', paragraphs=[dict(text=para, refs=[1])]))
            copydesk.finish_chart(story, [card])
            self.stories.append(dict(story, packet=[i], region='europe', country='GB'))
        self.stories[-1]['section'] = '最后一页'
        issue = dict(date='2026-12-16', number='008', slot='morning', variant='C1 · Test', articles=self.stories)
        snap = dict(newsroom=3, cutoff=cutoff.isoformat(), candidates=records.fingerprint(cards),
                    chief=dict(editor='model', variant=issue['variant']), date=issue['date'], number='008', slot='morning')
        report = dict(editor='model', status='verified', has_editorial_input=True, included=[s['id'] for s in self.stories])
        selection = dict(selected=list(range(1, 7)), packets=[s['packet'] for s in self.stories])
        for name, data in dict(snapshot=snap, issue=issue, report=report, text=self.stories, selection=selection,
                               candidates=cards, previous_urls=[], history=[], screening=[], checks={}).items():
            records.write(self.base / (name + '.json'), data)
        self.src = recut.source(self.base)
        self.client = Mock(return_value=dict(model='model', data=dict(pictures=[
            dict(id=i, model='gpt-image-2', reason='公交车站的生活', direction=f'海军蓝套色的第{i}班车。')
            for i in range(1, 7)])))
        self.artist = Mock(return_value=dict(model='gpt-image-2', data='iVBORw0KGgo=', request_id='mock'))
        self.desk = chief.Desk(self.client, illustrator=self.artist)
        self.enterContext(patch.object(recut.narrative, 'run', return_value=(
            deepcopy(self.stories[-1]), dict(action='fallback', body_changed=False, id='6'))))

    def test_checked_text_selection_and_history_immutable(self):
        for name, mismatch in [('text', self.stories[::-1]), ('previous_urls', ['https://example.org']),
                               ('selection', dict(selected=[1], packets=[[1]]))]:
            path = self.base / (name + '.json')
            prior = records.read(path)
            records.write(path, mismatch)
            with self.assertRaisesRegex(ValueError, 'changed'):
                recut.source(self.base)
            records.write(path, prior)

    def test_input_overlap_and_unaffordable_order_blocked_before_new_requests(self):
        for out, amount in [(self.base / 'D1', 450000), (self.output, 1000)]:
            with self.assertRaises(ValueError):
                recut.produce(self.src, out, self.desk, budget=amount, visual=False)
        self.assertEqual(self.desk.used, 0)

    def test_single_image_model_covers_plan_ending_draw_and_replay(self):
        model = 'gpt-image-2'
        last = dict(self.stories[-1], paragraphs=['换个角度写末篇。'])
        recut.narrative.run.return_value = (last, dict(action='changed'))
        revised = dict(model=model, reason='呼应末篇', direction='从车窗看公交站，窗外留白。')
        self.client.side_effect = [self.client.return_value, dict(model='model', data=revised)]
        with patch.object(recut, 'publish', return_value={}):
            recut.produce(self.src, self.output, self.desk, image_model=model, budget=390000, visual=False)
            recut.produce(self.src, self.output, chief.Desk(None), budget=390000, visual=False)
        plan, ending = [c.kwargs['schema']['properties'] for c in self.client.call_args_list]
        self.assertEqual(plan['pictures']['items']['properties']['model']['enum'], [model])
        self.assertEqual(ending['model']['enum'], [model])
        self.assertEqual([c.kwargs['model'] for c in self.artist.call_args_list], [model]*6)
        root = self.output / 'shared'
        self.assertEqual(records.read(root / 'art-budget.json')['reserved'], 360000)
        self.assertEqual(records.read(root / 'snapshot.json')['recut']['image_model'], model)
        self.assertEqual(list(recut.rates_for(root)), [model])

    def test_single_image_model_rejects_wrong_artist_before_drawing(self):
        self.client.return_value['data']['pictures'][0]['model'] = 'models/gemini-nano-banana-2.1'
        with self.assertRaisesRegex(gateway.ModelError, 'invalid or mismatched artplan answer'):
            recut.produce(self.src, self.output, self.desk, image_model='gpt-image-2',
                          budget=390000, visual=False)
        self.artist.assert_not_called()

    def test_existing_multi_model_snapshot_keeps_its_original_rates(self):
        root = self.output / 'shared'
        original = recut.prepare(self.src, root, self.desk)
        self.assertEqual(recut.prepare(self.src, root, chief.Desk(None), image_model='gpt-image-2'), original)
        self.assertIs(recut.rates_for(root, 'gpt-image-2'), artdesk.RATES)

    def test_cap_before_buying_and_frozen_configuration(self):
        self.desk.limit = 6
        with self.assertRaises(chief.BudgetExceeded):
            recut.produce(self.src, self.output, self.desk, visual=False)
        self.artist.assert_not_called()
        self.assertFalse((self.output / 'shared/art-budget.json').exists())
        with self.assertRaisesRegex(ValueError, 'different inputs'):
            recut.produce(self.src, self.output, self.desk, visual=False, budget=500000)
        self.client.assert_called_once()

    def test_frozen_edition_does_not_upgrade_its_story_jobs(self):
        root = self.output / 'shared'
        recut.prepare(self.src, root, self.desk)
        saved = records.read(root / 'snapshot.json')
        self.assertEqual(saved['recut']['story_style'], 3)
        self.assertTrue(recut.narrative.run.call_args.kwargs['six_steps'])
        for style in (2, 1):
            if style == 1:
                del saved['recut']['story_style']
            else:
                saved['recut']['story_style'] = style
            records.write(root / 'snapshot.json', saved)
            recut.prepare(self.src, root, chief.Desk(None))
            options = recut.narrative.run.call_args.kwargs
            self.assertFalse(options['six_steps'])
            self.assertEqual(options['legacy'], style == 1)
            self.assertEqual(records.read(root / 'snapshot.json'), saved)

    def test_control_shares_the_order_and_does_not_inherit_story_rejection(self):
        def render(path, pdf):
            pdf.write_bytes(b'fixture')
            stories = records.read(path)['articles']
            return dict(toc=[dict(id=s['id'], start=i, end=i, image_page=i if i > 1 else None)
                             for i, s in enumerate(stories, 1)], body_pages=6, total_pages=9, toc_pages=1)
        with patch.object(chief.layout, 'render', side_effect=render):
            result = recut.produce(self.src, self.output, self.desk, control=True, visual=False)
            replay = recut.produce(self.src, self.output, chief.Desk(None), control=True, visual=False)
        self.assertEqual(self.artist.call_count, 6)
        self.assertEqual(self.desk.used, 7)
        self.assertEqual(result, replay)
        self.assertFalse(result['D1']['need_review'])
        self.assertTrue(result['D2']['need_review'])
        self.assertEqual(records.read(self.base / 'issue.json')['articles'], self.stories)
        self.assertEqual(records.read(self.output / 'D1/run/artwork.json'),
                         records.read(self.output / 'D2/run/artwork.json'))
        self.assertEqual(artdesk.RATES, recut.rates_for(self.output / 'shared'))

    def test_proof_pages_follow_body_folios_and_batch_limit(self):
        issue = deepcopy(self.src['issue'])
        for s in issue['articles'][1:]:
            s['image'] = 'photo.jpg'
        stats = dict(toc_pages=2, body_pages=6, toc=[dict(start=i, image_page=i) for i in range(1, 7)])
        with patch.object(recut.chiefproof, '_jpeg', side_effect=lambda _, p: str(p)):
            jobs = list(recut.proof_jobs(issue, stats, 'model', self.root))
            self.assertEqual([j['images'] for j in jobs], [['1', '5', '6'], ['7', '8', '9']])
            stats['toc'][-1]['image_page'] = 3
            with self.assertRaisesRegex(ValueError, 'opening'):
                list(recut.proof_jobs(issue, stats, 'model', self.root))
