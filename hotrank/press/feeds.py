"""Public regional news feeds, isolated from the website's agent tools.

Indexes are constants. A feed can identify an article only by an exact HTTPS
publisher and a known article path. Feed summaries never stand in for articles.
"""

import asyncio
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from lxml import etree

from hotrank.agent.safe_fetcher import (
    MAX_REDIRECTS, SafeFetchError, ValidatedURL, _request_once,
)
from hotrank.services.press_detail import _schema


@dataclass(frozen=True)
class Publisher:
    name: str
    hosts: tuple[str, ...]
    route: str
    paragraphs: str
    indexes: dict[str, str]


_WP = (
    ".entry-content > p, .wp-block-post-content > p, .post-content > p, "
    ".article-content > p, .article-body > p, .single-post-content > p, "
    ".single-article-content > p, .article__body > p, [itemprop=articleBody] > p"
)
_DAY = r"/20[0-9]{2}/[01]?[0-9]/[0-3]?[0-9]/[a-z0-9-]+/?"
_BBC = {
    "africa": "world/africa", "latin_america": "world/latin_america",
    "middle_east": "world/middle_east", "india": "world/asia/india", "asia": "world/asia",
    "europe": "world/europe", "business": "business", "technology": "technology",
    "science": "science_and_environment",
}
_GUARDIAN = {
    "africa": "world/africa", "americas": "world/americas",
    "south_asia": "world/south-and-central-asia", "middle_east": "world/middleeast",
    "europe": "world/europe-news", "development": "global-development",
    "business": "us/business", "technology": "us/technology",
}
PUBLISHERS = {
    "bbc": Publisher(
        "BBC News", ("www.bbc.com", "www.bbc.co.uk"),
        r"/news/articles/[a-z0-9]{10,16}/?",
        'article [data-component="text-block"] p, main [data-component="text-block"] p, '
        'main [class*="-RichTextContainer"] > p, article [class*="-RichTextContainer"] > p',
        {key: f"https://feeds.bbci.co.uk/news/{section}/rss.xml" for key, section in _BBC.items()},
    ),
    "guardian": Publisher(
        "The Guardian", ("www.theguardian.com",),
        r"/(?:world|business|technology|global-development|science|environment|media|society|"
        r"politics|us-news|australia-news|uk-news)/20[0-9]{2}/[a-z]{3}/[0-3][0-9]/[a-z0-9-]+/?",
        '.article-body-commercial-selector > p, [data-gu-name="body"] > p, '
        'article [itemprop="articleBody"] > p',
        {key: f"https://www.theguardian.com/{section}/rss" for key, section in _GUARDIAN.items()},
    ),
    "aljazeera": Publisher(
        "Al Jazeera", ("www.aljazeera.com",),
        r"/(?:news|economy|features|environment|climate-crisis|science-and-technology)" + _DAY,
        ".wysiwyg--all-content > p, article .wysiwyg > p",
        {"news": "https://www.aljazeera.com/xml/rss/all.xml"},
    ),
    "unnews": Publisher(
        "UN News", ("news.un.org",), r"/en/story/20[0-9]{2}/[01][0-9]/[0-9]{6,9}/?",
        "article .field--name-body p, article .field--name-field-text-column p, "
        "article .field--name-field-text p, article .field--name-field-paragraphs p",
        {"world": "https://news.un.org/feed/subscribe/en/news/all/rss.xml"},
    ),
    "indianexpress": Publisher(
        "The Indian Express", ("indianexpress.com",),
        r"/article/(?:business|technology)/(?:[a-z0-9-]+/){0,2}[a-z0-9-]+-[0-9]{6,9}/?",
        '#pcl-full-content > p, .story_details > p, .full-details > p, '
        '#pcl-full-content .translation-content-en [id^="translation-content-body-"] > p',
        {key: f"https://indianexpress.com/section/{key}/feed/" for key in ("business", "technology")},
    ),
    "dawn": Publisher(
        "Dawn", ("www.dawn.com",), r"/news/[0-9]{6,9}(?:/[a-z0-9-]+)?/?",
        ".story__content > p, .story__content [itemprop=articleBody] > p",
        {"business": "https://www.dawn.com/feeds/business"},
    ),
    "techcabal": Publisher(
        "TechCabal", ("techcabal.com",), _DAY, _WP,
        {"technology": "https://techcabal.com/feed/"},
    ),
    "disruptafrica": Publisher(
        "Disrupt Africa", ("disruptafrica.com",), _DAY, _WP,
        {"technology": "https://disruptafrica.com/feed/"},
    ),
    "restofworld": Publisher(
        "Rest of World", ("restofworld.org",), r"/20[0-9]{2}/[a-z0-9-]+/?", _WP,
        {"technology": "https://restofworld.org/feed/latest/"},
    ),
    "techeu": Publisher(
        "Tech.eu", ("tech.eu",), _DAY,
        _WP + ", .article-content > blockquote, .post-content > blockquote, .entry-content > blockquote",
        {"technology": "https://tech.eu/feed/"},
    ),
    "tecnoblog": Publisher(
        "Tecnoblog", ("tecnoblog.net",), r"/(?:noticias|especiais)/[a-z0-9-]+/?",
        "article.article-content > .entry > p",
        {"technology": "https://tecnoblog.net/feed/"},
    ),
    "agenciabrasil": Publisher(
        "Agência Brasil", ("agenciabrasil.ebc.com.br",),
        r"/[a-z-]+/noticia/20[0-9]{2}-[01][0-9]/[a-z0-9-]+/?",
        ".field--name-body p, .field-name-body p, .conteudo-noticia p, .materia__conteudo p",
        {"news": "https://agenciabrasil.ebc.com.br/rss/ultimasnoticias/feed.xml"},
    ),
    "mercopress": Publisher(
        "MercoPress", ("en.mercopress.com",), _DAY,
        "section.content-page > .cnt > p",
        {"americas": "https://en.mercopress.com/rss/"},
    ),
}
CHANNELS = {
    f"{source}_{name}": (source, url)
    for source, site in PUBLISHERS.items() for name, url in site.indexes.items()
}


