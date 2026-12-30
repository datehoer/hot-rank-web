"""Exercise the live trend path without calling an external model or database."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from hotrank.agent import orchestrator
from hotrank.agent.source_config import parse_allowed_query_sources
from hotrank.agent.tool_executor import ToolContext
from hotrank.agent.tools import search_rankings
from hotrank.model_client import ModelHTTPError
from hotrank.schemas import AgentMessage, ToolResult


class TrendsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.allowed = parse_allowed_query_sources(None)
        self.question = "今天各个平台都在聊哪些冰雪话题？"
        self.msg = AgentMessage(
            role="user",
            content=self.question,
            platform=self.allowed,
            timestamp=1,
            session_id="test",
        )
        for module in (orchestrator, search_rankings):
            self.enterContext(
                patch.object(
                    module, "get_allowed_query_sources", return_value=self.allowed
                )
            )
        for name in ("check_message", "check_hard_block"):
            self.enterContext(
                patch.object(
                    orchestrator, name, return_value=SimpleNamespace(blocked=False)
                )
            )
        self.moderate = self.enterContext(
            patch.object(
                orchestrator,
                "moderate_text",
                return_value={"blocked": False, "suggestion": "pass"},
            )
        )
        self.enterContext(patch.object(orchestrator, "track_event"))
        self.planner = self.enterContext(
            patch.object(
                search_rankings,
                "collect_model_text",
                side_effect=ModelHTTPError(503, "model_not_found"),
            )
        )
        self.lookup = self.enterContext(
            patch.object(
                search_rankings,
                "search_rank_data",
                new_callable=AsyncMock,
            )
        )
        self.lookup.return_value = ToolResult(
            ok=True,
            message="success",
            source=["weibo_hot_search"],
            data=[
                {
                    "id": 1,
                    "source": "weibo_hot_search",
                    "title": "吉林冰雪周",
                    "url": "https://example.test/test",
                }
            ],
        )

    async def run_query(self, model):
        context = ToolContext(None, self.msg, self.msg.session_id)
        with patch.object(orchestrator, "stream_model_events", model):
            return [e async for e in orchestrator.run_agent(self.msg, context)]

    async def test_retrieval_precedes_summary_and_respects_selection(self):
        async def model(**kwargs):
            self.lookup.assert_awaited_once()
            self.assertIsNone(kwargs["tools"])
            prompt = kwargs["input_items"][-1]["content"]
            self.assertIn("吉林冰雪周", prompt)
            self.assertNotIn("example.test", prompt)
            yield {
                "type": "response.output_text.delta",
                "delta": "微博热搜出现了吉林冰雪周。",
            }
            yield {"type": "response.completed", "response": {"output": []}}

        self.msg.platform = ["weibo_hot_search"]
        events = await self.run_query(model)
        self.planner.assert_not_called()
        self.lookup.assert_awaited_once_with(
            None,
            self.question,
            24,
            self.msg.platform,
            True,
            allowed_sources=self.allowed,
        )
        self.assertEqual(
            [e["text"] for e in events if e["type"] == "delta"],
            ["微博热搜出现了吉林冰雪周。"],
        )
        self.assertEqual(events[-1]["type"], "done")

    async def test_failed_summary_returns_moderated_titles_and_no_unverified_links(
        self,
    ):
        async def model(**kwargs):
            yield {"type": "response.output_text.delta", "delta": "partial"}
            raise ModelHTTPError(502, "unavailable")

        events = await self.run_query(model)
        self.assertEqual(self.lookup.await_args.args[3], self.allowed)
        self.assertEqual(
            [e["result_count"] for e in events if e["type"] == "tool_result"], [1]
        )
        answer = "".join(e["text"] for e in events if e["type"] == "delta")
        self.assertIn("微博热搜", answer)
        self.assertIn("吉林冰雪周", answer)
        self.assertNotIn("example.test", answer)
        self.assertNotIn("partial", answer)
        self.moderate.assert_awaited_with(answer)
        self.assertEqual(events[-1]["type"], "done")

    async def test_empty_search_does_not_generate_an_answer_from_memory(self):
        self.lookup.return_value.data = []
        events = await self.run_query(None)
        self.assertIn("没有找到", events[-2]["text"])
        self.assertEqual(events[-1]["type"], "done")

    async def test_unavailable_search_is_not_reported_as_no_matches(self):
        self.lookup.side_effect = TimeoutError()
        events = await self.run_query(None)
        self.assertEqual(events[-1]["code"], "SEARCH_FAILED")
        self.assertTrue(events[-1]["retryable"])
        self.assertNotIn("delta", [event["type"] for event in events])

    async def test_unverified_model_links_fall_back_to_registered_titles(self):
        async def model(**kwargs):
            yield {
                "type": "response.output_text.delta",
                "delta": "查看 https://example.test",
            }
            yield {"type": "response.completed", "response": {"output": []}}

        self.lookup.return_value.data[0].update(
            source="36kr",
            url="https://www.36kr.com/p/1",
        )
        events = await self.run_query(model)
        answer = "".join(e["text"] for e in events if e["type"] == "delta")
        self.assertNotIn("example.test", answer)
        self.assertIn("吉林冰雪周 [1]", answer)
        self.assertEqual(
            [e["citation"]["url"] for e in events if e["type"] == "citation"],
            ["https://www.36kr.com/p/1"],
        )

    async def test_unavailable_query_planner_keeps_original_query(self):
        self.msg.content = "冰雪旅游"
        await search_rankings.get_rank_data(None, self.msg)
        self.planner.assert_awaited_once()
        self.lookup.assert_awaited_once_with(
            None,
            self.msg.content,
            72,
            self.msg.platform,
            True,
            allowed_sources=self.allowed,
        )
