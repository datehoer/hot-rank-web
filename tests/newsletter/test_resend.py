"""Provider tests must never read real account credentials or send traffic."""

import base64
import json
from datetime import UTC
from uuid import uuid4

import httpx
import pytest

from hotrank.newsletter import proof, samples
from hotrank.newsletter.resend import Resend, Uncertain, payload, private_value
from hotrank.newsletter.sandbox import Rejected

BOX = "proof@example.org"
ID = str(uuid4())


def adapter(handler):
    return Resend("re_mock", BOX, transport=httpx.MockTransport(handler))


def test_one_proof(tmp_path):
    calls = []

    def handler(req):
        calls.append(req.method)
        assert req.url.host == "api.resend.com" and req.url.scheme == "https"
        assert req.headers["Authorization"] == "Bearer re_mock"
        if req.method == "GET":
            assert req.url.path == "/emails/" + ID
            return httpx.Response(200, json={"id": ID, "to": [BOX], "last_event": "delivered"})
        assert req.url.path == "/emails"
        body = json.loads(req.content)
        assert body["to"] == [BOX] and "newsletter@email.hotday.uk" in body["from"]
        assert req.headers["Idempotency-Key"] == "hotday/" + body["tags"][0]["value"]
        assert "测试样刊" in body["subject"]
        assert "未为你开通订阅" in body["text"] and "未为你开通订阅" in body["html"]
        for value in ("127.0.0.1", "hotday.test", "模型费用", "内部试读", "re_mock"):
            assert value not in str(body)
        jpg, pdf = body["attachments"]
        assert "cid:" + jpg["content_id"] in body["html"]
        assert base64.b64decode(jpg["content"]) == samples.issue(3)["cover"]
        assert base64.b64decode(pdf["content"]) == samples.issue(3)["pdf"]
        return httpx.Response(200, json={"id": ID})

    provider = adapter(handler)
    assert proof.run(tmp_path, provider) == "not_started"
    assert proof.run(tmp_path, provider, True) == "accepted"
    assert proof.run(tmp_path, provider, True) == "delivered"
    assert calls == ["POST", "GET"]
    for f in tmp_path.iterdir():
        assert BOX not in f.read_text() and "re_mock" not in f.read_text()


def test_fail_closed(tmp_path):
    def fail(_):
        pytest.fail("no request permitted")

    provider = adapter(fail)
    m = proof.message("someone@example.org", "test")
    with pytest.raises(Rejected):
        provider.send(m)
    m = proof.message(BOX, "test")
    m["Bcc"] = "someone@example.org"
    with pytest.raises(Rejected):
        provider.send(m)
    del m["Bcc"]
    m["List-Unsubscribe"] = "<http://127.0.0.1/one-click>"
    with pytest.raises(ValueError):
        payload(m, BOX)
    path = tmp_path / "config"
    path.write_text("stub")
    path.chmod(0o644)
    with pytest.raises(ValueError):
        private_value(path)


@pytest.mark.parametrize("code", [200, 302, 403, 408, 409, 429, 500, None])
def test_uncertain_and_rejected(tmp_path, code):
    def handler(req):
        if code is None:
            raise httpx.ReadTimeout("after send")
        return httpx.Response(
            code,
            headers={"Location": "https://example.com"},
            json={"message": "private"},
        )

    provider = adapter(handler)
    with pytest.raises(Rejected if code in (403, 429) else Uncertain) as caught:
        proof.run(tmp_path, provider, True)
    assert "private" not in str(caught.value)
    assert proof.run(tmp_path, provider, True) == "locked"


def signed(client, secret, kind, data, *, event_id=None, stale=False, wrong=False):
    from datetime import datetime, timedelta

    from standardwebhooks import Webhook

    at = datetime.now(UTC) - timedelta(hours=int(stale))
    raw = json.dumps({"type": kind, "data": data, "created_at": at.isoformat()}).encode()
    mid = event_id or "msg_" + uuid4().hex
    sig = Webhook(secret).sign(mid, at, raw)
    return client.post(
        "/api/press/webhooks/resend",
        content=raw + b" " if wrong else raw,
        headers={"svix-signature": sig, "svix-id": mid, "svix-timestamp": str(int(at.timestamp()))},
    )


