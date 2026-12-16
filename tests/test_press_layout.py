"""Offline issue tests. The integration tests need the optional print runtime."""

import base64
import json
import os
from collections import Counter
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from hotrank.press import layout
from hotrank.press.layout import read_issue, render


def sample(count=1):
    articles = [
        {"id": f"story-{i}", "section": "科技与产业", "title": f"第 {i} 篇，入口处有什么？",
         "paragraphs": ["这段话里有 <script> 和 A & B。", "这里是第二段。"],
         "sources": [{"name": "原始资料", "url": f"https://example.org/a/{i}?a=1&b=2#one",
                      "date": "2026-12-13"}]}
        for i in range(count)
    ]
    return {"date": "2026-12-14", "number": "003", "slot": "morning", "articles": articles}


def chart(kind="bar", values=("-2.4", "0", "+4.30")):
    return {"kind": kind, "title": "分行业产量变化", "unit": "%", "note": "按相同口径同比。",
            "rows": [{"label": f"测试行业 {i}", "value": value, "ref": i}
                     for i, value in enumerate(values, start=1)]}


class LayoutTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.path = self.folder / "issue.json"
        self.pdf = self.folder / "edition.pdf"

    def write(self, issue):
        self.path.write_text(json.dumps(issue, ensure_ascii=False), encoding="utf-8")
        return self.path

    def test_optional_art_text_and_missing_date(self):
        data = sample()
        article = data["articles"][0]
        article.update(id=12, image=None, deck="")
        del article["sources"][0]["date"]
        issue = read_issue(self.write(data))
        story = issue["articles"][0]
        self.assertEqual(story["id"], "12")
        self.assertIsNone(story["image"])
        self.assertIsNone(issue["cover"])
        self.assertEqual(story["sources"][0]["date"], "")
        self.assertEqual(story["paragraphs"], article["paragraphs"])

    def test_rejects_bad_manuscripts_before_printing(self):
        for patch in ({"paragraphs": []}, {"paragraphs": [""]}, {"sources": []},
                      {"image": "../secret.png"}, {"image": "https://example.org/a.png"}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                data = sample()
                data["articles"][0].update(patch)
                read_issue(self.write(data))
        data = sample(2)
        data["articles"][1]["id"] = data["articles"][0]["id"]
        with self.assertRaisesRegex(ValueError, "重复"):
            read_issue(self.write(data))

    def test_invalid_links_leave_prior_edition_unchanged(self):
        self.pdf.write_bytes(b"previous")
        for url in ("javascript:alert(1)", "file:///tmp/x", "/relative", "https:///a",
                    "https://a b.example", "https://author@example.org", "https://example.org/%GG"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                data = sample()
                data["articles"][0]["sources"][0]["url"] = url
                render(self.write(data), self.pdf)
        self.assertEqual(self.pdf.read_bytes(), b"previous")
        self.assertFalse((self.folder / "summary.json").exists())

    def test_continuous_trend_and_two_year_table_survive_pdf_roundtrip(self):
        data = sample(2)
        line = chart("line", ["1000", "1120", "1110"])
        table = chart("table", ["24", "25", "18", "17"])
        for row, year in zip(line["rows"], (2022, 2023, 2024)):
            row["label"] = f"{year}年"
        for row, name in zip(table["rows"], ("流出2023年", "流出2024年", "流入2024年", "流入2023年")):
            row["label"] = name
        data["articles"][0]["chart"] = line
        data["articles"][1]["chart"] = table
        issue = read_issue(self.write(data))
        self.assertEqual(issue["articles"][0]["chart"]["rows"][1]["display"], "1,120")
        self.assertEqual(issue["articles"][1]["chart"]["matrix"],
                         [["项目", "2023年", "2024年"], ["流出", "24", "25"], ["流入", "17", "18"]])
        result = self.cli(data)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["charts"], 2)
        table["rows"][0]["label"] = "流出2019年"
        self.assertNotIn("matrix", read_issue(self.write(data))["articles"][1]["chart"])
        line["rows"][0]["label"] = "2020年"
        with self.assertRaisesRegex(ValueError, "连续年份"):
            read_issue(self.write(data))

    def test_rejects_invalid_chart_values_and_references(self):
        bad_ref = chart()
        bad_ref["rows"][0]["ref"] = False
        for figure in (chart("pie"), chart(values=["0"]), chart(values=["1"] * 6),
                       chart(values=["NaN", "0"]), chart(values=["10%", "0"]),
                       chart(values=["2.0", "1e3"]), bad_ref):
            with self.subTest(chart=figure), self.assertRaises(ValueError):
                data = sample()
                data["articles"][0]["chart"] = figure
                read_issue(self.write(data))

    def cli(self, data):
        result = subprocess.run(
            [sys.executable, "-m", "hotrank.press.layout", "--issue", self.write(data),
             "--output", self.pdf], capture_output=True, encoding="utf-8", timeout=90,
        )
        self.check_dependencies(result.stderr)
        return result

    def check_dependencies(self, message):
        missing = ("离线排印需要", "Cannot find module 'playwright'", "Executable doesn't exist",
                   "No module named 'pypdf'")
        if not os.environ.get("PRESS_REQUIRE_LAYOUT") and any(k in message for k in missing):
            self.skipTest("需要安装离线排印工具")

    def test_rejects_a_paragraph_lost_during_composition(self):
        run = layout._run

        def lose_paragraph(command, data, **kwargs):
            if "articles" in data:
                # Simulate a renderer that drops a paragraph before printing.
                data = json.loads(json.dumps(data))
                data["articles"][0]["paragraphs"].pop()
            return run(command, data, **kwargs)

        with patch.object(layout, "_run", side_effect=lose_paragraph):
            with self.assertRaises(RuntimeError) as error:
                render(self.write(sample()), self.pdf)
        self.check_dependencies(str(error.exception))
        self.assertIn("段落有遗漏", str(error.exception))

    def test_searchable_chinese_respects_font_specific_aliases(self):
        try:
            from pypdf import PdfWriter
            from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
            from hotrank.press.layout.verify import _restore_text
        except ModuleNotFoundError as exc:
            self.check_dependencies(str(exc))
            raise

        writer = PdfWriter()
        page = writer.add_blank_page(width=400, height=500)
        fonts = DictionaryObject()
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): fonts})
        for name in ('/Subset+STSongti-SC-Regular', '/Other'):
            cmap = DecodedStreamObject()
            cmap.set_data(b'<01> <2F1C>\n<02> <2F1D>\n<03> <2EE5>\n<04> <2EC9>\n')
            fonts[NameObject(name)] = DictionaryObject({
                NameObject('/BaseFont'): NameObject(name), NameObject('/ToUnicode'): cmap})
        _restore_text(writer)
        self.assertIn(b'<01> <53E3>', fonts['/Subset+STSongti-SC-Regular']['/ToUnicode'].get_data())
        self.assertEqual(fonts['/Other']['/ToUnicode'].get_data(),
                         b'<01> <53C8>\n<02> <53E3>\n<03> <9C7C>\n<04> <8D1D>\n')
        self.assertFalse(self.pdf.exists())
        self.assertFalse((self.folder / "summary.json").exists())

    def test_sol_illustrated_openings_stay_with_text(self):
        data = sample(6)
        # Opaque one-pixel PNG, enlarged by the same CSS as real square illustrations.
        (self.folder / "square.png").write_bytes(base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="))
        for story in data["articles"]:
            story.update(image="square.png", paragraphs=["列车沿着海岸驶向下一站。" * 12] * 3)
        data["articles"][-1]["section"] = "最后一页"
        for variant in ("D1 · Sol", "D2 · Sol"):
            with self.subTest(variant=variant):
                data["variant"] = variant
                result = self.cli(data)
                self.assertEqual(result.returncode, 0, result.stderr)
                for entry in json.loads(result.stdout)["toc"]:
                    self.assertEqual(entry["image_page"], entry["start"])
                    self.assertGreaterEqual(entry["image_height_px"], 210)
                    self.assertGreaterEqual(entry["opening_lines"], 3)

    def test_compact_punctuation_preserves_sources_and_number_groups(self):
        from hotrank.press.layout.typography import compact
        raw = '集团称，Liquid Intelligent Technologies已连接689所学校；另有385,200名学生。增长3.5%。'
        result = '集团称, Liquid Intelligent Technologies 已连接 689 所学校; 另有 385,200 名学生。增长 3.5%。'
        self.assertEqual(compact(raw), result)
        self.assertEqual(compact(result), result)
        data = sample()
        story = data['articles'][0]
        story['paragraphs'][0] = raw
        self.assertEqual(read_issue(self.write(data))['articles'][0]['paragraphs'][0], raw)
        data['typography'] = 'compact'
        printed = read_issue(self.write(data))['articles'][0]
        self.assertEqual(printed['paragraphs'][0], result)
        self.assertEqual(printed['sources'], story['sources'])
        self.assertEqual(json.loads(self.path.read_text())['articles'][0]['paragraphs'][0], raw)

    def test_compact_columns_keep_english_words_and_thousands_together(self):
        data = sample()
        data.update(typography='compact', variant='D2.1 · 修订')
        line = ('Nuvion此前也通过收购扩张：该公司于2026年10月收购尼日利亚金融科技企业Evolution，'
                '后者开发多币种账户和跨境支付产品。集团称，Liquid Intelligent Technologies已连接689所学校，'
                '让超过385,200名学习者能够上网；Econet InfraCo另为100所学校接通网络。')
        data['articles'][0]['paragraphs'] = [line * 32]
        result = self.cli(data)
        self.assertEqual(result.returncode, 0, result.stderr)
        from pypdf import PdfReader
        reader = PdfReader(self.pdf)
        text = '\n'.join(page.extract_text() for page in reader.pages)
        for word in ('Evolution', 'Nuvion', 'Liquid', 'Intelligent', 'Technologies', '385,200'):
            self.assertEqual(text.count(word), 32, word)

    def test_cli_paginated_issue_and_long_unpunctuated_text(self):
        data = sample(23)
        for article in data["articles"]:
            article["paragraphs"].append("在街角的旧书店里，每天都有新读者来找这本杂志。" * 38)
        data["articles"][0]["paragraphs"].append("从市场走到出口刚好十分钟" * 280)
        result = self.cli(data)
        self.assertEqual(result.returncode, 0, result.stderr)
        stats = json.loads((self.folder / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(stats, json.loads(result.stdout))
        self.assertEqual(stats["articles"], 23)
        self.assertEqual(stats["paragraphs"], 70)
        self.assertEqual(stats["unique_urls"], 23)
        self.assertGreater(stats["toc_pages"], 1)
        self.assertGreater(stats["body_pages"], 20)
        self.assertEqual(stats["total_pages"], stats["body_pages"] + stats["toc_pages"] + 2)
        self.assertGreater(stats["toc"][0]["end"], 2)
        self.assertEqual(stats["toc"][-1]["end"], stats["body_pages"])
        self.assertTrue(self.pdf.read_bytes().startswith(b"%PDF-"))
        self.assertFalse(list(self.folder.glob(".hotday-*")))

    def test_balanced_wrapped_contents_and_inline_charts(self):
        data = sample(32)
        for i, article in enumerate(data["articles"]):
            if i % 3 == 0:
                article["title"] += "城市图书馆周末延长开放时间，居民最希望增加哪些服务？"
        figures = [chart(), chart("table"), chart(values=["-5", "-2.2"]),
                   chart(values=["0.00", "0"]), chart(values=["1", "2", "3", "4", "5"])]
        # Some Chromium CMaps on macOS encode the last glyph as radical U+2EC5.
        figures[0]["rows"][0]["label"] = "承认有偏见"
        for i, figure in enumerate(figures):
            data["articles"][i]["chart"] = figure
        data["articles"][2]["paragraphs"].pop()
        result = self.cli(data)
        self.assertEqual(result.returncode, 0, result.stderr)
        stats = json.loads(result.stdout)
        counts = Counter(t["toc_page"] for t in stats["toc"])
        self.assertGreaterEqual(len(counts), 2)
        self.assertGreaterEqual(min(counts.values()), 8)
        self.assertLessEqual(max(counts.values()) - min(counts.values()), 2)
        self.assertEqual(stats["charts"], len(figures))
        self.assertEqual(stats["paragraphs"], 63)
        self.assertEqual(stats["unique_urls"], 32)
        for entry in stats["toc"][:len(figures)]:
            self.assertLessEqual(entry["start"], entry["chart_page"])
            self.assertLessEqual(entry["chart_page"], entry["end"])

    def test_rejects_chart_lost_during_composition(self):
        data = sample()
        data["articles"][0]["chart"] = chart()
        run = layout._run

        def lose_chart(command, payload, **kwargs):
            if "articles" in payload:
                payload = json.loads(json.dumps(payload))
                del payload["articles"][0]["chart"]
            return run(command, payload, **kwargs)

        with patch.object(layout, "_run", side_effect=lose_chart):
            with self.assertRaises(RuntimeError) as error:
                render(self.write(data), self.pdf)
        self.check_dependencies(str(error.exception))
        self.assertIn("图表有遗漏", str(error.exception))
        self.assertFalse(self.pdf.exists())

    def test_short_evening_issue_and_overflow(self):
        data = sample()
        data.update(slot="evening", cover="")
        result = self.cli(data)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["total_pages"], 4)
        original = self.pdf.read_bytes()
        data["articles"][0]["title"] = "超长标题" * 500
        result = self.cli(data)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("超出", result.stderr)
        self.assertEqual(self.pdf.read_bytes(), original)
        self.assertFalse(list(self.folder.glob(".hotday-*")))
