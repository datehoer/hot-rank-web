"""Deterministic editorial decisions from a tiny frozen article, no API or files."""
from copy import deepcopy
from datetime import datetime
import json
from unittest import TestCase

from hotrank.press import copydesk, gateway, narrative


CUTOFF = datetime.fromisoformat('2026-12-16T01:15:00-08:00')
PARAS = [
    '阿青推开木门，把书包放在靠窗的长凳上。每到周六，她都要从家里走到镇上的木工房。以前她来这儿是给做木工的外公送午饭，现在她有了自己的小抽屉，里面放着一把铅笔、几张砂纸，还有没做完的木头小鸟。',
    '小鸟的身子是从边角料里挑出来的。外公做完柜子，常把剩下的小块木头留在墙边的纸箱里。阿青翻了好几回，挑中一块浅色的。她沿着木纹画出小鸟的背，在另一头画了一个圆圈，给眼睛留位置。',
    '做翅膀得另找木片。阿青先在纸上画出翅膀的样子，把纸对折，照着折痕剪下来，摊在两片木头上比大小。她跟外公说，自己最喜欢这道工序，一张纸摊开，左右两边的翅膀就都有了。',
    '外公在一旁磨椅子腿。等阿青把翅膀磨平，他拿来两根细木条，教她把翅膀装到鸟身上。他做过不少木头玩具，柜子上还放着一辆小卡车，车斗里装着几块用来垫桌脚的木片。阿青小时候也玩过那辆车，把车头的绳子挂在手腕上，拖着满满一车碎木头，从屋子这头一直走到那头。',
    '阿青原本想给小鸟涂上颜色，后来发现翅膀上的木纹像羽毛，便把颜料收了回去。临走前，她把小鸟带到窗边，试着扯了扯连在翅膀上的线。两片翅膀往上抬了起来。她一松手，翅膀又落下了。',
]
MATERIAL = PARAS + ['外公把椅子翻了过来，开始磨椅子腿。', '木头小鸟放在窗台上。']
ROWS = [dict(id=190, section='最后一页', source='bbc', content='\n'.join(MATERIAL),
             hot_url='https://example.org/keep-local', raw='never-send')]


def viewpoint(subject, first, last, opening, ending):
    return dict(subject=subject, original=subject, angle='跟着' + subject + '走过周六下午。',
                opening=dict(ref=first, quote=MATERIAL[first-1][:20], anchor=opening),
                ending=dict(ref=last, quote=MATERIAL[last-1][-20:], anchor=ending))


def sample():
    return dict(
        angles=dict(angles=[viewpoint('阿青', 1, 5, '推开木门', '翅膀又落下了'),
                            viewpoint('外公', 6, 4, '磨椅子腿', '拿来两根细木条'),
                            viewpoint('木头小鸟', 7, 2, '放在窗台上', '画了一个圆圈')]),
        choice=dict(choice=1, reason='跟着阿青从进门到试飞，停在松手的那一刻。', refs=[1, 5]),
        ending=dict(title='阿青的小鸟会动翅膀', paragraphs=[dict(text=t, refs=[i])
                                                   for i, t in enumerate(PARAS, 1)]))


