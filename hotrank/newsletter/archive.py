"""Import final, reader-approved press packages and expose only their public fields."""

import re
from datetime import date
from io import BytesIO
from math import ceil
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Path, Query, Request
from fastapi.responses import HTMLResponse, Response
from PIL import Image
from psycopg2.extras import Json
from pypdf import PdfReader

from .db import serial

router = APIRouter()
Slot = Literal["morning", "evening"]
IssueId = Annotated[int, Path(gt=0, le=2**63 - 1)]


def _text(value, limit):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", value)
    ):
        raise ValueError("invalid_text")
    return value.strip()


def _source(raw):
    if not isinstance(raw, dict):
        raise ValueError("invalid_source")  # noqa: TRY004 - uniform validation errors
    url = _text(raw.get("url"), 4096)
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or parsed.port == 0
            or re.search(r'[\s\\<>"]', url)
        ):
            raise ValueError
    except ValueError:
        raise ValueError("invalid_source_url") from None
    return {"url": url, "name": _text(raw.get("name"), 200)}


def _item(raw):
    if not isinstance(raw, dict):
        raise ValueError("invalid_article")  # noqa: TRY004 - uniform validation errors
    sources = raw.get("sources")
    if not isinstance(sources, list) or not 1 <= len(sources) <= 50:
        raise ValueError("missing_sources")
    # Do not export full editorial records, trial metadata, costs, or recipient lists.
    return {
        "title": _text(raw.get("title"), 300),
        "section": _text(raw.get("section"), 80),
        "sentence": _text(raw.get("sentence"), 5000),
        "sources": [_source(s) for s in sources],
    }


def check_pdf(pdf):
    if not isinstance(pdf, bytes) or not pdf.startswith(b"%PDF-") or len(pdf) > 50_000_000:
        raise ValueError("invalid_pdf")
    try:
        reader = PdfReader(BytesIO(pdf), strict=True)
        if reader.is_encrypted or not reader.pages or reader.attachments:
            raise ValueError
    except Exception:  # noqa: BLE001 - normalize all decoder errors, including malformed streams
        raise ValueError("invalid_pdf") from None


def _validate(manifest, number):
    if manifest.get("validated") is not True:
        raise ValueError("not_validated")
    if not re.fullmatch(r"[0-9]{1,12}", number):
        raise ValueError("invalid_number")
    slot, version = manifest.get("slot"), manifest.get("version")
    if slot not in ("morning", "evening") or type(version) is not int or not 1 <= version <= 2**31 - 1:
        raise ValueError("invalid_edition")
    try:
        day = date.fromisoformat(manifest.get("date"))
    except (TypeError, ValueError):
        raise ValueError("invalid_date") from None
    raw = manifest.get("items")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 200:
        raise ValueError("missing_articles")
    items = [_item(item) for item in raw]
    minutes = ceil(sum(len(i["title"]) + len(i["sentence"]) for i in items) / 300)
    pdf, cover = manifest.get("pdf"), manifest.get("cover")
    check_pdf(pdf)
    if cover is not None:
        try:
            if not isinstance(cover, bytes) or len(cover) > 10_000_000:
                raise ValueError
            with Image.open(BytesIO(cover), formats=["JPEG"]) as image:
                if image.width * image.height > 32_000_000:
                    raise ValueError
                image.load()
        except Exception:  # noqa: BLE001 - normalize all decoder errors, including malformed streams
            raise ValueError("invalid_cover") from None
    return day, slot, version, items, minutes, pdf, cover


def publish(store, manifest, *, public=True) -> int:
    """An issue's number and Beijing slot stay paired across revisions and retries."""
    number = manifest.get("number") if isinstance(manifest, dict) else None
    if not isinstance(number, str) or not re.fullmatch(r"[0-9]{1,12}", number):
        number = "?"
    try:
        if not isinstance(manifest, dict):
            raise ValueError("invalid_manifest")  # noqa: TRY004 - uniform validation errors
        day, slot, version, items, minutes, pdf, cover = _validate(manifest, number)
        with store.tx() as cur:
            serial(cur)
            now = store.now()
            cur.execute(
                """SELECT * FROM issues WHERE number=%s OR (date=%s AND slot=%s)
                           FOR UPDATE""",
                (number, day, slot),
            )
            row = cur.fetchone()
            state = "published" if public else "private"
            published = now if public else None
            if row:
                if (row["number"], row["date"], row["slot"]) != (number, day, slot):
                    raise ValueError("identity_conflict")
                if version < row["version"]:
                    raise ValueError("stale_version")
                if row["state"] != "private" and not public:
                    raise ValueError("withdraw_before_replacing")
                if version == row["version"]:
                    previous_cover = bytes(row["cover"]) if row["cover"] else None
                    if (row["items"], bytes(row["pdf"]), previous_cover) != (items, pdf, cover):
                        raise ValueError("version_conflict")
                    # Never resurrect a withdrawn edition by replaying the same event.
                    if row["state"] != "private" or not public:
                        return row["id"]
                cur.execute(
                    """UPDATE issues SET version=%s, items=%s, minutes=%s, pdf=%s, cover=%s,
                               state=%s, published_at=COALESCE(published_at,%s),
                               publication=COALESCE(publication,CASE WHEN %s THEN nextval('publish_seq') END)
                               WHERE id=%s""",
                    (version, Json(items), minutes, pdf, cover, state, published, public, row["id"]),
                )
                return row["id"]
            cur.execute(
                """INSERT INTO issues(number,date,slot,version,validated,state,published_at,
                           items,minutes,pdf,cover,publication)
                           VALUES (%s,%s,%s,%s,true,%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN nextval('publish_seq') END)
                           RETURNING id""",
                (number, day, slot, version, state, published, Json(items), minutes, pdf, cover, public),
            )
            return cur.fetchone()["id"]
    except ValueError as exc:
        # A rejection outlives rollback, without retaining the failed package.
        with store.tx() as cur:
            cur.execute(
                "INSERT INTO rejections(number,reason,created_at) VALUES (%s,%s,%s)",
                (number, str(exc), store.now()),
            )
        raise


