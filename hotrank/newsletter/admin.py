"""Authenticated operations over the same isolated database as the reader."""

import re
from datetime import date
from secrets import compare_digest
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import public_mail, queue, readers
from .db import serial
from .resend import Resend


def authorized(request: Request):
    secret = getattr(request.app.state.store, "admin_key", None)
    if not secret or not compare_digest(
        request.headers.get("authorization", "").encode(), ("Bearer " + secret).encode()
    ):
        raise HTTPException(401, "unauthorized")


router = APIRouter(prefix="/admin", dependencies=[Depends(authorized)])


@router.get("")
def overview(request: Request, start: date | None = None, end: date | None = None):
    if start and end and start > end:
        raise HTTPException(422, "invalid_range")
    store = request.app.state.store
    with store.tx() as cur:
        serial(cur)
        now = store.now()
        readers.refresh(cur, now)
        span = (start or date.min, end or date.max)
        cur.execute(
            """WITH people AS (SELECT *,
                   status='active' AND confirmed_at IS NOT NULL AND suppressed IS NULL
                   AND (NOT weekdays OR %s) AS eligible FROM subscribers)
            SELECT count(*) AS total, count(confirmed_at) AS confirmed,
                count(*) FILTER (WHERE eligible) AS active,
                count(*) FILTER (WHERE eligible AND slot<>'evening') AS morning,
                count(*) FILTER (WHERE eligible AND slot<>'morning') AS evening,
                count(*) FILTER (WHERE status='paused') AS paused,
                count(*) FILTER (WHERE confirmed_at::date BETWEEN %s AND %s) AS added,
                (SELECT count(DISTINCT subscriber_id) FROM events WHERE action='unsubscribed'
                    AND created_at::date BETWEEN %s AND %s) AS unsubscribed,
                count(suppressed) AS suppressed FROM people""",
            (now.weekday() < 5, *span, *span),
        )
        counts = cur.fetchone()
        cur.execute(
            """SELECT i.id, i.number, i.date, i.slot, i.state, i.validated, i.version,
               i.published_at,i.publication, i.items->0->>'title' AS title, b.issue_id IS NOT NULL AS started,
               coalesce(b.paused,false) AS paused,
               count(d.id) FILTER (WHERE kind='regular') AS expected,
               count(d.submitted_at) FILTER (WHERE kind='regular') AS submitted,
               count(d.received_at) FILTER (WHERE kind='regular') AS received,
               count(*) FILTER (WHERE kind='regular' AND status='failed') AS failed,
               count(*) FILTER (WHERE kind='regular' AND status='unknown') AS unknown,
               count(*) FILTER (WHERE kind='regular' AND status='skipped') AS skipped,
               count(*) FILTER (WHERE kind='regular' AND status IN ('bounced','complaint')) AS bounced,
               count(*) FILTER (WHERE kind='regular' AND status='delayed') AS delayed,
               count(*) FILTER (WHERE kind='test') AS tests,
               count(*) FILTER (WHERE kind='manual') AS manual,
               count(*) FILTER (WHERE kind='first') AS first,
               (SELECT count(*) FROM downloads WHERE issue_id=i.id) AS downloads,
               (SELECT ARRAY[count(*) FILTER(WHERE rating=1), count(*) FILTER(WHERE rating=2),
                   count(*) FILTER(WHERE rating=3)] FROM feedback WHERE issue_id=i.id) AS ratings
            FROM issues i LEFT JOIN batches b ON b.issue_id=i.id
            LEFT JOIN deliveries d ON d.issue_id=i.id WHERE i.date BETWEEN %s AND %s
            GROUP BY i.id,b.issue_id ORDER BY i.date DESC,i.slot""",
            span,
        )
        issues = cur.fetchall()
        for issue in issues:
            ready = issue["state"] == "published" and issue["validated"] and not issue["started"]
            issue["estimate"] = len(queue.candidates(cur, issue, now)) if ready else 0
        cur.execute(
            """SELECT number,reason,created_at FROM rejections
                       WHERE created_at::date BETWEEN %s AND %s ORDER BY id DESC""",
            span,
        )
        return {
            "now": now,
            "start": start,
            "end": end,
            "counts": counts,
            "issues": issues,
            "rejections": cur.fetchall(),
        }


@router.get("/{issue_id}")
def detail(request: Request, issue_id: int):
    store = request.app.state.store
    with store.tx() as cur:
        cur.execute(
            """SELECT d.id, d.subscriber_id, d.kind, d.status, d.attempts, d.reason,
                    d.created_at,d.submitted_at,d.received_at,d.retry_at,s.email
                    FROM deliveries d LEFT JOIN subscribers s ON s.id=d.subscriber_id
                    WHERE issue_id=%s ORDER BY d.id DESC""",
            (issue_id,),
        )
        deliveries = cur.fetchall()
        for d in deliveries:
            d["email"] = (
                readers._mask(d["email"])
                if d["email"]
                else readers._mask(store.transport.recipient)
                if isinstance(store.transport, Resend)
                else "proof@example.test"
            )
        cur.execute(
            """SELECT id,action,reason,delivery_id,created_at FROM events
                       WHERE issue_id=%s ORDER BY id DESC""",
            (issue_id,),
        )
        return {"deliveries": deliveries, "events": cur.fetchall()}


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["start", "pause", "resume", "retry", "manual", "drain", "reconcile", "test"]
    delivery_id: int | None = Field(default=None, gt=0)
    subscriber_id: int | None = Field(default=None, gt=0)
    reason: str = Field(default="", max_length=200)


@router.post("/{issue_id}")
def operate(request: Request, issue_id: int, body: Operation):
    store = request.app.state.store
    action = body.action
    if public_mail.enabled(store) and action not in {"test", "reconcile"}:
        raise HTTPException(403, "demo_no_broadcast")
    try:
        if action == "start":
            return {"count": queue.start(store, issue_id)}
        if action in ("pause", "resume"):
            queue.pause(store, issue_id, action == "pause")
            return {"count": 1}
        if action == "reconcile":
            if hasattr(store.transport, "reconcile"):
                return {"count": store.transport.reconcile(issue_id)}
            return {"count": queue.reconcile(store, store.inbox, issue_id)}
        if action == "drain":
            return {"count": queue.drain(store, issue_id=issue_id)}
        if action == "retry":
            with store.tx() as cur:
                cur.execute(
                    "SELECT id FROM deliveries WHERE issue_id=%s AND id=%s", (issue_id, body.delivery_id)
                )
                if not cur.fetchone():
                    raise ValueError("invalid_job")
            queue.retry(store, body.delivery_id)
            job = body.delivery_id
        elif action == "manual":
            if not body.subscriber_id or re.search(r"[@:/\x00]|[A-Za-z0-9_-]{30,}", body.reason):
                raise ValueError("invalid_reason_or_reader")
            job = queue.extra(store, issue_id, body.subscriber_id, body.reason.strip())
        else:
            job = queue.extra(store, issue_id)
        return {"count": int(queue.run_one(store, only=job))}
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
