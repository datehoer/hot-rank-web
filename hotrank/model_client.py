import json
import logging
import os
import traceback

import aiohttp
import config

from config import (
    api_headers,
    api_response_url,
    base_url,
)


AGENT_SEARCH_MODEL = (
    os.getenv("AGENT_SEARCH_MODEL")
    or getattr(config, "AGENT_SEARCH_MODEL", None)
    or "gpt-4.1-mini"
)
AGENT_FALLBACK_MODEL = (
    os.getenv("AGENT_FALLBACK_MODEL")
    or getattr(config, "AGENT_FALLBACK_MODEL", None)
)
AGENT_MODEL = (
    os.getenv("AGENT_MODEL")
    or getattr(config, "AGENT_MODEL", None)
    or AGENT_SEARCH_MODEL
)
AGENT_API_RESPONSE_URL = (
    os.getenv("AGENT_API_RESPONSE_URL")
    or getattr(config, "AGENT_API_RESPONSE_URL", None)
    or api_response_url
)
_agent_api_key = (
    os.getenv("AGENT_API_KEY")
    or getattr(config, "AGENT_API_KEY", None)
)
AGENT_API_HEADERS = dict(api_headers)
if _agent_api_key:
    AGENT_API_HEADERS["Authorization"] = f"Bearer {_agent_api_key}"


MODEL_TIMEOUT = aiohttp.ClientTimeout(
    total=None,
    sock_connect=15,
    sock_read=60,
)

TERMINAL_EVENT_TYPES = {
    "response.completed",
    "response.incomplete",
    "response.failed",
    "error",
}

RETRYABLE_HTTP_STATUSES = {
    408,
    409,
    425,
    429,
}


class ModelHTTPError(RuntimeError):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:2000]}")
        self.status = status

    @property
    def retryable(self) -> bool:
        return (
            self.status in RETRYABLE_HTTP_STATUSES
            or self.status >= 500
        )


class ModelStreamError(RuntimeError):
    """A provider stream ended before a usable response was received."""


class ResponseText:
    """Some gateways provide only the final message or only per-part text."""

    def __init__(self):
        self.parts = {}
        self.completed = ""

    def accept(self, event):
        kind = event.get("type")
        key = event.get("output_index", 0), event.get("content_index", 0)
        if kind == "response.output_text.delta":
            self.parts.setdefault(key, []).append(event.get("delta", ""))
        elif kind == "response.output_text.done" and event.get("text"):
            self.parts[key] = [event["text"]]
        elif kind == "response.completed":
            response = event.get("response") or {}
            self.completed = "".join(
                part["text"]
                for item in response.get("output") or []
                if item.get("type") == "message"
                for part in item.get("content") or []
                if part.get("type") == "output_text" and part.get("text")
            )

    def text(self):
        return self.completed or "".join(
            chunk for key in sorted(self.parts) for chunk in self.parts[key]
        )


async def iter_sse(response):
    """正确解析 Server-Sent Events，兼容多行 data。"""
    data_lines = []

    async for raw_line in response.content:
        line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")

        if not line:
            if data_lines:
                yield "\n".join(data_lines)
                data_lines.clear()
            continue

        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())

    if data_lines:
        yield "\n".join(data_lines)


def _responses_text_format(response_format):
    if response_format is None:
        return None

    if response_format.get("type") in {"json_object", "json_schema"}:
        return response_format

    return {
        "type": "json_schema",
        "name": response_format.get("title", "structured_response"),
        "strict": True,
        "schema": response_format,
    }