def withdraw(store, issue_id):
    from . import queue

    with store.tx() as cur:
        serial(cur)
        cur.execute("UPDATE issues SET state='withdrawn' WHERE id=%s AND state='published'", (issue_id,))
        if cur.rowcount:
            queue.withdraw(cur, store, issue_id)


_COLUMNS = "id, number, date, slot, version, published_at, items, minutes, cover IS NOT NULL AS has_cover"
_PUBLIC = "state='published' AND validated"
_ORDER = "date DESC, slot ASC"  # evening before morning


def _public(row):
    items = row["items"]
    prefix = f"/api/press/issues/{row['id']}"
    return {
        "id": row["id"],
        "number": row["number"],
        "date": row["date"].isoformat(),
        "slot": row["slot"],
        "version": row["version"],
        "published_at": row["published_at"].isoformat(),
        "items": items,
        "articles": len(items),
        "title": items[0]["title"],
        "summary": items[0]["sentence"],
        "minutes": row["minutes"],
        "pdf": prefix + "/pdf",
        "cover": prefix + "/cover" if row["has_cover"] else None,
    }


def get_issue(cur, issue_id):
    cur.execute(f"SELECT {_COLUMNS} FROM issues WHERE id=%s AND {_PUBLIC}", (issue_id,))
    row = cur.fetchone()
    return _public(row) if row else None


def assets(cur, issue_id):
    cur.execute(f"SELECT pdf,cover FROM issues WHERE id=%s AND {_PUBLIC}", (issue_id,))
    row = cur.fetchone()
    if not row:
        raise ValueError("not_published")
    return bytes(row["pdf"]), bytes(row["cover"]) if row["cover"] else None


def _missing(cur, issue_id):
    cur.execute("SELECT 1 FROM issues WHERE id=%s AND state='withdrawn'", (issue_id,))
    if cur.fetchone():
        raise HTTPException(410, "withdrawn")
    raise HTTPException(404, "not_found")


@router.get("/issues/latest")
def latest(request: Request, slot: Slot | None = None):
    with request.app.state.store.tx() as cur:
        cur.execute(
            f"""SELECT {_COLUMNS} FROM issues WHERE {_PUBLIC} AND (%s IS NULL OR slot=%s)
                        ORDER BY {_ORDER} LIMIT 1""",
            (slot, slot),
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "not_found")
        return _public(row)


@router.get("/issues")
def history(
    request: Request,
    before: date | None = None,
    slot: Slot | None = None,
    limit: int = Query(7, ge=1, le=31),
):
    # Fetch one extra date, never split morning/evening across pages.
    with request.app.state.store.tx() as cur:
        cur.execute(
            f"""SELECT * FROM (
                            SELECT {_COLUMNS}, dense_rank() OVER (ORDER BY date DESC) AS day_index
                            FROM issues WHERE {_PUBLIC} AND (%s IS NULL OR slot=%s)
                            AND (%s IS NULL OR date<%s)
                        ) page WHERE day_index <= %s ORDER BY {_ORDER}""",
            (slot, slot, before, before, limit + 1),
        )
        rows = cur.fetchall()
        issues = [_public(r) for r in rows if r["day_index"] <= limit]
        return {"issues": issues, "next": issues[-1]["date"] if len(rows) > len(issues) else None}


@router.get("/issues/{issue_id}")
def detail(request: Request, issue_id: IssueId):
    with request.app.state.store.tx() as cur:
        return get_issue(cur, issue_id) or _missing(cur, issue_id)


@router.get("/issues/{issue_id}/pdf")
def pdf_download(request: Request, issue_id: IssueId):
    store = request.app.state.store
    with store.tx() as cur:
        cur.execute(f"SELECT number,pdf FROM issues WHERE id=%s AND {_PUBLIC}", (issue_id,))
        row = cur.fetchone()
        if not row:
            _missing(cur, issue_id)
        cur.execute("INSERT INTO downloads(issue_id,created_at) VALUES (%s,%s)", (issue_id, store.now()))
        return Response(
            bytes(row["pdf"]),
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="HotDay-{row["number"]}.pdf"',
                "Cache-Control": "no-store",
            },
        )


@router.get("/issues/{issue_id}/cover")
def cover_image(request: Request, issue_id: IssueId):
    with request.app.state.store.tx() as cur:
        cur.execute(f"SELECT cover FROM issues WHERE id=%s AND {_PUBLIC}", (issue_id,))
        row = cur.fetchone()
        if not row or not row["cover"]:
            _missing(cur, issue_id)
        return Response(
            bytes(row["cover"]), media_type="image/jpeg", headers={"Cache-Control": "no-store"}
        )


@router.get("/issues/{issue_id}/html")
def html_preview(request: Request, issue_id: IssueId):
    from . import mail

    store = request.app.state.store
    with store.tx() as cur:
        issue = get_issue(cur, issue_id)
        if not issue:
            _missing(cur, issue_id)
        cur.execute(f"SELECT cover FROM issues WHERE id=%s AND {_PUBLIC}", (issue_id,))
        row = cur.fetchone()
        if not row:
            _missing(cur, issue_id)
        cover = bytes(row["cover"]) if row["cover"] else None
    return HTMLResponse(
        mail.preview(store, issue, cover),
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'",
            "Referrer-Policy": "no-referrer",
        },
    )
