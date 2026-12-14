"""Routes and first-party discovery pages for the morning and evening editions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PressSource:
    name: str
    host: str
    path: str
    body: str
    index: str
    rss: bool = False
    parts: str = ":scope > p"


PRESS = {
    "openai": PressSource(
        "OpenAI", "openai.com", r"/index/[a-z0-9-]+/?", "main article .col-span-full",
        "/news/rss.xml", True, ":scope > p, :scope > ul > li",
    ),
    "anthropic": PressSource(
        "Anthropic", "www.anthropic.com", r"/(?:(?:news|research)/(?!announcements/?$)[a-z0-9-]+|claude-[a-z0-9-]+)/?",
        'article div[class*="_body"]', "/news",
    ),
    "deepmind": PressSource(
        "Google DeepMind", "deepmind.google", r"/blog/[a-z0-9-]+/?",
        "main#page-content .rich-text", "/blog/rss.xml", True,
    ),
    "huggingface": PressSource(
        "Hugging Face", "huggingface.co", r"/blog/(?:[A-Za-z0-9_-]+/)?[A-Za-z0-9_-]+/?",
        "main .blog-content > div", "/blog/feed.xml", True,
    ),
    "arxiv": PressSource(
        "arXiv · 预印本摘要", "arxiv.org", r"/abs/[0-9]{4}\.[0-9]{4,5}(?:v[0-9]+)?",
        "blockquote.abstract", "/list/cs.AI/recent",
    ),
    "techcrunch": PressSource(
        "TechCrunch", "techcrunch.com", r"/20[0-9]{2}/[01][0-9]/[0-3][0-9]/[a-z0-9-]+/?",
        "main .entry-content.wp-block-post-content", "/feed/", True,
    ),
    "ieeespectrum": PressSource(
        "IEEE Spectrum", "spectrum.ieee.org", r"/[a-z0-9]+(?:-[a-z0-9]+)+/?",
        "article .body-description", "/feeds/feed.rss", True,
    ),
    "worldbank": PressSource(
        "世界银行数据博客", "blogs.worldbank.org", r"/en/opendata/[a-z0-9-]+/?",
        "main .cmp-text", "/en/opendata",
    ),
    "federalreserve": PressSource(
        "美联储", "www.federalreserve.gov", r"/newsevents/pressreleases/[a-z]+[0-9]{8}[a-z]\.htm",
        "#article > .col-sm-8", "/feeds/press_all.xml", True,
    ),
    "eurostat": PressSource(
        "欧盟统计局", "ec.europa.eu", r"/eurostat/web/products-eurostat-news/w/ddn-[0-9]{8}-[0-9]+",
        ".publication-web-content", "/eurostat/web/main/news", parts="p.ecl-u-type-paragraph",
    ),
    "destatis": PressSource(
        "德国联邦统计局", "www.destatis.de", r"/EN/Press/20[0-9]{2}/[01][0-9]/PE[A-Za-z0-9_]+\.html",
        "main #content.richtext", "/EN/Home/_node.html",
    ),
    "stats_cn": PressSource(
        "中国国家统计局", "www.stats.gov.cn", r"/sj/zxfb/20[0-9]{4}/t20[0-9]{6}_[0-9]+\.html",
        ".txt-content .trs_editor_view > div", "/sj/zxfb/",
    ),
    "ons": PressSource(
        "英国国家统计局", "www.ons.gov.uk", r"/economy/(?:[a-z0-9]+/){1,4}bulletins/[a-z0-9]+/[a-z0-9]+/?",
        "article .section__content--markdown > section", "/releasecalendar?view=published",
        parts=":scope > p, :scope > ul > li",
    ),
    "abs_au": PressSource(
        "澳大利亚统计局", "www.abs.gov.au", r"/statistics/(?:labour|people|economy|industry)/[a-z0-9-]+/[a-z0-9-]+/(?!latest-release/?$)[a-z0-9-]+/?",
        "main .abs-section-content .abs-content, main .field-key-statistics .text-formatted", "/",
        parts=":scope > p, :scope > ul > li",
    ),
}
