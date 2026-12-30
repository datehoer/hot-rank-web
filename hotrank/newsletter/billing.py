"""Email-confirmed test memberships. Mail preferences never change Stripe state."""

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import StrictBool
from starlette.concurrency import run_in_threadpool
from stripe import SignatureVerificationError, WebhookSignature

from .readers import Link, _lookup
from .stripe_test import (
    EVENTS,
    PRICES,
    SESSIONS,
    SUBSCRIPTIONS,
    TRIAL_DAYS,
    check,
)

FINISHED = ("canceled", "incomplete_expired")
RENEWABLE = ("trialing", "active", "unpaid", "past_due")
REQUEST_LIMITS = {
    "status": (15, timedelta(minutes=1)),
    "checkout": (10, timedelta(minutes=1)),
    "abandon": (6, timedelta(minutes=1)),
    "cancel": (6, timedelta(minutes=1)),
    "resume": (3, timedelta(hours=1)),
}


class Checkout(Link):
    plan: Literal["month", "year"]


class Renewal(Link):
    cancel_at_period_end: StrictBool


def _view(row):
    status = row["status"] if row else "free"
    period = row["period_end"] if row else None
    pro = status in ("trialing", "active") and period and period > datetime.now(UTC)
    return {
        "tier": "pro" if pro else "free",
        "status": status,
        "plan": row["plan"] if row and row["subscription_id"] else None,
        "period_end": period,
        "cancel_at_period_end": bool(row and row["cancel_at_period_end"]),
        "trial_days": 0 if row and row["trial_used"] else TRIAL_DAYS,
        "prices": PRICES,
        "pending": row["plan"] if row and not row["subscription_id"] else None,
    }


def _save_subscription(cur, stripe, row, obj):
    # The session and subscription must both belong to this checkout attempt.
    items = obj.get("items", {}).get("data", [])
    check(
        obj.get("id") == row["subscription_id"]
        and obj.get("metadata", {}).get("hotday_ref") == row["reference"]
        and obj.get("status") in (*RENEWABLE, *FINISHED, "paused", "incomplete")
        and type(obj.get("cancel_at_period_end")) is bool
        and len(items) == 1
        and items[0].get("quantity") == 1
        and items[0].get("price", {}).get("id") == stripe.ids[row["plan"]]
    )
    end = items[0].get("current_period_end")
    check(isinstance(end, int) and 0 < end < 253402300799)
    row.update(
        status=obj["status"],
        period_end=datetime.fromtimestamp(end, UTC),
        cancel_at_period_end=obj["cancel_at_period_end"],
        trial_used=row["trial_used"] or bool(obj.get("trial_start")) or obj["status"] == "trialing",
    )
    cur.execute(
        """UPDATE stripe_test_memberships SET subscription_id=%(subscription_id)s,
            status=%(status)s,period_end=%(period_end)s,cancel_at_period_end=%(cancel_at_period_end)s,
            trial_used=%(trial_used)s WHERE subscriber_id=%(subscriber_id)s""",
        row,
    )


def _session(cur, stripe, row, obj):
    cid = obj.get("id", "")
    check(
        re.fullmatch(r"cs_test_\w+", cid)
        and obj.get("mode") == "subscription"
        and obj.get("client_reference_id") == row["reference"]
        and (not row["checkout_id"] or row["checkout_id"] == cid)
    )
    if obj.get("status") == "expired":
        cur.execute(
            """UPDATE stripe_test_memberships SET plan=NULL, checkout_id=NULL
               WHERE subscriber_id=%s""",
            (row["subscriber_id"],),
        )
        row.update(plan=None, checkout_id=None)
        return None
    if not row["checkout_id"]:
        cur.execute(
            "UPDATE stripe_test_memberships SET checkout_id=%s WHERE subscriber_id=%s",
            (cid, row["subscriber_id"]),
        )
        row["checkout_id"] = cid
    if obj.get("status") == "open":
        url = obj.get("url")
        check(isinstance(url, str) and url.startswith("https://checkout.stripe.com/"))
        return url
    sub = obj.get("subscription")
    check(obj.get("status") == "complete" and isinstance(sub, str) and re.fullmatch(r"sub_\w+", sub))
    row["subscription_id"] = sub
    _save_subscription(cur, stripe, row, stripe.request(SUBSCRIPTIONS + "/" + sub))
    return None


