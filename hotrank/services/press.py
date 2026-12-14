"""Read publisher indexes and emit details as JSON lines, without changing a database."""

import argparse
import asyncio
import json
import logging
import re
from datetime import date
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from lxml import etree

from hotrank.agent.safe_fetcher import (
    SafeFetchError, fetch_press_index, validate_source_url,
)
from hotrank.detail_sources import ARTICLE_SITES
from hotrank.press_sources import PRESS
from hotrank.services.article_detail import ARTICLE_PARSERS


def _links(markup, rss):
    if rss:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
        root = etree.fromstring(markup.encode(), parser)
        for item in root.iter("item"):
            yield item.findtext("link"), item.findtext("title"), item.findtext("pubDate")
    else:
        for a in BeautifulSoup(markup, "html.parser").select("a[href]"):
            yield a["href"], a.get_text(" ", strip=True), None


def discover(platform, markup):
    """Drop navigation, off-site links, repeated cards and unsupported page types."""
    source = PRESS[platform]
    base = f"https://{source.host}{source.index}"
    seen = set()
    for link, title, stamp in _links(markup, source.rss):
        if not link or not link.strip() or link.startswith("#"):
            continue
        try:
            url = urljoin(base, link.strip())
            route = urlsplit(url)
            if route.hostname != source.host or not ARTICLE_SITES[platform].accepts_path(route.path):
                continue
            url = validate_source_url(url, platform).url
        except (ValueError, SafeFetchError):
            continue
        key = route.path.rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        item = {"source": platform, "hot_url": url, "hot_label": " ".join((title or "").split())}
        if stamp:
            try:
                when = parsedate_to_datetime(stamp)
                if when.tzinfo is not None:
                    item["feed_published_at"] = when.isoformat()
            except (TypeError, ValueError, OverflowError):
                pass
        yield item


async def _candidates(platform, limit):
    page = await fetch_press_index(platform)
    if platform != "ons":
        for row in discover(platform, page):
            yield row
        return
    # The calendar links via short release pages. Resolve only official relative links.
    seen = set()
    for link, _, _ in _links(page, False):
        if not re.fullmatch(r"/releases/[a-z0-9]+", link) or link in seen:
            continue
        if len(seen) >= limit * 3:
            break
        seen.add(link)
        try:
            release = await fetch_press_index(platform, link)
        except SafeFetchError:
            continue
        for row in discover(platform, release):
            yield row


async def collect(platform, limit=5, *, since: date | None = None):
    """Bound work per publisher. Do not substitute feed summaries for missing articles."""
    if not 1 <= limit <= 25:
        raise ValueError("Expected 1–25 candidates per source")
    seen = set()
    async for row in _candidates(platform, limit):
        if row["hot_url"] in seen:
            continue
        seen.add(row["hot_url"])
        try:
            await ARTICLE_PARSERS[platform](row)
        except SafeFetchError:
            logging.warning("%s: rejected or unavailable detail", platform)
        if row.get("content"):
            if row.get("article_title"):
                row["hot_label"] = row["article_title"]
            published = (
                row.get("article_published_at") or row.get("article_date")
                or row.get("feed_published_at")
            )
            if since is None or (published and date.fromisoformat(published[:10]) >= since):
                yield row
        if len(seen) >= limit:
            break


async def main(sources, limit, since):
    for platform in sources:
        try:
            async for row in collect(platform, limit, since=since):
                print(json.dumps(row, ensure_ascii=False))
        except (SafeFetchError, etree.XMLSyntaxError) as error:
            logging.warning("%s: cannot read publisher index (%s)", platform, type(error).__name__)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source", action="append", choices=sorted(PRESS))
    cli.add_argument("--limit", type=int, default=5, choices=range(1, 26))
    cli.add_argument(
        "--since", type=date.fromisoformat, metavar="YYYY-MM-DD",
        help="Include dated items on or after this source date. Unknown dates are skipped.",
    )
    args = cli.parse_args()
    asyncio.run(main(args.source or list(PRESS), args.limit, args.since))
