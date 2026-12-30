"""Offline retrieval experiment. Only a disposable lab cluster and sanitized vectors.

Use python -m experiments.window_bench. This is not imported by the API.
No source credentials, embedding requests, query text or actual titles are needed.
"""
import argparse
import json
import math
import os
import re
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import psycopg2

from hotrank.agent.tools import rank_query as app

DAY = 86400
FEW = ["nodeseek", "fivech", "naver_news", "weibo_hot_search"]
VARIANTS = {"full": None, "half": None, "days30": 30, "days37": 37, "days45": 45}
INDEX = "trial_ann"


def connect(socket, port):
    if (not os.path.isabs(socket) or "," in socket or not Path(socket).is_dir()
            or os.getenv("PGHOSTADDR") or os.getenv("PGSERVICE")):
        raise ValueError("a private lab Unix socket directory is required")
    db = psycopg2.connect(host=socket, port=port, user="lab", dbname="hotday_lab",
                          connect_timeout=5, options="-c search_path=pg_catalog")
    db.autocommit = True
    with db.cursor() as cur:
        cur.execute("SELECT current_database(),current_user,inet_server_addr(),"
                    "current_setting('listen_addresses')")
        if cur.fetchone() != ("hotday_lab", "lab", None, ""):
            db.close()
            raise RuntimeError("requires isolated socket-only lab cluster")
        cur.execute("SET search_path = window_lab, public, pg_catalog;"
                    "SET statement_timeout='20min'; SET lock_timeout='1s'; "
                    "SET jit=off; SET max_parallel_workers_per_gather=0;"
                    "SET hnsw.iterative_scan=strict_order; SET hnsw.ef_search=800")
    return db


def scalar(cur, query, params=()):
    cur.execute(query, params)
    return cur.fetchone()[0]


def percentile(ms):
    if not ms:
        return None
    return {"p50_ms": round(statistics.median(ms), 2),
            "p95_ms": round(sorted(ms)[math.ceil(.95 * len(ms)) - 1], 2)}


def quality(reference, rows):
    if not reference or len(reference) != len(rows) or any(not r for r in reference):
        raise ValueError("unmatched or empty reference")
    total = sum(map(len, reference))
    return {
        "queries": len(reference), "reference_hits": total,
        "matched": sum(len(set(a) & set(b)) for a, b in zip(reference, rows)),
        "top1": sum(bool(b) and a[0] == b[0] for a, b in zip(reference, rows)),
        "same_order": sum(a == b for a, b in zip(reference, rows)),
        "short": sum(len(b) < len(a) for a, b in zip(reference, rows)),
    }


def setup(cur, epoch):
    # No IF NOT EXISTS. Never claim an existing lab namespace.
    cur.execute("""SELECT count(*),count(embedding),max(last_seen),count(*) FILTER
                   (WHERE (embedding IS NOT NULL)<>((hashint8(id)&7)=0))
                   FROM public.cap_data""")
    total, vectors, last, wrong = cur.fetchone()
    if not total or not vectors or wrong or last > epoch:
        raise ValueError("check the extraction date and sample membership")
    cur.execute("CREATE SCHEMA window_lab")
    cur.execute("CREATE TABLE window_lab.settings(epoch bigint NOT NULL)")
    cur.execute("INSERT INTO window_lab.settings VALUES (%s)", (epoch,))
    cur.execute("""CREATE UNLOGGED TABLE window_lab.hot_topic AS
        SELECT id, source, ''::text AS title, CASE WHEN valid THEN 'x'::text END AS url,
               heat AS hot_value, first_seen, last_seen, embedding
        FROM public.cap_data WHERE embedding IS NOT NULL ORDER BY id""")
    cur.execute("ALTER TABLE window_lab.hot_topic ADD PRIMARY KEY (id)")
    cur.execute("CREATE INDEX lab_last_seen ON window_lab.hot_topic(last_seen DESC)")
    cur.execute("ANALYZE window_lab.hot_topic")


