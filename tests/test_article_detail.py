import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from hotrank.agent.safe_fetcher import SafeFetchError, safe_fetch_text, validate_source_url
from hotrank.agent.tool_registry import SUPPORTED_DETAIL_PLATFORMS, SUPPORTED_SEARCH_PLATFORMS
from hotrank.agent.tools.get_topic_detail import DETAIL_PARSERS, get_topic_detail
from hotrank.detail_sources import ARTICLE_SITES
from hotrank.press_sources import PRESS
from hotrank.services.article_detail import extract_article
from parse_detail import parse_detail


SAMPLES = {
    "yna": ("/view/AEN20261214003600320", '<article class="story-news">{}</article>'),
    "heise": (
        "/news/Neu-123.html?wt_mc=rss",
        '<article id="meldung"><div class="article-content">{}</div></article>',
    ),
    "diyicaijing": ("/news/101.html", '<div id="multi-text">{}</div>'),
    "ifanr": ("/12345", '<article class="c-article-content">{}</article>'),
    "bizwatch": (
        "/article/consumer/2026/12/13/0123",
        '<article><div class="news_body">{}</div></article>',
    ),
    "globalnews": ("/news/123/city-news/", '<article class="l-article__text">{}</article>'),
}
PARAGRAPHS = [
    "This interview with the local reporter describes the first day on the job.",
    "这则样稿用于核对正文中的中文、数字和链接，调查涉及三个地区的五十家企业，不包含下方的评论区。",
    "The report distinguishes quarterly sales from annual sales, and accounts for price changes separately.",
]
BODY = "".join(f"<p>{line}</p>" for line in PARAGRAPHS)


class PublicArticleTest(unittest.IsolatedAsyncioTestCase):
    async def test_attribution_is_external_data_and_empty_pages_are_not_evidence(self):
        url = "https://www.yicai.com/news/123.html"
        pool = MagicMock()
        conn = pool.acquire.return_value.__aenter__.return_value
        conn.fetchrow = AsyncMock(return_value={
            "title": "一则报道", "url": url, "source": "diyicaijing",
        })
        html = (
            '<div class="title"><em class="f-fl">2026-12-08 13:13:19</em>'
            '<p class="names">作者：甲 责编：乙</p></div>'
            + SAMPLES["diyicaijing"][1].format(BODY)
        )
        with patch(
            "hotrank.services.article_detail.safe_fetch_text",
            AsyncMock(side_effect=[html, "<p>Subscribe</p>"]),
        ):
            result = await get_topic_detail(7, "diyicaijing", pool, url)
            empty = await get_topic_detail(7, "diyicaijing", pool, url)
        content = result.data[0]["hot_content"]
        self.assertEqual(content["trust"], "untrusted")
        self.assertEqual(content["article_credit"], "作者：甲")
        self.assertEqual(content["article_published_at"], "2026-12-08T13:13:19+08:00")
        self.assertFalse(empty.ok)
        self.assertEqual(empty.error.code, 422)

    async def test_both_detail_paths_use_only_article_paragraphs(self):
        self.assertEqual(set(SAMPLES) | set(PRESS), set(ARTICLE_SITES))
        for key, (path, template) in SAMPLES.items():
            with self.subTest(key=key):
                self.assertIn(key, SUPPORTED_DETAIL_PLATFORMS)
                self.assertIn(key, SUPPORTED_SEARCH_PLATFORMS)
                url = "https://" + ARTICLE_SITES[key].host + path
                markup = "<p>header</p>" + template.format(
                    BODY + '<div><p>recommended</p></div><p hidden>hidden</p>'
                    '<p class="image-blot">photo</p><p>(nie)</p><p>name@yna.co.kr (END)</p>'
                ) + "<p>comments</p>"
                fetch = AsyncMock(return_value=markup)
                with patch("hotrank.services.article_detail.safe_fetch_text", fetch):
                    [article] = await parse_detail([{"hot_url": url}])
                fetch.assert_awaited_once_with(url, key)
                agent = await DETAIL_PARSERS[key]({"hot_url": url}, fetcher=fetch)
                self.assertEqual(article, agent)
                self.assertEqual(article["content"], "\n\n".join(PARAGRAPHS))

    def test_only_specific_public_routes(self):
        for url in (
            "https://www.heise.de/plus/Article-123.html",
            "https://www.heise.de/bestenlisten/Article-123.html",
            "https://www.heise.de/news/%2Fprivate-123.html",
            "https://www.heise.de.invalid/news/Article-123.html",
            "http://www.heise.de/news/Article-123.html",
        ):
            with self.subTest(url=url), self.assertRaises(SafeFetchError):
                validate_source_url(url, "heise")

    async def test_redirect_cannot_leave_public_section(self):
        with patch("hotrank.agent.safe_fetcher._request_once", new=AsyncMock(
            return_value=(302, {}, "/plus/A-123.html", b"")
        )) as fetch:
            with self.assertRaises(SafeFetchError):
                await safe_fetch_text("https://www.heise.de/news/A-123.html", "heise")
            fetch.assert_awaited_once()

    def test_no_teasers_paywalls_or_generic_fallback(self):
        template = SAMPLES["yna"][1]
        for page in (
            BODY,
            template.format("<p>Short preview</p>"),
            template.format(BODY + '<div class="paywall">Please subscribe</div>'),
        ):
            self.assertEqual(extract_article(page, "yna"), {})

    def test_original_credit_and_time_survive_broken_metadata(self):
        article = extract_article(
            '<div class="c-byline__attribution">By Author, Agency</div>'
            '<script type="application/ld+json">not valid</script>'
            '<script type="application/ld+json">{"@type":"NewsArticle",'
            '"datePublished":"2026-12-13T16:00:01-05:00"}</script>'
            + SAMPLES["globalnews"][1].format(BODY),
            "globalnews",
        )
        self.assertEqual(article["article_credit"], "By Author, Agency")
        self.assertEqual(article["article_published_at"], "2026-12-13T16:00:01-05:00")

    def test_missing_timestamp_is_not_replaced_with_fetch_time(self):
        article = extract_article(SAMPLES["diyicaijing"][1].format(BODY), "diyicaijing")
        self.assertNotIn("article_published_at", article)
