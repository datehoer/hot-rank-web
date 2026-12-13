"""Sample exact searches and measure the active window index off the request path."""
import asyncio
import contextvars
import json
import logging
import os
import random
from time import perf_counter

import asyncpg

from hotrank.agent.tools import rank_query


_LOG = logging.getLogger(__name__)
_TASKS = set()
_BUDGET = 2.0
_TOP_K = 8
# Check the registry and the actual catalog together. The active row's xmin
# also changes on a switch away and back to the same index.
_ACTIVE = """
    SELECT w.index_name, w.cutoff, w.index_oid, w.xmin, w.created_at,
           (w.index_name = 'idx_hot_topic_window_' || w.cutoff::text
            AND w.cutoff > 0
            AND c.relname = w.index_name AND c.relnamespace = 'public'::regnamespace
            AND c.relkind = 'i' AND i.indrelid = 'public.hot_topic'::regclass
            AND i.indrelid = $1::oid AND i.indisvalid AND i.indisready AND i.indislive
            AND i.indnatts = 1 AND i.indkey[0] = 0
            AND am.amname = 'hnsw' AND op.opcname = 'halfvec_cosine_ops'
            AND op.opcnamespace = 'public'::regnamespace
            AND a.atttypid = 'public.vector'::regtype AND a.atttypmod = 1536
            AND EXISTS (SELECT FROM pg_attribute
                        WHERE attrelid = i.indrelid AND attname = 'last_seen'
                          AND atttypid = 'bigint'::regtype)
            AND pg_get_expr(i.indexprs, i.indrelid) = '(embedding)::halfvec(1536)'
            AND pg_get_expr(i.indpred, i.indrelid) =
                format('((embedding IS NOT NULL) AND (last_seen >= %s))',
                       CASE WHEN w.cutoff < 2147483648 THEN w.cutoff::text
                            ELSE format('%L::bigint', w.cutoff) END)
            AND EXISTS (SELECT FROM pg_extension
                        WHERE extname = 'vector' AND extnamespace = 'public'::regnamespace
                          AND string_to_array(extversion, '.')::int[] >= ARRAY[0, 8, 0])
           ) AS valid
    FROM rank_store.window_index w
    LEFT JOIN pg_index i ON i.indexrelid = w.index_oid
    LEFT JOIN pg_class c ON c.oid = i.indexrelid
    LEFT JOIN pg_am am ON am.oid = c.relam
    LEFT JOIN pg_opclass op ON op.oid = i.indclass[0]
    LEFT JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attname = 'embedding'
    WHERE w.active LIMIT 2
"""


def sample_limit(hours, platform, allowed_sources, top_k, use_half):
    """Return the per-process concurrency cap, or zero to skip this request."""
    if (os.getenv("HOTRANK_WINDOW_SHADOW") != "1" or use_half or hours != 720
            or top_k != _TOP_K or not allowed_sources
            or set(platform) != set(allowed_sources)):
        return 0
    try:
        rate = float(os.getenv("HOTRANK_WINDOW_SHADOW_SAMPLE_RATE", "0.01"))
        limit = int(os.getenv("HOTRANK_WINDOW_SHADOW_MAX_INFLIGHT", "1"))
    except ValueError:
        return 0
    if not (0 < rate <= 0.05 and 1 <= limit <= 2):
        return 0
    return limit if random.random() < rate else 0


def _uses_window(plan, name):
    if (plan.get("Node Type") == "Index Scan" and plan.get("Index Name") == name
            and plan.get("Schema") == "public" and plan.get("Relation Name") == "hot_topic"):
        return True
    return any(_uses_window(child, name) for child in plan.get("Plans", []))


def _elapsed(start):
    return round((perf_counter() - start) * 1000, 2)