def article_target(source, link):
    """Build a clean target from a trusted host and a restricted article ID/slug."""
    site = PUBLISHERS[source]
    try:
        parsed = urlsplit(link)
        if (parsed.scheme != "https" or parsed.netloc not in site.hosts
                or not re.fullmatch(site.route, parsed.path)):
            raise SafeFetchError("Unrecognized publisher or article route.")
    except (ValueError, TypeError) as error:
        raise SafeFetchError("Invalid article URL.") from error
    # All registered routes identify the article by path. Discard tracking parameters.
    return ValidatedURL(f"https://{parsed.netloc}{parsed.path}", parsed.netloc, 443)


def _instant(value):
    if not value or not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
    return when.isoformat() if when.tzinfo else None


def _non_news(row):
    """Exclude contributions, reader solicitations, digests and paid placements."""
    title = row["hot_label"].casefold()
    credit = row.get("article_credit", "").casefold()
    if re.search(r"\b(?:sponsored (?:post|content)|advertorial|paid content|partner content)\b", credit):
        return True
    if re.search(r"\[(?:sponsored|advertorial|partner content)\]|^(?:tell us:|share your story:)", title):
        return True
    if row["source"] == "guardian":
        # The Guardian appends a pipe and the writer's name to opinion pieces.
        slug = urlsplit(row["hot_url"]).path.rsplit("/", 1)[-1]
        return " | " in title or "-briefing-" in slug or "community team" in credit
    return False


def discover(channel, raw):
    source, _ = CHANNELS[channel]
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    root = etree.fromstring(raw, parser)
    if root.getroottree().docinfo.doctype:
        raise ValueError("Unexpected feed DTD")
    for item in root.iter("item", "{http://www.w3.org/2005/Atom}entry"):
        title = item.findtext("{*}title")
        link = item.find("{*}link")
        if link is None or not title or not title.strip():
            continue
        href = link.get("href") or link.text
        if not href:
            continue
        try:
            target = article_target(source, href.strip())
        except SafeFetchError:
            continue
        row = {
            "source": source, "feed_channel": channel, "hot_url": target.url,
            "hot_label": " ".join(title.split()),
        }
        stamp = _instant(item.findtext("{*}pubDate") or item.findtext("{*}published")
                         or item.findtext("{http://purl.org/dc/elements/1.1/}date"))
        if stamp:
            row["feed_published_at"] = stamp
        yield row


