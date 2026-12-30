"""Cold/warm boundary, planner behavior and metrics on a disposable fixture."""
import os
from unittest import TestCase, skipUnless
from unittest.mock import MagicMock, patch

import psycopg2

from experiments import window_bench as lab
from experiments import window_holdout as holdout


class WindowUnitTests(TestCase):
    def test_holdout_filter_excludes_the_query_id_before_limiting_candidates(self):
        for sql in (lab.scoped_query("days37", 1797149100, 720, False),
                    lab.query(False, False, False, 1797149100)):
            self.assertIn("FROM hot_topic ", sql)
            self.assertNotIn("public.", sql)
            filtered = holdout.exclude_self(sql)
            self.assertLess(filtered.index("id <> %(skip)s"), filtered.index("LIMIT"))
        for sql in ("SELECT 1", "LIMIT 48 AND source = ANY(%(p4)s)"):
            with self.assertRaises(ValueError):
                holdout.exclude_self(sql)

    def test_holdout_reports_empty_queries_and_rejects_self_hits(self):
        inputs = [{"skip": 5}, {"skip": 6}]
        stats = holdout.compare(inputs, [[], [3]], [[4], [3]])
        self.assertEqual((stats["empty_reference"], stats["unexpected"]), (1, 1))
        self.assertEqual(stats["nonempty"]["top1"], 1)
        self.assertIsNone(holdout.compare(inputs, [[], []], [[], []])["nonempty"])
        for rows in ([[5], []], [[], [6]], [[]]):
            with self.assertRaises(ValueError):
                holdout.compare(inputs, [[], [3]], rows)

    def test_incomplete_or_approximate_lists_are_not_counted_as_exact(self):
        stats = lab.quality([[1, 2], [4, 5], [6]], [[2, 1], [4], []])
        self.assertEqual(stats, dict(queries=3, reference_hits=5, matched=3,
                                     top1=1, same_order=0, short=2))
        with self.assertRaises(ValueError):
            lab.quality([[1]], [])
        self.assertEqual(lab.percentile(list(range(1, 21)))["p95_ms"], 19)

    def test_guard_rejects_remote_and_ambiguous_connections_before_connecting(self):
        with patch.object(psycopg2, "connect") as connect:
            for path in ["localhost", "/tmp,remote", ""]:
                with self.assertRaises(ValueError):
                    lab.connect(path, 5432)
            for key in ["PGHOSTADDR", "PGSERVICE"]:
                with patch.dict(os.environ, {key: "override"}), self.assertRaises(ValueError):
                    lab.connect("/tmp", 5432)
            connect.assert_not_called()

    def test_rejects_queries_outside_the_window_and_keeps_original_filters(self):
        epoch = 1797149100
        for hours in (0, 721, 45 * 24):
            with self.assertRaises(ValueError):
                lab.scoped_query("days37", epoch, hours, True)
        for days in (30, 37, 45):
            variant = f"days{days}"
            sql = lab.scoped_query(variant, epoch, 720, True)
            self.assertIn(f"last_seen >= {epoch - days * lab.DAY}", sql)
            self.assertIn("source = ANY", sql)
            self.assertIn("NULLIF(BTRIM(url)", sql)
            self.assertIn("INTERVAL '1 hour'", sql)
            self.assertIn("hot_value DESC NULLS LAST", sql)
            self.assertIn("LIMIT 48", sql)
            self.assertNotIn("NOW()", sql)

    def test_too_few_candidates_require_exact_fallback(self):
        with patch.object(lab, "uses_ann", return_value=True), \
                patch.object(lab, "fetch", return_value=[1, 2]) as exact:
            cur = MagicMock()
            cur.fetchall.return_value = [(1, 47), (2, 47)]
            self.assertEqual(lab.routed(cur, "approx", "exact", {"p2": 2}),
                             ([1, 2], "insufficient"))
            exact.assert_called_once()
            cur.fetchall.return_value = [(1, 48), (2, 48)]
            self.assertEqual(lab.routed(cur, "approx", "exact", {"p2": 2}), ([1, 2], "ann"))
            exact.assert_called_once()


