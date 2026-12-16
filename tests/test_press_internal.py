"""Offline contract tests for the private collection service. No publisher is contacted."""

import json
import os
import unittest
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

from aiohttp import web
from aiohttp.test_utils import TestServer

from hotrank.press import collect, continuity, copydesk, coverage, editorial, internal
from hotrank.press.records import write
from hotrank.services.article_detail import parse_article


DAY = date(2026, 12, 10)
CUTOFF = datetime.fromisoformat("2026-12-14T04:36:00-08:00")
URL = "https://www.yicai.com/news/123.html"
ROW = dict(source="diyicaijing", hot_url=URL, hot_label="A sample publication",
           article_kind="article", article_date=DAY.isoformat(), content="This is the published report. " * 10)


class ClientTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.output = Path(temp.name) / "sources.jsonl"
        self.output.write_bytes(b"old snapshot\n")
        self.job, self.snap = str(uuid4()), str(uuid4())
        self.payload = (json.dumps(ROW) + "\n").encode()
        self.calls = []
        self.args = SimpleNamespace(since=DAY, limit=4, source=None, boards_only=False, feeds_only=False,
                                    feed=None, mode=None, max_age_seconds=900, scope=None,
                                    snapshot_id=None, output=self.output)
        self.routes = {
            "POST /collections": dict(collection_id=self.job, status="queued"),
            f"GET /collections/{self.job}": dict(collection_id=self.job, status="partial_success"),
            "POST /snapshots": dict(id=self.snap, job_id=self.job,
                                    report=dict(sources={"diyicaijing": dict(article=1)}, written=1,
                                                since=DAY.isoformat(), cutoff=CUTOFF.isoformat())),
            f"GET /snapshots/{self.snap}/export": self.payload,
            "GET /sources": dict(items=[dict(source="diyicaijing", enabled=True, name="第一财经",
                                             consumers=["press"], channels=["diyicaijing_test"]),
                                       dict(source="disabled", enabled=False, consumers=["press"])]),
        }

        async def handler(request):
            route = request.method + " " + request.path.removeprefix("/internal/v1")
            payload = await request.json() if request.can_read_body else None
            self.calls.append((route, payload, request.headers.get("Authorization"), request.query_string))
            answer = self.routes.get(route)
            if isinstance(answer, bytes):
                return web.Response(body=answer, content_type="application/x-ndjson")
            if isinstance(answer, web.Response):
                return answer
            return web.json_response(answer)

        app = web.Application()
        app.router.add_route("*", "/{path:.*}", handler)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        env = patch.dict(os.environ, HOTDAY_API_URL=str(server.make_url("/")),
                         HOTDAY_WRITE_TOKEN="test-write", HTTP_PROXY="http://127.0.0.1:1", NO_PROXY="")
        env.start()
        self.addCleanup(env.stop)

    async def test_collection_poll_and_frozen_export_do_not_merge_local_rows(self):
        with patch.object(internal.asyncio, "sleep", AsyncMock()):
            report = await internal.collect(self.args)
        self.assertEqual(self.output.read_bytes(), self.payload)
        self.assertEqual((report["snapshot_id"], report["collection_status"]), (self.snap, "partial_success"))
        self.assertEqual(self.calls[0][1], dict(source_group="press_global", mode="if_stale", priority="high",
                                                include_details=True, limit=4, max_age_seconds=900))
        snap = self.calls[2][1]
        self.assertEqual(snap["collection_id"], self.job)
        self.assertEqual(snap["scope"], "window")
        self.assertEqual(snap["since"], "2026-12-10T00:00:00-08:00")
        self.assertIsNotNone(datetime.fromisoformat(snap["cutoff"]).tzinfo)
        self.assertEqual(self.calls[-1][-1], "format=jsonl")
        self.assertEqual({c[2] for c in self.calls}, {"Bearer test-write"})

    async def test_datasets_only_when_explicitly_requested(self):
        self.args.include_datasets = True
        dataset = dict(ROW, article_kind="dataset", tables=[{"rows": [["2026", "124"]]}])
        self.routes[f"GET /snapshots/{self.snap}/export"] = json.dumps(dataset).encode()
        with patch.object(internal.asyncio, "sleep", AsyncMock()):
            report = await internal.collect(self.args)
        self.assertTrue(self.calls[-2][1]["include_datasets"])
        self.assertTrue(report["include_datasets"])
        self.assertEqual(json.loads(self.output.read_text()), dataset)
        self.assertFalse(editorial.prepare([dataset], cutoff=CUTOFF))

    async def test_channel_uses_registry_and_filters_snapshot(self):
        self.args.feed = ["diyicaijing_test"]
        self.args.scope = "collection"
        self.args.mode = "force"
        with patch.object(internal.asyncio, "sleep", AsyncMock()):
            await internal.collect(self.args)
        self.assertEqual(self.calls[0][0], "GET /sources")
        self.assertEqual(self.calls[1][1]["sources"], ["diyicaijing"])
        self.assertEqual(self.calls[1][1]["mode"], "force")
        self.assertEqual(self.calls[-2][1]["scope"], "collection")
        self.assertEqual(self.calls[-2][1]["channels"], self.args.feed)
        self.args.feed = None
        self.args.source = ["disabled"]
        with self.assertRaises(internal.ServiceError):
            await internal.collect(self.args)
        self.assertEqual(self.calls[-1][0], "GET /sources")

    async def test_replay_never_submits_job_and_rejects_partial_or_non_article_exports(self):
        self.args.snapshot_id = UUID(self.snap)
        info = self.routes["POST /snapshots"]
        self.routes[f"GET /snapshots/{self.snap}"] = info
        export = f"GET /snapshots/{self.snap}/export"
        for body in (b"", b"{bad json", self.payload * 2,
                     json.dumps(dict(ROW, article_kind="lead")).encode(),
                     json.dumps(dict(ROW, article_kind="dataset")).encode()):
            self.routes[export] = body
            with self.assertRaises(internal.ServiceError):
                await internal.collect(self.args)
            self.assertEqual(self.output.read_bytes(), b"old snapshot\n")
            self.assertEqual(list(self.output.parent.iterdir()), [self.output])
        self.routes[export] = self.payload
        await internal.collect(self.args)
        self.assertEqual(self.output.read_bytes(), self.payload)
        self.assertTrue(all(verb.startswith("GET /snapshots/") for verb, *_ in self.calls))

    async def test_no_redirect_no_local_fallback_no_credentials_in_errors(self):
        self.routes["POST /collections"] = web.Response(status=307, headers={"Location": "/leak"},
                                                       text="test-write")
        with self.assertRaises(internal.ServiceError) as failed:
            await internal.collect(self.args)
        self.assertNotIn("test-write", str(failed.exception))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.output.read_bytes(), b"old snapshot\n")
        for origin in ("http://example.org", "http://localhost@evil.test", "https://x.test/?secret=value",
                       "https://test-write@localhost/", "https://x.test/path"):
            with patch.dict(os.environ, HOTDAY_API_URL=origin), self.assertRaises(internal.ServiceError):
                await internal.collect(self.args)
        self.assertEqual(len(self.calls), 1)

    async def test_resolve_preserves_source_identity_and_removes_tracking(self):
        url = "https://qwen.ai/blog?id=qwen3"
        self.routes["POST /articles/resolve"] = dict(collection_id=self.job, status="succeeded")
        data = dict(items=[dict(ROW, source="qwen", hot_url=url)])
        self.routes[f"GET /collections/{self.job}/results"] = dict(
            collection_id=self.job, runs=[dict(source="qwen", state="ok", result=data)])
        entry = await internal.resolve("qwen", url + "&utm_source=abc#top")
        self.assertEqual(entry["content"], ROW["content"])
        self.assertEqual(self.calls[0][1]["url"], url)

    async def test_resolve_only_requested_article_and_no_summary_or_local_fetch(self):
        self.routes["POST /articles/resolve"] = dict(collection_id=self.job, status="succeeded")
        data = dict(items=[dict(ROW, source="wrong"), dict(ROW, hot_url="https://www.yicai.com/news/999.html"),
                           dict(ROW, article_kind="lead")])
        self.routes[f"GET /collections/{self.job}/results"] = dict(
            collection_id=self.job, runs=[dict(source="diyicaijing", state="ok", result=data)])
        item = {"hot_url": URL + "?utm_campaign=tracker"}
        with patch("hotrank.services.article_detail.safe_fetch_text", AsyncMock()) as fallback:
            self.assertNotIn("content", await parse_article(item, platform="diyicaijing"))
            data["items"].append(ROW)
            self.assertEqual((await parse_article(item, platform="diyicaijing"))["content"], ROW["content"])
            fallback.assert_not_awaited()
        self.assertEqual(self.calls[0][1]["url"], URL)
        self.assertEqual(self.calls[0][1]["max_age_seconds"], 86400)


