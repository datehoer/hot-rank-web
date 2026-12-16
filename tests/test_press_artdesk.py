"""No live gateway. Exercise the actual reservation, checkpoint and image files."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, call

from hotrank.press import artdesk, gateway, pipeline, records


BASE = 'gpt-image-2'
ALT = 'models/gemini-nano-banana-2.1'
PNG = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk'
       '+A8AAQUBAScY42YAAAAASUVORK5CYII=')


def edition():
    stories = [dict(id=str(i), section='城市', title=f'车站故事{i}', paragraphs=[f'第{i}站的乘客走下列车。'])
               for i in (41, 9, 73, 12, 6, 28)]
    stories[2]['image'] = 'existing.png'
    stories[-1]['section'] = '最后一页'
    return stories


def choices(ids=(41, 73, 28), model=BASE):
    return dict(pictures=[dict(id=i, model=model, reason='各站旅客的日常动作不同',
                               direction=f'从站台俯瞰第{i}站的乘客。') for i in ids])


class ArtDirectionTest(TestCase):
    def test_exact_allowance_and_minimum_three_positions(self):
        self.assertEqual(artdesk.micros('0.450001'), 450001)
        self.assertEqual(artdesk.micros('0.000001'), 1)
        self.assertEqual(artdesk.micros('0.1800000'), 180000)
        for value in ('0.0000001', '0.1199999', '0.44999999999999999999999999999999999999',
                      '-1', 'NaN', 'Infinity', 'invalid', '100.01'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                artdesk.micros(value)
        self.assertEqual(artdesk.limits(edition(), 180000, 6), 3)
        for amount, count in ((179999, 3), (180000.0, 3), (200000, 2), (999999, 10)):
            with self.subTest(amount=amount, count=count), self.assertRaises(ValueError):
                artdesk.limits(edition(), amount, count)
        job = artdesk.plan_job(edition(), 'editor', budget=180000)
        self.assertEqual(job['schema']['properties']['pictures']['items']['properties']['model']['enum'], [BASE])
        added = edition()
        added[3]['image'] = 'second.png'
        with self.assertRaisesRegex(ValueError, 'existing'):
            artdesk.plan_job(added, 'editor', budget=180000)

    def test_required_positions_are_sorted_by_reading_order_not_by_id(self):
        before = choices([28, 73, 41])
        plan = artdesk.select(edition(), before, count=3)
        self.assertEqual([p['id'] for p in plan['pictures']], ['41', '73', '28'])
        self.assertEqual([p['role'] for p in plan['pictures']], ['cover', 'opening', 'closing'])
        self.assertEqual([p['placement'] for p in plan['pictures']], ['cover', 'image', 'image'])
        self.assertEqual(before, choices([28, 73, 41]))
        self.assertEqual(plan['reserved'], 180000)
        for ids in ([9, 73, 28], [41, 9, 28], [41, 73, 9], [41, 73, 73, 28],
                    [41, 73, 777, 28], [41, True, 73, 28]):
            with self.subTest(ids=ids), self.assertRaisesRegex(ValueError, 'positions'):
                artdesk.select(edition(), choices(ids), count=len(ids))

    def test_budget_applies_to_the_whole_order_and_allows_one_repair(self):
        # Each alternative could fit alone, but three together exceed the limit.
        bad = choices(model=ALT)
        with self.assertRaisesRegex(ValueError, '195000'):
            artdesk.select(edition(), bad, budget=185000, count=3)
        with self.assertRaisesRegex(ValueError, 'unknown'):
            artdesk.select(edition(), choices(model='unlisted'), count=3)
        ask = Mock(side_effect=[bad, choices()])
        result = artdesk.direct(edition(), 'editor', ask, count=3, budget=185000)
        self.assertEqual(result['reserved'], 180000)
        self.assertEqual([c.args[1] for c in ask.call_args_list], ['artplan', 'artplan_repair'])
        again = Mock(return_value=bad)
        with self.assertRaisesRegex(ValueError, '195000'):
            artdesk.direct(edition(), 'editor', again, count=3, budget=185000)
        self.assertEqual(again.call_count, 2)

    def test_revised_ending_can_replace_only_the_final_image_within_remaining_allowance(self):
        stories = edition()
        ending = dict(stories[-1], paragraphs=['列车长等最后一位乘客下车才关门。'])
        first = artdesk.select(stories, choices(), count=3, budget=185000)
        change = dict(model=ALT, reason='末篇改从列车长的视角叙述', direction='从车门内看乘客走向站台。')
        ask = Mock(side_effect=[choices(), change])
        plan = artdesk.direct(stories, 'editor', ask, ending=ending, count=3, budget=185000)
        job, stage = ask.call_args.args
        self.assertEqual(stage, 'artending')
        self.assertIn(ending['paragraphs'][0], job['prompt'])
        self.assertIn(stories[-1]['paragraphs'][0], job['prompt'])
        self.assertEqual(set(job['schema']['properties']['model']['enum']), {BASE, ALT})
        self.assertEqual(plan['pictures'][:-1], first['pictures'][:-1])
        self.assertEqual(plan['previous_ending'], first['pictures'][-1])
        self.assertEqual(plan['pictures'][-1]['id'], '28')
        self.assertIn(change['direction'], plan['pictures'][-1]['prompt'])
        self.assertEqual(plan['reserved'], 185000)
        with self.assertRaisesRegex(ValueError, 'different story'):
            artdesk.direct(stories, 'editor', Mock(return_value=choices()), count=3,
                           ending=dict(ending, id='41'))
        with self.assertRaisesRegex(ValueError, 'limit'):
            artdesk.direct(stories, 'editor', Mock(side_effect=[choices(), change]), count=3,
                           ending=ending, budget=180000)


class DrawTest(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.plan = artdesk.select(edition(), choices(), count=3)
        self.desk = Mock(illustrator=True)
        self.paint = self.desk.request.return_value
        self.paint.return_value = dict(model=BASE, data=PNG, request_id='mock-receipt')

    def draw(self, **kwargs):
        return artdesk.draw(self.root, self.plan, self.desk, workers=1, **kwargs)

    def test_offline_replay_never_creates_reservations_or_buys_a_missing_image(self):
        self.desk.illustrator = None
        with self.assertRaisesRegex(pipeline.Incomplete, 'missing art reservation'):
            self.draw()
        self.assertEqual(list(self.root.iterdir()), [])
        self.desk.request.assert_not_called()
        self.desk.illustrator = True
        result = self.draw()
        self.desk.illustrator = None
        self.desk.request.reset_mock()
        (self.root / 'responses' / (result[1]['job'] + '.json')).unlink()
        with self.assertRaisesRegex(pipeline.Incomplete, 'no cached illustration'):
            self.draw()
        self.desk.request.assert_not_called()

    def test_successful_replay_restores_files_without_new_purchases(self):
        first = self.draw()
        self.assertEqual(self.desk.request.call_args_list, [call('art', image=True)] * 3)
        self.assertEqual(self.paint.call_count, 3)
        self.assertEqual(records.read(self.root / 'artwork.json'), first)
        self.assertEqual({f.name for f in (self.root / 'art-orders').iterdir()},
                         {p['job'] for p in first})
        image = self.root / first[0]['file']
        saved = image.read_bytes()
        image.unlink()
        self.assertEqual(self.draw(), first)
        self.assertEqual(image.read_bytes(), saved)
        self.desk.illustrator = None
        self.assertEqual(self.draw(), first)
        self.assertEqual(self.paint.call_count, 3)

    def test_interrupted_request_keeps_its_reservation_and_exposes_original_failure(self):
        ok = self.paint.return_value
        failure = gateway.ModelError('timeout waiting for receipt')
        self.paint.side_effect = [ok, ok, failure]
        with self.assertRaises(gateway.ModelError) as error:
            self.draw()
        self.assertIs(error.exception, failure)
        last = self.plan['pictures'][-1]['job']
        self.assertTrue((self.root / 'art-orders' / last).is_file())
        self.assertFalse((self.root / 'responses' / (last + '.json')).exists())
        self.assertFalse((self.root / 'artwork.json').exists())
        with self.assertRaisesRegex(pipeline.Incomplete, 'check receipt.*28'):
            self.draw()
        self.assertEqual(self.paint.call_count, 3)

    def test_forged_job_or_changed_allowance_cannot_escape_the_frozen_order(self):
        original = deepcopy(self.plan)
        for edit in (dict(reserved=1), dict(prompt='另一幅图'), dict(role='closing'),
                     dict(id='73'), dict(model=ALT)):
            self.plan = deepcopy(original)
            self.plan['pictures'][0].update(edit)
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, 'inconsistent'):
                self.draw()
        self.plan = original
        with self.assertRaisesRegex(ValueError, 'budget'):
            self.draw(budget=artdesk.DEFAULT_LIMIT + 1)
        self.desk.request.assert_not_called()
        self.draw()
        self.plan = artdesk.select(edition(), choices(model=ALT), count=3)
        with self.assertRaisesRegex(ValueError, 'locked'):
            self.draw()
        self.plan = original
        path = self.root / 'art-budget.json'
        order = records.read(path)
        order['orders'][0]['reserved'] = 1
        records.write(path, order)
        with self.assertRaisesRegex(ValueError, 'locked'):
            self.draw()
        self.assertEqual(self.paint.call_count, 3)