@pytest.mark.parametrize("lost", [True, False])
def test_resend_receipts(store, client, inbox, lost):
    import secrets

    from fastapi.testclient import TestClient

    from hotrank.newsletter import archive, queue
    from hotrank.newsletter.app import create_app

    from .test_queue import apply, confirm, jobs

    token = apply(client, inbox, "proof")
    manage = confirm(client, token)
    with store.tx() as cur:
        cur.execute("UPDATE subscribers SET email=%s", (BOX,))
    issue = archive.publish(store, samples.issue(3))
    assert queue.start(store, issue) == 1
    store.base = "https://news.example.org"
    payloads = []

    def post(req):
        payloads.append(json.loads(req.content))
        if lost:
            raise httpx.ReadTimeout("late")
        return httpx.Response(200, json={"id": ID})

    store.transport = adapter(post)
    assert queue.drain(store) == 1
    job = jobs(store, issue)[0]
    assert job["status"] == ("unknown" if lost else "submitted")
    assert job["resend_id"] == (None if lost else ID)
    assert "List-Unsubscribe-Post" in payloads[0]["headers"]
    assert "hotday.test" not in str(payloads[0])
    assert client.post("/api/press/webhooks/resend").status_code == 404
    data = {"email_id": ID, "to": [BOX], "tags": {"hd_ref": job["resend_ref"]}}
    secret = "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()
    with TestClient(create_app(store, webhook_secret=secret)) as api:
        assert signed(api, secret, "email.delivered", data, wrong=True).status_code == 400
        assert signed(api, secret, "email.delivered", data, stale=True).status_code == 400
        assert signed(api, secret, "email.delivered", dict(data, to=["other@example.org"])).status_code == 200
        assert jobs(store, issue)[0]["status"] == job["status"]
        assert signed(api, secret, "email.delivery_delayed", data).status_code == 200
        assert jobs(store, issue)[0]["status"] == "delayed"
        assert queue.drain(store) == 0
        for _ in range(2):
            assert signed(api, secret, "email.delivered", data, event_id="msg_same").status_code == 200
        signed(api, secret, "email.delivery_delayed", data)
        assert jobs(store, issue)[0]["status"] == "received"
        assert jobs(store, issue)[0]["resend_id"] == ID
        summary = client.post("/api/press/manage", json={"action": "view", "token": manage}).json()
        assert summary["received"] == 1
        after = archive.publish(store, samples.issue(4))
        assert queue.start(store, after) == 1
        if lost:
            signed(api, secret, "email.complained", data)
        else:
            signed(api, secret, "email.bounced", dict(data, bounce={"type": "Permanent"}))
        assert jobs(store, issue)[0]["status"] == ("complaint" if lost else "bounced")
        assert jobs(store, after)[0]["status"] == "skipped"
        assert queue.drain(store) == 0 and len(payloads) == 1


def test_press_export(store, tmp_path, cli):
    from hotrank.newsletter.ready import consume

    from .test_queue import jobs

    folder = tmp_path / "013"
    run = folder / "final/D2/run"
    (run / "briefing").mkdir(parents=True)
    data = samples.issue(3)
    stamp = {k: data[k] for k in ("number", "slot", "date")}
    metrics = {**stamp, "status": "ready", "run": "final/D2/run", "articles": 8, "sender": "internal"}
    for index, article in enumerate(data["items"]):
        article["id"] = f"story-{index}"
    (run / "issue.json").write_text(json.dumps({**stamp, "articles": data["items"]}))
    (folder / "metrics.json").write_text(json.dumps(metrics))
    (run / "briefing/digest.json").write_text(json.dumps({**stamp, "items": data["items"]}))
    (folder / "HotDay-013.pdf").write_bytes(data["pdf"])
    (run / "edition.pdf").write_bytes(data["pdf"])
    for flag in (True, False):
        (run / "report.json").write_text(json.dumps({"status": "verified", "need_review": flag}))
        if flag:
            with pytest.raises(ValueError, match="editorial_review_required"):
                consume(store, folder, enable_batch=True)
    assert "Issue id 1" in cli("import-ready", str(folder), "--enqueue")
    assert consume(store, folder, enable_batch=True) == 1
    assert not jobs(store, 1)
    with store.tx() as cur:
        cur.execute("SELECT count(*) AS n FROM batches")
        assert cur.fetchone()["n"] == 1
        cur.execute("SELECT * FROM issues")
        row = cur.fetchone()
        assert bytes(row["pdf"]) == data["pdf"] and "internal" not in str(row)
    digest = run / "briefing/digest.json"
    original = digest.read_bytes()
    digest.write_text(json.dumps({**stamp, "items": list(reversed(data["items"]))}))
    with pytest.raises(ValueError, match="stale_digest"):
        consume(store, folder)
    digest.write_bytes(original)
    report = run / "report.json"
    report.write_text(json.dumps({"status": "verified", "included": []}))
    with pytest.raises(ValueError, match="report_mismatch"):
        consume(store, folder)
    report.write_text(json.dumps({"status": "verified", "included": [a["id"] for a in data["items"]]}))
    (run / "edition.pdf").write_bytes(b"stale")
    with pytest.raises(ValueError, match="pdf_mismatch"):
        consume(store, folder)
    (folder / "metrics.json").write_text(json.dumps({**metrics, "run": "../secrets"}))
    with pytest.raises(ValueError, match="invalid_run"):
        consume(store, folder)


