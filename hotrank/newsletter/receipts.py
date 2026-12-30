"""Verified Resend events. Only update known provider deliveries and linked contacts."""

import re
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from standardwebhooks import Webhook, WebhookVerificationError

from . import queue, readers
from .db import serial

STATES = {
    "sent": "submitted",
    "delivery_delayed": "delayed",
    "delivered": "received",
    "complained": "complaint",
    "failed": "failed",
    "suppressed": "bounced",
}


def contact_stop(store, data, created, key):
    if data.get("unsubscribed") is not True or not isinstance(created, str):
        return False
    try:
        at = datetime.fromisoformat(created)
        contact = str(UUID(str(data.get("id"))))
    except ValueError:
        return False
    if not at.tzinfo or not isinstance(data.get("email"), str):
        return False
    with store.tx() as cur:
        serial(cur)
        cur.execute(
            """SELECT id FROM subscribers WHERE email=%s AND resend_contact=%s
            AND status IN ('active','paused') AND NOT EXISTS (
              SELECT FROM events e WHERE e.subscriber_id=subscribers.id AND
                e.action IN ('confirmed','resubscribed') AND e.created_at>%s)
            FOR UPDATE""",
            (data["email"], contact, at),
        )
        row = cur.fetchone()
        if not row or not queue.event(
            cur, store.now(), "provider_unsubscribe", job={"subscriber_id": row["id"]}, receipt=key
        ):
            return False
        readers._unsubscribe(cur, store, row["id"], store.now())
        return True


def apply_event(store, record, key):
    data = record.get("data")
    kind = record.get("type")
    if not isinstance(data, dict) or not isinstance(kind, str):
        return False
    if kind == "contact.updated":
        return contact_stop(store, data, record.get("created_at"), key)
    if not kind.startswith("email."):
        return False
    state = STATES.get(kind[6:])
    if kind == "email.bounced":
        bounce = data.get("bounce")
        state = "bounced" if isinstance(bounce, dict) and bounce.get("type") == "Permanent" else "failed"
    to = data.get("to")
    if not state or not isinstance(to, list) or len(to) != 1 or not isinstance(to[0], str):
        return False
    try:
        pid = str(UUID(str(data.get("email_id"))))
        bid = str(UUID(str(data["broadcast_id"]))) if data.get("broadcast_id") else None
    except ValueError:
        return False
    tags = data.get("tags")
    ref = tags.get("hd_ref") if isinstance(tags, dict) else None
    if not isinstance(ref, str) or not re.fullmatch("[0-9a-f]{64}", ref):
        ref = None
    with store.tx() as cur:
        serial(cur)
        cur.execute(
            """SELECT d.message_id FROM deliveries d JOIN subscribers s ON d.subscriber_id=s.id
             WHERE s.email=%s AND (d.resend_id=%s OR (d.resend_id IS NULL AND
             (d.resend_ref=%s OR d.broadcast_id=%s)))""",
            (to[0], pid, ref, bid),
        )
        jobs = cur.fetchall()
    if len(jobs) != 1:
        return False
    return queue.receipt(store, jobs[0]["message_id"], state, key, resend_id=pid)


def receiver(store, secret: str):
    router = APIRouter()
    verifier = Webhook(secret)

    @router.post("/webhooks/resend")
    async def receive(request: Request):
        headers = {
            "webhook-" + k: request.headers.get("svix-" + k, "") for k in ("id", "timestamp", "signature")
        }
        event_id = headers["webhook-id"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", event_id):
            raise HTTPException(400, "invalid_event_id")
        raw = bytearray()
        async for block in request.stream():
            if len(raw) + len(block) > 262144:
                raise HTTPException(413, "event_too_large")
            raw.extend(block)
        try:
            record = verifier.verify(bytes(raw), headers)
        except (WebhookVerificationError, ValueError, OverflowError, OSError):
            raise HTTPException(400, "invalid_signature_or_payload") from None
        if not isinstance(record, dict):
            raise HTTPException(400, "invalid_payload")
        await run_in_threadpool(apply_event, store, record, "resend:" + event_id)
        return {"ok": True}

    return router
