"""Second query distribution for window_bench. Only aggregate statistics leave the lab."""
import argparse
import json
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

from experiments import window_bench as lab


def exclude_self(sql):
    marker = "AND source = ANY"
    if sql.count(marker) != 1 or "LIMIT" in sql.split(marker)[0]:
        raise ValueError("review candidate filters before excluding the query topic")
    return sql.replace(marker, "AND id <> %(skip)s " + marker)


def compare(queries, reference, results):
    if not queries or len(queries) != len(reference) or len(queries) != len(results):
        raise ValueError("unmatched inputs")
    paired = []
    for q, a, b in zip(queries, reference, results):
        if q["skip"] in a or q["skip"] in b:
            raise ValueError("self hit in holdout")
        if a:
            paired.append((a, b))
    return {
        "inputs": len(queries),
        "empty_reference": len(queries) - len(paired),
        "unexpected": sum(1 for a, b in zip(reference, results) if not a and b),
        "nonempty": lab.quality(*zip(*paired)) if paired else None,
    }


def evaluate(cur, epoch, sources, hours, size):
    cur.execute("""SELECT id, embedding::text FROM window_lab.hot_topic
        WHERE url IS NOT NULL AND source=ANY(%s) AND last_seen >= %s
        ORDER BY hashint8extended(id,77),id LIMIT %s""", (sources, epoch - hours * 3600, size))
    queries = [dict(p1=vec, p2=8, p3=hours, p4=sources, skip=topic)
               for topic, vec in cur.fetchall()]
    if len(queries) != size:
        raise ValueError("insufficient eligible topics")
    exact = exclude_self(lab.query(False, False, False, epoch))
    ann = exclude_self(lab.scoped_query("days37", epoch, hours, False))
    ref, baseline = lab.timed(cur, exact, queries)
    rows, ms, reasons = [], [], Counter()
    for q in queries:
        start = time.perf_counter()
        result, reason = lab.routed(cur, ann, exact, q)
        ms.append((time.perf_counter() - start) * 1000)
        rows.append(result)
        reasons[reason] += 1
    return {"sources": len(sources), "hours": hours, "paths": reasons,
            "exact": baseline, "routed": lab.percentile(ms), **compare(queries, ref, rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--size", type=int, default=64, choices=range(1, 129))
    args = parser.parse_args()
    with closing(lab.connect(args.socket, args.port)) as db, db.cursor() as cur:
        epoch = lab.scalar(cur, "SELECT epoch FROM window_lab.settings")
        sources = [r[0] for r in lab.select(cur, "SELECT DISTINCT source FROM hot_topic ORDER BY 1")]
        cur.execute("""SELECT source FROM hot_topic WHERE last_seen >= %s AND url IS NOT NULL
                       GROUP BY source ORDER BY count(*) DESC,source LIMIT 15""",
                    (epoch - 30 * lab.DAY,))
        busiest = [r[0] for r in cur.fetchall()]
        results = {"variant": "days37", "index": lab.create_index(cur, "days37", epoch)}
        try:
            for key, scope, hours in (("30d", sources, 720), ("30d_five", lab.FEW + ["3dm"], 720),
                                      ("30d_busiest", busiest, 720), ("7d", sources, 168)):
                results[key] = evaluate(cur, epoch, scope, hours, args.size)
        finally:
            cur.execute("DROP INDEX window_lab.trial_ann")
    with args.output.open("x") as file:
        json.dump(results, file, indent=2)


if __name__ == "__main__":
    main()