def predicate(variant, epoch):
    days = VARIANTS[variant]
    if days is None:
        return ""
    return f" WHERE embedding IS NOT NULL AND last_seen >= {int(epoch) - days * DAY}"


def create_index(cur, variant, epoch):
    expression = ("embedding vector_cosine_ops" if variant == "full"
                  else "(embedding::halfvec(1536)) halfvec_cosine_ops")
    start = time.perf_counter()
    cur.execute(f"CREATE INDEX trial_ann ON window_lab.hot_topic USING hnsw "
                f"({expression}) WITH (m=16,ef_construction=64){predicate(variant, epoch)}")
    elapsed = time.perf_counter() - start
    cur.execute("ANALYZE window_lab.hot_topic")
    return {"bytes": scalar(cur, "SELECT pg_relation_size('window_lab.trial_ann')"),
            "seconds": round(elapsed, 3),
            "vectors": scalar(cur, "SELECT count(*) FROM window_lab.hot_topic" +
                              predicate(variant, epoch))}


def query(ann, full, heat, epoch):
    # Freeze the clock; reuse actual filters, candidate count, threshold and output ordering.
    sql = (app._HALF if ann else app._EXACT).replace("NOW()", f"to_timestamp({int(epoch)})")
    # The sanitized fixture already joins topics to their vectors. Keep all reads
    # on the lab's search path and fail closed if the production join changes.
    join = ("FROM public.hot_topic_embedding e JOIN public.hot_topic t ON t.id = e.topic_id"
            if ann else
            "FROM public.hot_topic t JOIN public.hot_topic_embedding e ON e.topic_id = t.id")
    sql = " ".join(sql.split())
    if sql.count(join) != 1 or sql.count("public.") != 2:
        raise ValueError("review topic and vector joins before benchmarking")
    sql = sql.replace(join, "FROM hot_topic")
    sql = re.sub(r"\b[te]\.", "", sql)
    if ann and full:
        sql = sql.replace("embedding::halfvec(1536)", "embedding").replace(
            "($1::vector)::halfvec(1536)", "$1::vector")
    sql += " ORDER BY similarity DESC" + (", hot_value DESC NULLS LAST" if heat else "")
    return re.sub(r"\$(\d+)", r"%(p\1)s", sql + " LIMIT $2")


def scoped_query(variant, epoch, hours, heat):
    """Expose a constant that proves coverage to the planner. Never truncate a search."""
    days = VARIANTS[variant]
    if not 0 < hours <= 720 or (days and hours > days * 24):
        raise ValueError("outside the tested horizon, use exact search")
    text = query(True, variant == "full", heat, epoch)
    if days:
        clause = "AND source = ANY"
        if text.count(clause) != 1:
            raise ValueError("review candidate filters before benchmarking")
        text = text.replace(clause, f"AND embedding IS NOT NULL AND last_seen >= {epoch - days * DAY} {clause}")
    return text


def uses_ann(cur, sql, params):
    plan = scalar(cur, "EXPLAIN (FORMAT JSON,COSTS OFF) " + sql, params)[0]["Plan"]

    def walk(node):
        return node.get("Index Name") == INDEX or any(map(walk, node.get("Plans", [])))
    return walk(plan)


def keys(cur, epoch, hours, sources, size):
    # Avoid self-search. Each input is a centroid of two distinct real item vectors.
    where = "last_seen >= %s AND source=ANY(%s) AND url IS NOT NULL"
    args = (epoch - hours * 3600, sources)
    n = scalar(cur, "SELECT count(*) FROM hot_topic WHERE " + where, args)
    if n < 2 * size:
        raise ValueError("insufficient sample for requested query set")
    cur.execute(f"""WITH pairs AS (
        SELECT embedding, row_number() OVER (ORDER BY hashint8extended(id,42),id) rn
        FROM hot_topic WHERE {where} ORDER BY hashint8extended(id,42),id LIMIT %s
    ) SELECT avg(embedding)::text FROM pairs GROUP BY (rn-1)/2 ORDER BY (rn-1)/2""",
                (*args, size * 2))
    return n, [dict(p1=row[0], p2=8, p3=hours, p4=sources) for row in cur.fetchall()]