class NarrativeTest(TestCase):
    def setUp(self):
        original = sample()['ending']
        original['title'] = '木工房里的周六'
        original['paragraphs'] = original['paragraphs'][1:4]
        story = copydesk.checked_story(ROWS, original)
        copydesk.finish_chart(story, ROWS)
        self.story = dict(story, image='local.png', packet=[190], region='asia', country='CN')
        self.data = sample()
        self.calls = []

    def ask(self, job, stage):
        self.calls.append((stage, job))
        self.assertEqual(job['model'], 'editor')
        self.assertNotIn('never-send', job['prompt'])
        self.assertNotIn('keep-local', job['prompt'])
        self.assertNotIn('local.png', job['prompt'])
        return deepcopy(self.data[stage])

    def edit(self, rounds=1, ask=None):
        return narrative.run(ROWS, self.story, 'editor', CUTOFF, ask or self.ask, rounds=rounds)

    def payload(self, index):
        return json.loads(self.calls[index][1]['prompt'].splitlines()[-1])

    def test_three_distinct_stages_land_the_chosen_opening_and_ending(self):
        initial = deepcopy(self.story)
        final, audit = self.edit()
        self.assertEqual([s for s, _ in self.calls], ['angles', 'choice', 'ending'])
        for stage, job in self.calls:
            self.assertTrue(gateway._matches(self.data[stage], job['schema']))
        self.assertNotIn('draft', self.payload(0))
        self.assertEqual(self.payload(1)['angles'], audit['angles'])
        self.assertEqual(self.payload(2)['selected'], audit['angles'][0])
        self.assertNotIn('angles', self.payload(2))
        self.assertEqual(audit['choice'], self.data['choice'])
        self.assertEqual(audit['action'], 'accepted', audit)
        self.assertTrue(audit['body_changed'] and audit['title_changed'])
        self.assertEqual(final['paragraphs'], PARAS)
        self.assertEqual(final['refs'], [[1], [2], [3], [4], [5]])
        for k in ('id', 'packet', 'region', 'country', 'section', 'image', 'sources'):
            self.assertEqual(final[k], initial[k])
        self.assertEqual(self.story, initial)

    def test_bad_excerpt_removed_without_renumbering_or_predetermining_the_choice(self):
        items = self.data['angles']['angles']
        items[1]['ending']['quote'] = '这句话没有出现在原文里。'
        items[0], items[2] = items[2], items[0]
        self.data['choice']['choice'] = 3
        _, audit = self.edit()
        self.assertEqual(audit['action'], 'accepted', audit)
        self.assertEqual([a['id'] for a in self.payload(1)['angles']], [1, 3])
        self.assertEqual(self.payload(2)['selected']['subject'], '阿青')
        self.assertEqual(audit['attempts'][0]['rejected'][0]['id'], 2)
        self.assertNotIn('这句话没有出现在原文里', self.calls[1][1]['prompt'])

    def test_duplicate_or_unverifiable_viewpoints_cannot_advance(self):
        for fault in ('repeat', 'name', 'wrong-line', 'boolean', 'invented'):
            with self.subTest(fault=fault):
                self.calls.clear()
                items = sample()['angles']['angles'][:2]
                if fault == 'repeat':
                    items[1] = dict(items[0], angle='换个说法')
                elif fault == 'name':
                    items[1]['original'] = '不存在的人'
                elif fault == 'wrong-line':
                    items[1]['opening']['ref'] = 1
                elif fault == 'boolean':
                    items[1]['ending']['ref'] = True
                else:
                    items[1]['opening']['quote'] += '未记载的细节'
                self.data['angles']['angles'] = items
                final, audit = self.edit()
                self.assertIs(final, self.story)
                self.assertEqual(audit['failed_stage'], 'angles')
                self.assertEqual(len(self.calls), 1)

    def test_choice_must_match_one_verified_plan_and_both_of_its_sources(self):
        for change in (dict(choice=0), dict(choice=True), dict(refs=[1, 4]), dict(refs=[1]),
                       dict(refs=[1, 5, 9]), dict(reason=' ')):
            with self.subTest(change=change):
                self.calls.clear()
                self.data['choice'] = sample()['choice'] | change
                final, audit = self.edit()
                self.assertIs(final, self.story)
                self.assertEqual(audit['failed_stage'], 'choice')
                self.assertEqual([s for s, _ in self.calls], ['angles', 'choice'])

    def test_wrong_anchors_wrong_refs_or_bad_copy_never_replace_original(self):
        for index, fields in (
            (0, dict(refs=[2])), (-1, dict(refs=[4])), (1, dict(refs=[999])),
            (0, dict(text=PARAS[0].replace('阿青', '小芳'))),
            (-1, dict(text=PARAS[-1].replace('翅膀又落下了', '翅膀还在动'))),
            (-1, dict(text=PARAS[-1] + '这就是生活的意义。')),
            (1, dict(text='公司将于2026年12月10日开通线路。' + PARAS[1])),
            (2, dict(text=PARAS[2] + '过长。' * 30)),
        ):
            with self.subTest(index=index, fields=fields):
                self.data = sample()
                self.data['ending']['paragraphs'][index].update(fields)
                final, audit = self.edit()
                self.assertIs(final, self.story)
                self.assertEqual(audit['failed_stage'], 'ending')
                self.assertEqual(audit['action'], 'fallback')
                self.assertTrue(audit['attempts'][-1]['reason'])

    def test_opening_is_an_evidence_cue_not_a_required_literal_phrase(self):
        self.data['angles']['angles'][0]['opening']['anchor'] = '到了木工房之后把门推开'
        final, audit = self.edit()
        self.assertEqual(audit['action'], 'accepted', audit)
        self.assertEqual(final['paragraphs'][0], PARAS[0])
        _, old = narrative.run(ROWS, self.story, 'editor', CUTOFF, self.ask, rounds=1, legacy=True)
        self.assertEqual(old['action'], 'fallback')
        self.assertIn('opening anchor', old['reason'])

    def test_short_story_can_introduce_a_character_before_the_opening_action(self):
        rows = self.data['ending']['paragraphs']
        rows[0] = dict(text='阿青在给小鸟做翅膀。', refs=[3])
        rows[1] = dict(text='星期六，阿青推开木门，走进了木工房。' + rows[1]['text'], refs=[1, 2])
        final, audit = self.edit()
        self.assertEqual(audit['action'], 'accepted', audit)
        self.assertLess(sum(map(len, final['paragraphs'])), 450)

    def test_opening_and_ending_alone_are_still_too_short(self):
        paragraphs = self.data['ending']['paragraphs']
        self.data['ending']['paragraphs'] = [paragraphs[0], paragraphs[-1]]
        final, audit = self.edit()
        self.assertIs(final, self.story)
        self.assertIn('closing length', audit['reason'])

    def test_only_retry_the_failed_step_and_include_feedback_in_the_cache_key(self):
        for retry in ('angles', 'choice', 'ending'):
            self.calls.clear()

            def ask(job, stage):
                data = self.ask(job, stage)
                if stage == retry and sum(s == stage for s, _ in self.calls) == 1:
                    if stage == 'angles':
                        data['angles'].clear()
                    elif stage == 'choice':
                        data['choice'] = 99
                    else:
                        data['paragraphs'][0]['refs'] = [3]
                return data

            _, audit = self.edit(rounds=2, ask=ask)
            self.assertEqual(audit['action'], 'accepted', audit)
            self.assertEqual(len(audit['attempts']), 4)
            jobs = [j for s, j in self.calls if s == retry]
            self.assertEqual(len(jobs), 2)
            self.assertNotEqual(jobs[0]['prompt'], jobs[1]['prompt'])

    def test_retry_limit_and_transport_errors(self):
        for invalid in (0, True, 4):
            with self.assertRaises(ValueError):
                self.edit(rounds=invalid)
        self.data['angles']['angles'] = []
        final, audit = self.edit(rounds=3)
        self.assertIs(final, self.story)
        self.assertEqual(len(audit['attempts']), 3)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(len({job['prompt'] for _, job in self.calls}), 3)
        for fail in ('angles', 'choice', 'ending'):
            self.calls.clear()
            self.data = sample()

            def ask(job, stage):
                value = self.ask(job, stage)
                if stage == fail:
                    raise gateway.ModelError('unavailable')
                return value

            with self.assertRaises(gateway.ModelError):
                self.edit(rounds=3, ask=ask)
            self.assertEqual(sum(s == fail for s, _ in self.calls), 1)
