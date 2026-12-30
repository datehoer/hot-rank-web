import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from hotrank.agent.tools import rank_query, search_rankings


SOURCES = ["36kr", "cbc", "v2ex", "fivech", "nodeseek"]
VECTOR = [1.0] + [0.0] * 1535
PLAN = json.dumps([{"Plan": {"Plans": [{"Index Name": "idx_hot_topic_embedding_half_hnsw"}]}}])


def hit(i, count=48):
    return {
        "id": i, "source": "36kr", "title": str(i), "url": "https://example.com",
        "hot_value": "88", "similarity": 0.9, "candidate_count": count,
    }


class RankQueryTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, HOTRANK_SEARCH_HALF="1"))
        self.conn = MagicMock()
        self.conn.fetchval = AsyncMock(side_effect=[True, PLAN])
        self.conn.execute = AsyncMock()
        self.conn.fetch = AsyncMock(return_value=[hit(1), hit(2)])

    async def query(self, *, use_half=True, need_hot=True):
        return await rank_query.fetch_rankings(
            self.conn, VECTOR, 2, 720, SOURCES, need_hot, use_half=use_half
        )

    def test_pilot_bounds(self):
        use = rank_query.use_half_search
        self.assertTrue(use(72, SOURCES, 8))
        self.assertFalse(use(71, SOURCES, 8))
        self.assertFalse(use(720, SOURCES[:4] * 2, 8))
        self.assertFalse(use(720, SOURCES, 49))
        del os.environ["HOTRANK_SEARCH_HALF"]
        self.assertFalse(use(720, SOURCES, 8))

    async def test_exact_does_not_probe_the_database_for_half_support(self):
        await self.query(use_half=False, need_hot=False)
        self.conn.transaction.assert_not_called()
        self.conn.fetchval.assert_not_called()
        self.conn.execute.assert_not_called()
        sql, *args = self.conn.fetch.await_args.args
        self.assertNotIn("halfvec", sql)
        self.assertIn("ORDER BY similarity DESC LIMIT $2", sql)
        self.assertEqual(args, [VECTOR, 2, 720, SOURCES])

    async def test_half_scopes_then_reranks_original_vectors_and_orders_ties(self):
        result = await self.query()
        self.assertEqual(result, [hit(1), hit(2)])
        settings = self.conn.execute.await_args.args[0]
        self.assertIn("SET LOCAL hnsw.ef_search = 800", settings)
        self.assertIn("SET LOCAL hnsw.iterative_scan = strict_order", settings)
        self.assertNotIn("enable_sort", settings)
        sql, *args = self.conn.fetch.await_args.args
        scope, final = sql.split("LIMIT 48")
        self.assertIn("t.source = ANY($4)", scope)
        self.assertIn("t.last_seen >=", scope)
        self.assertIn("NULLIF(BTRIM(t.url), '') IS NOT NULL", scope)
        self.assertIn("ORDER BY e.embedding::halfvec(1536) <=>", scope)
        self.assertIn("1 - (embedding <=> $1::vector) > 0.3", final)
        self.assertIn("ORDER BY similarity DESC, hot_value DESC NULLS LAST", final)
        self.assertNotIn("halfvec", final)
        self.assertEqual(args, [VECTOR, 2, 720, SOURCES])
        self.assertEqual(self.conn.fetchval.await_args.args[1:], tuple(args))
        self.assertTrue(self.conn.fetchval.await_args.args[0].startswith("EXPLAIN"))

    async def test_unavailable_extension_or_unselected_index_uses_exact(self):
        for responses in ([False], [True, '[{"Plan": {"Node Type": "Seq Scan"}}]']):
            self.conn.fetchval.side_effect = responses
            self.conn.fetch.reset_mock()
            await self.query()
            self.conn.fetch.assert_awaited_once()
            self.assertNotIn("halfvec", self.conn.fetch.await_args.args[0])

    async def test_short_candidate_pool_or_filtered_results_retry_exact(self):
        for partial in ([], [hit(1)], [hit(1, 47), hit(2, 47)]):
            self.conn.fetchval.side_effect = [True, PLAN]
            self.conn.fetch.side_effect = [partial, [hit(3)]]
            self.assertEqual(await self.query(), [hit(3)])
            self.assertNotIn("halfvec", self.conn.fetch.await_args.args[0])

    async def test_error_exits_failed_transaction_before_exact_retry(self):
        tx = self.conn.transaction.return_value

        async def fetch(sql, *_args, **_kwargs):
            if "halfvec" in sql:
                raise TimeoutError()
            tx.__aexit__.assert_awaited_once()
            self.assertIs(tx.__aexit__.await_args.args[0], TimeoutError)
            return [hit(5)]

        self.conn.fetch.side_effect = fetch
        with self.assertLogs(level="WARNING"):
            self.assertEqual(await self.query(), [hit(5)])

    async def test_external_cancellation_is_never_retried(self):
        self.conn.fetch.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await self.query()
        self.conn.fetch.assert_awaited_once()

    async def test_result_cache_isolation_and_api_shape(self):
        pool = MagicMock()
        pool.acquire.return_value.__aenter__.return_value = self.conn
        cache = AsyncMock()
        cache.get.side_effect = [json.dumps(VECTOR), None, json.dumps(VECTOR), "[]"]
        with patch.object(search_rankings, "redis_cache", cache):
            args = (pool, "query", 720, SOURCES, False, 2)
            response = await search_rankings.search_rank_data(*args)
            self.assertTrue(response.ok)
            self.assertEqual(response.source, SOURCES)
            self.assertEqual([entry["id"] for entry in response.data], [1, 2])
            self.assertNotIn("candidate_count", response.data[0])
            self.assertNotIn("hot_value DESC", self.conn.fetch.await_args.args[0])
            key = search_rankings.build_rank_result_cache_key(*args[1:])
            self.assertEqual(cache.set.await_args.args[0], key + ":half-v1")
            self.assertEqual(cache.set.await_args.kwargs["ex"], 180)
            os.environ["HOTRANK_SEARCH_HALF"] = "0"
            response = await search_rankings.search_rank_data(*args)
            self.assertEqual(response.data, [])
            self.assertEqual(cache.get.await_args.args[0], key)
            pool.acquire.assert_called_once()
