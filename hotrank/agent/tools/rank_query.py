"""Exact ranking and opt-in half-precision retrieval with full-vector reranking."""
import json
import logging
import os


_HALF_INDEX = "idx_hot_topic_embedding_half_hnsw"
_CANDIDATES = 48
_SCOPE = """
    NULLIF(BTRIM(url), '') IS NOT NULL
    AND source = ANY($4)
    AND last_seen >= EXTRACT(EPOCH FROM NOW() - ($3 * INTERVAL '1 hour'))::bigint
"""
_SIMILARITY = "1 - (embedding <=> $1::vector)"
_COLUMNS = f"id, source, title, url, hot_value, {_SIMILARITY} AS similarity"
_EXACT = f"""
    SELECT {_COLUMNS}
    FROM hot_topic
    WHERE {_SCOPE} AND {_SIMILARITY} > 0.3
"""
_HALF = f"""
    WITH nearest AS MATERIALIZED (
        SELECT id, source, title, url, hot_value, embedding
        FROM hot_topic
        WHERE {_SCOPE} AND embedding IS NOT NULL
        ORDER BY embedding::halfvec(1536) <=> ($1::vector)::halfvec(1536)
        LIMIT {_CANDIDATES}
    )
    SELECT {_COLUMNS}, (SELECT COUNT(*) FROM nearest) AS candidate_count
    FROM nearest
    WHERE {_SIMILARITY} > 0.3
"""
_SUPPORTED = """
    SELECT EXISTS (
        SELECT FROM pg_index i
        JOIN pg_class c ON c.oid = i.indexrelid
        JOIN pg_am am ON am.oid = c.relam
        JOIN pg_opclass op ON op.oid = i.indclass[0]
        WHERE i.indexrelid = to_regclass($1)
          AND i.indrelid = to_regclass('hot_topic')
          AND i.indisvalid AND i.indisready AND i.indpred IS NULL
          AND am.amname = 'hnsw' AND op.opcname = 'halfvec_cosine_ops'
          AND (SELECT string_to_array(extversion, '.')::int[]
               FROM pg_extension WHERE extname = 'vector') >= ARRAY[0, 8, 0]
    )
"""


def use_half_search(hours, platform, top_k):
    # Conservative pilot bounds. The planner still has to select the index.
    return (
        os.getenv("HOTRANK_SEARCH_HALF") == "1"
        and hours >= 72
        and len(set(platform)) > 4
        and 0 < top_k <= _CANDIDATES
    )


def _uses_half_index(plan):
    return plan.get("Index Name") == _HALF_INDEX or any(
        _uses_half_index(child) for child in plan.get("Plans", [])
    )


async def _try_half(conn, sql, args):
    async with conn.transaction():
        if not await conn.fetchval(_SUPPORTED, f"public.{_HALF_INDEX}", timeout=1):
            return None
        # Keep EXPLAIN and the prepared statement on plans for this query's filters.
        await conn.execute(
            "SET LOCAL plan_cache_mode = force_custom_plan; "
            "SET LOCAL hnsw.ef_search = 800; "
            "SET LOCAL hnsw.iterative_scan = strict_order",
            timeout=1,
        )
        plan = await conn.fetchval(
            "EXPLAIN (FORMAT JSON, COSTS OFF) " + sql, *args, timeout=1
        )
        if not _uses_half_index(json.loads(plan)[0]["Plan"]):
            return None
        rows = await conn.fetch(sql, *args, timeout=3)
        if rows and len(rows) == args[1] and rows[0]["candidate_count"] == _CANDIDATES:
            return rows
        return None


async def fetch_rankings(conn, embedding, top_k, hours, platform, need_hot, *, use_half):
    order = " ORDER BY similarity DESC"
    if need_hot:
        order += ", hot_value DESC NULLS LAST"
    order += " LIMIT $2"
    args = (embedding, top_k, hours, platform)
    if use_half:
        try:
            rows = await _try_half(conn, _HALF + order, args)
            if rows is not None:
                return rows
        except Exception as exc:
            # Exit the failed transaction before retrying on the pooled connection.
            logging.warning("Half-vector lookup failed (%s), using exact search", type(exc).__name__)
    return await conn.fetch(_EXACT + order, *args)
