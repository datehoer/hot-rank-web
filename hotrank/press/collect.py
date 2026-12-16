"""Collect dated articles from publisher indexes and the public HotDay board."""

import argparse
import asyncio
import json
import os
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
from uuid import UUID

if __name__ == "__main__":
    # A standalone collection run needs no analytics or application configuration.
    os.environ["UMAMI_ANALYTICS_ENABLED"] = "false"

from hotrank.agent.safe_fetcher import (
    SafeFetchError, ValidatedURL, _request_once, validate_source_url,
)
from hotrank.detail_sources import ARTICLE_SITES
from hotrank.press import internal
from hotrank.press.feeds import CHANNELS, collect_feeds
from hotrank.press_sources import PRESS
from hotrank.services.article_detail import ARTICLE_PARSERS
from hotrank.services.press import _candidates

LOS_ANGELES = ZoneInfo("America/Los_Angeles")
BOARD = ValidatedURL("https://hotrank-api.hotday.uk/rank/hot", "hotrank-api.hotday.uk", 443)
BOARD_HOSTS = {site.host: key for key, site in ARTICLE_SITES.items() if key not in PRESS}


async def read_boards():
    """Use the same pinned, size-limited transport as the fixed publisher indexes."""
    status, _, _, raw = await _request_once(BOARD)
    if status != 200:
        raise SafeFetchError("Expected the board without redirection.")
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("code") != 200 or not isinstance(payload.get("data"), list):
        raise ValueError("Unexpected public board response")
    rows = {key: [] for key in BOARD_HOSTS.values()}
    for card in payload["data"]:
        if not isinstance(card, dict) or not isinstance(card.get("data"), list):
            continue
        for rank, entry in enumerate(card["data"], 1):
            if not isinstance(entry, dict):
                continue
            url, title = entry.get("hot_url"), entry.get("hot_label")
            if not isinstance(url, str) or not isinstance(title, str) or not title.strip():
                continue
            try:
                route = urlsplit(url)
                key = BOARD_HOSTS.get(route.hostname)
                if not key or not ARTICLE_SITES[key].accepts_path(route.path):
                    continue
                url = validate_source_url(url, key).url
            except (SafeFetchError, ValueError):
                continue
            # Never trust a board's source, timestamp, body or byline as article metadata.
            rows[key].append({
                "source": key, "hot_url": url, "hot_label": " ".join(title.split()),
                "board_rank": rank,
            })
    return rows


def date_issue(row, since, cutoff):
    """Keep date-only values in the publisher's calendar. Compare instants in LA."""
    try:
        day = date.fromisoformat(row["article_date"]) if row.get("article_date") else None
        if day and day > cutoff.astimezone(LOS_ANGELES).date():
            return "future"
        stamp = row.get("article_published_at") or row.get("feed_published_at")
        if stamp:
            published = datetime.fromisoformat(stamp)
            if published.tzinfo is None:
                return "undated"
            if published >= cutoff:
                return "future"
            day = published.astimezone(LOS_ANGELES).date()
        if not day:
            return "undated"
    except (TypeError, ValueError, OverflowError):
        return "undated"
    return "old" if day < since else None


async def _source_rows(source, boards, limit):
    if source in PRESS:
        async for row in _candidates(source, limit):
            yield row
    else:
        for row in boards[source]:
            yield row


async def collect_source(source, boards, limit, since, cutoff, semaphore):
    """Serialize requests per publisher and isolate a slow or broken source."""
    items, seen = [], set()
    stats = Counter()
    async with semaphore:
        try:
            async with asyncio.timeout(120):
                async for row in _source_rows(source, boards, limit):
                    url = row["hot_url"]
                    if url in seen:
                        continue
                    seen.add(url)
                    stats["attempted"] += 1
                    try:
                        await ARTICLE_PARSERS[source](row)
                    except Exception as error:
                        stats[f"detail_{type(error).__name__}"] += 1
                    else:
                        row["hot_label"] = row.get("article_title") or row["hot_label"]
                        if not row.get("content") or not row["hot_label"]:
                            stats["missing_text_or_title"] += 1
                        elif issue := date_issue(row, since, cutoff):
                            stats[issue] += 1
                        else:
                            row["article_credit"] = row.get("article_credit") or ARTICLE_SITES[source].host
                            row.setdefault("article_kind", "article")
                            stats[row["article_kind"]] += 1
                            items.append(row)
                    if len(seen) >= limit:
                        break
        except TimeoutError:
            stats["source_timeout"] += 1
        except Exception as error:
            stats[f"index_{type(error).__name__}"] += 1
    if not stats:
        stats["no_candidates"] += 1
    return items, dict(stats)


