"""Optional checks against an isolated local database. See docs/rank-reads.md."""
import json
import os
import unittest
from unittest.mock import patch

import asyncpg
from pgvector.asyncpg import register_vector

from hotrank.agent.tools import rank_query
from hotrank.services import latest_board


SOCKET = os.getenv("HOTRANK_TEST_PG_SOCKET")


@unittest.skipUnless(SOCKET, "requires the isolated PostgreSQL test fixture")
class RankPostgresTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertTrue(os.path.isabs(SOCKET))
        self.conn = await asyncpg.connect(
            host=SOCKET, port=int(os.environ["HOTRANK_TEST_PG_PORT"]),
            user="lab", database="webtest", timeout=5,
        )
        self.addAsyncCleanup(self.conn.close)
        identity = await self.conn.fetchrow("SELECT current_database(), current_user, inet_server_addr()")
        self.assertEqual(tuple(identity), ("webtest", "lab", None))
        await register_vector(self.conn)
        tx = self.conn.transaction()
        await tx.start()

        async def rollback():
            await tx.rollback()

        self.addAsyncCleanup(rollback)
        await self.conn.execute("SET LOCAL statement_timeout = '10s'; SET LOCAL lock_timeout = '1s'")

    async def test_expiry_boundary_and_same_second_tiebreak(self):
        self.enterContext(patch.dict(os.environ, HOTRANK_READ_CURRENT="1"))
        await self.conn.execute("""
            CREATE TABLE public.boardtest (id bigint, insert_time bigint, data jsonb);
            INSERT INTO public.boardtest VALUES
                (2, 123, '["new"]'), (1, 123, '["old"]'), (3, 100, '["late"]');
            INSERT INTO rank_store.current_board (source, source_row_id, captured_at, payload)
            SELECT source, 1, EXTRACT(EPOCH FROM NOW())::bigint - age, '["item"]'::jsonb
            FROM (VALUES ('fresh', 0), ('boundary', 5400), ('expired', 5401), ('future', -1))
                 AS boards(source, age);
        """)
        cards = [{"tablename": name} for name in ("fresh", "boundary", "expired", "future", "missing")]
        boards = await latest_board.fetch_boards(self.conn, cards)
        self.assertEqual(set(boards), {"fresh", "boundary"})
        self.assertEqual(json.loads(boards["fresh"]["data"]), ["item"])
        row = await latest_board.fetch_source_board(self.conn, "boardtest")
        self.assertEqual(json.loads(row["data"]), ["new"])

    async def test_primary_stale_and_future_boundaries_and_staging_order(self):
        self.enterContext(patch.dict(os.environ, HOTRANK_BOARD_PRIMARY="1"))
        await self.conn.execute("""
            CREATE TABLE rank_store.board_inbox (LIKE rank_store.current_board);
            INSERT INTO rank_store.current_board VALUES ('old',1,1,'["old"]'),
                ('future',1,4102444800,'["invalid"]');
            INSERT INTO rank_store.board_inbox VALUES ('old',3,2,'["newest"]'),
                ('old',2,2,'["older"]'), ('old',4,1,'["late"]'), ('old',5,4102444800,'[]');
        """)
        boards = await latest_board.fetch_boards(self.conn, [{"tablename": "old"},
                                                             {"tablename": "future"}])
        self.assertEqual(set(boards), {"old"})
        rows = await latest_board.fetch_staged_boards(self.conn, "old")
        self.assertEqual([json.loads(r["data"]) for r in rows], [["newest"], ["older"]])
        self.assertIsNone(await latest_board.fetch_source_board(self.conn, "missing"))
        self.assertEqual(await self.conn.fetchval("SELECT 1"), 1)

    async def test_real_half_index_reranks_and_filters_with_original_scores(self):
        # Only the tiny test fixture discourages explicit sorting, never the API.
        await self.conn.execute("""
            SET LOCAL enable_sort = off;
            SET LOCAL jit = off;
            WITH ins1 AS (
                INSERT INTO hot_topic (source, title, url, hot_value, first_seen, last_seen, has_embedding)
                SELECT 'test' || i % 5, 'item' || i, 'https://example.org', i::text,
                    0, EXTRACT(EPOCH FROM NOW())::bigint, true
                FROM generate_series(1, 64) i
                RETURNING id, title, last_seen
            )
            INSERT INTO hot_topic_embedding (topic_id, embedding, window_ts)
            SELECT id,
                (ARRAY[1, substring(title FROM 5)::real / 200] || array_fill(0::real, ARRAY[1534]))::vector,
                ((last_seen / 604800) + 1) * 604800
            FROM ins1;
            WITH src(source, title, url, hot, age, x) AS (VALUES
                ('test1', 'tie-low', 'url', '3', 0, 1),
                ('test2', 'tie-high', 'url', '9', 0, 1),
                ('test3', 'tie-null', 'url', NULL, 0, 1),
                ('test1', 'no-link', NULL, '9', 0, 1),
                ('test2', 'blank', '  ', '9', 0, 1),
                ('test3', 'too-old', 'url', '9', 2592001, 1),
                ('test4', 'orthogonal', 'url', '9', 0, 0),
                ('hidden', 'unauthorized', 'url', '9', 0, 1)
            ), ins2 AS (
                INSERT INTO hot_topic (source, title, url, hot_value, first_seen, last_seen, has_embedding)
                SELECT source, title, url, hot, 0, EXTRACT(EPOCH FROM NOW())::bigint - age, true
                FROM src
                RETURNING id, source, title, last_seen
            )
            INSERT INTO hot_topic_embedding (topic_id, embedding, window_ts)
            SELECT ins2.id,
                (ARRAY[src.x, 1 - src.x] || array_fill(0::real, ARRAY[1534]))::vector,
                ((ins2.last_seen / 604800) + 1) * 604800
            FROM ins2 JOIN src ON src.source = ins2.source AND src.title = ins2.title;
        """)
        args = (self.conn, [1.0] + [0.0] * 1535, 8, 720, [f"test{i}" for i in range(5)], True)
        exact = await rank_query.fetch_rankings(*args, use_half=False)
        half = await rank_query.fetch_rankings(*args, use_half=True)
        self.assertEqual(half[0]["candidate_count"], 48)
        self.assertEqual([r["title"] for r in half[:3]], ["tie-high", "tie-low", "tie-null"])
        self.assertEqual([(r["id"], r["similarity"]) for r in half],
                         [(r["id"], r["similarity"]) for r in exact])
        all_hits = await rank_query.fetch_rankings(*args[:2], 100, *args[3:], use_half=False)
        self.assertEqual(len(all_hits), 67)
        with patch.object(rank_query, "_HALF_INDEX", "idx_hot_topic_embedding"):
            self.assertEqual(await rank_query.fetch_rankings(*args, use_half=True), exact)
        with patch.object(rank_query, "_HALF", "SELECT invalid syntax("), self.assertLogs(level="WARNING"):
            self.assertEqual(await rank_query.fetch_rankings(*args, use_half=True), exact)
