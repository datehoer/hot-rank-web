"""Public board citations must stay separate from server-side article fetching."""

import unittest
from urllib.parse import quote

from hotrank.agent.citations import CitationRegistry
from hotrank.agent.safe_fetcher import SafeFetchError, validate_source_url
from hotrank.agent.tool_executor import ToolContext
from hotrank.agent.tool_registry import SUPPORTED_DETAIL_PLATFORMS
from hotrank.schemas import AgentMessage

TITLE = "吉林冰雪周"
TENCENT = "https://view.inews.qq.com/a/20261229A0DRV900"
GOOGLE = "https://news.google.com/rss/articles/CBMiZEFVX3lxTE9BbkJWcmsyM2t2Nk5x?oc=5"
WEIBO = "https://s.weibo.com/weibo?q=" + quote(TITLE)


class BoardCitationTest(unittest.TestCase):
    def test_links_are_display_only_and_drop_tracking_parameters(self):
        for platform, url, canonical in (
            ("tencent_news", TENCENT + "#top", TENCENT),
            ("googlenews", GOOGLE, GOOGLE),
            ("weibo_hot_search", WEIBO, WEIBO),
            (
                "douyin_hot",
                "https://www.douyin.com/search/" + TITLE,
                "https://www.douyin.com/search/" + quote(TITLE),
            ),
            (
                "baidu_hot_search",
                "https://www.baidu.com/s?wd=" + quote(TITLE) + "&sa=fyb&rsv_dl=fyb",
                "https://www.baidu.com/s?wd=" + quote(TITLE),
            ),
            (
                "sina",
                "https://so.sina.cn/search/list.d.html?keyword=" + quote(TITLE),
                None,
            ),
            (
                "toutiao_hot",
                "https://www.toutiao.com/trending/123/?log_pb=tracking",
                "https://www.toutiao.com/trending/123/",
            ),
            ("toutiao_hot", "https://www.toutiao.com/article/123", None),
            (
                "sina_news",
                "https://finance.sina.com.cn/stock/bxjj/2026-12-30/doc-inkfwcqu0911057.shtml",
                None,
            ),
            ("huxiu", "https://www.huxiu.com/article/123.html", None),
            ("hupu", "https://bbs.hupu.com/123.html", None),
            ("xueqiu", "https://xueqiu.com/123/456", None),
            ("acfun", "https://m.acfun.cn/v/?ac=49129075", None),
            ("taipingyang", "https://www.pcauto.com.cn/news/5199/51991923.html", None),
        ):
            with self.subTest(platform=platform, url=url):
                registry = CitationRegistry()
                record = {
                    "topic_id": 1,
                    "title": TITLE,
                    "url": url,
                    "platform": platform,
                }
                source_id = registry.register(**record)
                self.assertIsNotNone(source_id)
                self.assertIsNone(registry.register(**record, detail_status="fetched"))
                _, citations = registry.resolve_answer(f"[[source:{source_id}]]")
                self.assertEqual(citations[0]["url"], canonical or url)
                self.assertEqual(citations[0]["detail_status"], "title_only")
                self.assertNotIn(platform, SUPPORTED_DETAIL_PLATFORMS)
                with self.assertRaises(SafeFetchError):
                    validate_source_url(canonical or url, platform)

    def test_rejects_wrong_platform_route_or_topic(self):
        registry = CitationRegistry()
        for platform, url in (
            ("tencent_news", GOOGLE),
            ("tencent_news", TENCENT.replace("https:", "http:")),
            ("tencent_news", TENCENT.replace("qq.com", "qq.com.example.org")),
            ("tencent_news", TENCENT.replace("view.", "user@view.")),
            ("tencent_news", TENCENT.replace("qq.com", "qq.com:8443")),
            ("tencent_news", TENCENT.replace("/a/", "/other/")),
            ("googlenews", GOOGLE + "&url=https://example.org/"),
            ("googlenews", GOOGLE.replace("articles/", "articles/../")),
            ("weibo_hot_search", WEIBO + "&q=other"),
            ("weibo_hot_search", WEIBO.replace("/weibo?", "/search?")),
            ("weibo_hot_search", "https://s.weibo.com/weibo?q=other"),
            ("weibo_hot_search", "https://s.weibo.com/weibo?q=%FF"),
            ("acfun", "https://m.acfun.cn/v/?ac=1&next=other"),
            ("taipingyang", "https://www.pcauto.com.cn/news/12/redirect.html"),
            ("douyin_hot", "https://www.douyin.com/search/other"),
            ("baidu_hot_search", "https://www.baidu.com/link?wd=" + quote(TITLE)),
        ):
            with self.subTest(platform=platform, url=url):
                self.assertIsNone(
                    registry.register(
                        topic_id=1,
                        title=TITLE,
                        url=url,
                        platform=platform,
                    )
                )
        self.assertEqual(registry.registered_source_ids(), [])

    def test_trend_search_exposes_only_selected_ids_to_model(self):
        message = AgentMessage(
            role="user",
            content="今天各个平台都在聊哪些冰雪话题？",
            session_id="snow",
            timestamp=1,
            platform=["tencent_news", "weibo_hot_search"],
        )
        context = ToolContext(
            None,
            message,
            message.session_id,
            allowed_sources=frozenset(message.platform),
        )
        result = context.prepare_tool_result(
            "get_rank_data",
            {
                "ok": True,
                "data": [
                    {"id": 1, "source": "tencent_news", "title": TITLE, "url": TENCENT},
                    {
                        "id": 2,
                        "source": "weibo_hot_search",
                        "title": TITLE,
                        "url": WEIBO,
                    },
                    {"id": 3, "source": "googlenews", "title": TITLE, "url": GOOGLE},
                ],
            },
        )
        self.assertNotIn("https://", str(result))
        first, second = [row["source_id"] for row in result["data"]]
        answer, citations = context.citations.resolve_answer(
            f"微博[[source:{second}]] 腾讯[[source:{first}]] [[source:src_fake]]"
        )
        self.assertEqual(answer.strip(), "微博[1] 腾讯[2]")
        self.assertEqual([item["url"] for item in citations], [WEIBO, TENCENT])