async def collect(since, limit, cutoff, *, boards_only=False):
    """Return results in source/index order, independent of network completion order."""
    if not 1 <= limit <= 25:
        raise ValueError("Expected 1–25 candidate URLs per source")
    sources = [] if boards_only else list(PRESS)
    report = {}
    boards = {}
    try:
        boards = await asyncio.wait_for(read_boards(), timeout=15)
    except Exception as error:
        report["hotday"] = {f"index_{type(error).__name__}": 1}
    else:
        sources.extend(boards)
    semaphore = asyncio.Semaphore(8)
    results = await asyncio.gather(*(
        collect_source(key, boards, limit, since, cutoff, semaphore) for key in sources
    ))
    rows = []
    for source, (items, stats) in zip(sources, results):
        rows.extend(items)
        report[source] = stats
    return rows, report


async def collect_requested(args, cutoff):
    rows, report = [], {}
    if not args.feeds_only and not args.feed:
        rows, report = await collect(args.since, args.limit, cutoff, boards_only=args.boards_only)
    if not args.boards_only:
        extra, stats = await collect_feeds(args.since, args.limit, cutoff, date_issue, args.feed)
        rows.extend(extra)
        report.update(stats)
    return rows, report


def _write_atomic(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False)
    pending = Path(temp.name)
    try:
        with temp:
            temp.writelines(lines)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def save_snapshot(path, rows, since, cutoff):
    """Replace successful URLs only. A failed run never truncates an earlier snapshot."""
    if not rows:
        return 0
    merged = {}
    if path.exists():
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    old = json.loads(line)
                    if not date_issue(old, since, cutoff):
                        merged[old["hot_url"], old.get("event_key")] = old
    merged.update(((row["hot_url"], row.get("event_key")), row) for row in rows)
    _write_atomic(path, (json.dumps(row, ensure_ascii=False) + "\n" for row in merged.values()))
    return len(merged)


def main():
    cutoff = datetime.now(LOS_ANGELES)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--since", type=date.fromisoformat, default=cutoff.date() - timedelta(days=7))
    parser.add_argument("--limit", type=int, default=12, choices=range(1, 26), help="Candidates per source or feed")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--boards-only", action="store_true", help="Use only public HotDay boards")
    mode.add_argument("--feeds-only", action="store_true", help="Use only international news feeds")
    mode.add_argument("--feed", action="append", help="Use only these feeds (repeatable)")
    mode.add_argument("--source", action="append", help="Internal API source key (repeatable)")
    mode.add_argument("--snapshot-id", type=UUID, help="Export a frozen API snapshot without a new job")
    parser.add_argument("--include-datasets", action="store_true",
                        help="Include dated supplementary data from hotToday, never as standalone news")
    parser.add_argument("--mode", choices=("if_stale", "cached", "force"))
    parser.add_argument("--scope", choices=("window", "collection"))
    parser.add_argument("--max-age-seconds", type=int, default=900)
    args = parser.parse_args()
    if args.since > cutoff.date():
        parser.error("--since cannot be in the future")
    if not 0 <= args.max_age_seconds <= 2592000:
        parser.error("--max-age-seconds must be between 0 and 2592000")
    if internal.configured():
        if args.snapshot_id and (args.mode or args.scope or args.max_age_seconds != 900):
            parser.error("--snapshot-id cannot start or change a collection")
        try:
            report = asyncio.run(internal.collect(args))
        except internal.ServiceError as exc:
            parser.exit(1, f"{exc}\n")
        if report["written"] or not args.output.exists():
            _write_atomic(args.output.with_suffix(".report.json"), [json.dumps(report, indent=2) + "\n"])
        print(json.dumps(report))
        return 0 if report["written"] else 1
    if args.source or args.snapshot_id or args.mode or args.scope or args.include_datasets or args.max_age_seconds != 900:
        parser.error("These options require HOTDAY_API_URL and HOTDAY_WRITE_TOKEN")
    if args.feed and set(args.feed) - CHANNELS.keys():
        parser.error("Unknown feed channel")
    rows, sources = asyncio.run(collect_requested(args, cutoff))
    saved = save_snapshot(args.output, rows, args.since, cutoff)
    report = {
        "since": args.since.isoformat(), "cutoff": cutoff.isoformat(), "sources": sources,
        "collected": len(rows), "written": saved, "retained": saved - len(rows),
    }
    _write_atomic(args.output.with_suffix(".report.json"), [json.dumps(report, indent=2) + "\n"])
    print(json.dumps(report))
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
