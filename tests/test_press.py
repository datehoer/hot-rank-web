import unittest
from unittest.mock import AsyncMock, patch

from hotrank.agent.safe_fetcher import SafeFetchError, fetch_press_index, validate_source_url
from hotrank.agent.tool_registry import SUPPORTED_SEARCH_PLATFORMS
from hotrank.agent.tools.get_topic_detail import DETAIL_PARSERS
from hotrank.press_sources import PRESS
from hotrank.services.article_detail import extract_article
from hotrank.services.press import collect, discover
from parse_detail import parse_detail


PAGES = {
    "openai": ("/index/new-model/", '<main><article><div class="col-span-full">{}</div></article></main>'),
    "anthropic": ("/news/ai-update", '<article><div class="abc_body">{}</div></article>'),
    "deepmind": ("/blog/news/", '<main id="page-content"><div class="rich-text">{}</div></main>'),
    "huggingface": ("/blog/labs/small", '<main><div class="blog-content"><div>{}</div></div></main>'),
    "techcrunch": ("/2026/12/13/mobile/", '<main><div class="entry-content wp-block-post-content">{}</div></main>'),
    "ieeespectrum": ("/chip-report", '<article><div class="body-description">{}</div></article>'),
    "worldbank": ("/en/opendata/latest", '<main><div class="cmp-text">{}</div></main>'),
    "federalreserve": ("/newsevents/pressreleases/bcreg20261210a.htm", '<div id="article"><div class="col-sm-8">{}</div></div>'),
    "eurostat": ("/eurostat/web/products-eurostat-news/w/ddn-20261211-1", '<div class="publication-web-content">{}</div>'),
    "destatis": ("/EN/Press/2026/12/PE26_429_611.html", '<main><div id="content" class="richtext">{}</div></main>'),
    "stats_cn": ("/sj/zxfb/202612/t20261214_1966062.html", '<div class="txt-content"><div class="trs_editor_view"><div>{}</div></div></div>'),
    "ons": ("/economy/gdp/bulletins/gdp/october2026", '<article><div class="section__content--markdown"><section>{}</section></div></article>'),
    "abs_au": ("/statistics/labour/jobs/multiple-jobs/sep-2026", '<main><div class="abs-section-content"><div class="abs-content">{}</div></div></main>'),
    "arxiv": ("/abs/2612.12345v2", '<blockquote class="abstract">Abstract: {}</blockquote>'),
}
PARAS = [f"Section {i} of the bulletin contains field evidence collected in several different markets." for i in range(3)]
BODY = "".join(f'<p class="ecl-u-type-paragraph">{v}</p>' for v in PARAS)
FEED = """<rss><channel><item><title>Update</title><link>https://openai.com/index/new-model/</link>
<pubDate>Fri, 11 Dec 2026 19:00:00 GMT</pubDate><description>summary</description></item>
<item><link>https://openai.com/index/new-model/#footnote</link></item>
<item><link>https://example.com/index/offsite</link></item></channel></rss>"""