class PressConsumerTest(unittest.TestCase):
    def test_cli_when_configured_preserves_old_report_on_empty_export(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "sources.jsonl"
            report = path.with_suffix(".report.json")
            path.write_bytes(b"previous")
            report.write_bytes(b"previous report")
            with (patch("sys.argv", ["collect", "--output", str(path), "--source", "qwen"]),
                  patch("builtins.print"), patch.object(internal, "configured", return_value=True),
                  patch.object(internal, "collect", AsyncMock(return_value={"written": 0})) as api,
                  patch.object(collect, "collect_requested", AsyncMock()) as local):
                self.assertEqual(collect.main(), 1)
                local.assert_not_awaited()
                self.assertEqual(api.await_args.args[0].source, ["qwen"])
            self.assertEqual(report.read_bytes(), b"previous report")
            self.assertEqual(path.read_bytes(), b"previous")

    def test_same_url_events_are_distinct_across_issues_and_coverage_handles_new_stats(self):
        rows = [dict(ROW, source="deepseek_updates", hot_url="https://api-docs.deepseek.com/updates/",
                     event_key=key) for key in ("v1", "v2")]
        extra = [dict(rows[0], article_kind=kind, event_key=kind) for kind in ("lead", "dataset")]
        cards = editorial.prepare(rows + extra, cutoff=CUTOFF)
        self.assertEqual([c["event_key"] for c in cards], ["v1", "v2"])
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            run = base / "run"
            old = base / "prior.json"
            write(old, dict(number="001", articles=[dict(title="Old", sources=[copydesk.source(rows[0])])]))
            previous, _ = continuity.history([old])
            [new] = editorial.prepare(rows, cutoff=CUTOFF, previous=previous)
            self.assertEqual(new["event_key"], "v2")
            self.assertEqual(copydesk.source(new)["url"], rows[0]["hot_url"])
            write(run / "previous_urls.json", previous)
            write(run / "snapshot.json", dict(cutoff=CUTOFF.isoformat()))
            write(run / "candidates.json", [new])
            write(run / "selection.json", {})
            write(run / "issue.json", dict(articles=[dict(id=str(new["id"]), sources=[copydesk.source(new)])]))
            write(base / "sources.report.json", dict(cutoff=CUTOFF.isoformat(), sources={
                "deepseek_updates": dict(missing_text=2, missing_title=1, state="ok", origin="cache",
                                         errors=[dict(stage="index"), dict(stage="detail")])
            }))
            collect.save_snapshot(base / "sources.jsonl", rows, DAY, CUTOFF)
            [summary] = coverage.report(base)
            self.assertEqual((summary["往期同链接"], summary["索引错误"], summary["详情错误"],
                              summary["缺标题或正文"], summary["名称"]), (1, 1, 1, 3, "DeepSeek"))
