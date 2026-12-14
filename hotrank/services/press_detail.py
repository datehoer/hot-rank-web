"""Extract first-party prose without conflating dates, summaries and articles."""

import json
import re
from datetime import datetime

from hotrank.press_sources import PRESS


def _text(node):
    return " ".join(node.get_text().split()) if node else ""


def _schema(soup):
    for node in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.string or "")
        except (ValueError, RecursionError):
            continue
        if isinstance(data, dict):
            data = data.get("@graph", [data])
        if isinstance(data, list):
            for entry in data:
                if isinstance(entry, dict) and entry.get("@type") in (
                    "BlogPosting", "Article", "NewsArticle", "TechArticle", "SocialMediaPosting"
                ):
                    yield entry


def _credit(soup, platform, meta):
    if platform == "arxiv":
        return ", ".join(a.get("content", "") for a in soup.select('meta[name="citation_author"]'))
    authors = meta.get("author")
    if not isinstance(authors, list):
        authors = [authors]
    names = [a.get("name") if isinstance(a, dict) else a for a in authors]
    credit = ", ".join(n for n in names if isinstance(n, str) and n.strip())
    author = soup.select_one('meta[name="author"]')
    return credit or (author.get("content") if author else "") or PRESS[platform].name


# Date-only sources must never become an invented midnight or the crawl time.
_DATES = {
    "openai": ("main p.text-meta", "%B %d, %Y"),
    "anthropic": ("main time, article time", "%Y-%m-%d"),
    "worldbank": ("main time", "%B %d, %Y"),
    "federalreserve": ("#article .article__time", "%B %d, %Y"),
    "stats_cn": (".detail-title-des p", "%Y/%m/%d %H:%M"),
    "destatis": ("main #content .h-no-margin-top", "%d %B %Y"),
    "ons": (".alert-bulletins__date", "%d %B %Y"),
    "abs_au": ("#release-date-section .field__item", "%d/%m/%Y"),
    "arxiv": ('meta[name="citation_date"]', "%Y/%m/%d"),
}


def _publication(soup, platform, meta):
    tag = soup.select_one('meta[property="article:published_time"]')
    stamp = tag.get("content") if tag else meta.get("datePublished")
    if isinstance(stamp, str):
        try:
            value = datetime.fromisoformat(stamp)
        except ValueError:
            pass
        else:
            if value.tzinfo is not None:
                return {"article_published_at": value.isoformat()}
    if platform not in _DATES:
        return {}
    selector, fmt = _DATES[platform]
    node = soup.select_one(selector)
    if not node:
        return {}
    text = node.get("datetime") or node.get("content") or _text(node)
    if platform == "destatis":
        text = text.rsplit(" of ", 1)[-1]
    try:
        value = datetime.strptime(text, fmt)
    except ValueError:
        return {}
    if platform == "stats_cn":
        return {"article_published_at": value.isoformat() + "+08:00"}
    return {"article_date": value.date().isoformat()}


def extract_press(soup, platform):
    site = PRESS[platform]
    schemas = list(_schema(soup))
    if any(str(s.get("isAccessibleForFree")).lower() == "false" for s in schemas):
        return {}
    if soup.select_one('.paywall, [data-paywall], .subscription-wall'):
        return {}
    meta = schemas[0] if schemas else {}
    bodies = soup.select(site.body)
    if not bodies:
        return {}
    published = _publication(soup, platform, meta)
    for node in soup.select(
        'script, style, template, noscript, [hidden], [aria-hidden="true"], '
        '.ad, .advertisement, .related, .caption, .shortcode-media, .article__time, '
        '.releaseTime, .chartImage, .abs-chart-footnotes'
    ):
        node.decompose()
    if platform == "arxiv":
        abstract = re.sub(r"^Abstract:\s*", "", _text(bodies[0]))
        if len(abstract) < 160:
            return {}
        result = {"article_kind": "abstract", "content": abstract}
    else:
        paragraphs = []
        for body in bodies:
            if not body.parent:
                continue
            if platform == "ons" and body.parent.get("id", "").startswith((
                "related-links", "cite-this", "glossary", "data-on-", "data-sources-"
            )):
                continue
            for node in body.select(site.parts):
                text = _text(node)
                if not text or text.startswith((
                    "For media inquiries,", "Implementation Note issued", "Source dataset:",
                    "Figure ", "Back to table of contents", "Download this chart",
                    "We will take appropriate actions in response to notice of copyright",
                    "To participate in our polls, sign up", "Source datasets:",
                )) or (platform == "destatis" and (" tel: " in text or text == "More information:")):
                    continue
                if platform == "techcrunch" and text.startswith((
                    "Sign up for TechCrunch", "Subscribe to TechCrunch",
                )):
                    continue
                paragraphs.append(text)
        if sum(len(p) >= 25 for p in paragraphs) < 3 or sum(map(len, paragraphs)) < 200:
            return {}
        result = {"article_kind": "article", "content": "\n\n".join(paragraphs)}
    title = soup.select_one('meta[property="og:title"]')
    headline = (title and title.get("content")) or _text(soup.title)
    if headline:
        result["article_title"] = " ".join(headline.split())[:400]
    result["article_credit"] = _credit(soup, platform, meta)[:160]
    result.update(published)
    return result
