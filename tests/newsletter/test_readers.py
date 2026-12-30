"""Exercise reader endpoints using a real isolated PostgreSQL and loopback SMTP."""

import importlib.util
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from hotrank.newsletter import archive, queue, readers, samples
from hotrank.newsletter.db import BJ, ROOT

API = "/api/press/"
EMAIL = "reader@example.test"


def post(client, route, code=200, **data):
    response = client.post(API + route, json=data)
    assert response.status_code == code, (route, response.status_code)
    return response.json()


def token(inbox, purpose="confirm"):
    msg = inbox.messages()[-1]
    plain = msg.get_body(("plain",)).get_content()
    url = re.search(r"http://127\.0\.0\.1:\d+/#live/" + purpose + r"/[a-zA-Z0-9_-]+", plain)
    assert url and url[0] in msg.get_body(("html",)).get_content()
    return url[0].split("/")[-1]


def start(client, inbox, **prefs):
    post(client, "subscribe", 202, email=EMAIL, **prefs)
    return post(client, "confirm", token=token(inbox))["manage"]


def rows(store, sql):
    with store.tx() as cur:
        cur.execute(sql)
        return cur.fetchall()


def test_application_is_private_scoped_and_idempotent(client, store, inbox):
    info = post(client, "subscribe", 202, email=" Reader@EXAMPLE.test ")
    first = token(inbox)
    assert set(info) == {"request"} and first not in str(info)
    assert str(inbox.messages()[0]["To"]) == EMAIL
    post(client, "manage", 410, token=info["request"], action="view")
    post(client, "confirm", 410, token=info["request"])
    post(client, "unsubscribe", 410, token=first)
    post(client, "manage", 410, token=first, action="unsubscribe")
    post(client, "manage", 422, email=EMAIL, action="view")
    for _ in range(2):
        preview = post(client, "inspect", purpose="confirm", token=first)
        assert preview == {
            "email": "r***@example.test",
            "slot": "both",
            "format": "light",
            "weekdays": False,
            "lang": "zh",
        }
    assert rows(store, "SELECT status FROM subscribers") == [{"status": "pending"}]
    assert not rows(store, "SELECT * FROM deliveries")

    # An unrelated request must neither change preferences nor invalidate our first link.
    post(client, "subscribe", 202, email=EMAIL, slot="evening", format="brief", weekdays=True)
    other = token(inbox)
    assert first != other
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: client.post(API + "confirm", json={"token": first}), range(2)))
    assert sorted(r.status_code for r in replies) == [200, 410]
    manage = next(r.json()["manage"] for r in replies if r.status_code == 200)
    post(client, "confirm", 410, token=other)
    assert len(rows(store, "SELECT * FROM events WHERE action='confirmed'")) == 1
    assert len(rows(store, "SELECT * FROM subscribers")) == 1
    assert not rows(store, "SELECT * FROM deliveries")  # no matching edition yet
    view = post(client, "manage", token=manage, action="view")
    assert view["slot"] == "both" and view["format"] == "light" and not view["weekdays"]
    assert view["status"] == "active" and view["last_issue"] is None
    assert EMAIL not in str(view)
    duplicate = post(client, "subscribe", 202, email=EMAIL, slot="morning")
    assert duplicate.keys() == info.keys()
    assert token(inbox, "manage") != manage
    assert post(client, "manage", token=manage, action="view") == view
    for table in ("tokens", "events", "rate_limits"):
        data = str(rows(store, "SELECT * FROM " + table))
        assert all(secret not in data for secret in (EMAIL, first, other, manage, info["request"]))


def test_correction_resend_and_management_recovery(client, store, inbox):
    unknown = post(client, "request-management", 202, email="unknown@example.test")
    assert not inbox.messages()
    request = post(client, "subscribe", 202, email="typo@example.test")["request"]
    typo = token(inbox)
    resend = post(client, "subscribe", 202, email=EMAIL, correction=request)["request"]
    original = token(inbox)
    post(client, "confirm", 410, token=typo)
    assert post(client, "request-management", 202, email=EMAIL) == unknown
    assert len(inbox.messages()) == 2
    post(client, "subscribe", 202, email=EMAIL, correction=resend, lang="en")
    fresh = token(inbox)
    assert "Confirm" in inbox.messages()[-1]["Subject"]
    post(client, "confirm", 410, token=original)
    store.freeze(store.now() + timedelta(hours=24))
    post(client, "confirm", 410, token=fresh)
    post(client, "inspect", 410, token=fresh, purpose="confirm")
    manage = start(client, inbox, slot="evening", format="full", weekdays=True)
    state = post(client, "manage", token=manage, action="view")
    assert (state["slot"], state["format"], state["weekdays"]) == ("evening", "full", True)
    store.freeze(store.now() + timedelta(days=30))
    post(client, "manage", 410, token=manage, action="view")
    assert unknown == post(client, "request-management", 202, email=EMAIL)
    recovered = token(inbox, "manage")
    post(client, "confirm", 410, token=recovered)
    assert post(client, "manage", token=recovered, action="view") == state


