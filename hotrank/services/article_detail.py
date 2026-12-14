"""Extract visible paragraphs and attribution from selected public news pages."""

import json
import re
from datetime import datetime
from functools import partial

from bs4 import BeautifulSoup

from hotrank.agent.safe_fetcher import safe_fetch_text, validate_source_url
from hotrank.detail_sources import ARTICLE_SITES
from hotrank.press import internal
from hotrank.press_sources import PRESS
from hotrank.services.press_detail import extract_press


def _text(node):
    return " ".join(node.get_text().split()) if node else ""


def _published_at(soup, platform):
    if platform == "diyicaijing":
        value = _text(soup.select_one(".title em.f-fl"))
        try:
            return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").isoformat() + "+08:00"
        except ValueError:
            return None
    if platform == "globalnews":
        for tag in soup.select('script[type="application/ld+json"]'):
            try:
                data = json.loads(tag.string or "")
            except (ValueError, RecursionError):
                continue
            if isinstance(data, dict) and data.get("@type") == "NewsArticle":
                return data.get("datePublished")
        return None
    tag = soup.select_one('meta[property="article:published_time"], meta[name="date"]')
    return tag.get("content") if tag else None


def _credit(soup, platform):
    if platform == "globalnews":
        return _text(soup.select_one(".c-byline__attribution"))
    if platform == "ifanr":
        return _text(soup.select_one(".c-card-author__name"))
    if platform == "diyicaijing":
        return _text(soup.select_one(".title .names")).split("责编")[0].strip()
    tag = soup.select_one('meta[name="author"]')
    return re.sub(r"\s*[^,\s]+@[^,\s]+", "", tag.get("content", "")).strip() if tag else ""


def extract_article(markup: str, platform: str) -> dict:
    """Fail closed when only a teaser, a subscription prompt or menus are visible."""
    soup = BeautifulSoup(markup, "html.parser")
    if platform in PRESS:
        return extract_press(soup, platform)
    body = soup.select_one(ARTICLE_SITES[platform].body)
    if not body or body.select_one('.paywall, [data-paywall], .subscription-wall'):
        return {}
    for node in body.select(
        'script, style, template, noscript, [hidden], [aria-hidden="true"], '
        '.ad, .advertisement, .related, .image-blot, .caption'
    ):
        node.decompose()
    # Sidebars, comment threads, photo captions and other stories are nested.
    # Never fill missing text by falling back to all <p> tags on the page.
    paragraphs = []
    for tag in body.find_all("p", recursive=False):
        text = _text(tag)
        if not text or re.fullmatch(r"(?:\S+@yna\.co\.kr\s*)?\(END\)|\(\s*[a-z]+\s*\)", text):
            continue
        if text.startswith(("— with files from ", "Story continues below advertisement")):
            continue
        paragraphs.append(text)
    if sum(len(p) >= 25 for p in paragraphs) < 3 or sum(map(len, paragraphs)) < 200:
        return {}

    result = {"content": "\n\n".join(paragraphs)}
    credit = _credit(soup, platform)
    if credit:
        result["article_credit"] = credit[:160]
    stamp = _published_at(soup, platform)
    if isinstance(stamp, str):
        try:
            dt = datetime.fromisoformat(stamp)
        except ValueError:
            pass
        else:
            if dt.tzinfo is not None:
                result["article_published_at"] = dt.isoformat()
    return result


async def parse_article(item, *, platform, fetcher=None):
    url = validate_source_url(item["hot_url"], platform).url
    if fetcher is None and internal.configured():
        fields = await internal.resolve(platform, url)
    else:
        page = await (fetcher or safe_fetch_text)(url, platform)
        fields = extract_article(page, platform)
    if fields:
        item.update(fields)
    return item


ARTICLE_PARSERS = {key: partial(parse_article, platform=key) for key in ARTICLE_SITES}
