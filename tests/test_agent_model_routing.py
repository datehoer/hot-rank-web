"""Responses compatibility and failover on the assistant's existing connection."""

import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import Mock

from hotrank.model_client import ModelHTTPError, ModelStreamError, stream_model_events


@asynccontextmanager
async def reply(status, *events):
    async def text():
        return "upstream error"

    async def lines():
        for event in events:
            yield f'data: {{"type":"{event}"}}\n'.encode()
            yield b"\n"

    yield SimpleNamespace(
        status=status, headers={"Content-Type": "text/event-stream"}, text=text, content=lines()
    )


class ModelRoutingTest(unittest.IsolatedAsyncioTestCase):
    async def stream(self, session):
        return [
            event["type"]
            async for event in stream_model_events(
                input_items=[{"role": "user", "content": "test"}],
                model_name="gpt-4.1-mini",
                fallback_model="gpt-5-mini",
                session=session,
                tools=[{"name": "get_rank_data", "type": "function"}],
                response_url="https://gateway.example/v1/responses",
            )
        ]

    async def test_transient_failure_switches_model_once_on_same_route(self):
        for status in (502, 503):
            with self.subTest(status=status):
                session = Mock()
                session.post.side_effect = [reply(status), reply(200, "response.completed")]
                self.assertEqual(await self.stream(session), ["response.completed"])
                first, second = session.post.call_args_list
                self.assertEqual(first.args, second.args)
                a, b = first.kwargs["json"], second.kwargs["json"]
                self.assertEqual((a["model"], b["model"]), ("gpt-4.1-mini", "gpt-5-mini"))
                self.assertEqual(a["input"], b["input"])
                self.assertEqual(a["tools"], b["tools"])
                self.assertNotIn("reasoning", a)
                self.assertNotIn("temperature", b)
                self.assertNotIn("top_p", b)

    async def test_no_second_request_after_output_or_authorization_error(self):
        for response, error in (
            (reply(200, "response.output_text.delta"), ModelStreamError),
            (reply(401), ModelHTTPError),
            (reply(403), ModelHTTPError),
        ):
            session = Mock()
            session.post.return_value = response
            with self.assertRaises(error):
                await self.stream(session)
            session.post.assert_called_once()