class PressTest(unittest.IsolatedAsyncioTestCase):
    async def test_realistic_routes_and_both_entry_points(self):
        self.assertEqual(set(PAGES), set(PRESS))
        for key, (path, wrapper) in PAGES.items():
            with self.subTest(site=key):
                self.assertIn(key, SUPPORTED_SEARCH_PLATFORMS)
                url = "https://" + PRESS[key].host + path
                content = " ".join(PARAS) if key == "arxiv" else BODY
                page = wrapper.format(content + '<p hidden>noise</p>') + '<p>other story</p>'
                fetch = AsyncMock(return_value=page)
                with patch("hotrank.services.article_detail.safe_fetch_text", fetch):
                    [result] = await parse_detail([{"hot_url": url}])
                self.assertEqual(result, await DETAIL_PARSERS[key]({"hot_url": url}, fetcher=fetch))
                self.assertEqual(result["article_kind"], "abstract" if key == "arxiv" else "article")
                self.assertEqual(result["content"], (" " if key == "arxiv" else "\n\n").join(PARAS))
                with self.assertRaises(SafeFetchError):
                    validate_source_url(url.replace("https:", "http:"), key)

    def test_body_in_multiple_sections_without_related_links(self):
        part = PAGES["deepmind"][1]
        result = extract_article(part.format(BODY) + part.format("<p>Conclusions.</p>"), "deepmind")
        self.assertTrue(result["content"].endswith("Conclusions."))
        page = PAGES["ons"][1].format("<ul>" + BODY.replace("<p ", "<li ").replace("</p>", "</li>") + "</ul>")
        self.assertEqual(extract_article(page, "ons")["content"], "\n\n".join(PARAS))

    def test_chinese_mobile_duplicate_and_publish_time(self):
        page = '<div class="detail-title-des"><p>2026/12/14 09:30</p></div>'
        page += PAGES["stats_cn"][1].format(BODY) + '<div class="mobile-news-content">' + BODY + '</div>'
        result = extract_article(page, "stats_cn")
        self.assertEqual(result["article_published_at"], "2026-12-14T09:30:00+08:00")
        self.assertEqual(result["content"].count(PARAS[0]), 1)

    def test_do_not_take_dates_from_other_articles(self):
        page = PAGES["worldbank"][1].format(BODY + "<time>December 11, 2026</time>")
        row = extract_article(page, "worldbank")
        self.assertEqual(row["article_date"], "2026-12-11")
        self.assertNotIn("article_published_at", row)
        self.assertNotIn("article_date", extract_article(PAGES["openai"][1].format(BODY) + "<time>2024-01-01</time>", "openai"))

    def test_metadata_and_paywall(self):
        page = PAGES["huggingface"][1].format(BODY)
        schema = '<script type="application/ld+json">{"@type":"SocialMediaPosting","author":[{"name":"A"}],"isAccessibleForFree":true}</script>'
        self.assertEqual(extract_article(page + schema, "huggingface")["article_credit"], "A")
        self.assertEqual(extract_article(page + schema.replace("true", "false"), "huggingface"), {})
        self.assertEqual(extract_article(page + '<div class="paywall"></div>', "huggingface"), {})

    async def test_feed_routes_and_no_teaser_substitution(self):
        [item] = discover("openai", FEED)
        self.assertEqual(item["feed_published_at"], "2026-12-11T19:00:00+00:00")
        with patch("hotrank.services.press.fetch_press_index", AsyncMock(return_value=FEED)), patch(
            "hotrank.services.article_detail.safe_fetch_text", AsyncMock(return_value="<p>preview</p>")
        ):
            self.assertEqual([x async for x in collect("openai", 1)], [])

    async def test_calendar_and_safe_index(self):
        index = '<a href="//unknown.invalid">bad</a><a href="/releases/gdp2026">good</a>'
        release = f'<a href="{PAGES["ons"][0]}">Report</a>'
        with patch("hotrank.services.press.fetch_press_index", AsyncMock(side_effect=[index, release])), patch(
            "hotrank.services.article_detail.safe_fetch_text", AsyncMock(return_value=PAGES["ons"][1].format(BODY))
        ):
            [row] = [x async for x in collect("ons", 1)]
        self.assertEqual(row["hot_label"], "Report")
        with self.assertRaises(SafeFetchError):
            await fetch_press_index("ons", "/releases/../admin")
        with patch("hotrank.agent.safe_fetcher._request_once", AsyncMock(return_value=(302, {}, "/private", b""))) as fetch:
            with self.assertRaises(SafeFetchError):
                await fetch_press_index("openai")
            fetch.assert_awaited_once()

    async def test_skip_old_pinned_stories_and_use_page_titles(self):
        from datetime import date

        index = '<a href="/en/opendata/old">pinned</a><a href="/en/opendata/new">card</a>'
        page = PAGES["worldbank"][1].format(BODY + "<time>{}</time>")
        fetch = AsyncMock(side_effect=[
            page.format("May 5, 2026"),
            '<meta property="og:title" content="New issue">' + page.format("December 10, 2026"),
        ])
        with patch("hotrank.services.press.fetch_press_index", AsyncMock(return_value=index)), patch(
            "hotrank.services.article_detail.safe_fetch_text", fetch
        ):
            [row] = [x async for x in collect("worldbank", 2, since=date(2026, 12, 9))]
        self.assertEqual(row["hot_label"], "New issue")

    async def test_feed_time_is_not_mislabeled_as_page_time(self):
        from datetime import date

        with patch("hotrank.services.press.fetch_press_index", AsyncMock(return_value=FEED)), patch(
            "hotrank.services.article_detail.safe_fetch_text",
            AsyncMock(return_value=PAGES["openai"][1].format(BODY)),
        ):
            [item] = [x async for x in collect("openai", 1, since=date(2026, 12, 11))]
        self.assertIn("feed_published_at", item)
        self.assertNotIn("article_published_at", item)