def _sync(cur, stripe, row):
    if row["subscription_id"] and row["status"] not in FINISHED:
        sub = stripe.request(SUBSCRIPTIONS + "/" + row["subscription_id"])
        _save_subscription(cur, stripe, row, sub)
    elif row["checkout_id"] and not row["subscription_id"]:
        return _session(cur, stripe, row, stripe.request(SESSIONS + "/" + row["checkout_id"]))
    return None


def _create(cur, stripe, row, base):
    ref = row["reference"]
    # No management link, reader address or local database ID goes to Stripe.
    data = {
        "mode": "subscription",
        "adaptive_pricing[enabled]": "false",
        "client_reference_id": ref,
        "subscription_data[metadata][hotday_ref]": ref,
        "line_items[0][price]": stripe.ids[row["plan"]],
        "line_items[0][quantity]": "1",
        "payment_method_types[0]": "card",
        "success_url": base + "/api/press/billing/return",
        "cancel_url": base + "/api/press/billing/return?cancel=1",
    }
    if not row["trial_used"]:
        data["subscription_data[trial_period_days]"] = str(TRIAL_DAYS)
    return _session(cur, stripe, row, stripe.request(SESSIONS, data, idem="hotday-" + ref))


def _get(cur, sid):
    cur.execute("SELECT * FROM stripe_test_memberships WHERE subscriber_id=%s FOR UPDATE", (sid,))
    return cur.fetchone()


def _consume(cur, key, limit, window, detail="billing_limit"):
    # Use database time even when the local newsletter clock is frozen.
    cur.execute(
        "DELETE FROM rate_limits WHERE key=%s AND created_at<=statement_timestamp()-%s",
        (key, window),
    )
    cur.execute("SELECT count(*) AS n FROM rate_limits WHERE key=%s", (key,))
    if cur.fetchone()["n"] >= limit:
        raise HTTPException(429, detail)
    cur.execute("INSERT INTO rate_limits(key,created_at) VALUES (%s,statement_timestamp())", (key,))


def _reserve(store, data, action):
    # Commit quotas and the idempotency key before Stripe I/O. A provider
    # failure or stale UI conflict must not roll back the request counter.
    with store.tx() as cur:
        sid = _lookup(cur, data.token, "manage", store.now(), billing=action != "checkout")["id"]
        # Serialize quota decisions per reader, separate from positive mail locks.
        cur.execute("SELECT pg_advisory_xact_lock(-%s::bigint)", (sid,))
        bucket = action
        if action == "renewal":
            bucket = "cancel" if data.cancel_at_period_end else "resume"
        _consume(cur, f"billing:{bucket}:{sid}", *REQUEST_LIMITS[bucket])
        if action != "checkout":
            return
        cur.execute(
            """INSERT INTO stripe_test_memberships (subscriber_id,reference,plan)
               VALUES (%s,%s,%s) ON CONFLICT (subscriber_id) DO UPDATE SET
               reference=excluded.reference, plan=excluded.plan, created_at=now(),
               checkout_id=NULL, subscription_id=NULL, period_end=NULL,
               status='free', cancel_at_period_end=false
               WHERE stripe_test_memberships.plan IS NULL
                  OR stripe_test_memberships.status IN ('canceled','incomplete_expired')""",
            (sid, str(uuid4()), data.plan),
        )
        if cur.rowcount:
            _consume(cur, f"checkout:{sid}", 5, timedelta(hours=1), "checkout_limit")