async def _measure(conn, args, need_hot, topic_oid, reference, metrics):
    await conn.execute(
        "SET LOCAL search_path = pg_catalog, public, pg_temp; "
        "SET LOCAL lock_timeout = '50ms'; SET LOCAL statement_timeout = '1250ms'; "
        + rank_query._HNSW_SETTINGS, timeout=0.25,
    )
    active = await conn.fetch(_ACTIVE, topic_oid, timeout=0.25)
    if not active:
        return "inactive"
    if len(active) != 1 or not active[0]["valid"]:
        return "invalid_index"
    if active[0]["cutoff"] > args[2]:
        return "uncovered"

    # force_custom_plan makes the original start a known constant. Never derive
    # a query bound or interpolate an identifier from the rotating registry.
    sql = rank_query._WINDOW + rank_query._order(need_hot)
    plan = await conn.fetchval(
        "EXPLAIN (VERBOSE, FORMAT JSON, COSTS OFF) " + sql, *args, timeout=0.25,
    )
    if not _uses_window(json.loads(plan)[0]["Plan"], active[0]["index_name"]):
        return "other_plan"
    started = perf_counter()
    rows = await conn.fetch(sql, *args, timeout=1.5)
    metrics["shadow_query_ms"] = _elapsed(started)
    if await conn.fetch(_ACTIVE, topic_oid, timeout=0.25) != active:
        return "rotation"

    ids = tuple(row["id"] for row in rows)
    metrics.update(
        shadow_count=len(ids),
        top1=bool(ids) and ids[0] == reference[0],
        overlap_at_8=len(set(reference).intersection(ids)) / len(reference),
        same_order=ids == reference,
    )
    if rows and rows[0]["candidate_count"] != rank_query._CANDIDATES:
        return "short_candidates"
    if len(ids) < _TOP_K:
        return "short_results"
    return "ok"


def _report(reason, metrics):
    # Allow only fixed reason codes, counts, quality scores and elapsed times.
    _LOG.info("window_shadow %s", json.dumps({"reason": reason, **metrics}))


async def _compare(pool, args, need_hot, topic_oid, reference, metrics):
    started = perf_counter()
    reason = "error"
    try:
        if pool.get_idle_size() < 2:
            reason = "pool_busy"
            return
        async with asyncio.timeout(_BUDGET):
            async with pool.acquire(timeout=0.1) as conn:
                async with conn.transaction(isolation="read_committed", readonly=True):
                    reason = await _measure(conn, args, need_hot, topic_oid, reference, metrics)
    except asyncio.CancelledError:
        reason = "cancelled"
        raise
    except (TimeoutError, asyncpg.QueryCanceledError, asyncpg.LockNotAvailableError):
        reason = "timeout"
    except (asyncpg.UndefinedTableError, asyncpg.InvalidSchemaNameError):
        reason = "missing_registry"
    except Exception:
        # Database errors and EXPLAIN output can contain the complete vector.
        reason = "error"
    finally:
        _report(reason, {**metrics, "shadow_ms": _elapsed(started)})


def schedule(pool, limit, embedding, platform, need_hot, records, exact_ms):
    """Keep no request context, query text or result payload in the worker."""
    metrics = {"exact_ms": round(exact_ms, 2), "reference_count": len(records)}
    if not records:
        return _report("empty_reference", metrics)
    if len(_TASKS) >= limit:
        return _report("busy", metrics)
    try:
        reference = tuple(row["id"] for row in records)
        args = (embedding, _TOP_K, records[0]["window_start"], list(platform))
        worker = _compare(pool, args, need_hot, records[0]["topic_oid"], reference, metrics)
        try:
            task = asyncio.create_task(worker, context=contextvars.Context())
        except Exception:
            worker.close()
            raise
        _TASKS.add(task)
        task.add_done_callback(_TASKS.discard, context=contextvars.Context())
    except Exception:
        _report("schedule_error", metrics)


async def cancel_window_shadows():
    """Drain background comparisons before the application's pool closes."""
    tasks = tuple(_TASKS)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