def fetch(cur, sql, args):
    cur.execute(sql, args)
    return [row[0] for row in cur.fetchall()]


def timed(cur, sql, queries):
    fetch(cur, sql, queries[0])
    rows, ms = [], []
    for q in queries:
        begin = time.perf_counter()
        rows.append(fetch(cur, sql, q))
        ms.append((time.perf_counter() - begin) * 1000)
    return rows, percentile(ms)


def routed(cur, sql, exact, params):
    if uses_ann(cur, sql, params):
        cur.execute(sql, params)
        rows = cur.fetchall()
        if len(rows) == params["p2"] and rows[0][-1] == app._CANDIDATES:
            return [r[0] for r in rows], "ann"
        reason = "insufficient"
    else:
        reason = "plan"
    return fetch(cur, exact, params), reason


def scenario(cur, variant, epoch, hours, sources, heat, size):
    n, queries = keys(cur, epoch, hours, sources, size)
    exact = query(False, False, heat, epoch)
    ann = scoped_query(variant, epoch, hours, heat)
    ref, baseline = timed(cur, exact, queries)
    natural = uses_ann(cur, ann, queries[0])
    out = {"pool": n, "natural_ann": natural, "exact": baseline,
           "ann_without_explicit_cutoff": uses_ann(
               cur, query(True, variant == "full", heat, epoch), queries[0])}
    # Force only the diagnostic branch so we can see what the normal planner avoids.
    try:
        cur.execute("SET enable_sort=off")
        if not uses_ann(cur, ann, queries[0]):
            raise RuntimeError("lab index not used")
        candidate, stats = timed(cur, ann, queries)
        out["diagnostic"] = {**stats, **quality(ref, candidate)}
    finally:
        cur.execute("SET enable_sort=on")
    if variant == "days37" and len(sources) > 5 and not heat and hours in (720, 72):
        sweep = {}
        try:
            cur.execute("SET enable_sort=off")
            for width in (100, 400):
                cur.execute("SET hnsw.ef_search=%s", (width,))
                if not uses_ann(cur, ann, queries[0]):
                    raise RuntimeError("lab index not used")
                candidate, stats = timed(cur, ann, queries)
                sweep[str(width)] = {**stats, **quality(ref, candidate)}
        finally:
            cur.execute("SET enable_sort=on; SET hnsw.ef_search=800")
        out["ef_sweep"] = sweep
    times, actual, reasons = [], [], {}
    for q in queries:
        begin = time.perf_counter()
        if hours < 72 or len(set(sources)) <= 4:
            rows, reason = fetch(cur, exact, q), "small"
        else:
            rows, reason = routed(cur, ann, exact, q)
        times.append((time.perf_counter() - begin) * 1000)
        reasons[reason] = reasons.get(reason, 0) + 1
        actual.append(rows)
    out["routed"] = {**percentile(times), **quality(ref, actual), "paths": reasons}
    return out, queries


def concurrent(args, queries, exact, ann):
    def client(job):
        batch, approximate = job
        with closing(connect(args.socket, args.port)) as db, db.cursor() as c:
            times = []
            for q in batch:
                start = time.perf_counter()
                if approximate:
                    routed(c, ann, exact, q)
                else:
                    fetch(c, exact, q)
                times.append(1000 * (time.perf_counter() - start))
            return times
    output = {}
    jobs = (queries * math.ceil(48 / len(queries)))[:48]
    for mode in ["exact", "routed"]:
        with ThreadPoolExecutor(max_workers=4) as pool:
            start = time.perf_counter()
            times = sum(pool.map(client, [(jobs[i::4], mode == "routed") for i in range(4)]), [])
            output[mode] = {**percentile(times), "queries": len(times),
                            "qps": round(len(times) / (time.perf_counter() - start), 2)}
    return output