async def stream_model_events(
    input_items,
    session,
    tools=None,
    response_format=None,
    model_name=AGENT_SEARCH_MODEL,
    response_url=api_response_url,
    fallback_model=None,
):
    """Stream raw semantic events from the Responses-compatible endpoint."""
    # Switch only within this endpoint and credential, before any events escape.
    models = (model_name,) * 3
    if fallback_model and fallback_model != model_name:
        models = (model_name, fallback_model)
    for attempt, model in enumerate(models):
        emitted = False
        terminal_received = False
        req_json = {
            "model": model,
            "input": input_items,
            "stream": True,
            "max_output_tokens": 8012,
        }
        if not model.startswith("gpt-4.1"):
            req_json["reasoning"] = {"effort": "low", "summary": "auto"}
        if not model.startswith("gpt-5-mini"):
            req_json.update(temperature=0.1, top_p=1.0)
        if tools:
            req_json["tools"] = tools
            req_json["tool_choice"] = "auto"

        text_format = _responses_text_format(response_format)
        if text_format:
            req_json["text"] = {"format": text_format}

        try:
            async with session.post(response_url, json=req_json) as response:
                content_type = response.headers.get("Content-Type", "")

                if response.status >= 400:
                    body = await response.text()
                    raise ModelHTTPError(response.status, body)

                if "text/event-stream" not in content_type:
                    raise ModelStreamError("Expected a Responses event stream")

                async for data in iter_sse(response):
                    if not data:
                        continue

                    if data == "[DONE]":
                        break

                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError as exc:
                        logging.warning("Invalid Responses SSE payload: %s", exc)
                        continue

                    event_type = event.get("type")

                    emitted = True
                    yield event

                    if event_type in TERMINAL_EVENT_TYPES:
                        terminal_received = True
                        return

                if not terminal_received:
                    raise ModelStreamError(
                        "Responses stream ended without a terminal event"
                    )
        except (ModelHTTPError, ModelStreamError, aiohttp.ClientError, TimeoutError) as exc:
            logging.warning(
                "Model request failed: model=%s error=%s status=%s",
                model, type(exc).__name__, getattr(exc, "status", None),
            )
            retryable = not isinstance(exc, ModelHTTPError) or exc.retryable
            if emitted or attempt + 1 == len(models) or not retryable:
                raise


async def collect_model_text(
    messages,
    response_format=None,
    *,
    model_name=AGENT_SEARCH_MODEL,
    response_url=api_response_url,
    trust_env=False,
    api_key=None,
):
    """Consume a Responses stream and return its complete text output."""
    input_items = [
        {
            "role": "system",
            "content": messages["system"],
        },
        {
            "role": "user",
            "content": messages["user"],
        },
    ]
    output = ResponseText()
    headers = dict(api_headers)
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    async with aiohttp.ClientSession(
        headers=headers,
        timeout=MODEL_TIMEOUT,
        trust_env=trust_env,
    ) as session:
        async for event in stream_model_events(
            input_items=input_items,
            session=session,
            response_format=response_format,
            model_name=model_name,
            response_url=response_url,
        ):
            event_type = event.get("type")

            output.accept(event)
            if event_type == "response.incomplete":
                response = event.get("response") or {}
                details = response.get("incomplete_details") or {}
                reason = details.get("reason", "unknown")
                raise ModelStreamError(f"Model response incomplete: {reason}")
            elif event_type in {"error", "response.failed"}:
                raise ModelStreamError("AI model response failed")

    return output.text()


async def embedding_with_model(text: list[str], model: str = "text-embedding-3-small"):
    embedding_api_url = base_url + "/embeddings"
    err = 10
    while err > 0:
        try:
            async with aiohttp.ClientSession() as client:
                async with client.post(
                    embedding_api_url,
                    headers=api_headers,
                    json={
                        "model": model,
                        "input": text,
                        "dimensions": 1536,
                        "encoding_format": "float",
                    },
                ) as response:
                    if response.status == 200:
                        data = await response.json()
                        return data["data"][0]["embedding"]
                    else:
                        logging.warning(f"embedding error, code:{response.status}")
                        err -= 1
        except Exception as exc:
            logging.error(f"embedding error: {exc}\n{traceback.format_exc()}")
            err -= 1
    return []
