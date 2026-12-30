"""Exact ranking and opt-in half-precision retrieval with full-vector reranking."""
import json
import logging
import os


_HALF_INDEX = "idx_hot_topic_embedding_half_hnsw"
_CANDIDATES = 48
_HNSW_SETTINGS = (
    "SET LOCAL plan_cache_mode = force_custom_plan; "
    "SET LOCAL hnsw.ef_search = 800; "
    "SET LOCAL hnsw.iterative_scan = strict_order"
)
_START = "EXTRACT(EPOCH FROM NOW() - ($3 * INTERVAL '1 hour'))::bigint"
_SCOPE = """
    NULLIF(BTRIM(t.url), '') IS NOT NULL
    AND t.source = ANY($4)
    AND t.last_seen >= {start}
"""
_SIMILARITY = "1 - (e.embedding <=> $1::vector)"
_COLUMNS = f"t.id, t.source, t.title, t.url, t.hot_value, {_SIMILARITY} AS similarity"


def _exact_sql(extra=""):
    return f"""
    SELECT {_COLUMNS}{extra}
    FROM public.hot_topic t
    JOIN public.hot_topic_embedding e ON e.topic_id = t.id
    WHERE {_SCOPE.format(start=_START)} AND {_SIMILARITY} > 0.3
"""


def _rerank_sql(emb_table, start, window_bound=False):
    window_filter = f" AND e.window_ts >= {start}" if window_bound else ""
    return f"""
    WITH nearest AS MATERIALIZED (
        SELECT t.id, t.source, t.title, t.url, t.hot_value, e.embedding
        FROM {emb_table} e
        JOIN public.hot_topic t ON t.id = e.topic_id
        WHERE {_SCOPE.format(start=start)}{window_filter}
        ORDER BY e.embedding::halfvec(1536) <=> ($1::vector)::halfvec(1536)
        LIMIT {_CANDIDATES}
    )
    SELECT id, source, title, url, hot_value, 1 - (embedding <=> $1::vector) AS similarity,
           (SELECT COUNT(*) FROM nearest) AS candidate_count
    FROM nearest
    WHERE 1 - (embedding <=> $1::vector) > 0.3
"""


_EXACT = _exact_sql()
# Freeze the DB's rounded second for sampled comparisons, even across UTC midnight.
_SAMPLED_EXACT = _exact_sql(f", {_START} AS window_start, e.tableoid AS topic_oid")
_HALF = _rerank_sql("public.hot_topic_embedding", _START)
_WINDOW = _rerank_sql("public.hot_topic_embedding", "$3::bigint", window_bound=True)
_SUPPORTED = """
    SELECT EXISTS (
        SELECT FROM pg_index i
        JOIN pg_class c ON c.oid = i.indexrelid
        JOIN pg_am am ON am.oid = c.relam
        JOIN pg_opclass op ON op.oid = i.indclass[0]
        WHERE i.indexrelid = to_regclass($1)
          AND i.indrelid = to_regclass('public.hot_topic_embedding')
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
        await conn.execute(_HNSW_SETTINGS, timeout=1)
        plan = await conn.fetchval(
            "EXPLAIN (FORMAT JSON, COSTS OFF) " + sql, *args, timeout=1
        )
        if not _uses_half_index(json.loads(plan)[0]["Plan"]):
            return None
        rows = await conn.fetch(sql, *args, timeout=3)
        if rows and len(rows) == args[1] and rows[0]["candidate_count"] == _CANDIDATES:
            return rows
        return None


def _order(need_hot):
    order = " ORDER BY similarity DESC"
    if need_hot:
        order += ", hot_value DESC NULLS LAST"
    return order + " LIMIT $2"


async def fetch_rankings(conn, embedding, top_k, hours, platform, need_hot, *,
                         use_half, capture_window=False):
    order = _order(need_hot)
    args = (embedding, top_k, hours, platform)
    if use_half:
        try:
            rows = await _try_half(conn, _HALF + order, args)
            if rows is not None:
                return rows
        except Exception as exc:
            # Exit the failed transaction before retrying on the pooled connection.
            logging.warning("Half-vector lookup failed (%s), using exact search", type(exc).__name__)
    sql = _SAMPLED_EXACT if capture_window else _EXACT
    return await conn.fetch(sql + order, *args)