def test_fixed_and_manual_pauses_do_not_backfill(client, store, inbox):
    manage = start(client, inbox)

    def control(action="view", code=200, **changes):
        return post(client, "manage", code, token=manage, action=action, **changes)

    first_date = control()["confirmed_at"]
    assert control("preferences", slot="morning")["slot"] == "morning"
    result = control("preferences", slot="evening", weekdays=True, format="brief")
    assert result["slot"] == "evening" and result["format"] == "brief" and result["weekdays"]
    control("pause", 422, days=3)
    control("pause", 422, until="2026-12-17")
    control("pause", 422, days=30, until="2027-01-01")
    paused = control("pause", days=7)
    assert paused["status"] == "paused"
    assert datetime.fromisoformat(paused["paused_until"]) == store.now() + timedelta(days=7)
    store.freeze(store.now() + timedelta(days=6))
    old_issue = archive.publish(store, samples.issue(5))
    assert control()["status"] == "paused"
    store.freeze(store.now() + timedelta(days=1))
    assert control()["status"] == "active"
    assert queue.start(store, old_issue) == 0
    assert control("pause", days=30)["paused_until"] == (store.now() + timedelta(days=30)).isoformat()
    control("resume")
    assert control("pause", until="2026-12-25")["paused_until"] == "2026-12-25T00:00:00+08:00"
    store.freeze(datetime(2026, 12, 25, tzinfo=BJ))
    assert control()["status"] == "active"
    assert len(rows(store, "SELECT * FROM events WHERE action='expired_pause'")) == 2
    assert control("pause")["paused_until"] is None
    store.freeze(store.now() + timedelta(days=10))
    issue = archive.publish(store, samples.issue(7))
    assert control()["status"] == "paused"
    assert control("resume")["confirmed_at"] == first_date
    assert queue.start(store, issue) == 0
    assert control("unsubscribe")["status"] == "unsubscribed"
    control("view", 410)
    post(client, "subscribe", 202, email=EMAIL)
    assert rows(store, "SELECT status FROM subscribers") == [{"status": "unsubscribed"}]
    new = post(client, "confirm", token=token(inbox))["manage"]
    assert new != manage
    view = post(client, "manage", token=new, action="view")
    assert view["status"] == "active" and view["confirmed_at"] == first_date
    assert len(rows(store, "SELECT * FROM events WHERE action='resubscribed'")) == 1


def test_edition_selection_feedback_and_unsubscribe(client, store, inbox):
    morning = archive.publish(store, samples.issue(2))
    archive.publish(store, samples.issue(3))
    manage = start(client, inbox, slot="morning")
    assert rows(store, "SELECT issue_id,kind FROM deliveries") == [{"issue_id": morning, "kind": "first"}]
    post(client, "manage", token=manage, action="preferences", slot="both")
    assert len(rows(store, "SELECT * FROM deliveries")) == 1
    with store.tx() as cur:
        cur.execute("SELECT id FROM subscribers")
        sid = cur.fetchone()["id"]
        feedback = readers.issue_token(cur, store, sid, "feedback", morning)
        unsubscribe = readers.issue_token(cur, store, sid, "unsubscribe", morning)
    post(client, "feedback", 410, token=unsubscribe, rating=1)
    post(client, "feedback", 422, token=feedback, rating=True)
    post(client, "feedback", 422, token=feedback, rating=1, comment="a" * 1001)
    post(client, "feedback", 422, token=feedback, rating=1, comment="\x00")
    post(client, "inspect", token=feedback, purpose="feedback")
    assert not rows(store, "SELECT * FROM feedback")
    post(client, "feedback", token=feedback, rating=1)
    post(client, "feedback", token=feedback, rating=3, comment=" 有帮助 ")
    preview = post(client, "inspect", token=feedback, purpose="feedback")
    assert (preview["issue_id"], preview["rating"], preview["comment"]) == (morning, 3, "有帮助")
    assert len(rows(store, "SELECT * FROM feedback")) == 1
    post(client, "inspect", token=unsubscribe, purpose="unsubscribe")
    assert post(client, "manage", token=manage, action="view")["status"] == "active"
    assert post(client, "unsubscribe", token=unsubscribe)["status"] == "unsubscribed"
    assert rows(store, "SELECT status FROM deliveries") == [{"status": "skipped"}]
    post(client, "unsubscribe", 410, token=unsubscribe)
    post(client, "manage", 410, token=manage, action="view")
    post(client, "feedback", 410, token=feedback, rating=1)