def writes(cur, epoch):
    """An isolated transaction measures warm maintenance, including re-entry."""
    result = {}
    for name, cond in (("recent", "last_seen>=%s"), ("cold", "last_seen<%s"),
                       ("reentry", "last_seen<%s")):
        threshold = epoch - (7 if name == "recent" else 60) * DAY
        cur.execute("SELECT id FROM hot_topic WHERE " + cond + " ORDER BY id DESC LIMIT 100",
                    (threshold,))
        ids = [x[0] for x in cur.fetchall()]
        if len(ids) != 100:
            raise ValueError("sample needs recent and historical rows")
        cur.execute("BEGIN")
        try:
            start = time.perf_counter()
            target = epoch - 50 * DAY if name == "cold" else epoch
            cur.execute("UPDATE window_lab.hot_topic SET last_seen=%s WHERE id=ANY(%s)", (target, ids))
            result[name + "_100_ms"] = round((time.perf_counter() - start) * 1000, 2)
            if scalar(cur, "SELECT count(*) FROM hot_topic WHERE id=ANY(%s) AND last_seen=%s",
                      (ids, target)) != len(ids):
                raise ValueError("incomplete update")
        finally:
            cur.execute("ROLLBACK")
    return result


def run(cur, args):
    epoch = scalar(cur, "SELECT epoch FROM window_lab.settings")
    if scalar(cur, "SELECT to_regclass('window_lab.hot_topic') IS NULL "
              "OR to_regclass('window_lab.trial_ann') IS NOT NULL"):
        raise ValueError("missing lab table or existing trial index")
    sources = [r[0] for r in select(cur, "SELECT DISTINCT source FROM hot_topic ORDER BY 1")]
    tests = [
        ("30d", 720, sources, False), ("30d_heat", 720, sources, True),
        ("7d", 168, sources, False), ("72h", 72, sources, False),
        ("24h", 24, sources, False),
        ("30d_five", 720, FEW + ["3dm"], False),
        ("72h_four", 72, FEW, True), ("24h_four", 24, FEW, False),
    ]
    if args.init_epoch is not None:
        with (args.output / "no_ann_writes.json").open("x") as file:
            json.dump(writes(cur, epoch), file, indent=2)
    for variant in args.variants:
        record = {"variant": variant, "cases": {}}
        index = create_index(cur, variant, epoch)
        print(variant, "build", index, flush=True)
        record["index"] = index
        try:
            for scope, hours, platforms, heat in tests:
                stats, queries = scenario(cur, variant, epoch, hours, platforms, heat, args.size)
                record["cases"][scope] = stats
                print(variant, scope, stats["routed"], flush=True)
                if scope == "30d":
                    record["parallel"] = concurrent(
                        args, queries, query(False, False, False, epoch),
                        scoped_query(variant, epoch, hours, False))
            record["writes"] = writes(cur, epoch)
        finally:
            # The index was created by this session in a private lab schema.
            cur.execute("DROP INDEX window_lab.trial_ann")
        with (args.output / (variant + ".json")).open("x") as file:
            json.dump(record, file, indent=2)


def select(cur, sql):
    cur.execute(sql)
    return cur.fetchall()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--init-epoch", type=int)
    parser.add_argument("--size", type=int, default=32, choices=range(1, 65))
    parser.add_argument("--variants", nargs="+", choices=list(VARIANTS), default=list(VARIANTS))
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    with closing(connect(args.socket, args.port)) as db, db.cursor() as cur:
        if args.init_epoch is not None:
            setup(cur, args.init_epoch)
        run(cur, args)


if __name__ == "__main__":
    main()
