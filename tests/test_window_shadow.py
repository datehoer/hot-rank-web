"""Only synthetic rows, and an optional socket-only, disposable test cluster."""
import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg
from pgvector.asyncpg import register_vector

from hotrank.agent.tools import rank_query, search_rankings, window_shadow as shadow


SOURCES = ["sample_source_" + str(i) for i in range(5)]
VECTOR = [0.987654321] + [0.0] * 1535
CUTOFF = 1700000000
NAME = f"idx_hot_topic_window_{CUTOFF}"
ACTIVE = [{"valid": True, "index_name": NAME, "cutoff": CUTOFF, "index_oid": 100}]
SCAN = {"Node Type": "Index Scan", "Schema": "public", "Relation Name": "hot_topic_embedding",
        "Index Name": NAME}
PLAN = json.dumps([{"Plan": {"Plans": [SCAN]}}])
IDS = tuple(range(123456780, 123456788))
ARGS = (VECTOR, 8, CUTOFF, SOURCES)


def hits(ids=IDS, candidates=48):
    return [
        {"id": i, "title": "private_title", "source": SOURCES[0], "url": "private_url",
         "hot_value": "9", "similarity": 0.91, "candidate_count": candidates,
         "window_start": CUTOFF, "topic_oid": 200}
        for i in ids
    ]


def logged(log):
    return [json.loads(record.getMessage().split(" ", 1)[1]) for record in log.records]


class WindowShadowTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(
            os.environ, HOTRANK_SEARCH_HALF="0", HOTRANK_WINDOW_SHADOW="1",
            HOTRANK_WINDOW_SHADOW_SAMPLE_RATE="0.01", HOTRANK_WINDOW_SHADOW_MAX_INFLIGHT="1",
        ))
        self.draw = self.enterContext(patch.object(shadow.random, "random", return_value=0))
        self.pool = MagicMock()
        self.pool.get_idle_size.return_value = 2
        self.conn = MagicMock()
        self.pool.acquire.return_value.__aenter__.return_value = self.conn
        self.conn.execute = AsyncMock()
        self.conn.fetchval = AsyncMock(return_value=PLAN)
        self.conn.fetch = AsyncMock(side_effect=[ACTIVE, hits(), ACTIVE])
        self.addAsyncCleanup(shadow.cancel_window_shadows)

    def test_scope_disabled_bad_config_and_sampling(self):
        sample = shadow.sample_limit
        args = (720, SOURCES, SOURCES[::-1], 8, False)
        self.assertEqual(sample(*args), 1)
        for invalid in [(719, SOURCES, SOURCES, 8, False), (720, SOURCES, None, 8, False),
                        (720, SOURCES[:-1], SOURCES, 8, False),
                        (720, SOURCES, SOURCES, 7, False), (720, SOURCES, SOURCES, 8, True)]:
            self.assertFalse(sample(*invalid))
        self.draw.return_value = 0.01
        self.assertFalse(sample(*args))
        self.draw.return_value = 0
        for key, invalid_values in [
            ("HOTRANK_WINDOW_SHADOW_SAMPLE_RATE", ("nan", "0.06", "0", "oops")),
            ("HOTRANK_WINDOW_SHADOW_MAX_INFLIGHT", ("0", "3", "oops")),
        ]:
            for value in invalid_values:
                with patch.dict(os.environ, {key: value}):
                    self.assertFalse(sample(*args))
        del os.environ["HOTRANK_WINDOW_SHADOW"]
        self.assertFalse(sample(*args))

    async def test_exact_response_and_cache_unchanged_while_worker_runs(self):
        cache = AsyncMock()
        self.enterContext(patch.object(search_rankings, "redis_cache", cache))
        self.enterContext(patch.object(search_rankings, "get_allowed_query_sources",
                                       AsyncMock(return_value=SOURCES)))
        self.enterContext(patch.object(search_rankings, "collect_model_text", AsyncMock(
            return_value='{"search_query":"private_query","hours":720,"need_hot":true}'
        )))
        message = MagicMock(content="private_query", platform=SOURCES)
        foreground = MagicMock()
        foreground.__aenter__.return_value.fetch = AsyncMock(return_value=hits())
        background = self.pool.acquire.return_value
        self.pool.acquire.side_effect = [foreground, background]
        self.conn.fetch.side_effect = [ACTIVE, hits(IDS[::-1]), ACTIVE]
        cache.get.side_effect = [json.dumps(VECTOR), None, json.dumps(VECTOR), "[]"]
        with self.assertLogs(shadow._LOG, "INFO") as log:
            result = await search_rankings.get_rank_data(self.pool, message)
            self.assertEqual(len(shadow._TASKS), 1)
            foreground.__aexit__.assert_awaited_once()
            exact = foreground.__aenter__.return_value.fetch.await_args.args[0]
            self.assertNotIn("halfvec", exact)
            self.assertIn("AS window_start", exact)
            self.assertEqual([row["id"] for row in result.data], list(IDS))
            self.assertEqual(set(result.data[0]), {"id", "source", "title", "url", "hot_value", "similarity"})
            key = search_rankings.build_rank_result_cache_key("private_query", 720, SOURCES, True, 8)
            cache.set.assert_awaited_once_with(key, json.dumps(result.data, ensure_ascii=False), ex=180)
            await asyncio.gather(*shadow._TASKS)
            self.assertEqual([row["id"] for row in result.data], list(IDS))
            cache.set.assert_awaited_once()
            again = await search_rankings.get_rank_data(self.pool, message)
            self.assertEqual(again.data, [])
        self.assertEqual(self.pool.acquire.call_count, 2)
        self.pool.acquire.assert_called_with(timeout=0.1)
        self.conn.transaction.assert_called_once_with(isolation="read_committed", readonly=True)
        background.__aexit__.assert_awaited_once()
        self.assertFalse(shadow._TASKS)
        sql, *args = self.conn.fetch.await_args_list[1].args
        self.assertEqual(tuple(args), ARGS)
        self.assertIn("FROM public.hot_topic_embedding", sql)
        self.assertIn("t.last_seen >= $3::bigint", sql)
        self.assertIn("e.window_ts >= $3::bigint", sql)
        self.assertIn("LIMIT 48", sql)
        self.assertIn("1 - (embedding <=> $1::vector) > 0.3", sql)
        self.assertIn("ORDER BY similarity DESC, hot_value DESC NULLS LAST", sql)
        self.assertNotIn("enable_sort", self.conn.execute.await_args.args[0])
        self.assertEqual(self.conn.fetchval.await_args.args[1:], ARGS)
        metrics, = logged(log)
        self.assertEqual(metrics["reason"], "ok")
        self.assertFalse(metrics["top1"])
        self.assertFalse(metrics["same_order"])
        self.assertEqual(metrics["overlap_at_8"], 1)
        for key in ("exact_ms", "shadow_ms", "shadow_query_ms"):
            self.assertGreaterEqual(metrics[key], 0)
        for private in ("private", SOURCES[0], str(VECTOR[0]), str(IDS[0]), str(CUTOFF)):
            self.assertNotIn(private, str(log.output))

    async def test_unusable_index_and_wrong_plans_skip_the_read(self):
        for active, reason in [
            ([], "inactive"), (ACTIVE * 2, "invalid_index"),
            ([dict(ACTIVE[0], valid=False)], "invalid_index"),
            ([dict(ACTIVE[0], cutoff=CUTOFF + 1)], "uncovered"),
        ]:
            self.conn.fetch.side_effect = [active]
            self.assertEqual(await shadow._measure(self.conn, ARGS, False, 200, IDS, {}), reason)
        self.conn.fetchval.assert_not_called()
        for wrong in [{"Index Name": "other"}, {"Schema": "pg_temp"},
                      {"Relation Name": "other"}, {"Node Type": "Seq Scan"}]:
            self.conn.fetch.side_effect = [ACTIVE]
            self.conn.fetchval.return_value = json.dumps([{"Plan": {**SCAN, **wrong}}])
            reason = await shadow._measure(self.conn, ARGS, False, 200, IDS, {})
            self.assertEqual(reason, "other_plan")

    async def test_rotation_and_incomplete_retrieval(self):
        for found, after, reason in [
            (hits(), [dict(ACTIVE[0], index_oid=99)], "rotation"),
            (hits(candidates=47), ACTIVE, "short_candidates"),
            ([], ACTIVE, "short_results"),
            (hits(IDS[1:]), ACTIVE, "short_results"),
            (hits(IDS[:-1]), ACTIVE, "short_results"),
            (hits(IDS[::-1]), ACTIVE, "ok"),
        ]:
            metrics = {}
            self.conn.fetch.side_effect = [ACTIVE, found, after]
            self.assertEqual(await shadow._measure(self.conn, ARGS, False, 200, IDS, metrics), reason)
            if reason == "rotation":
                self.assertNotIn("top1", metrics)
            else:
                self.assertEqual(metrics["overlap_at_8"], len(found) / 8)
                self.assertEqual(metrics["same_order"], tuple(r["id"] for r in found) == IDS)
                self.assertEqual(metrics["top1"], bool(found) and found[0]["id"] == IDS[0])

    async def test_background_limit_timeout_and_shutdown_release_connections(self):
        entered = asyncio.Event()

        async def stall(*args, **kwargs):
            entered.set()
            await asyncio.Event().wait()

        self.conn.execute.side_effect = stall
        with self.assertLogs(shadow._LOG, "INFO") as log:
            shadow.schedule(self.pool, 1, VECTOR, SOURCES, True, hits(), 5)
            shadow.schedule(self.pool, 1, VECTOR, SOURCES, True, hits(), 5)
            await asyncio.wait_for(entered.wait(), timeout=1)
            await shadow.cancel_window_shadows()
            self.assertFalse(shadow._TASKS)
            with patch.object(shadow, "_BUDGET", 0.01):
                shadow.schedule(self.pool, 1, VECTOR, SOURCES, True, hits(), 5)
                await asyncio.gather(*shadow._TASKS)
        self.assertEqual([m["reason"] for m in logged(log)], ["busy", "cancelled", "timeout"])
        self.assertEqual(self.pool.acquire.return_value.__aexit__.await_count, 2)
        self.assertEqual(self.conn.transaction.return_value.__aexit__.await_count, 2)
        self.assertFalse(shadow._TASKS)

    async def test_no_spare_connection_no_reference_and_db_errors_are_safe(self):
        with self.assertLogs(shadow._LOG, "INFO") as log:
            shadow.schedule(self.pool, 1, VECTOR, SOURCES, True, [], 5)
            self.pool.get_idle_size.return_value = 1
            await shadow._compare(self.pool, ARGS, True, 200, IDS, {})
            self.pool.acquire.assert_not_called()
            self.pool.get_idle_size.return_value = 2
            for exc in (asyncpg.UndefinedTableError, asyncpg.QueryCanceledError, RuntimeError):
                self.conn.execute.side_effect = exc("private")
                await shadow._compare(self.pool, ARGS, True, 200, IDS, {})
            with patch.object(asyncio, "create_task", side_effect=RuntimeError("private")):
                shadow.schedule(self.pool, 1, VECTOR, SOURCES, True, hits(), 5)
        self.assertNotIn("private", str(log.output))
        self.assertEqual([m["reason"] for m in logged(log)],
                         ["empty_reference", "pool_busy", "missing_registry", "timeout",
                          "error", "schedule_error"])


