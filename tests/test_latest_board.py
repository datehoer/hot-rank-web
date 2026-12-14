import json
import os
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from hotrank.services import latest_board, rank_data


def card(source):
    return {"tablename": source, "name": source.upper()}


def payload(label):
    return [{"title": label, "url": "https://example.com", "hotScore": 3}]


def row(source, data):
    return {"source": source, "data": json.dumps(data), "insert_time": 1234567890}


class LatestBoardTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, HOTRANK_READ_CURRENT="1"))
        self.pool = MagicMock()
        self.conn = AsyncMock()
        self.pool.acquire.return_value.__aenter__.return_value = self.conn
        self.cache = self.enterContext(patch.object(rank_data, "redis_cache", AsyncMock()))
        self.rss = self.enterContext(patch.object(rank_data, "generate_rank_rss"))

    async def load(self, cards, blog=None):
        entries = {"card_table": json.dumps(cards), "myblog": json.dumps(blog) if blog else None}
        self.cache.get.side_effect = entries.get
        return await rank_data.load_rank_data(self.pool, "hot")

    async def test_default_keeps_source_tables_and_ties_use_latest_id(self):
        del os.environ["HOTRANK_READ_CURRENT"]
        self.conn.fetchrow.return_value = row("36kr", payload("Legacy"))
        result = await self.load([card("36kr")])
        self.assertEqual(result["data"][0]["data"][0]["hot_label"], "Legacy")
        self.conn.fetch.assert_not_called()
        sql = self.conn.fetchrow.await_args.args[0]
        self.assertIn('public."36kr"', sql)
        self.assertIn("ORDER BY insert_time DESC, id DESC LIMIT 1", sql)

    async def test_cache_hit_does_not_read_database_or_write_rss(self):
        self.cache.get.return_value = '[{"name": "Cached"}]'
        result = await rank_data.load_rank_data(self.pool, "hot")
        self.assertEqual(result, {"code": 200, "msg": "success", "data": [{"name": "Cached"}]})
        self.cache.get.assert_awaited_once_with("rank")
        self.pool.acquire.assert_not_called()
        self.cache.setex.assert_not_called()
        self.rss.assert_not_called()

    async def test_primary_survives_mirror_gaps_without_reading_frozen_sources(self):
        with patch.dict(os.environ, HOTRANK_BOARD_PRIMARY="1", HOTRANK_READ_CURRENT="0"):
            self.conn.fetch.side_effect = [
                [row("36kr", payload("Current"))],
                [row("cbc", []), row("cbc", payload("Staged"))],
            ]
            result = await self.load([card("36kr"), card("cbc")])
            self.assertEqual([b["data"][0]["hot_label"] for b in result["data"]],
                             ["Current", "Staged"])
            self.assertEqual(self.conn.fetch.await_args_list[0].args[0], latest_board._PRIMARY)
            self.assertIn("board_inbox", self.conn.fetch.await_args_list[1].args[0])
            self.conn.fetchrow.assert_not_awaited()

    async def test_primary_emergency_fallback_requires_both_new_paths_to_fail(self):
        self.conn.fetch.side_effect = [TimeoutError(), TimeoutError()]
        self.conn.fetchrow.return_value = row("cbc", payload("Legacy"))
        with patch.dict(os.environ, HOTRANK_BOARD_PRIMARY="1"), self.assertLogs(level="WARNING"):
            result = await self.load([card("cbc")])
        self.assertEqual(result["data"][0]["data"][0]["hot_label"], "Legacy")
        self.conn.fetchrow.assert_awaited_once()
        with self.assertRaises(ValueError):
            await latest_board.fetch_staged_boards(self.conn, 'a"b')

    async def test_primary_without_source_table_keeps_other_cards_on_a_double_miss(self):
        self.conn.fetch.side_effect = [[row("36kr", payload("Current"))], []]
        self.conn.fetchval.return_value = False
        with patch.dict(os.environ, HOTRANK_BOARD_PRIMARY="1"), self.assertLogs(level="WARNING"):
            result = await self.load([card("cbc"), card("36kr")])
        self.assertEqual([b["name"] for b in result["data"]], ["36KR"])
        self.assertEqual(self.conn.fetchval.await_args.args[1], 'public."cbc"')
        self.conn.fetchrow.assert_not_awaited()

    async def test_batch_preserves_blog_card_order_douban_and_cache(self):
        self.conn.fetch.return_value = [
            row("douban_movie", [{"data": payload("A")}, {"data": payload("B")}]),
            row("36kr", payload("Current")),
        ]
        self.conn.fetchrow.return_value = row("cbc", payload("Fallback"))
        blog = {"name": "Blog", "data": []}
        result = await self.load([card(s) for s in ("myblog", "36kr", "cbc", "douban_movie")], blog)
        self.assertEqual(result["code"], 200)
        boards = result["data"]
        self.assertEqual(boards[0], blog)
        self.assertEqual([b["data"][0]["hot_label"] for b in boards[1:]],
                         ["Current", "Fallback", "A", "B"])
        self.assertEqual([b["id"] for b in boards[-2:]], [998, 999])
        self.assertEqual(boards[1]["insert_time"],
                         time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(1234567890)))
        self.conn.fetch.assert_awaited_once_with(
            latest_board._LATEST, ["36kr", "cbc", "douban_movie"], timeout=3
        )
        self.conn.fetchrow.assert_awaited_once()
        self.assertIn('public."cbc"', self.conn.fetchrow.await_args.args[0])
        self.rss.assert_called_once_with(boards)
        self.cache.setex.assert_awaited_once_with("rank", 3600, json.dumps(boards, ensure_ascii=False))

    async def test_missing_table_or_timeout_falls_back_to_source(self):
        self.conn.fetch.side_effect = [TimeoutError(), RuntimeError("missing schema")]
        self.conn.fetchrow.return_value = row("cbc", payload("Legacy"))
        for _ in range(2):
            with self.assertLogs(level="WARNING"):
                result = await self.load([card("cbc")])
            self.assertEqual(result["data"][0]["data"][0]["hot_label"], "Legacy")
        self.assertEqual(self.conn.fetchrow.await_count, 2)

    async def test_malformed_and_empty_rows_fall_back_independently(self):
        self.conn.fetch.return_value = [
            row("cbc", [{}]), row("36kr", []), row("v2ex", payload("Current"))
        ]
        self.conn.fetchrow.side_effect = [row("cbc", payload("Old")), None]
        with self.assertLogs(level="WARNING"):
            result = await self.load([card("cbc"), card("36kr"), card("v2ex")])
        self.assertEqual([b["data"][0]["hot_label"] for b in result["data"]], ["Old", "Current"])
        self.assertEqual(self.conn.fetchrow.await_count, 2)

    async def test_bad_catalog_entries_never_reach_sql(self):
        bad = ['bad" sql', "", "z" * 64, "myblog", None]
        cards = [{"tablename": source} for source in bad] + [None, {}]
        self.assertEqual(await latest_board.fetch_boards(self.conn, cards), {})
        for source in bad:
            with self.assertRaises(ValueError):
                await latest_board.fetch_source_board(self.conn, source)
        self.conn.fetch.assert_not_called()
        self.conn.fetchrow.assert_not_called()
        self.conn.fetch.return_value = []
        await latest_board.fetch_boards(self.conn, [*cards, card("36kr"), card("36kr")])
        self.assertEqual(self.conn.fetch.await_args.args[1], ["36kr"])
