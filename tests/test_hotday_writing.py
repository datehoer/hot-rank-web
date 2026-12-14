"""Editorial regression cases; no API, configuration or database required."""

import runpy
import subprocess
import sys
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1] / "skills" / "hotday-writing"
CHECKER = SKILL / "scripts" / "check_prose.py"
review = runpy.run_path(str(CHECKER))["review"]


def labels(text):
    return [item[2] for item in review(text)]


class EditorialReviewTest(unittest.TestCase):
    def test_product_story_with_pasted_pdf_breaks(self):
        text = (
            "韩国农心请厨师爱德华·李给辛拉面想两种新吃\\\n"
            "法。他配了一碗奶酪大酱的，一碗海鲜鱼饼\\\n"
            "的。大家投了两个星期的票，海鲜鱼饼赢了，\\\n"
            "限量上市。"
        )
        rows = {label: number for _, number, label, _, _ in review(text)}
        self.assertEqual(rows, {"产品研发": 1, "省略品类": 2, "投票时长": 3, "上市主体": 3})

    def test_register_applies_beyond_the_original_food_example(self):
        self.assertIn("投票时长", labels("会员投了十天的票。"))
        self.assertIn("结果表述", labels("这个程序这回又认对了两张。"))
        self.assertIn("亲历归属", labels("本刊实测了这款软件。"))
        self.assertEqual(labels("烘焙师研发了两款挂耳咖啡。为期十天的会员投票已经结束。"), [])

    def test_edition_reports_article_and_line_and_skips_table_data(self):
        text = (
            "@a|研究|实验甲|评论|hf1|已有结果。\n"
            "再跑一遍，改变的是留言的规矩。\n"
            "!市场数据|标题,我实测|说明\n"
            "@b|生活|产品乙|消费|tc1|大家投了两周的票。\n"
            "投票期为两周。"
        )
        self.assertEqual({r[:2] for r in review(text)}, {("实验甲", 2), ("产品乙", 4)})

    def test_quoted_material_and_reference_links(self):
        text = (
            '---\ntitle: 我翻了\n---\n记者写道，“我实测了两款。”\n'
            '```text\n我翻了\n```\n'
            '| 本刊实测 | 价格 |\n[查看资料](https://example.com/我翻了)\n'
            '本刊实测了新版本。'
        )
        self.assertEqual([(r[1], r[2]) for r in review(text)], [(10, "亲历归属")])

    def test_percentage_point_vs_relative_change(self):
        self.assertIn("变化单位", labels("错误率从 2.4% 降至 1.2%，下降了 1.2%。"))
        self.assertFalse(labels("错误率从 2.4% 降至 1.2%，下降了 50%。"))
        self.assertFalse(labels("错误率由 2.4% 降至 1.2%，下降 1.2 个百分点。"))
        self.assertFalse(labels("占比从 100% 降至 90%，下降了 10%。"))

    def test_hints_do_not_block_or_alter_input(self):
        result = subprocess.run(
            [sys.executable, str(CHECKER), "-"], input="本刊试驾了新车。",
            text=True, capture_output=True, check=True,
        )
        self.assertIn("亲历归属", result.stdout)
        self.assertIn("第 1 行", result.stdout)

    def test_no_manuscript_is_an_input_error(self):
        result = subprocess.run(
            [sys.executable, str(CHECKER), "-"], input=" ", text=True, capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("中文稿件", result.stderr)


class ProofreadingTest(unittest.TestCase):
    def setUp(self):
        from datetime import date
        self.cutoff = date(2026, 12, 14)
        self.checks = runpy.run_path(str(CHECKER))

    def inspect(self, text, source='', *, previous=(), title='本周进展'):
        story = dict(title=title, paragraphs=[text], refs=[[1]])
        return self.checks['review_story'](story, [{'text': source}], self.cutoff, previous)

    def test_stale_promises_and_attributed_history(self):
        self.assertEqual(self.inspect('眼镜将于2026年12月10日在韩国上市。')[0]['level'], 'block')
        self.assertEqual(self.inspect('服务12月10日将上线。')[0]['label'], '预告已过期')
        for t in ('原定12月10日发售，实际进度尚不清楚。', '公司原计划于12月10日开售。',
                  '公司此前表示将于12月10日开售。', '将于12月14日晚间发布。', '将于1月5日开通。',
                  '2027年1月4日将举行活动。', '“将于12月10日发售”是原来的预告。'):
            self.assertEqual(self.inspect(t), [], t)
        self.assertEqual(self.inspect('未确认是否如期上市。', title='新品将于12月10日上市')[0]['position'], 0)

    def test_ba_construction_is_not_a_future_announcement(self):
        for t in ('12月11日的报道中将它描述为一种介于公开发布与私下交流之间的用法。',
                  '媒体在12月11日将这项调整称作新产品发布前的准备。'):
            self.assertFalse(self.inspect(t))
        for t in ('12月11日将面向公众开放。', '12月11日晚间将正式发布。', '将于12月11日在当地上市。'):
            self.assertEqual(self.inspect(t)[0]['label'], '预告已过期')

    def test_notice_and_enrollment(self):
        self.assertEqual(self.inspect('罢工已经推迟。公司尚未收到工会发出的罢工通知。')[0]['level'], 'block')
        self.assertFalse(self.inspect('工会尚未发出罢工通知。', "The union hasn't issued a strike notice."))
        self.assertIn('缺少通知', [r['label'] for r in self.inspect(
            '罢工已经推迟。', "The union hasn't issued a strike notice.")])
        self.assertTrue(self.inspect('计算机专业入学人数下降。', 'Total undergraduate enrollment fell.'))
        self.assertFalse(self.inspect('计算机专业入学人数下降。', 'First-year enrollment fell.'))

    def test_cited_evidence_and_not_keywords_alone(self):
        self.assertFalse(self.inspect('已有十家店暂停营业。', '열 곳이 휴업했다.'))
        self.assertEqual(self.inspect('停业登记增多。', '폐업 건수가 늘었다.')[0]['label'], '经营状态')
        self.assertFalse(self.inspect('结业申报增多。', '폐업 건수가 늘었다.'))
        self.assertTrue(self.inspect('已正式商用。', 'The team built a proof-of-concept.'))
        self.assertTrue(self.inspect('识别率为96.2%。', 'Accuracy reached 86.2%.'))
        self.assertFalse(self.inspect('识别率为96.2%。', 'Overall accuracy was 96.2 percent.'))
        self.assertTrue(self.inspect('模型找出了96.2%的字段。', 'The pipeline identified 96.2%.'))
        self.assertTrue(self.inspect('公司建了六层围墙。', 'A six-story wall.'))
        self.assertTrue(self.inspect('法院裁定业主无权起诉。', 'The lawyers argued they could not sue.'))

    def test_issue_checks_follow_refs(self):
        article = dict(title='制造业', packet=[5], paragraphs=['订单上升2.3%。'], refs=[[2]])
        cards = [dict(id=5, content='第一段2.3%。\n第二段2.7%。')]
        issue = dict(articles=[article])
        fn = self.checks['review_issue']
        self.assertEqual(list(fn(issue, cards, self.cutoff))[0][2], '数字缺据')
        self.assertFalse(list(fn(issue, [dict(id=5, content='简介\n订单上升2.3%。')], self.cutoff)))
        article['refs'] = [[3]]
        self.assertEqual(list(fn(issue, cards, self.cutoff))[0][2], '引用错位')

    def test_date_leads_in_markdown_and_structured_copy(self):
        rows = list(review('## 一\n2026年5月，协会发布报告。\n\n## 二\n5月2日，学校开学。'))
        self.assertEqual(rows[0][:3], ('二', 5, '导语重复'))
        prev = [{'paragraphs': ['2026年，学校开学。']}]
        self.assertTrue(self.inspect('12月10日，学校开学。', previous=prev))
        self.assertFalse(self.inspect('学校于12月10日开学。', previous=prev))
