import json
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

from hotrank import model_client
from hotrank.routers import rankings
from hotrank.services import today_news


class ParseHotTopicsResponseTest(unittest.TestCase):
    def test_empty_response_raises(self):
        with self.assertRaisesRegex(ValueError, "AI response is empty"):
            today_news.parse_hot_topics_response("")

    def test_invalid_shape_raises(self):
        with self.assertRaisesRegex(ValueError, "expected object"):
            today_news.parse_hot_topics_response("[]")

    def test_missing_list_raises(self):
        with self.assertRaisesRegex(ValueError, "hot_topics must be a list"):
            today_news.parse_hot_topics_response('{"hot_topics": {}}')

    def test_valid_topics(self):
        topics = today_news.parse_hot_topics_response(
            '{"hot_topics": [{"hot_label": "A", "hot_url": "https://x", "hot_value": "1"}]}'
        )
        self.assertEqual(len(topics), 1)
        self.assertEqual(topics[0]["hot_label"], "A")


class TodayTopNewsTest(unittest.IsolatedAsyncioTestCase):
    async def generate(self, topics, responses):
        ranks = {"data": [{"name": "澎湃新闻", "data": topics}]}
        cache = AsyncMock()
        rss = Mock()
        model = AsyncMock(side_effect=responses)
        with (
            patch.object(today_news, "load_rank_data", AsyncMock(return_value=ranks)),
            patch.object(today_news, "redis_cache", cache),
            patch.object(today_news, "generate_ai_rss", rss),
            patch.object(today_news, "collect_model_text", model),
        ):
            result = await today_news.generate_today_top_news(None)
        return result, cache, rss, model

    async def test_empty_model_response_returns_clear_error(self):
        topic = {"hot_label": "A", "hot_url": "https://example.com/a"}
        result, cache, rss, _ = await self.generate([topic], [""] * 3)
        self.assertEqual(result["code"], 500)
        self.assertIn("AI response is empty", result["msg"])
        cache.setex.assert_not_awaited()
        rss.assert_not_called()

    async def test_no_candidates_skips_model(self):
        result, cache, rss, model = await self.generate([], [])
        self.assertEqual(result["data"], [])
        self.assertEqual(result["code"], 200)
        model.assert_not_awaited()
        cache.setex.assert_not_awaited()
        rss.assert_not_called()

    async def test_configured_gateway_and_model_are_used(self):
        env = {
            "NEWAPI_BASE_URL": "https://gateway.example/v1/",
            "TODAY_NEWS_MODEL": "news-test",
            "TODAY_NEWS_API_KEY": "news-test-key",
        }
        model = AsyncMock(return_value="{}")
        with patch.dict(os.environ, env), patch.object(today_news, "collect_model_text", model):
            await today_news.request_news_json("新闻", {}, json.loads)
        self.assertEqual(model.await_args.kwargs["response_url"], "https://gateway.example/v1/responses")
        self.assertEqual(model.await_args.kwargs["model_name"], "news-test")
        self.assertEqual(model.await_args.kwargs["api_key"], "news-test-key")

    async def test_default_model_and_billing_error(self):
        topic = {"hot_label": "A", "hot_url": "https://example.com/a"}
        error = model_client.ModelHTTPError(402, '{"error":{"code":"insufficient_balance_error"}}')
        with patch.dict(os.environ, {"NEWAPI_BASE_URL": "", "TODAY_NEWS_MODEL": ""}):
            result, cache, rss, model = await self.generate([topic], [error])
        self.assertEqual(model.await_args.kwargs["response_url"], today_news.api_response_url)
        self.assertEqual(model.await_args.kwargs["model_name"], "deepseek-v4.1-flash")
        self.assertEqual(model.await_count, 1)
        self.assertEqual(result["code"], 500)
        self.assertIn("余额", result["msg"])
        cache.setex.assert_not_awaited()
        rss.assert_not_called()

    async def test_rejected_summary_does_not_publish_an_empty_list(self):
        topic = {"hot_label": "A", "hot_url": "https://example.com/a"}
        result, cache, rss, model = await self.generate([topic], [
            json.dumps({"hot_topics": [topic]}),
            model_client.ModelHTTPError(401, "upstream diagnostic"),
        ])
        self.assertEqual(result["code"], 500)
        self.assertIn("401", result["msg"])
        self.assertNotIn("upstream diagnostic", result["msg"])
        self.assertEqual(model.await_count, 2)
        cache.setex.assert_not_awaited()
        rss.assert_not_called()

    async def test_only_successful_summaries_are_published(self):
        topics = [
            {"hot_label": "A", "hot_url": "https://example.com/a", "hot_value": 2},
            {"hot_label": "B", "hot_url": "https://example.com/b", "hot_value": 1},
        ]
        summary = {"hot_content": "新闻摘要", "hot_tag": "科技动态"}
        responses = [json.dumps({"hot_topics": topics})]
        responses.extend(['{"hot_tag":"科技动态","hot_content":" "}'] * 3)
        responses.append(json.dumps(summary))
        result, cache, rss, _ = await self.generate(topics, responses)
        expected = [{**topics[1], "hot_source": "澎湃新闻", **summary}]
        self.assertEqual(result["code"], 200)
        self.assertEqual(result["data"], expected)
        cache.setex.assert_awaited_once_with(
            "todayTopNews", 3600, json.dumps(expected, ensure_ascii=False)
        )
        rss.assert_called_once_with(expected)