@pytest.mark.parametrize("multipart", [False, True])
def test_one_click_requires_explicit_post(client, store, inbox, multipart):
    manage = start(client, inbox)
    with store.tx() as cur:
        cur.execute("SELECT id FROM subscribers")
        one = readers.issue_token(cur, store, cur.fetchone()["id"], "one_click")
    url = API + "one-click/" + one
    form = {"List-Unsubscribe": "One-Click"}
    assert client.get(url).status_code in (404, 405)
    assert client.post(url).status_code == 422
    assert client.post(url, content=b"x" * 8193).status_code == 413
    assert client.post(API + "one-click/" + manage, data=form).status_code == 410
    assert post(client, "manage", token=manage, action="view")["status"] == "active"
    response = (
        client.post(url, files={"List-Unsubscribe": (None, "One-Click")})
        if multipart
        else client.post(url, data=form)
    )
    assert response.json() == {"status": "unsubscribed"}
    post(client, "manage", 410, token=manage, action="view")


def test_limits_validation_and_sanitized_errors(client, store, inbox, caplog):
    post(client, "subscribe", 422, email="bad\naddress")
    post(client, "subscribe", 422, email=EMAIL, slot="other")
    post(client, "subscribe", 422, email=EMAIL, format="daily")
    assert not rows(store, "SELECT * FROM subscribers")
    for _ in range(5):
        post(client, "request-management", 202, email=EMAIL)
    post(client, "subscribe", 429, email=EMAIL.upper())
    assert not inbox.messages()
    store.freeze(store.now() + timedelta(hours=1))
    store.transport = None
    post(client, "subscribe", 503, email=EMAIL)
    store.transport = Mock()
    store.transport.send.side_effect = OSError(EMAIL)
    post(client, "subscribe", 202, email=EMAIL)
    assert rows(store, "SELECT action FROM events") == [{"action": "notice_failed"}]
    assert EMAIL not in caplog.text


def test_legacy_redis_uuid_workflow_is_independent(monkeypatch, store):
    # Run the original router, replacing only its external service boundaries.
    cache, send = AsyncMock(), Mock()
    monkeypatch.setitem(sys.modules, "hotrank.cache", SimpleNamespace(redis_cache=cache))
    monkeypatch.setitem(sys.modules, "sendEmail", SimpleNamespace(send_email=send))
    spec = importlib.util.spec_from_file_location("legacy_general", ROOT / "hotrank/routers/general.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    app = FastAPI()
    app.include_router(module.router)
    address = "legacy@example.org"
    with TestClient(app) as legacy:
        cache.hget.return_value = None
        registered = legacy.post("/subscribe", json={"email": address}).json()["data"]
        uuid = registered["uuid"]
        cache.hset.assert_awaited_once_with("subscriberEmail", address, uuid)
        cache.hget.return_value = uuid
        assert legacy.post("/subscribe", json={"email": address}).json()["code"] == 500
        assert legacy.post("/unsubscribe", json={"email": address, "uuid": "wrong"}).json()["code"] == 500
        assert legacy.post("/unsubscribe", json={"email": address, "uuid": uuid}).json()["code"] == 200
        cache.hdel.assert_awaited_once_with("subscriberEmail", address)
    assert send.call_count == 2
    assert not rows(store, "SELECT * FROM subscribers")


def test_actual_management_statistics_and_first_dispatch_scope(client, store, inbox):
    archive.publish(store, samples.issue(2))
    start(client, inbox)
    # Confirmation should start only that person's welcome mail, not other readers' jobs.
    store.auto_send = True
    post(client, "subscribe", 202, email="next@example.test")
    manage = post(client, "confirm", token=token(inbox))["manage"]
    waiting = post(client, "manage", token=manage, action="view")
    assert waiting["submitted"] == 1 and waiting["received"] == 0 and waiting["last_issue"] is None
    assert len(inbox.messages()) == 3
    assert rows(store, "SELECT status FROM deliveries ORDER BY id") == [
        {"status": "queued"},
        {"status": "submitted"},
    ]
    queue.reconcile(store, inbox)
    received = post(client, "manage", token=manage, action="view")
    assert received["received"] == received["submitted"] == 1 and received["last_issue"] == "012"
    post(client, "manage", token=manage, action="preferences", format="full")
    assert len(inbox.messages()) == 3