SOCKET = os.getenv("HOTRANK_TEST_PG_SOCKET")


@unittest.skipUnless(SOCKET, "requires the isolated PostgreSQL test fixture")
class WindowPostgresTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertTrue(os.path.isabs(SOCKET) and "," not in SOCKET)
        self.conn = await asyncpg.connect(
            host=SOCKET, port=int(os.environ["HOTRANK_TEST_PG_PORT"]),
            user="lab", database="webtest", timeout=5,
        )
        self.addAsyncCleanup(self.conn.close)
        identity = await self.conn.fetchrow(
            "SELECT current_database(), current_user, inet_server_addr(), current_setting('listen_addresses')"
        )
        self.assertEqual(tuple(identity), ("webtest", "lab", None, ""))
        await register_vector(self.conn)
        tx = self.conn.transaction()
        await tx.start()

        async def rollback():
            await tx.rollback()

        self.addAsyncCleanup(rollback)
        # Only the tiny rollback-only fixture discourages explicit sorting.
        await self.conn.execute("""
            SET LOCAL lock_timeout = '1s';
            SET LOCAL statement_timeout = '10s';
            SET LOCAL jit = off;
            SET LOCAL enable_sort = off;
            CREATE TABLE IF NOT EXISTS rank_store.window_index (
                index_name text PRIMARY KEY, cutoff bigint, index_oid oid,
                active boolean, created_at timestamptz DEFAULT clock_timestamp()
            );
            INSERT INTO public.hot_topic (source, title, url, first_seen, last_seen, has_embedding)
            SELECT 'sample_source_' || i % 5, 'item' || i, 'url', 0,
                   EXTRACT(EPOCH FROM NOW() - INTERVAL '720 hours')::bigint + i - 2,
                   true
            FROM generate_series(1, 80) AS i;
            INSERT INTO public.hot_topic_embedding (topic_id, embedding, window_ts)
            SELECT t.id,
                   (ARRAY[1, row_number() OVER (ORDER BY t.id)::real / 200] || array_fill(0::real, ARRAY[1534]))::vector,
                   ((t.last_seen / 604800) + 1) * 604800
            FROM public.hot_topic t
            WHERE t.source LIKE 'sample_source_%';
        """)

    async def test_timeout_releases_a_real_pool_slot(self):
        async with asyncpg.create_pool(
            host=SOCKET, port=int(os.environ["HOTRANK_TEST_PG_PORT"]), user="lab",
            database="webtest", min_size=2, max_size=2, timeout=5,
        ) as pool:
            with patch.object(shadow, "_ACTIVE", "SELECT pg_sleep(5), $1::oid"), \
                    patch.object(shadow, "_BUDGET", 0.1), self.assertLogs(shadow._LOG, "INFO") as log:
                shadow.schedule(pool, 1, VECTOR, SOURCES, True, hits(), 1)
                await asyncio.wait_for(asyncio.gather(*shadow._TASKS), 2)
            self.assertEqual(logged(log)[0]["reason"], "timeout")
            self.assertFalse(shadow._TASKS)
            async with pool.acquire(timeout=1) as first, pool.acquire(timeout=1) as second:
                for conn in (first, second):
                    self.assertFalse(conn.is_in_transaction())
                    self.assertEqual(await conn.fetchval("SELECT 1"), 1)

    async def test_original_boundary_valid_index_and_stale_registry(self):
        records = await rank_query.fetch_rankings(
            self.conn, VECTOR, 8, 720, SOURCES, True, use_half=False, capture_window=True,
        )
        self.assertEqual(records[0]["title"], "item2")
        start = records[0]["window_start"]
        oid = records[0]["topic_oid"]
        name = f"idx_hot_topic_window_{start}"
        await self.conn.execute(f"""
            CREATE INDEX {name} ON public.hot_topic_embedding USING hnsw
                ((embedding::halfvec(1536)) halfvec_cosine_ops)
                WHERE window_ts >= {start};
            INSERT INTO rank_store.window_index(index_name, cutoff, index_oid, active)
                VALUES ('{name}', {start}, 'public.{name}'::regclass, true);
        """)
        metrics = {}
        args = (VECTOR, 8, start, SOURCES)
        ids = tuple(row["id"] for row in records)
        self.assertEqual(await shadow._measure(self.conn, args, True, oid, ids, metrics), "ok")
        self.assertTrue(metrics["same_order"])
        self.assertEqual(metrics["overlap_at_8"], 1)
        uncovered = (VECTOR, 8, start - 1, SOURCES)
        self.assertEqual(await shadow._measure(self.conn, uncovered, True, oid, ids, {}), "uncovered")
        self.assertEqual(await shadow._measure(self.conn, args, True, oid + 1, ids, {}), "invalid_index")
        await self.conn.execute(f"""
            DROP INDEX public.{name};
            CREATE INDEX {name} ON public.hot_topic_embedding USING hnsw
                ((embedding::halfvec(1536)) halfvec_cosine_ops)
                WHERE window_ts >= {start + 1};
        """)
        self.assertEqual(await shadow._measure(self.conn, args, True, oid, ids, {}), "invalid_index")
        await self.conn.execute(
            "UPDATE rank_store.window_index SET index_oid = $1::text::regclass WHERE index_name = $2",
            f"public.{name}", name,
        )
        self.assertEqual(await shadow._measure(self.conn, args, True, oid, ids, {}), "invalid_index")