def _action(store, stripe, data, action):
    _reserve(store, data, action)
    with store.tx() as cur:
        reader = _lookup(cur, data.token, "manage", store.now(), billing=action != "checkout")
        row = _get(cur, reader["id"])
        if not row:
            if action == "status":
                return _view(None)
            raise HTTPException(409, "no_membership")
        url = _sync(cur, stripe, row)
        if action == "status":
            return _view(row)
        if action == "renewal" and row["status"] in RENEWABLE:
            if row["cancel_at_period_end"] != data.cancel_at_period_end:
                obj = stripe.request(
                    SUBSCRIPTIONS + "/" + row["subscription_id"],
                    {"cancel_at_period_end": str(data.cancel_at_period_end).lower()},
                )
                _save_subscription(cur, stripe, row, obj)
            return _view(row)
        if row["plan"] and not row["subscription_id"]:
            if action == "checkout" and data.plan == row["plan"]:
                url = url or _create(cur, stripe, row, store.base)
                if url:
                    return {"url": url}
            elif action == "abandon":
                if not row["checkout_id"]:
                    # No checkout URL has been returned to the reader.
                    cur.execute(
                        "UPDATE stripe_test_memberships SET plan=NULL WHERE subscriber_id=%s",
                        (row["subscriber_id"],),
                    )
                    row["plan"] = None
                else:
                    obj = stripe.request(SESSIONS + "/" + row["checkout_id"] + "/expire", {})
                    _session(cur, stripe, row, obj)
                return _view(row)
        # Commit a discovered state change even on a stale UI action.
    raise HTTPException(409, "membership_changed")


def _event(store, stripe, event):
    kind = event.get("type")
    if kind not in EVENTS or event.get("livemode") is not False:
        return
    obj = event.get("data", {}).get("object")
    eid = event.get("id")
    if not isinstance(obj, dict) or not isinstance(eid, str) or not re.fullmatch(r"evt_\w{1,180}", eid):
        raise HTTPException(400, "invalid_event")
    with store.tx() as cur:
        if kind.startswith("checkout."):
            cur.execute(
                "SELECT * FROM stripe_test_memberships WHERE checkout_id=%s FOR UPDATE", (obj.get("id"),)
            )
        else:
            sub = obj.get("id")
            if kind.startswith("invoice."):
                details = (obj.get("parent") or {}).get("subscription_details") or {}
                sub = details.get("subscription") or obj.get("subscription")
            if not isinstance(sub, str):
                return
            cur.execute(
                "SELECT * FROM stripe_test_memberships WHERE subscription_id=%s FOR UPDATE", (sub,)
            )
        row = cur.fetchone()
        if row:
            cur.execute(
                "INSERT INTO stripe_test_events(event_id) VALUES (%s) ON CONFLICT DO NOTHING", (eid,)
            )
            if cur.rowcount:
                # Reread Stripe instead of applying a possibly delayed event snapshot.
                _sync(cur, stripe, row)


def router(store, stripe):
    routes = APIRouter()

    @routes.post("/billing/status")
    def status(data: Link):
        return _action(store, stripe, data, "status")

    @routes.post("/billing/checkout")
    def checkout(data: Checkout):
        return _action(store, stripe, data, "checkout")

    @routes.post("/billing/abandon")
    def abandon(data: Link):
        return _action(store, stripe, data, "abandon")

    @routes.post("/billing/renewal")
    def renewal(data: Renewal):
        return _action(store, stripe, data, "renewal")

    @routes.get("/billing/return", response_class=HTMLResponse)
    def redirect_page(cancel: bool = False):
        heading = "已离开测试付款页" if cancel else "已提交测试付款"
        en = "Checkout closed" if cancel else "Test checkout submitted"
        return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <title>HotDay Pro · Stripe 测试</title>
        <style>:root{{color-scheme:light dark}}body{{font:17px/1.65 system-ui;max-width:35em;
        margin:12vh auto;padding:1.5em}}h1{{border-top:2px solid;padding-top:.6em}}</style>
        <body>HotDay Pro · Stripe 测试<h1>{heading}</h1>
        <p>不会真实扣款。请关闭此页，回到「管理订阅」刷新会员状态。</p>
        <p lang="en">{en}. No real charge. Close this tab and refresh your membership in
        Manage subscription.</p></body></html>"""

    @routes.post("/webhooks/stripe")
    async def webhook(request: Request):
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 262144:
                raise HTTPException(413, "event_too_large")
            body.extend(chunk)
        try:
            raw = body.decode()
            WebhookSignature.verify_header(
                raw, request.headers.get("stripe-signature", ""), stripe.secret, tolerance=300
            )
            event = json.loads(raw)
            if not isinstance(event, dict) or not isinstance(event.get("data"), dict):
                raise TypeError
        except (ValueError, TypeError, SignatureVerificationError, OverflowError):
            raise HTTPException(400, "invalid_signature_or_payload") from None
        await run_in_threadpool(_event, store, stripe, event)
        return {"ok": True}

    return routes
