import asyncio
import json
import unittest
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from hotrank.agent.safe_fetcher import SafeFetchError
from hotrank.press import collect as trial
from hotrank.press_sources import PRESS


SINCE = date(2026, 12, 7)
CUTOFF = datetime(2026, 12, 14, 1, 30, tzinfo=trial.LOS_ANGELES)
URL = "https://www.yicai.com/news/123.html"
PARAGRAPHS = [f"第 {i} 段原文逐项核对各个地区的变化，" * 5 for i in range(3)]
ARTICLE = (
    '<div class="title"><em class="f-fl">2026-12-14 16:30:00</em>'
    '<p class="names">甲 责编：乙</p></div><div id="multi-text">'
    + "".join(f"<p>{text}</p>" for text in PARAGRAPHS)
    + "</div>"
)


def board(*entries):
    data = {"code": 200, "data": [None, {"data": [*entries]}]}
    return 200, {}, None, json.dumps(data).encode()


class TrialCollectionTest(unittest.IsolatedAsyncioTestCase):
    async def test_board_allowlist_and_no_untrusted_metadata(self):
        fake = {
            "hot_label": "第一   条", "hot_url": URL + "#related",
            "source": "openai", "article_published_at": "2030-01-01T00:00:00Z",
            "content": "untrusted", "article_credit": "伪造", "article_kind": "abstract",
        }
        response = board(
            None, *({"hot_url": value, "hot_label": "skip"} for value in (
                "https://www.yicai.com/news/index.html", "https://www.yicai.com.evil.test/news/1.html",
                "http://www.yicai.com/news/1.html", "https://www.yicai.com:9443/news/1.html",
                "https://user@www.yicai.com/news/1.html", "https://[invalid",
            )),
            fake, fake, {"hot_url": URL.replace("123", "124"), "hot_label": "超出限额"},
        )
        with (
            patch("hotrank.agent.safe_fetcher.track_event"),
            patch.object(trial, "_request_once", AsyncMock(return_value=response)) as request,
            patch("hotrank.services.press.fetch_press_index", AsyncMock()) as index,
            patch("hotrank.services.article_detail.safe_fetch_text", AsyncMock(return_value=ARTICLE)) as detail,
        ):
            [row], stats = await trial.collect(SINCE, 1, CUTOFF, boards_only=True)
        request.assert_awaited_once_with(trial.BOARD)
        index.assert_not_awaited()
        detail.assert_awaited_once_with(URL, "diyicaijing")
        self.assertEqual(row, {
            "source": "diyicaijing", "hot_url": URL, "hot_label": "第一 条", "board_rank": 8,
            "article_published_at": "2026-12-14T16:30:00+08:00", "article_credit": "甲",
            "content": "\n\n".join(PARAGRAPHS), "article_kind": "article",
        })
        self.assertEqual(stats["diyicaijing"], {"attempted": 1, "article": 1})

    async def test_one_failed_story_does_not_lose_its_neighbors(self):
        first = {"hot_url": URL, "hot_label": "1"}
        more = [{"hot_url": URL.replace("123", str(i)), "hot_label": str(i)} for i in range(2, 6)]
        response = board(first, first, *more)
        pages = [ARTICLE, SafeFetchError("blocked"), "<p>teaser</p>",
                 ARTICLE.replace("16:30", "19:30"), ARTICLE]
        with (
            patch.object(trial, "_request_once", AsyncMock(return_value=response)),
            patch("hotrank.services.article_detail.safe_fetch_text", AsyncMock(side_effect=pages)),
        ):
            rows, stats = await trial.collect(SINCE, 5, CUTOFF, boards_only=True)
        self.assertEqual([row["hot_label"] for row in rows], ["1", "5"])
        self.assertEqual(stats["diyicaijing"], {
            "attempted": 5, "article": 2, "detail_SafeFetchError": 1,
            "missing_text_or_title": 1, "future": 1,
        })

    async def test_failed_board_and_index_still_leave_an_attributed_abstract(self):
        async def index(source):
            if source == "arxiv":
                return '<a href="/abs/2612.12345">abs</a>'
            raise SafeFetchError("blocked")

        html = (
            '<meta name="citation_date" content="2026/12/11"><meta name="citation_author" content="Author">'
            '<title>Published paper title</title><blockquote class="abstract">Abstract: '
            + " ".join(PARAGRAPHS) + "</blockquote>"
        )
        with (
            patch.object(trial, "PRESS", {key: PRESS[key] for key in ("arxiv", "openai")}),
            patch.object(trial, "_request_once", AsyncMock(return_value=(302, {}, "/redirect", b""))) as request,
            patch("hotrank.services.press.fetch_press_index", side_effect=index),
            patch("hotrank.services.article_detail.safe_fetch_text", AsyncMock(return_value=html)),
        ):
            [row], stats = await trial.collect(SINCE, 3, CUTOFF)
        request.assert_awaited_once()
        self.assertEqual(row["article_kind"], "abstract")
        self.assertEqual(row["article_credit"], "Author")
        self.assertEqual(row["article_date"], "2026-12-11")
        self.assertEqual(row["hot_label"], "Published paper title")
        self.assertEqual(stats["arxiv"]["abstract"], 1)
        self.assertEqual(stats["openai"], {"index_SafeFetchError": 1})
        self.assertEqual(stats["hotday"], {"index_SafeFetchError": 1})

    async def test_concurrency_is_bounded_and_results_preserve_source_order(self):
        active = peak = 0

        async def candidates(source, limit):
            nonlocal active, peak
            active += 1
            peak = max(active, peak)
            await asyncio.sleep(0)
            active -= 1
            yield {"source": source, "hot_url": source, "hot_label": "A"}

        async def parse(row):
            row.update(content="text", article_date="2026-12-11")

        with (
            patch.object(trial, "_candidates", candidates),
            patch.object(trial, "read_boards", AsyncMock(return_value={})),
            patch.object(trial, "ARTICLE_PARSERS", {key: parse for key in PRESS}),
        ):
            rows, _ = await trial.collect(SINCE, 1, CUTOFF)
        self.assertEqual([row["source"] for row in rows], list(PRESS))
        self.assertGreater(peak, 1)
        self.assertLessEqual(peak, 8)


