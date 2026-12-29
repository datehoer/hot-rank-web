"""Offline checks for the separate final ranking step in the trial newsroom."""
from datetime import datetime
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from hotrank.press import gateway, pipeline, trial_base
from hotrank.press.meter import Meter


LUNA = 'gpt-6-luna'
SOL = 'gpt-6.2-sol'


class RankerTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.rows = [dict(source='techcrunch', hot_label=f'AI model on product line {i}',
                          hot_url=f'https://example.org/news/{i}', article_date='2026-12-29',
                          content=f'第{i}家公司报告。' + '材料充足，说明具体设备和地点。' * 15)
                     for i in range(1, 4)]
        self.options = dict(cutoff=datetime.fromisoformat('2026-12-29T19:00+08:00'), number='026',
                            slot='evening', count=2, reserves=1, select_only=True, chooser=LUNA,
                            reviewer=SOL, ranker=SOL, fallback=LUNA)

    def select(self, client):
        return pipeline.produce(self.rows, self.folder, client=client, **self.options)

    def test_screen_review_and_final_ranking_have_separate_roles(self):
        self.options['recent'] = [dict(key='023-1', title='电网扩建计划获批', lead='工程预计明年完工')]
        calls = []

        def client(**job):
            fields = job['schema']['properties']
            if 'items' in fields:
                data = dict(items=[dict(id=i, region='africa', country='KE', proof='',
                                        decision='repeat' if i == 1 else 'new',
                                        previous='023-1' if i == 1 else '', reason='同一公告' if i == 1 else '')
                                   for i in (1, 2, 3)])
            elif 'pairs' in fields:
                data = dict(pairs=[])
            else:
                self.assertIn('ids', fields)
                data = dict(ids=[3, 2], exclude=[], confirmed=[])
            calls.append((next(iter(data)), job['model']))
            return dict(model=job['model'], data=data)

        result = self.select(client)
        self.assertEqual(calls, [('items', LUNA), ('pairs', SOL), ('ids', SOL)])
        self.assertEqual(result['selected'], [3, 2])
        self.assertEqual(result['ranking_model'], SOL)
        self.assertEqual(result['fallbacks'], [])

    def test_final_ranking_falls_back_once_and_replays_without_requests(self):
        for failure in (gateway.ModelError('HTTP 429'), dict(model=SOL, data=dict(ids=[True, 0, 999]))):
            with self.subTest(failure=failure), TemporaryDirectory() as tmp:
                self.folder = Path(tmp)
                client = Mock(side_effect=[failure, dict(model=LUNA, data=dict(ids=[3, 2, 1], exclude=[]))])
                result = self.select(client)
                primary, backup = [call.kwargs for call in client.call_args_list]
                self.assertEqual(primary['model'], SOL)
                self.assertEqual(backup, dict(primary, model=LUNA))
                self.assertEqual(result['recommended'], [3, 2, 1])
                self.assertEqual(result['ranking_model'], LUNA)
                self.assertFalse(result['failures'])
                note, = result['fallbacks']
                self.assertEqual((note['model'], note['fallback']), (SOL, LUNA))
                self.assertEqual(self.select(Mock(side_effect=AssertionError('unexpected retry'))), result)

    def test_both_unavailable_preserves_rules_without_retry_loop(self):
        client = Mock(side_effect=gateway.ModelError('HTTP 429'))
        result = self.select(client)
        self.assertEqual([c.kwargs['model'] for c in client.call_args_list], [SOL, LUNA])
        self.assertEqual(result['failures']['selection'], 'HTTP 429')
        self.assertIsNone(result['ranking_model'])
        self.assertEqual(result['selected'], result['rules'])

    def test_ranker_cannot_silently_change_on_resume(self):
        client = Mock(return_value=dict(model=SOL, data=dict(ids=[3, 2, 1], exclude=[])))
        result = self.select(client)
        self.assertEqual(self.select(client), result)
        self.options['ranker'] = LUNA
        with self.assertRaisesRegex(ValueError, 'snapshot'):
            self.select(client)
        client.assert_called_once()

    def test_budget_stop_does_not_retry_on_luna(self):
        meter = Meter(self.folder, 'newsroom', fetch=Mock(side_effect=AssertionError('no receipts')))
        self.assertEqual(meter.limit, 3_000_000)
        meter.events.append(dict(reserve=3_000_000, micros=3_000_000))

        def request(**job):
            with meter.request(job):
                self.fail('full issue budget must prevent a new request')

        client = Mock(side_effect=request)
        with self.assertRaisesRegex(RuntimeError, 'spending guard'):
            self.select(client)
        self.assertEqual([c.kwargs['model'] for c in client.call_args_list], [SOL])

    def test_no_ranker_keeps_chooser_for_final_ranking(self):
        del self.options['ranker']
        client = Mock(return_value=dict(model=LUNA, data=dict(ids=[3, 2, 1], exclude=[])))
        self.assertEqual(self.select(client)['selected'], [3, 2])
        self.assertEqual([c.kwargs['model'] for c in client.call_args_list], [LUNA])

    def test_trial_passes_configured_models(self):
        env = dict(PRESS_CHOOSER=LUNA, PRESS_CHOOSER_FALLBACK=LUNA, PRESS_REVIEWER=SOL,
                   PRESS_RANKER=SOL, PRESS_WRITER=SOL, PRESS_ROUTINE=SOL, PRESS_BRIEF=LUNA)
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(pipeline, 'produce') as produce,
            patch.object(trial_base, 'freeze', return_value=(self.rows, self.options['cutoff'])),
        ):
            trial_base.draft(self.folder, '026', 'evening', self.folder)
        for role in ('chooser', 'reviewer', 'ranker', 'fallback'):
            self.assertEqual(produce.call_args.kwargs[role], self.options[role])