def extract(source, raw):
    site = PUBLISHERS[source]
    soup = BeautifulSoup(raw.decode("utf-8", errors="replace"), "lxml")
    if soup.title and re.fullmatch(
        r"maintenance|(?:service |temporarily )?unavailable|(?:403 )?(?:access denied|forbidden)|"
        r"just a moment[.…]*|client challenge|captcha|verify (?:that )?you are human|"
        r"(?:sign in|log in|login|institutional login|authentication required)(?:\s+[|–-]\s+.{1,90})?",
        soup.title.get_text(" ", strip=True), re.I,
    ):
        return {}
    schemas = list(_schema(soup))
    if (any(str(entry.get("isAccessibleForFree")).rsplit("/", 1)[-1].lower() == "false" for entry in schemas)
            or soup.select_one(".paywall, [data-paywall], .subscription-wall, .piano-paywall")):
        return {}
    if source == "indianexpress":
        access = str(schemas[0].get("isAccessibleForFree", "")).strip().lower() if schemas else ""
        if access not in ("true", "https://schema.org/true", "http://schema.org/true"):
            return {}
        if soup.select_one('.ie-premium-content-block, .container-wall-exclusive, [data-premium=true], '
                           '#paywall, .subscriber-only, .premium-content, '
                           '[itemprop="isAccessibleForFree"][content="false" i]'):
            return {}
        container = soup.select_one("#pcl-full-content, .story_details, .full-details")
        if container and re.search(r"\b(?:subscribe|sign in|log in|register) (?:now )?to (?:read|continue|unlock)"
                                   r"|\b(?:subscribers only|subscriber-only story)\b",
                                   container.get_text(" ", strip=True), re.I):
            return {}
    for tag in soup.select(
        'aside, nav, footer, figure, figcaption, script, style, noscript, template, [hidden], [aria-hidden="true"], '
        '.ad, .ads, .advertisement, .ad-slot, .ad-wrapper, .ad-container, .ad-unit, .adsbygoogle, '
        '.ie-mobile-ad-carousel-wrapper, [id^="taboola-"], [id^="gpt_ad_"], [id^="div-gpt-ad-"], '
        '[data-ad-slot], [data-ad-unit], a[rel~="sponsored"], .sponsored-content, .sponsored-links, '
        '#onetrust-banner-sdk, #onetrust-consent-sdk, .cookie-banner, .cookie-notice, .cookie-consent, '
        '.related, .related-articles, .related-stories, .recommended-articles, .article-recommendations, '
        '.newsletter, .newsletter-signup, .subscription-popup, .wp-block-embed, .wp-block-pullquote'
    ):
        if tag.parent is not None:
            tag.decompose()
    paragraphs = []
    for tag in soup.select(site.paragraphs):
        text = " ".join(tag.get_text().split())
        if not text or text.lower().startswith((
            "sign up for ", "sign up to ", "sign up here ", "subscribe to ", "follow us ", "read more:",
            "also read:", "get our newsletter", "skip past newsletter promotion",
            "are you interested in this type of content?", "want to stay in the know?",
            "leia também:", "saiba mais:",
        )) or re.fullmatch(r"(?:advertisement|advertising|sponsored links|story continues below advertisement)"
                           r"\s*[:：]?", text, re.I) or re.match(r"(?i)^find more .{1,100} coverage here,? and follow ", text):
            continue
        paragraphs.append(text)
    if paragraphs and paragraphs[-1].endswith(":"):
        # A quotation or list outside the supported body layout did not survive.
        paragraphs.pop()
    if len(paragraphs) < 4 or sum(len(p) >= 45 for p in paragraphs) < 3 or sum(map(len, paragraphs)) < 500:
        return {}
    meta = schemas[0] if schemas else {}
    authors = meta.get("author") or []
    if not isinstance(authors, list):
        authors = [authors]
    names = [a.get("name") if isinstance(a, dict) else a for a in authors]
    byline = ", ".join(n.strip() for n in names if isinstance(n, str) and n.strip())
    author_tag = soup.select_one('meta[name="author"]')
    result = {
        "content": "\n\n".join(paragraphs), "article_kind": "article",
        "article_credit": (byline or (author_tag and author_tag.get("content")) or site.name)[:160],
    }
    published = soup.select_one('meta[property="article:published_time"]')
    value = (published and published.get("content")) or meta.get("datePublished")
    if stamp := _instant(value):
        result["article_published_at"] = stamp
    elif isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            result["article_date"] = date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    return result


