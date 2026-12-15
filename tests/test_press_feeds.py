import asyncio
import json
import unittest
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from hotrank.agent.safe_fetcher import SafeFetchError
from hotrank.press import collect, feeds


SINCE = date(2026, 12, 7)
CUTOFF = datetime(2026, 12, 14, 1, 30, tzinfo=collect.LOS_ANGELES)
BBC_URL = "https://www.bbc.com/news/articles/c0abcd123456"
TEXT = [
    f"Interview {n} with residents about a local survey. "
    "The annual figures cover several towns and villages and include new household data."
    for n in range(4)
]
BODY = "".join(f"<p>{p}</p>" for p in TEXT)
BBC_PAGE = f'<article><div data-component="text-block">{BODY}</div></article>'.encode()
SAMPLES = {
    "bbc": ("/news/articles/c0abcd123456", '<article><div data-component="text-block">{}</div></article>'),
    "guardian": ("/world/2026/dec/11/market-update", '<div class="article-body-commercial-selector">{}</div>'),
    "aljazeera": ("/economy/2026/12/8/opening-prices", '<div class="wysiwyg--all-content">{}</div>'),
    "unnews": ("/en/story/2026/12/1234567", '<article><div class="field--name-body">{}</div></article>'),
    "indianexpress": ("/article/business/market-news/item-1234567/", '<div id="pcl-full-content">{}</div>'),
    "dawn": ("/news/1234567/trade-rises", '<div class="story__content">{}</div>'),
    "techcabal": ("/2026/12/10/tech-launch/", '<div class="article-content">{}</div>'),
    "disruptafrica": ("/2026/12/10/tech-launch/", '<div class="entry-content">{}</div>'),
    "restofworld": ("/2026/local-story/", '<div class="entry-content">{}</div>'),
    "techeu": ("/2026/12/10/tech-launch/", '<div class="post-content">{}</div>'),
    "tecnoblog": ("/noticias/local-story/", '<article class="article-content"><div class="entry">{}</div></article>'),
    "agenciabrasil": ("/economia/noticia/2026-12/opening-prices", '<div class="field--name-body">{}</div>'),
    "mercopress": ("/2026/12/10/tech-launch", '<section class="content-page"><div class="cnt">{}</div></section>'),
}


def rss(*urls, stamp="Fri, 11 Dec 2026 09:00:00 GMT"):
    items = "".join(
        f"<item><link>{url}</link><title>Report {n}</title><pubDate>{stamp}</pubDate>"
        f"<description>{'No article text. ' * 50}</description></item>"
        for n, url in enumerate(urls)
    )
    return f"<rss><channel>{items}</channel></rss>".encode()


def response(raw):
    return 200, {}, None, raw