@pytest.mark.parametrize("scenario", ["changed", "sent", "timeout", "unsubscribe", "paused"])
def test_approved_broadcast(store, client, inbox, scenario):
    from hotrank.newsletter import archive, queue
    from hotrank.newsletter.broadcast import Broadcasts
    from hotrank.newsletter.receipts import apply_event

    from .test_queue import apply, confirm, jobs, manage

    readers = {x: confirm(client, apply(client, inbox, x)) for x in ("left", "right")}
    issue = archive.publish(store, samples.issue(3))
    assert queue.start(store, issue) == 2
    store.base = "https://news.hotday.uk"
    segment, bid = str(uuid4()), str(uuid4())
    audience = {x + "@example.test": str(uuid4()) for x in readers}
    tx = []

    def handler(r):
        tx.append(r.url.path)
        if r.url.path == "/contacts":
            assert r.url.params["segment_id"] == segment
            contacts = [{"id": cid, "email": email, "unsubscribed": False} for email, cid in audience.items()]
            if scenario == "changed" and tx.count("/contacts") == 2:
                contacts.pop()
            return httpx.Response(200, json={"data": contacts, "has_more": False})
        if r.url.path == "/broadcasts":
            doc = json.loads(r.content)
            assert doc["send"] is False and doc["segment_id"] == segment
            for part in ("html", "text"):
                assert "{{{RESEND_UNSUBSCRIBE_URL}}}" in doc[part]
                assert "https://news.hotday.uk/api/press/issues/1/pdf" in doc[part]
                assert "@example.test" not in doc[part]
            if scenario == "paused":
                manage(client, readers["left"], "pause", days=7)
            return httpx.Response(200, json={"id": bid})
        assert r.url.path == f"/broadcasts/{bid}/send"
        if scenario == "timeout":
            raise httpx.ReadTimeout("after acceptance")
        return httpx.Response(200, json={"id": bid})

    api = Broadcasts("re_mock", transport=httpx.MockTransport(handler))

    def go():
        return api.dispatch(store, issue, segment, frozenset(audience))

    if scenario in ("changed", "paused"):
        with pytest.raises(ValueError, match="(draft|eligibility)_changed"):
            go()
        assert not any(path.endswith("/send") for path in tx)
        return
    if scenario == "timeout":
        with pytest.raises(Uncertain):
            go()
        assert all(j["status"] == "unknown" for j in jobs(store, issue))
    else:
        assert go() == 2
    assert go() == queue.drain(store) == 0 and tx.count(f"/broadcasts/{bid}/send") == 1
    target = "left@example.test"
    event = {"type": "email.delivered", "data": {"to": [target], "email_id": ID, "broadcast_id": bid}}
    assert apply_event(store, event, "one")
    assert not apply_event(store, event, "two")
    assert sum(j["status"] == "received" for j in jobs(store, issue)) == 1
    if scenario == "unsubscribe":
        next_id = archive.publish(store, samples.issue(4))
        assert queue.start(store, next_id) == 2
        stop = {
            "type": "contact.updated",
            "data": {"id": audience[target], "email": target, "unsubscribed": True},
            "created_at": store.now().isoformat(),
        }
        assert apply_event(store, stop, "stop")
        assert not apply_event(store, stop, "stop")
        assert [j["status"] for j in jobs(store, next_id)] == ["skipped", "queued"]