async def _index(channel):
    _, url = CHANNELS[channel]
    target = ValidatedURL(url, urlsplit(url).hostname, 443)
    status, _, _, raw = await _request_once(target, feed=True)
    if status != 200:
        raise SafeFetchError("Feed must respond directly.")
    return list(discover(channel, raw))


async def _detail(row):
    source = row["source"]
    target = article_target(source, row["hot_url"])
    for _ in range(MAX_REDIRECTS + 1):
        status, _, redirect, raw = await _request_once(target)
        if status == 200:
            fields = extract(source, raw)
            if fields:
                row.update(fields, hot_url=target.url)
            return
        if not 300 <= status < 400 or not redirect:
            raise SafeFetchError("Unexpected article status.")
        target = article_target(source, urljoin(target.url, redirect))
    raise SafeFetchError("Too many article redirects.")


async def collect_feeds(since, limit, cutoff, date_issue, channels=None):
    """Collect at most limit unique candidates per channel, fairly across publishers."""
    channels = list(dict.fromkeys(channels or CHANNELS))
    if not 1 <= limit <= 25 or not set(channels).issubset(CHANNELS):
        raise ValueError("Unexpected feed or candidate limit")
    stats = {key: Counter() for key in channels}
    global_limit = asyncio.Semaphore(8)
    site_limits = defaultdict(lambda: asyncio.Semaphore(2))

    async def get_index(key):
        async with site_limits[CHANNELS[key][0]], global_limit:
            try:
                candidates = await asyncio.wait_for(_index(key), timeout=15)
                stats[key]["discovered"] = len(candidates)
                return candidates
            except Exception as error:
                stats[key][f"index_{type(error).__name__}"] += 1
                return []

    async def get_detail(row):
        counter = stats[row["feed_channel"]]
        async with site_limits[row["source"]], global_limit:
            counter["attempted"] += 1
            try:
                await asyncio.wait_for(_detail(row), timeout=20)
            except Exception as error:
                counter[f"detail_{type(error).__name__}"] += 1
                return
            if not row.get("content"):
                counter["missing_text"] += 1
            elif _non_news(row):
                counter["non_news"] += 1
            elif issue := date_issue(row, since, cutoff):
                counter[issue] += 1
            else:
                return row

    indexes = await asyncio.gather(*(get_index(key) for key in channels))
    queue, seen = [], set()
    for key, entries in zip(channels, indexes):
        count = 0
        for row in entries:
            if _non_news(row):
                stats[key]["non_news"] += 1
                continue
            if row["hot_url"] in seen:
                stats[key]["duplicate"] += 1
                continue
            if row.get("feed_published_at") and (issue := date_issue(row, since, cutoff)):
                stats[key][f"feed_{issue}"] += 1
                continue
            seen.add(row["hot_url"])
            queue.append(row)
            count += 1
            if count >= limit:
                break
    accepted = {}
    for row in await asyncio.gather(*(get_detail(row) for row in queue)):
        if row:
            counter = stats[row["feed_channel"]]
            if row["hot_url"] in accepted:
                counter["duplicate"] += 1
            else:
                accepted[row["hot_url"]] = row
                counter["article"] += 1
    return list(accepted.values()), {key: dict(value) for key, value in stats.items()}