@skipUnless(os.getenv("HOTRANK_TEST_PG_SOCKET"), "requires an isolated pgvector cluster")
class WindowLiveTests(TestCase):
    def test_index_boundary_reentry_and_cold_content_remain_readable(self):
        socket = os.environ["HOTRANK_TEST_PG_SOCKET"]
        self.assertTrue(socket.startswith("/") and "," not in socket)
        self.assertFalse(os.getenv("PGHOSTADDR") or os.getenv("PGSERVICE"))
        db = psycopg2.connect(host=socket, port=int(os.environ["HOTRANK_TEST_PG_PORT"]),
                              user="lab", dbname="webtest")
        self.addCleanup(db.close)
        cur = db.cursor()
        self.addCleanup(cur.close)
        cur.execute("SELECT current_database(),current_user,inet_server_addr()")
        self.assertEqual(cur.fetchone(), ("webtest", "lab", None))
        epoch = 1797149100
        # An operator must not be able to turn on a partial index via the current API flag.
        cur.execute("CREATE INDEX test_partial_37 ON public.hot_topic_embedding USING hnsw "
                    "((embedding::halfvec(1536)) halfvec_cosine_ops) "
                    f"WHERE window_ts >= {epoch - 37 * lab.DAY}")
        supported = lab.app._SUPPORTED.replace("$1", "%s")
        self.assertFalse(lab.scalar(cur, supported, ("public.test_partial_37",)))
        self.assertTrue(lab.scalar(cur, supported, ("public." + lab.app._HALF_INDEX,)))
        cur.execute("""SET LOCAL enable_sort=off;
            CREATE TEMP TABLE hot_topic(id bigint, source text, title text, url text,
                hot_value text, last_seen bigint, embedding vector(1536));
            INSERT INTO hot_topic SELECT i,'s','t','url',NULL,
                %s - (CASE i WHEN 1 THEN 60*86400 WHEN 2 THEN 37*86400
                       WHEN 3 THEN 30*86400 WHEN 4 THEN 30*86400+1 ELSE 0 END),
                (ARRAY[1, i::real / 100] || array_fill(0::real,ARRAY[1534]))::vector
            FROM generate_series(1,65) i;
        """, (epoch,))
        cur.execute("CREATE INDEX trial_ann ON hot_topic USING hnsw "
                    "((embedding::halfvec(1536)) halfvec_cosine_ops)" + lab.predicate("days37", epoch))
        vector = lab.scalar(cur, "SELECT embedding::text FROM hot_topic WHERE id=1")
        params = dict(p1=vector, p2=8, p3=720, p4=["s"])
        ann = lab.scoped_query("days37", epoch, 720, False)
        exact = lab.query(False, False, False, epoch)
        self.assertTrue(lab.uses_ann(cur, ann, params))
        self.assertEqual(lab.fetch(cur, ann, params), lab.fetch(cur, exact, params))
        self.assertEqual(lab.fetch(cur, ann, params)[0], 3)
        self.assertEqual(lab.scalar(cur, "SELECT count(*) FROM hot_topic" +
                                   lab.predicate("days37", epoch)), 64)
        cur.execute("UPDATE hot_topic SET last_seen=%s WHERE id=1", (epoch,))
        self.assertEqual(lab.fetch(cur, ann, params)[0], 1)
        cur.execute("UPDATE hot_topic SET last_seen=%s WHERE id=1", (epoch - 60 * lab.DAY,))
        self.assertEqual(lab.fetch(cur, ann, params)[0], 3)
        self.assertEqual(lab.fetch(cur, exact, dict(params, p3=90 * 24))[0], 1)
        self.assertEqual(lab.scalar(cur, "SELECT embedding::text FROM hot_topic WHERE id=1"), vector)
        self.assertEqual(lab.scalar(cur, "SELECT count(*) FROM hot_topic"), 65)