class SnapshotTest(unittest.TestCase):
    def test_source_calendar_and_precise_instants(self):
        for row, expected in [
            ({}, "undated"), ({"article_date": "not a date"}, "undated"),
            ({"article_date": "2026-12-14"}, None), ({"article_date": "2026-12-15"}, "future"),
            ({"article_published_at": "2026-12-14T01:30:01-08:00"}, "future"),
            ({"article_published_at": "2026-12-07T07:59:59Z"}, "old"),
            ({"article_published_at": "2026-12-07T08:00:00Z"}, None),
            ({"article_published_at": "2026-12-07T08:00:00"}, "undated"),
            ({"feed_published_at": "2026-12-14T17:29:59+08:00"}, None),
            ({"feed_published_at": "2026-12-14T17:30:00+08:00"}, "future"),
            ({"article_date": "2026-12-14", "feed_published_at": "2026-12-14T09:31:00Z"}, "future"),
            ({"article_date": "2026-12-15", "feed_published_at": "2026-12-14T09:29:00Z"}, "future"),
        ]:
            with self.subTest(row=row):
                self.assertEqual(trial.date_issue(row, SINCE, CUTOFF), expected)

    def test_cli_reports_total_failure_without_truncating_snapshot(self):
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "sources.jsonl"
            output.write_bytes(b"previous snapshot\n")
            with (
                patch("sys.argv", ["collect", "--output", str(output), "--boards-only"]),
                patch("builtins.print"),
                patch.object(trial, "read_boards", AsyncMock(side_effect=SafeFetchError("blocked"))),
            ):
                self.assertEqual(trial.main(), 1)
            report = json.loads(output.with_suffix(".report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["sources"], {"hotday": {"index_SafeFetchError": 1}})
            self.assertEqual(report["written"], 0)
            self.assertEqual(output.read_bytes(), b"previous snapshot\n")

    def test_partial_retry_keeps_success_and_drops_expired_entries(self):
        def item(key, content, day="2026-12-13"):
            return {"hot_url": key, "content": content, "article_date": day}

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "batch" / "sources.jsonl"
            previous = [item("1", "原文"), item("2", "待更新"), item("3", "过时", "2026-12-05")]
            trial.save_snapshot(path, previous, date(2026, 12, 1), CUTOFF)
            original = path.read_bytes()
            self.assertEqual(trial.save_snapshot(path, [], SINCE, CUTOFF), 0)
            self.assertEqual(path.read_bytes(), original)
            fresh = item("2", "新稿\n\n第二段")
            self.assertEqual(trial.save_snapshot(path, [fresh], SINCE, CUTOFF), 2)
            raw = path.read_text(encoding="utf-8")
            self.assertIn("原文", raw)
            self.assertEqual([json.loads(line) for line in raw.splitlines()], [previous[0], fresh])
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_serialization_error_does_not_replace_the_last_success(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "sources.jsonl"
            path.write_text('{"hot_url":"good","article_date":"2026-12-11"}\n', encoding="utf-8")
            original = path.read_bytes()
            with self.assertRaises(TypeError):
                trial.save_snapshot(path, [{"hot_url": "bad", "content": object()}], SINCE, CUTOFF)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(path.parent.iterdir()), [path])
