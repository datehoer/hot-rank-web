"""Six editorial jobs, using only a frozen source and a scripted model."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from hotrank.press import chief, copydesk, gateway, narrative, records, recut, storydesk
from test_press_narrative import CUTOFF, MATERIAL, ROWS, sample


class StoryDeskTest(TestCase):
    def setUp(self):
        draft = sample()['ending']
        story = copydesk.checked_story(ROWS, dict(title='旧稿留在本地', paragraphs=draft['paragraphs'][1:4]))
        copydesk.finish_chart(story, ROWS)
        self.story = dict(story, packet=[190], image='local.png')
        self.calls = []
        self.data = dict(
            discover=dict(angles=[dict(subject=name, pitch='从这里讲起。', ref=i, quote=MATERIAL[i-1][:15])
                                  for name, i in [('阿青', 1), ('外公', 6), ('木鸟', 7)]]),
            select=dict(reviews=[dict(id=i, hook='各有看点', omit='不用写得太满') for i in (3, 2, 1)],
                        choice=1, reason='松手的一刻最动人。'),
            plan=dict(method='首尾呼应', opening='进门', turn='做翅膀', ending='松手', refs=[1, 3, 5]),
            write=draft,
            verify=dict(summary='核对了题目和动作', fixes=[
                dict(part=0, issue='标题细化', text='阿青的木鸟', refs=[1]),
                dict(part=1, issue='动作顺序', text=MATERIAL[0][:-1]+'。', refs=[1])]),
            read=dict(retell='翅膀会飞', strength='有画面', weakness='恰到好处', verdict='keep'))

    def ask(self, job, stage):
        for hidden in ('never-send', 'keep-local', '旧稿留在本地', 'local.png'):
            self.assertNotIn(hidden, job['prompt'])
        self.calls.append((stage, json.loads(job['prompt'].splitlines()[-1])))
        return deepcopy(self.data[stage])

    def run_story(self, rounds=1, ask=None):
        return narrative.run(ROWS, self.story, 'editor', CUTOFF, ask or self.ask, rounds=rounds, six_steps=True)

    def test_isolation_and_publication(self):
        final, audit = self.run_story()
        self.assertEqual(audit['action'], 'accepted')
        self.assertEqual([s for s, _ in self.calls], list(storydesk.SCHEMAS))
        self.assertEqual(set(self.calls[0][1]), {'material', 'sources'})
        self.assertEqual([r['text'] for r in self.calls[0][1]['material']], MATERIAL)
        self.assertEqual(self.calls[3][1]['selected']['subject'], '阿青')
        self.assertNotIn('draft', self.calls[3][1])
        self.assertEqual(set(self.calls[4][1]), {'material', 'sources', 'manuscript'})
        self.assertEqual(self.calls[-1][1], dict(title='阿青的木鸟', paragraphs=final['paragraphs']))
        self.assertEqual(audit['choice'], self.data['select'])
        self.assertEqual(final['image'], 'local.png')
        self.assertEqual(self.story['title'], '旧稿留在本地')

    def test_excerpts_and_wrong_evidence(self):
        lines = {1: '甲'*80 + '.', 2: '另一句原文', 3: '不同的原文'}
        answer = self.data['discover']
        for i, a in enumerate(answer['angles'], 1):
            a.update(quote=lines[i], ref=i)
        self.assertEqual(storydesk._angles(answer, lines)[0]['quote'], '甲'*80)
        answer['angles'][0]['quote'] = '甲'*80 + '?'
        with self.assertRaises(ValueError):
            storydesk._angles(answer, lines)

    def test_invalid_text_never_reaches_the_reader(self):
        for stage, field, value in [('discover', 'angles', self.data['discover']['angles'][:2]),
                                    ('select', 'choice', 0), ('select', 'reviews', []),
                                    ('plan', 'refs', [1, 1]), ('write', 'title', 'plan.opening'),
                                    ('verify', 'fixes', self.data['verify']['fixes'] * 2),
                                    ('verify', 'fixes', [dict(part=3, issue='改动', text='错引', refs=[90])])]:
            with self.subTest(stage=stage, field=field):
                original = self.data[stage][field]
                self.data[stage][field] = value
                result, log = self.run_story()
                self.assertIs(result, self.story)
                self.assertEqual(log['failed_stage'], stage)
                self.data[stage][field] = original

    def test_reader_can_send_copy_back_for_fresh_verification(self):
        def ask(job, stage):
            reply = self.ask(job, stage)
            if stage == 'read' and len(self.calls) == 6:
                reply.update(verdict='revise', weakness='结尾拖沓')
            return reply

        _, log = self.run_story(2, ask)
        self.assertEqual(log['action'], 'accepted')
        self.assertEqual([k for k, _ in self.calls[6:]], ['write', 'verify', 'read'])
        self.assertEqual(self.calls[6][1]['revision'], '结尾拖沓')
        self.data['read']['verdict'] = 'revise'
        self.assertEqual(self.run_story(2)[1]['failed_stage'], 'read')

    def test_short_correction_requires_new_verified_copy(self):
        def ask(job, stage):
            answer = self.ask(job, stage)
            if stage == 'verify' and len(self.calls) <= 6:
                answer['fixes'] = [dict(part=i, issue='没有依据', text='删去细节。', refs=[i]) for i in range(1, 5)]
            return answer

        _, log = self.run_story(2, ask)
        self.assertEqual(log['action'], 'accepted')
        self.assertNotIn('failed_stage', log)
        self.assertIn('length_review', log['passes'][0])
        self.assertEqual([k for k, _ in self.calls[4:]], ['verify', 'verify', 'write', 'verify', 'read'])

    def test_no_paid_retry_on_gateway_failure(self):
        def fail(job, stage):
            self.ask(job, stage)
            raise gateway.ModelError('incomplete chat response')
        with self.assertRaises(gateway.ModelError):
            self.run_story(2, fail)
        self.assertEqual(len(self.calls), 1)

    def test_isolated_replay_and_failed_submission(self):
        parent = Path(self.enterContext(TemporaryDirectory())).resolve()
        src = dict(base=parent/'base', issue=dict(articles=[self.story]), bundles={190: ROWS},
                   cutoff=CUTOFF, editor='editor')

        def fake(**job):
            stage = next(s for s, schema in storydesk.SCHEMAS.items() if schema == job['schema'])
            return dict(data=self.ask(job, stage), model=job['model'])

        output = parent/'test'
        with self.assertRaises(ValueError):
            recut.story_only(src, src['base'], chief.Desk(fake))
        log = recut.story_only(src, output, chief.Desk(fake))
        self.assertEqual(log['action'], 'accepted')
        self.assertEqual(recut.story_only(src, output, chief.Desk(None)), log)
        with self.assertRaises(ValueError):
            recut.story_only(src, output, chief.Desk(None), model='different')
        self.data['select']['choice'] = 11
        self.assertEqual(recut.story_only(src, parent/'bad', chief.Desk(fake))['action'], 'fallback')
        self.assertIsNone(records.read(parent/'bad'/'closing.json'))
