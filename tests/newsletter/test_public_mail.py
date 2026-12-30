"""Exercise public sign-ups against a real isolated database and simulated providers."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from hotrank.newsletter.app import create_app
from hotrank.newsletter.demo import BASE, Pilot, seed

from .test_billing import Sandbox
from .test_readers import API, post, rows


@pytest.fixture
def public(store):
    sent = []

    def handler(request):
        assert request.method == "POST"
        body = json.loads(request.content)
        sent.append(body)
        return httpx.Response(200, json={"id": str(uuid4())})

    stripe = Sandbox()
    store.base = BASE
    store.auto_send = True
    store.admin_key = "test-admin"
    store.transport = Pilot(
        store,
        "re_mock",
        "proof@example.org",
        public=True,
        transport=httpx.MockTransport(handler),
    )
    seed(store, 4)
    app = create_app(store, stripe_test=stripe.gateway)
    with TestClient(app, client=("127.0.0.1", 8012)) as client:
        yield client, sent, stripe


def _solve(response):
    assert response.status_code == 429
    challenge = response.json()["challenge"]
    left, _, right, *_ = challenge["question"].split()
    return {
        "challenge_id": challenge["id"],
        "challenge_answer": str(int(left) + int(right)),
    }


def test_limits_and_human_check_are_shared_across_forms(public, store):
    client, sent, _ = public
    url = API + "subscribe"
    identity = {"email": "New+Tag@example.org"}
    post(client, "subscribe", 422, email="offline@example.test")
    post(client, "subscribe", 202, **identity)
    assert sent[0]["to"] == ["new+tag@example.org"]
    res = client.post(
        API + "request-management", json={"email": " NEW+TAG@example.org "}
    )
    assert res.json() == {"detail": "mail_cooldown", "retry_after": 60}
    assert res.headers["Retry-After"] == "60"
    store.freeze(store.now() + timedelta(seconds=60))
    post(client, "subscribe", 202, **identity)
    store.freeze(store.now() + timedelta(seconds=60))
    attempt = client.post(url, json=identity)
    old = _solve(attempt)
    # An incorrect answer rotates the question. The old answer cannot be replayed.
    _solve(client.post(url, json={**identity, **old, "challenge_answer": "0"}))
    expired = _solve(client.post(url, json={**identity, **old}))
    store.freeze(store.now() + timedelta(minutes=5))
    current = _solve(client.post(url, json={**identity, **expired}))
    assert len(sent) == 2
    post(client, "subscribe", 202, **identity, **current)
    assert len(sent) == 3
    limited = client.post(url, json=identity)
    assert (
        limited.status_code == 429 and limited.json()["detail"] == "too_many_requests"
    )
    assert limited.json()["retry_after"] == 3180
    assert "example.org" not in str(rows(store, "SELECT * FROM rate_limits"))
    store.freeze(store.now() + timedelta(hours=1))
    post(client, "subscribe", 202, **identity)


def test_ip_limit_only_trusts_loopback_proxy(public, store):
    client, sent, _ = public
    path = API + "request-management"
    for n in range(10):
        data = {"email": f"visitor{n}@example.org"}
        res = client.post(path, json=data, headers={"X-Real-IP": "203.0.113.1"})
        if n >= 2:
            res = client.post(
                path, json={**data, **_solve(res)}, headers={"X-Real-IP": "203.0.113.1"}
            )
        assert res.status_code == 202
    more = {"email": "visitor11@example.org"}
    res = client.post(path, json=more, headers={"X-Real-IP": "203.0.113.1"})
    assert res.status_code == 429 and res.json()["detail"] == "too_many_requests"
    assert (
        client.post(path, json=more, headers={"X-Real-IP": "203.0.113.2"}).status_code
        == 202
    )
    with TestClient(client.app, client=("203.0.113.1", 8012)) as direct:
        res = direct.post(path, json=more, headers={"X-Real-IP": "203.0.113.3"})
        assert res.json()["detail"] == "too_many_requests" and res.status_code == 429
    assert sent == [] and not rows(store, "SELECT * FROM subscribers")


def test_parallel_submits_and_daily_limit(public, store):
    client, sent, _ = public
    path = API + "subscribe"
    with ThreadPoolExecutor(3) as pool:
        results = list(
            pool.map(
                lambda _: client.post(path, json={"email": "same@example.org"}),
                range(3),
            )
        )
    assert sorted(r.status_code for r in results) == [202, 429, 429]
    assert len(sent) == 1
    with store.tx() as cur:
        cur.execute(
            "INSERT INTO events(action,created_at) SELECT 'pilot_send',%s FROM generate_series(1,99)",
            (store.now(),),
        )
    res = client.post(path, json={"email": "another@example.org"})
    assert res.status_code == 429 and res.json() == {
        "detail": "mail_budget_exhausted",
        "retry_after": 86400,
    }
    assert len(sent) == 1 and len(rows(store, "SELECT * FROM subscribers")) == 1
    store.freeze(store.now() + timedelta(days=1))
    post(client, "subscribe", 202, email="another@example.org")
    assert len(sent) == 2


def test_distinct_readers_keep_separate_stripe_and_mail_history(public, store):
    client, sent, stripe = public

    def signup(email, slot):
        post(client, "subscribe", 202, email=email, slot=slot)
        assert sent[-1]["to"] == [email]
        token = sent[-1]["text"].split("/#live/confirm/")[1].split()[0]
        post(client, "billing/checkout", 410, token=token, plan="month")
        return post(client, "confirm", token=token)["manage"]

    a, b = "a@example.org", "b@example.net"
    first = signup(a, "morning")
    other = signup(b, "evening")
    assert [m["to"] for m in sent] == [[a], [a], [b], [b]]
    assert "012" in sent[1]["subject"] and "013" in sent[3]["subject"]
    post(client, "billing/checkout", token=first, plan="month")
    stripe.complete()
    assert post(client, "billing/status", token=first)["tier"] == "pro"
    assert post(client, "billing/status", token=other)["tier"] == "free"
    post(client, "manage", token=first, action="unsubscribe")
    store.freeze(store.now() + timedelta(hours=1))
    again = signup(a, "evening")
    assert (
        len(sent) == 5
    )  # New confirmation only, no second sample even for another slot.
    assert post(client, "billing/status", token=again)["trial_days"] == 0
    assert post(client, "billing/status", token=other)["trial_days"] == 0
    assert post(client, "billing/status", token=again)["tier"] == "pro"
    assert post(client, "billing/status", token=other)["tier"] == "free"
    assert a not in str(stripe.calls) and b not in str(stripe.calls)
    for action in ["start", "drain", "manual"]:
        res = client.post(
            API + "admin/1",
            headers={"Authorization": "Bearer test-admin"},
            json={"action": action},
        )
        assert res.status_code == 403
