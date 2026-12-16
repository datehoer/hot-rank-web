"""Authenticated HotDay collection jobs and immutable snapshots, independent of the model gateway."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, time
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo

import aiohttp


LOCAL = ZoneInfo("America/Los_Angeles")


class ServiceError(RuntimeError):
    """Safe to report without disclosing credentials or response bodies."""


def configured():
    return bool(os.getenv("HOTDAY_API_URL") or os.getenv("HOTDAY_WRITE_TOKEN"))


def _origin():
    origin = os.getenv("HOTDAY_API_URL", "").strip().rstrip("/")
    try:
        parts = urlsplit(origin)
        loopback = parts.scheme == "http" and parts.hostname in {"127.0.0.1", "localhost", "::1"}
        if (not parts.hostname or parts.username is not None or parts.password is not None
                or parts.query or parts.fragment or parts.path or "\\" in origin
                or any(ord(c) <= 32 or ord(c) == 127 for c in origin)
                or (parts.scheme != "https" and not loopback) or parts.port == 0):
            raise ValueError
    except ValueError:
        raise ServiceError("HOTDAY_API_URL must be an HTTPS origin or a loopback HTTP origin") from None
    return origin + "/internal/v1"


@asynccontextmanager
async def _session():
    token = os.getenv("HOTDAY_WRITE_TOKEN", "").strip()
    if not token or not token.isascii() or not token.isprintable():
        raise ServiceError("A valid HOTDAY_WRITE_TOKEN is required")
    base = _origin()
    try:
        async with aiohttp.ClientSession(
            headers={"Authorization": "Bearer " + token},
            timeout=aiohttp.ClientTimeout(total=120, connect=8),
            trust_env=False, cookie_jar=aiohttp.DummyCookieJar(),
        ) as session:
            yield Client(session, base)
    except (aiohttp.ClientError, TimeoutError, UnicodeError, ValueError, KeyError, TypeError):
        # Never include an HTTP response, an application URL or a repr of the client in logs.
        raise ServiceError("HotDay API unavailable or invalid response") from None


class Client:
    def __init__(self, session, base):
        self.session = session
        self.base = base

    async def request(self, path, payload=None):
        verb = "GET" if payload is None else "POST"
        async with self.session.request(verb, self.base + path, json=payload, allow_redirects=False) as response:
            if not 200 <= response.status < 300:
                raise ServiceError(f"HotDay API returned HTTP {response.status}")
            data = await response.json()
            if not isinstance(data, dict):
                raise ServiceError("Expected a HotDay object")
            return data

    async def job(self, path, payload, timeout):
        async with asyncio.timeout(timeout):
            item = await self.request(path, payload)
            job = UUID(item["collection_id"])
            while item["status"] in ("queued", "running"):
                await asyncio.sleep(1)
                item = await self.request(f"/collections/{job}")
                if UUID(item["collection_id"]) != job:
                    raise ServiceError("Unexpected collection identifier")
            if item["status"] not in ("succeeded", "partial_success", "failed"):
                raise ServiceError("Unknown collection status")
            return item

    async def selection(self, args):
        if not (args.source or args.feed):
            group = "board_details" if args.boards_only else "feeds" if args.feeds_only else "press_global"
            return {"source_group": group}
        catalog = (await self.request("/sources"))["items"]
        active = {s["source"]: s for s in catalog if s["enabled"] and "press" in s["consumers"]}
        if args.feed:
            channels = {c: key for key, site in active.items() for c in site.get("channels", [])}
            if set(args.feed) - channels.keys():
                raise ServiceError("Unknown or disabled HotDay feed channel")
            return {"sources": list(dict.fromkeys(channels[c] for c in args.feed))}
        if set(args.source) - active.keys():
            raise ServiceError("Unknown or disabled HotDay press source")
        return {"sources": list(dict.fromkeys(args.source))}

    async def snapshot(self, args):
        if args.snapshot_id:
            snap = await self.request(f"/snapshots/{args.snapshot_id}")
            if UUID(snap["id"]) != args.snapshot_id:
                raise ServiceError("Unexpected snapshot identifier")
            return snap
        selection = await self.selection(args)
        job = await self.job("/collections", {
            **selection, "limit": args.limit, "mode": args.mode or "if_stale", "priority": "high",
            "include_details": True, "max_age_seconds": args.max_age_seconds,
        }, timeout=1800)
        start = datetime.combine(args.since, time.min, tzinfo=LOCAL)
        # Freeze after the workers finish, so newly fetched versions belong to this run.
        payload = {
            "name": "HotDay " + args.since.isoformat(), "since": start.isoformat(),
            "cutoff": datetime.now(LOCAL).isoformat(), "scope": args.scope or "window",
            "collection_id": job["collection_id"],
        }
        if args.feed:
            payload["channels"] = list(dict.fromkeys(args.feed))
        if getattr(args, "include_datasets", False):
            payload["include_datasets"] = True
        snap = await self.request("/snapshots", payload)
        if snap.get("job_id") and UUID(snap["job_id"]) != UUID(job["collection_id"]):
            raise ServiceError("Snapshot belongs to another collection")
        snap.update(job_id=job["collection_id"], collection_status=job["status"])
        return snap

    async def export(self, snap, output, *, include_datasets=False):
        """Store the exact server export. A partial transfer cannot replace an earlier copy."""
        identifier = UUID(snap["id"])
        report = dict(snap["report"], snapshot_id=str(identifier), collection_id=snap.get("job_id"))
        if "collection_status" in snap:
            report["collection_status"] = snap["collection_status"]
        cutoff = datetime.fromisoformat(report["cutoff"])
        if cutoff.utcoffset() is None or not isinstance(report.get("sources"), dict):
            raise ServiceError("Invalid snapshot report")
        report["cutoff"] = cutoff.astimezone(LOCAL).isoformat()
        if include_datasets:
            report["include_datasets"] = True
        if not report["written"]:
            return report
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        temp = NamedTemporaryFile("w+b", dir=output.parent, delete=False)
        pending = Path(temp.name)
        try:
            with temp:
                url = self.base + f"/snapshots/{identifier}/export?format=jsonl"
                async with self.session.get(url, allow_redirects=False) as response:
                    if response.status != 200:
                        raise ServiceError(f"HotDay export returned HTTP {response.status}")
                    async for chunk in response.content.iter_chunked(64 * 1024):
                        temp.write(chunk)
                temp.seek(0)
                count = 0
                for line in temp:
                    row = json.loads(line)
                    if (not isinstance(row, dict) or row.get("source") not in report["sources"]
                            or not (row.get("article_kind") in ("article", "abstract")
                                    or (include_datasets and row.get("article_kind") == "dataset"))
                            or not all(isinstance(row.get(k), str) and row[k].strip()
                                       for k in ("hot_url", "hot_label", "content"))):
                        raise ServiceError("Unexpected item in HotDay press snapshot")
                    count += 1
                if count != report["written"]:
                    raise ServiceError("Incomplete HotDay snapshot export")
            pending.replace(output)
        finally:
            pending.unlink(missing_ok=True)
        return report


async def collect(args):
    async with _session() as client:
        snap = await client.snapshot(args)
        return await client.export(snap, args.output, include_datasets=getattr(args, "include_datasets", False))


async def resolve(source, url):
    """A detail lookup may only return text for the one requested source and URL."""
    parts = urlsplit(url)
    # A few registered publishers identify distinct records using a query parameter.
    keys = {"qwen": {"id"}, "rbi": {"id", "prid"}}.get(source, set())
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if k.lower() in keys])
    clean = parts._replace(query=query, fragment="").geturl()
    async with _session() as client:
        job = await client.job("/articles/resolve", {
            "source": source, "url": clean, "max_age_seconds": 86400, "priority": "high"
        }, timeout=60)
        if job["status"] != "succeeded":
            raise ServiceError("HotDay could not resolve the requested article")
        identifier = UUID(job["collection_id"])
        result = await client.request(f"/collections/{identifier}/results")
        if UUID(result["collection_id"]) != identifier:
            raise ServiceError("Unexpected article result")
        for run in result["runs"]:
            if run["source"] != source or run["state"] != "ok":
                continue
            for row in run["result"]["items"]:
                if (row.get("source") == source and clean in (row.get("hot_url"), row.get("discovery_url"))
                        and row.get("article_kind") in ("article", "abstract")
                        and isinstance(row.get("content"), str) and row["content"].strip()):
                    return {k: row[k] for k in ("content", "article_title", "article_date", "article_credit",
                                                 "article_published_at", "article_kind", "original_url",
                                                 "original_publisher") if isinstance(row.get(k), str)}
        return {}
