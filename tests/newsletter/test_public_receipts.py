"""Public Demo tests use isolated PostgreSQL and an in-memory Resend endpoint."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest

from hotrank.newsletter import archive, proof, queue, readers, samples
from hotrank.newsletter.demo import BASE, Pilot
from hotrank.newsletter.sandbox import Rejected

ADMIN = "proof@example.org"


class Provider:
    def __init__(self):
        self.messages = {}
        self.receipts = {}
        self.checks = []

    def __call__(self, req):
        if req.method == "GET":
            rid = req.url.path.rsplit("/", 1)[1]
            self.checks.append(rid)
            return httpx.Response(200, json=self.receipts[rid])
        rid = str(uuid4())
        body = json.loads(req.content)
        assert len(body["to"]) == 1
        self.messages[rid] = body
        self.receipts[rid] = {"id": rid, "to": body["to"], "last_event": "delivered"}
        return httpx.Response(200, json={"id": rid})


@pytest.fixture
def provider(store):
    service = Provider()
    store.base = BASE
    store.auto_send = True
    store.transport = Pilot(
        store, "re_mock", ADMIN, public=True, transport=httpx.MockTransport(service)
    )
    return service


def apply(store, address):
    prefs = {"slot": "both", "format": "light", "weekdays": False, "lang": "zh"}
    with store.tx() as cur:
        cur.execute(
            "INSERT INTO subscribers(email, status, created_at) VALUES (%s, 'pending', %s) RETURNING id",
            (address, store.now()),
        )
        sid = cur.fetchone()["id"]
        return sid, readers.issue_token(cur, store, sid, "confirm", preferences=prefs)


def suppressed(store):
    with store.tx() as cur:
        cur.execute(
            "SELECT email,suppressed FROM subscribers WHERE suppressed IS NOT NULL"
        )
        return {row["email"]: row["suppressed"] for row in cur.fetchall()}


def test_notices_are_bound_to_one_live_token_and_recipient(store, provider):
    pilot = store.transport
    left, a = apply(store, "left@example.org")
    right, b = apply(store, "right@example.org")

    def submit(pair):
        sid, token = pair
        return pilot.send_notice(sid, "confirm", token, "zh")

    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(submit, [(left, a), (right, b)]))
    for rid, name, token in zip(ids, ("left", "right"), (a, b)):
        msg = provider.messages[rid]
        assert msg["to"] == [name + "@example.org"]
        assert f"{BASE}/#live/confirm/{token}" in msg["text"]
    assert pilot.recipient == ADMIN
    for sid, purpose, token in [
        (left, "confirm", a),
        (left, "confirm", b),
        (right, "manage", b),
        (right, "confirm", "invalid"),
    ]:
        with pytest.raises(Rejected):
            pilot.send_notice(sid, purpose, token, "zh")
    for target in ("left@example.org", ADMIN):
        with pytest.raises(Rejected):
            pilot.send(proof.message(target, "direct"))
    assert len(provider.messages) == 2


def test_full_sample_and_late_complaint_only_affect_the_intended_reader(
    store, client, provider
):
    pilot = store.transport
    issue = archive.publish(store, samples.issue(3))
    sid, token = apply(store, "left@example.org")
    other, untouched = apply(store, "right@example.org")
    confirm_id = pilot.send_notice(sid, "confirm", token, "zh")
    assert client.post("/api/press/confirm", json={"token": token}).status_code == 200
    with store.tx() as cur:
        cur.execute(
            "SELECT resend_id FROM deliveries WHERE kind='first' AND subscriber_id=%s",
            (sid,),
        )
        sample_id = cur.fetchone()["resend_id"]
        manage = readers.issue_token(cur, store, sid, "manage")
    manage_id = pilot.send_notice(sid, "manage", manage, "en")
    assert "Confirm" not in provider.messages[manage_id]["subject"]
    assert "Manage" in provider.messages[manage_id]["subject"]
    assert "List-Unsubscribe" in provider.messages[sample_id]["headers"]
    assert all(msg["to"] == ["left@example.org"] for msg in provider.messages.values())
    assert pilot.reconcile() == 1
    assert set(provider.checks) == {confirm_id, sample_id, manage_id}
    assert pilot.reconcile() == 0 and len(provider.checks) == 3
    with pytest.raises(ValueError, match="sample_only"):
        queue.start(store, issue)
    with pytest.raises(ValueError, match="sample_only"):
        queue.extra(store, issue, subscriber_id=sid, reason="duplicate")
    provider.receipts[sample_id]["last_event"] = "complained"
    store.freeze(store.now() + timedelta(hours=6))
    assert pilot.reconcile(issue) == 1
    assert suppressed(store) == {"left@example.org": "complaint"}
    with store.tx() as cur:
        manage = readers.issue_token(cur, store, sid, "manage")
    with pytest.raises(Rejected):
        pilot.send_notice(sid, "manage", manage, "en")
    assert pilot.send_notice(other, "confirm", untouched, "en")
    assert queue.run_one(store, only=queue.extra(store, issue))
    assert list(provider.messages.values())[-1]["to"] == [ADMIN]


def test_notice_checks_both_id_and_address_and_remembers_late_bounces(store, provider):
    pilot = store.transport
    sid, raw = apply(store, "left@example.org")
    rid = pilot.send_notice(sid, "confirm", raw, "zh")
    assert pilot.reconcile() == 0
    provider.receipts[rid].update(last_event="bounced", to=["right@example.org"])
    store.freeze(store.now() + timedelta(minutes=3))
    assert pilot.reconcile() == 0 and not suppressed(store)
    provider.receipts[rid].update(to=["left@example.org"], id=str(uuid4()))
    store.freeze(store.now() + timedelta(minutes=3))
    assert pilot.reconcile() == 0 and not suppressed(store)
    provider.receipts[rid].update(id=rid)
    store.freeze(store.now() + timedelta(minutes=3))
    assert pilot.reconcile() == 1 and suppressed(store) == {
        "left@example.org": "bounced"
    }
    assert pilot.reconcile() == 0 and len(provider.checks) == 4


def test_parallel_notice_attempts_share_one_persistent_budget(store, provider):
    pilot = store.transport
    jobs = [apply(store, f"person{i}@example.org") for i in range(4)]
    now = store.now()
    with store.tx() as cur:
        cur.execute(
            "INSERT INTO events(action,created_at) SELECT 'pilot_send', %s FROM generate_series(1,99)",
            (now,),
        )
        assert pilot.budget_available(cur, now)

    def submit(job):
        sid, token = job
        try:
            return pilot.send_notice(sid, "confirm", token, "en")
        except Rejected:
            return None

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(submit, jobs))
    assert len(provider.messages) == 1 and results.count(None) == 3
    with store.tx() as cur:
        assert not pilot.budget_available(cur, now)
        assert pilot.budget_available(cur, now + timedelta(days=1))