class ResponsesTextTest(unittest.IsolatedAsyncioTestCase):
    async def collect(self, *events):
        async def stream(**kwargs):
            for event in events:
                yield event

        with patch.object(model_client, "stream_model_events", stream):
            return await model_client.collect_model_text({"system": "test", "user": "test"})

    async def test_completed_message_with_no_deltas(self):
        text = await self.collect({
            "type": "response.completed",
            "response": {"output": [
                {"type": "reasoning", "summary": []},
                {"type": "message", "content": [{"type": "output_text", "text": "摘要"}]},
            ]},
        })
        self.assertEqual(text, "摘要")

    async def test_done_replaces_deltas_for_its_part(self):
        text = await self.collect(
            {"type": "response.output_text.delta", "delta": "摘"},
            {"type": "response.output_text.done", "text": "摘要"},
            {"type": "response.output_text.delta", "content_index": 1, "delta": "。"},
            {"type": "response.completed"},
        )
        self.assertEqual(text, "摘要。")

    async def test_failed_stream_with_partial_text_still_raises(self):
        with self.assertRaisesRegex(RuntimeError, "incomplete"):
            await self.collect(
                {"type": "response.output_text.done", "text": "partial"},
                {"type": "response.incomplete"},
            )


class TodayTopNewsRouteTest(unittest.IsolatedAsyncioTestCase):
    async def test_empty_cache_and_failure_allow_immediate_retry(self):
        cache = Mock()
        cache.get = AsyncMock(return_value="[]")
        lock = AsyncMock()
        lock.acquire.return_value = True
        cache.lock.return_value = lock
        success = {"code": 200, "msg": "success", "data": [{"hot_label": "A"}]}
        generate = AsyncMock(side_effect=[RuntimeError("rank unavailable"), success])
        with (
            patch.object(rankings, "redis_cache", cache),
            patch.object(rankings, "generate_today_top_news", generate),
        ):
            with self.assertRaisesRegex(RuntimeError, "rank unavailable"):
                await rankings.get_today_top_news(Mock())
            lock.release.assert_awaited_once()
            self.assertEqual(await rankings.get_today_top_news(Mock()), success)
        self.assertEqual(lock.release.await_count, 2)

    async def test_running_generation_is_reported(self):
        cache = Mock()
        cache.get = AsyncMock(return_value=None)
        lock = AsyncMock()
        lock.acquire.return_value = False
        cache.lock.return_value = lock
        with (
            patch.object(rankings, "redis_cache", cache),
            patch.object(rankings, "generate_today_top_news") as generate,
        ):
            result = await rankings.get_today_top_news(Mock())
        self.assertEqual(result["code"], 202)
        generate.assert_not_called()
        lock.release.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