class FeedExtractionTest(unittest.TestCase):
    def test_registered_routes_and_scoped_paragraphs(self):
        self.assertEqual(set(SAMPLES), set(feeds.PUBLISHERS))
        for source, (path, template) in SAMPLES.items():
            with self.subTest(source=source):
                publisher = feeds.PUBLISHERS[source]
                url = f"https://{publisher.hosts[0]}{path}"
                channel = next(k for k, (key, _) in feeds.CHANNELS.items() if key == source)
                [row] = feeds.discover(channel, rss(url + "?utm_campaign=top#comments"))
                self.assertEqual(row["hot_url"], url)
                self.assertEqual(row["feed_published_at"], "2026-12-11T09:00:00+00:00")
                self.assertNotIn("content", row)
                extra = '<p hidden>ads</p><p>Sign up for alerts now</p><aside><p>related</p></aside>'
                page = "<p>navigation</p>" + template.format(BODY + extra) + "<p>comments</p>"
                if source == "indianexpress":
                    self.assertEqual(feeds.extract(source, page.encode()), {})
                    page = ('<script type="application/ld+json">{"@type":"NewsArticle",'
                            '"isAccessibleForFree":true}</script>' + page)
                    for marker in ('<div class="ie-premium-content-block"></div>',
                                   '<div class="container-wall-exclusive"></div>'):
                        self.assertEqual(feeds.extract(source, (page + marker).encode()), {})
                result = feeds.extract(source, page.encode())
                self.assertEqual(result, {
                    "content": "\n\n".join(TEXT), "article_kind": "article", "article_credit": publisher.name,
                })

    def test_atom_uses_publication_not_update_and_rejects_feed_dtd(self):
        xml = f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Draft</title>
        <link href="{BBC_URL}"/><updated>2026-12-11T08:00:00Z</updated></entry></feed>"""
        [row] = feeds.discover("bbc_africa", xml.encode())
        self.assertNotIn("feed_published_at", row)
        with self.assertRaises(ValueError):
            list(feeds.discover("bbc_africa", b'<!DOCTYPE rss [<!ENTITY x "bad">]><rss/>'))

    def test_only_exact_https_publishers_and_article_routes(self):
        invalid = [
            BBC_URL.replace("https:", "http:"), BBC_URL.replace("www.", "name@www."),
            BBC_URL.replace(".com/", ".com:444/"), BBC_URL.replace(".com/", ".com.test/"),
            BBC_URL.replace("articles", "live"), BBC_URL.replace("articles", "articles/%2e%2e"),
            BBC_URL.replace("www.bbc.com", "127.0.0.1"), "https://[malformed",
        ]
        self.assertEqual(list(feeds.discover("bbc_africa", rss(*invalid))), [])
        for link in invalid:
            with self.subTest(link=link), self.assertRaises(SafeFetchError):
                feeds.article_target("bbc", link)

    def test_attribution_time_and_paid_or_incomplete_pages(self):
        meta = {"@type": "NewsArticle", "author": [{"name": "Rosa"}],
                "datePublished": "2026-12-10T13:00:00-03:00", "isAccessibleForFree": True}

        def page():
            return b'<script type="application/ld+json">' + json.dumps(meta).encode() + b'</script>' + BBC_PAGE

        row = feeds.extract("bbc", page())
        self.assertEqual(row["article_credit"], "Rosa")
        self.assertEqual(row["article_published_at"], meta["datePublished"])
        meta["datePublished"] = "2026-12-10"
        self.assertEqual(feeds.extract("bbc", page())["article_date"], "2026-12-10")
        meta["isAccessibleForFree"] = False
        self.assertEqual(feeds.extract("bbc", page()), {})
        meta["isAccessibleForFree"] = "http://schema.org/False"
        self.assertEqual(feeds.extract("bbc", page()), {})
        self.assertEqual(feeds.extract("bbc", BBC_PAGE + b'<div data-paywall></div>'), {})
        self.assertEqual(feeds.extract("bbc", BBC_PAGE.replace(TEXT[0].encode(), b"")), {})

    def test_bbc_rich_text_omits_captions_promos_and_navigation(self):
        rich = '<div class="ssrcss-abc-RichTextContainer css-id">{}</div>'
        page = (
            "<main><figure><figcaption>" + rich.format("<p>caption</p>") + "</figcaption></figure>"
            + rich.format(BODY) + '<div class="ssrcss-xy-PromoLink"><p>related</p></div>'
            + rich.format("<p>Sign up here for alerts.</p>") + "</main>"
        )
        self.assertEqual(feeds.extract("bbc", page.encode())["content"], "\n\n".join(TEXT))

    def test_advertising_as_a_topic_is_preserved_but_slots_and_maintenance_are_not(self):
        ending = "Advertisements are one source of revenue for publishers."
        markup = ('<div class="article-content">' + BODY + '<p class="cookie-banner">Consent</p>'
                  '<p data-ad-slot="mid">Promotion</p><p class="related-stories">Other headlines</p>'
                  '<p>Story continues below advertisement</p><p>' + ending + '</p></div>')
        self.assertEqual(feeds.extract("techeu", markup.encode())["content"], "\n\n".join([*TEXT, ending]))
        for title in ("Maintenance", "Access Denied", "Sign in | News", "Just a moment..."):
            self.assertEqual(feeds.extract("techeu", (f"<title>{title}</title>" + markup).encode()), {})

    def test_non_news_filter_uses_genre_not_a_subject_or_place(self):
        base = {"source": "guardian", "hot_label": "New investment figures",
                "hot_url": "https://www.theguardian.com/world/2026/dec/11/markets"}
        self.assertFalse(feeds._non_news(base))
        for title in ("Tell us: how are businesses doing?", "New investment figures | Letter",
                      "New investment figures | A. Writer", "A new company [Sponsored]"):
            with self.subTest(title=title):
                self.assertTrue(feeds._non_news(dict(base, hot_label=title)))
        self.assertTrue(feeds._non_news(dict(base, source="disruptafrica", article_credit="Sponsored Post")))

    def test_supported_quotation_in_article_is_preserved(self):
        page = '<div class="article-content">' + BODY + '<blockquote><p>Quoted words.</p></blockquote></div>'
        article = feeds.extract("techeu", page.encode())
        self.assertTrue(article["content"].endswith("\n\nQuoted words."))


class FeedCollectionTest(unittest.IsolatedAsyncioTestCase):
    async def test_boundaries_rechecked_at_every_redirect(self):
        with patch.object(feeds, "_request_once", AsyncMock(return_value=(302, {}, BBC_URL, b""))) as request:
            with self.assertRaises(SafeFetchError):
                await feeds._index("bbc_africa")
            self.assertEqual(request.await_count, 1)
            self.assertEqual(request.await_args.kwargs, {"feed": True})
            self.assertEqual(request.await_args.args[0].hostname, "feeds.bbci.co.uk")
        for redirect in ("//example.org/news/articles/c0abcd123456", "/settings", "http://127.0.0.1/admin"):
            with (
                self.subTest(redirect=redirect),
                patch.object(feeds, "_request_once", AsyncMock(return_value=(302, {}, redirect, b""))) as request,
            ):
                with self.assertRaises(SafeFetchError):
                    await feeds._detail({"source": "bbc", "hot_url": BBC_URL})
                self.assertEqual(request.await_count, 1)

    async def test_duplicate_discovery_and_one_failed_channel(self):
        result = [response(rss(BBC_URL)), response(rss(BBC_URL)), SafeFetchError("blocked"), response(BBC_PAGE)]
        channels = ["bbc_africa", "bbc_business", "guardian_africa"]
        with patch.object(feeds, "_request_once", AsyncMock(side_effect=result)) as request:
            [row], stats = await feeds.collect_feeds(SINCE, 2, CUTOFF, collect.date_issue, channels)
        self.assertEqual(request.await_count, 4)
        self.assertEqual(row["feed_channel"], "bbc_africa")
        self.assertEqual(row["source"], "bbc")
        self.assertEqual(stats["bbc_business"]["duplicate"], 1)
        self.assertEqual(stats["guardian_africa"]["index_SafeFetchError"], 1)

    async def test_old_feed_future_page_and_teasers_are_ineligible(self):
        for stamp, expected in [
            ("Sun, 06 Dec 2026 08:00:00 GMT", "feed_old"),
            ("Mon, 14 Dec 2026 09:30:00 GMT", "feed_future"),
        ]:
            with patch.object(feeds, "_request_once", AsyncMock(return_value=response(rss(BBC_URL, stamp=stamp)))) as req:
                rows, stats = await feeds.collect_feeds(SINCE, 1, CUTOFF, collect.date_issue, ["bbc_africa"])
                self.assertEqual(rows, [])
                self.assertEqual(stats["bbc_africa"][expected], 1)
                self.assertEqual(req.await_count, 1)
        time = b'<meta property="article:published_time" content="2026-12-14T09:31:00Z">'
        result = [response(rss(BBC_URL, BBC_URL[:-1] + "7")), response(b"<p>Preview</p>"), response(time + BBC_PAGE)]
        with patch.object(feeds, "_request_once", AsyncMock(side_effect=result)):
            rows, stats = await feeds.collect_feeds(SINCE, 2, CUTOFF, collect.date_issue, ["bbc_africa"])
        self.assertEqual(rows, [])
        self.assertEqual(stats["bbc_africa"], {"discovered": 2, "attempted": 2, "future": 1, "missing_text": 1})

    async def test_per_publisher_and_total_parallelism(self):
        active, peak = Counter(), Counter()

        async def get_index(key):
            source = feeds.CHANNELS[key][0]
            active[source] += 1
            active["global"] += 1
            for name in (source, "global"):
                peak[name] = max(peak[name], active[name])
            await asyncio.sleep(0)
            active[source] -= 1
            active["global"] -= 1
            return []

        with patch.object(feeds, "_index", get_index):
            await feeds.collect_feeds(SINCE, 2, CUTOFF, collect.date_issue)
        self.assertLessEqual(peak.pop("global"), 8)
        self.assertEqual(peak["bbc"], 2)
        self.assertTrue(all(value <= 2 for value in peak.values()))


class FeedCliTest(unittest.TestCase):
    def test_feed_only_mode_never_calls_boards_or_publisher_indexes(self):
        with TemporaryDirectory() as folder:
            output = Path(folder) / "items.jsonl"
            for options in (["--feeds-only"], ["--feed", "bbc_africa", "--feed", "bbc_business"]):
                with (
                    patch("sys.argv", ["collect", "--output", str(output), *options]),
                    patch("builtins.print"),
                    patch.object(collect, "collect", AsyncMock()) as legacy,
                    patch.object(collect, "collect_feeds", AsyncMock(return_value=([], {}))) as run,
                ):
                    self.assertEqual(collect.main(), 1)
                    legacy.assert_not_awaited()
                    self.assertEqual(run.await_args.args[-1], None if len(options) == 1 else options[1::2])
