"""Public article routes shared by the fetch policy and detail parsers."""

import re
from dataclasses import dataclass

from hotrank.press_sources import PRESS


@dataclass(frozen=True)
class ArticleSite:
    host: str
    path: str
    body: str

    def accepts_path(self, path: str) -> bool:
        return re.fullmatch(self.path, path) is not None


# Keep the scope to the news sections observed on the ranking boards.
# In particular, heise+ and product rankings are not standard news pages.
ARTICLE_SITES = {
    **{key: ArticleSite(s.host, s.path, s.body) for key, s in PRESS.items()},
    "yna": ArticleSite("en.yna.co.kr", r"/view/AEN[0-9]+", "article.story-news"),
    "heise": ArticleSite(
        "www.heise.de", r"/news/[^/%\\]+-[0-9]+\.html", "article#meldung .article-content"
    ),
    "bizwatch": ArticleSite(
        "news.bizwatch.co.kr",
        r"/article/[a-z0-9_-]+/[0-9]{4}/[0-9]{2}/[0-9]{2}/[0-9]+",
        "article .news_body",
    ),
    "globalnews": ArticleSite(
        "globalnews.ca", r"/news/[0-9]+/[a-z0-9-]+/?", "article.l-article__text"
    ),
    "ifanr": ArticleSite("www.ifanr.com", r"/[0-9]+/?", "article.c-article-content"),
    "diyicaijing": ArticleSite(
        "www.yicai.com", r"/news/[0-9]+\.html", "#multi-text"
    ),
}
