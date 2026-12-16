"""Opt-in desk instructions must not invalidate saved writing or copy-edit jobs."""
from datetime import datetime
from unittest import TestCase

from hotrank.press import copydesk, records


CUTOFF = datetime.fromisoformat('2026-12-16T10:00:00-08:00')
ROW = dict(id=3, category='world', source='bbc', hot_url='https://example.org/3',
           hot_label='博物馆的新藏品', content='工人把一辆咖啡车推进了展厅。')
STORY = dict(title='咖啡车进了博物馆', paragraphs=[ROW['content']], refs=[[1]])
CONCERNS = [dict(level='revise', label='套话', position=1)]


def write(row, **kwargs):
    return copydesk.writing([row], False, 'writer', 'brief', cutoff=CUTOFF, **kwargs)


def revise(row, **kwargs):
    return copydesk.revision([row], False, 'writer', 'brief', CUTOFF, STORY, CONCERNS, **kwargs)


def review(*paragraphs, enabled=True):
    return copydesk.findings(dict(title='今天的消息', paragraphs=paragraphs), None, CUTOFF.date(),
                             desk_v3=enabled)


class ProseV3Test(TestCase):
    def test_instructions_to_the_writer_are_not_ordinary_limitations(self):
        text = '材料没有提供投票结束后的结果，因此不能据此补写最终裁决。'
        flags = review(text, '投票将于当晚结束。')
        self.assertEqual([(x['label'], x['level']) for x in flags], [('写稿指令', 'revise')])
        self.assertEqual(review('他提醒学员：“' + text + '”', '投票将于当晚结束。'), [])
        self.assertEqual(review('材料没有提供样本量，不能据此判断误差。')[0]['level'], 'note')

    def test_saved_job_fingerprints_without_desk_flag(self):
        # Captured from the pre-v3 client, including the book and the selected example.
        for legacy, classic, writing_hash, revision_hash in (
            (False, False, '2f7c4211150fa26eee5f0cbecf545e552eecbfeda176c0d091d5225a5daed023',
             '783acd31109b1583c5fc2ffbab347ec7b94f714c09bc239ff57ea255fc1a5f97'),
            (False, True, 'e860bdcb72859acd880f8c94c8008b88be35169ce62e14f6cf819086fb345525',
             'ad3212294d651b23306738c175aa27b67c8f8c768e9f77e3e9044c5a37f463de'),
            (True, False, '2f7c4211150fa26eee5f0cbecf545e552eecbfeda176c0d091d5225a5daed023',
             '57d092dee534e6803f4cef4a8ecfcaa7486dbe7e0232ec790c892768493f6bae'),
            (True, True, 'e860bdcb72859acd880f8c94c8008b88be35169ce62e14f6cf819086fb345525',
             '7ea936506c13344af0b3108ef565d2e37a3eafb94f6a76f72411b3cb2bfa767f'),
        ):
            with self.subTest(legacy=legacy, classic=classic):
                options = dict(legacy=legacy, classic=classic)
                self.assertEqual(records.fingerprint(write(ROW, **options)), writing_hash)
                self.assertEqual(records.fingerprint(revise(ROW, **options)), revision_hash)

    def test_instructions_apply_to_writing_and_both_revision_formats(self):
        flagged = dict(ROW, _desk_v3=True)
        self.assertEqual(write(ROW), write(dict(ROW, _closing=True)))
        for fn in (write, revise):
            for legacy in (False, True):
                old, new = fn(ROW, legacy=legacy), fn(flagged, legacy=legacy)
                self.assertEqual({**new, 'system': old['system']}, old)
                for phrase in ('材料未交代', '分母', '可靠引语', '不作编者总结'):
                    self.assertIn(phrase, new['system'])
                self.assertNotIn('这是本期末篇', new['system'])
                if fn is revise:
                    self.assertIn('原样交回', new['system'])

    def test_closing_uses_actual_story_details_even_for_science_and_long_material(self):
        for length in (1, 550):
            row = dict(ROW, category='tech', content=ROW['content'] * length, _desk_v3=True, _closing=True)
            job = write(row)
            self.assertIn('450 至 700 字', job['prompt'])
            self.assertIn('辛拉面', job['system'])
            for fn in (write, revise):
                text = fn(row)['system']
                for phrase in ('生活、人文或科学', '严禁虚构', '有趣事实', '实际经历者'):
                    self.assertIn(phrase, text)
            self.assertNotIn('_closing', job['prompt'])
            self.assertNotIn('_desk_v3', job['prompt'])
        abstract = write(dict(row, article_kind='abstract'))
        self.assertIn('180 至 260 字', abstract['prompt'])
        self.assertNotIn('这是本期末篇', abstract['system'])

    def test_unrelated_aside_suggests_one_revision_without_blocking(self):
        text = '报道没有说明该协定与加巴谈判之间存在直接联系。'
        self.assertEqual(review(text, '另一段。', enabled=False), [])
        for paragraphs in ([text, '另一段。'], ['另一段。', text]):
            findings = review(*paragraphs)
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0]['level'], 'revise')
            self.assertEqual(findings[0]['position'], paragraphs.index(text) + 1)
        plan = '公司计划明年完成验证，报道没有确认客户已经采用这项技术。'
        self.assertEqual([(x['label'], x['level']) for x in review(plan)], [('编者式收尾', 'revise')])

    def test_important_limits_are_retained_and_notes_cannot_trigger_revision(self):
        for text in ('报道没有给出这一增幅的统计基期或测量口径。',
                     '公告没有提供独立测试结果。', '材料未交代具体分母。',
                     '报道并未说明主管机构是否回应。', '资料没有显示当事人已经照办。',
                     '报道没有说明污染与疾病之间存在直接联系。'):
            for paragraphs in ([text, '其他信息。'], ['其他信息。', text]):
                with self.subTest(paragraphs=paragraphs):
                    checks = review(*paragraphs)
                    self.assertEqual([x['level'] for x in checks], ['note'])
                    self.assertEqual(copydesk._revision_fields(checks), {})
        self.assertEqual(review('公司尚未回应。', '融资金额未披露。'), [])
        self.assertEqual(review('报道没有给出样本数量。', enabled=False)[0]['level'], 'revise')

    def test_reliable_quotes_and_existing_contrast_signal_are_not_double_counted(self):
        for text in ('她说：“报道没有说明两件事有何联系。”', '他说，「材料没有交代分母」。',
                     '负责人说，"报道没有说明两件事有何联系"。', '他说：“最重要的不是规模，而是价格。”'):
            with self.subTest(text=text):
                self.assertEqual(review(text), [])
        findings = review('他说，市场最重要的不是规模或名气，而是能按不同等级和价格出售农产品。')
        self.assertEqual([(x['label'], x['level']) for x in findings], [('刻意转折', 'note')])
        findings = review('材料没有交代分母。报道没有说明基期。', '其他信息。')
        self.assertEqual([x['label'] for x in findings], ['资料缺口表述'])

    def test_style_pass_never_downgrades_fact_blocks(self):
        checks = review('公司将于2026年12月10日正式上线，报道没有说明收费方式。')
        self.assertIn(('预告已过期', 'block'), [(x['label'], x['level']) for x in checks])
