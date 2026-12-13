import ipaddress
import socket
import unittest
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import web
from aiohttp.test_utils import TestServer

from hotrank.agent.safe_fetcher import (
    MAX_RESPONSE_BYTES,
    PinnedResolver,
    SafeFetchError,
    ValidatedURL,
    _request_once,
    safe_fetch_text,
    validate_content_type,
)


class ValidateContentTypeTest(unittest.TestCase):
    def test_allows_known_media_types(self):
        self.assertEqual(validate_content_type("text/html"), "text/html")
        self.assertEqual(validate_content_type("TEXT/HTML"), "text/html")
        self.assertEqual(validate_content_type(" application/json "), "application/json")

    def test_rejects_unknown_media_types(self):
        for value in ("application/octet-stream", "text/css", "image/png", ""):
            with self.subTest(value=value), self.assertRaises(SafeFetchError):
                validate_content_type(value)


class PinnedResolverTest(unittest.IsolatedAsyncioTestCase):
    async def test_resolves_only_pinned_host(self):
        resolver = PinnedResolver(
            "www.36kr.com",
            [("93.184.216.34", socket.AF_INET)],
        )
        result = await resolver.resolve("www.36kr.com", 443)
        self.assertEqual(result[0]["host"], "93.184.216.34")

        with self.assertRaises(SafeFetchError):
            await resolver.resolve("evil.com", 443)


class _FakeContent:
    def __init__(self, chunks):
        self._chunks = chunks

    async def iter_chunked(self, size):
        for chunk in self._chunks:
            yield chunk


class _FakeResponse:
    def __init__(
        self,
        *,
        status=200,
        headers=None,
        content_type="text/html",
        content_length=None,
        chunks=None,
    ):
        self.status = status
        self.headers = headers or {}
        self.content_type = content_type
        self.content_length = content_length
        self.content = _FakeContent(chunks or [])


class _FakeGetContext:
    def __init__(self, response):
        self._response = response

    async def __aenter__(self):
        return self._response

    async def __aexit__(self, *_args):
        return None


def _session_factory(response):
    class _FakeSession:
        def __init__(self, **_kwargs):
            self._response = response

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def get(self, url, allow_redirects=False):
            return _FakeGetContext(self._response)

    return _FakeSession


class SafeFetcherTransportTest(unittest.IsolatedAsyncioTestCase):
    async def test_reads_small_response_after_connection_release(self):
        async def article(_request):
            return web.Response(text="article", content_type="text/html")

        app = web.Application()
        app.router.add_get("/article", article)
        host = "www.36kr.com"
        async with TestServer(app, host="127.0.0.1") as server:
            target = ValidatedURL(
                str(server.make_url("/article").with_host(host)), host, server.port
            )
            with (
                patch(
                    "hotrank.agent.safe_fetcher.resolve_public_addresses",
                    AsyncMock(return_value=[("127.0.0.1", socket.AF_INET)]),
                ),
                patch(
                    "hotrank.agent.safe_fetcher.validate_public_ip",
                    side_effect=ipaddress.ip_address,
                ) as validate_ip,
            ):
                status, _, _, body = await _request_once(target)
        self.assertEqual((status, body), (200, b"article"))
        validate_ip.assert_any_call("127.0.0.1")

    def _patches(self, response, addresses=("93.184.216.34", socket.AF_INET)):
        return (
            patch(
                "hotrank.agent.safe_fetcher.resolve_public_addresses",
                AsyncMock(return_value=[addresses]),
            ),
            patch(
                "hotrank.agent.safe_fetcher.aiohttp.ClientSession",
                _session_factory(response),
            ),
        )

    async def test_rejects_disallowed_content_type(self):
        with patch(
            "hotrank.agent.safe_fetcher.resolve_public_addresses",
            AsyncMock(return_value=[("93.184.216.34", socket.AF_INET)]),
        ), patch(
            "hotrank.agent.safe_fetcher.aiohttp.ClientSession",
            _session_factory(
                _FakeResponse(content_type="application/octet-stream")
            ),
        ):
            with self.assertRaises(SafeFetchError):
                await safe_fetch_text("https://www.36kr.com/news", "36kr")

    async def test_rejects_oversized_content_length_header(self):
        with patch(
            "hotrank.agent.safe_fetcher.resolve_public_addresses",
            AsyncMock(return_value=[("93.184.216.34", socket.AF_INET)]),
        ), patch(
            "hotrank.agent.safe_fetcher.aiohttp.ClientSession",
            _session_factory(
                _FakeResponse(
                    content_type="text/html",
                    content_length=MAX_RESPONSE_BYTES + 1,
                )
            ),
        ):
            with self.assertRaises(SafeFetchError):
                await safe_fetch_text("https://www.36kr.com/news", "36kr")

    async def test_rejects_oversized_streamed_body(self):
        with patch(
            "hotrank.agent.safe_fetcher.resolve_public_addresses",
            AsyncMock(return_value=[("93.184.216.34", socket.AF_INET)]),
        ), patch(
            "hotrank.agent.safe_fetcher.aiohttp.ClientSession",
            _session_factory(
                _FakeResponse(
                    content_type="text/html",
                    content_length=None,
                    chunks=[b"x" * (MAX_RESPONSE_BYTES + 1)],
                )
            ),
        ):
            with self.assertRaises(SafeFetchError):
                await safe_fetch_text("https://www.36kr.com/news", "36kr")

    async def test_closes_connection_when_peer_is_missing_or_changed(self):
        for peer in (None, ("8.8.8.8", 443)):
            connection = Mock()
            connection.transport.get_extra_info.return_value = peer
            with (
                self.subTest(peer=peer),
                patch(
                    "hotrank.agent.safe_fetcher.resolve_public_addresses",
                    AsyncMock(return_value=[("93.184.216.34", socket.AF_INET)]),
                ),
                patch("aiohttp.TCPConnector.connect", AsyncMock(return_value=connection)),
            ):
                with self.assertRaisesRegex(SafeFetchError, "connection peer"):
                    await safe_fetch_text("https://www.36kr.com/news", "36kr")
                connection.close.assert_called_once_with()

    async def test_rejects_multihop_redirect_to_private(self):
        with patch(
            "hotrank.agent.safe_fetcher._request_once",
            AsyncMock(side_effect=[
                (302, {}, "https://www.36kr.com/next", b""),
                (302, {}, "http://127.0.0.1/admin", b""),
            ]),
        ):
            with self.assertRaises(SafeFetchError):
                await safe_fetch_text("https://www.36kr.com/news", "36kr")

    async def test_rejects_redirect_beyond_limit(self):
        redirects = [
            (302, {}, f"https://www.36kr.com/hop{i}", b"")
            for i in range(4)
        ]
        with patch(
            "hotrank.agent.safe_fetcher._request_once",
            AsyncMock(side_effect=redirects),
        ):
            with self.assertRaises(SafeFetchError):
                await safe_fetch_text("https://www.36kr.com/news", "36kr")


if __name__ == "__main__":
    unittest.main()
