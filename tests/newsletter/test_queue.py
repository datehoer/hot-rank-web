import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from hotrank.newsletter import archive, queue, samples
from hotrank.newsletter.sandbox import Rejected

API = "/api/press/"


def apply(client, inbox, name, **prefs):
    address = name + "@example.test"
    response = client.post(API + "subscribe", json=dict(email=address, **prefs))
    assert response.status_code == 202
    mail = inbox.messages()[-1]
    assert mail["To"] == address
    return re.search(r"#live/confirm/([\w-]+)", mail.get_body(("plain",)).get_content())[1]


def confirm(client, token):
    response = client.post(API + "confirm", json={"token": token})
    assert response.status_code == 200
    return response.json()["manage"]


def manage(client, token, action, **kwargs):
    response = client.post(API + "manage", json=dict(token=token, action=action, **kwargs))
    assert response.status_code == 200
    return response.json()


def jobs(store, issue_id):
    with store.tx() as cur:
        cur.execute("SELECT * FROM deliveries WHERE issue_id=%s ORDER BY id", (issue_id,))
        return cur.fetchall()


def test_friday_saturday(store, client, inbox):
    # Wednesday + Thursday, first copies delivered before the Friday run.
    for i in range(4):
        archive.publish(store, samples.issue(i))
    readers = {}
    for name in "abcdefgh":
        raw = apply(
            client,
            inbox,
            name,
            slot={"b": "morning", "c": "evening"}.get(name, "both"),
            weekdays=name == "d",
            format="full" if name == "a" else "light",
        )
        if name != "e":
            readers[name] = confirm(client, raw)
    assert queue.drain(store) == 7
    messages = inbox.messages()
    assert len(messages) == 15
    assert [m["To"] for m in messages[8:]] == [x + "@example.test" for x in "abcdfgh"]
    assert next(iter(messages[8].iter_attachments())).get_content() == samples.issue(3)["pdf"]
    assert "早刊" in messages[9]["Subject"]
    assert queue.receipt(store, str(messages[-1]["Message-ID"]), "bounced", "local-bounce")
    assert queue.reconcile(store, inbox) == 6
    manage(client, readers["f"], "pause", days=7)
    manage(client, readers["g"], "unsubscribe")
    admin = API + "admin"
    store.admin_key = "local-tests"
    headers = {"Authorization": "Bearer " + store.admin_key}
    counts = client.get(admin, headers=headers).json()["counts"]
    assert counts == {
        "total": 8,
        "confirmed": 7,
        "active": 4,
        "morning": 3,
        "evening": 3,
        "added": 7,
        "paused": 1,
        "unsubscribed": 1,
        "suppressed": 1,
    }
    base = store.now()
    for i, (hours, names) in enumerate(((12, "abd"), (24, "acd"), (36, "ab")), 4):
        store.freeze(base + timedelta(hours=hours))
        manifest = samples.issue(i)
        issue = archive.publish(store, manifest)
        summary = client.get(admin, headers=headers).json()["issues"][0]
        assert summary["estimate"] == len(names)
        with ThreadPoolExecutor(2) as pool:
            assert sum(pool.map(lambda _, current=issue: queue.start(store, current), range(2))) == len(
                names
            )
            assert sum(pool.map(lambda _: queue.drain(store), range(2))) == len(names)
        assert queue.reconcile(store, inbox) == len(names)
        assert queue.reconcile(store, inbox) == 0
        assert [m["To"] for m in inbox.messages()[-len(names) :]] == [n + "@example.test" for n in names]
        assert all(j["status"] == "received" and j["kind"] == "regular" for j in jobs(store, issue))
        summary = client.get(admin, headers=headers).json()["issues"][0]
        assert summary["submitted"] == summary["received"] == summary["expected"] == len(names)
        assert (
            archive.publish(store, manifest) == archive.publish(store, dict(manifest, version=2)) == issue
        )
        assert queue.start(store, issue) == queue.drain(store) == 0
    assert len(inbox.messages()) == 15 + 8
    store.freeze(base + timedelta(days=4))
    monday = archive.publish(store, samples.issue(10))
    assert queue.start(store, monday) == 3


def test_racing_confirmation_publication(store, client, inbox):
    token = apply(client, inbox, "race")

    def publish():
        issue = archive.publish(store, samples.issue())
        queue.start(store, issue)
        return issue

    with ThreadPoolExecutor(2) as pool:
        publication = pool.submit(publish)
        confirmed = pool.submit(confirm, client, token)
        issue = publication.result()
        confirmed.result()
    assert len(jobs(store, issue)) == queue.drain(store) == 1
    assert len(inbox.messages()) == 2


def test_recheck_before_handoff_and_expiry(store, client, inbox):
    tokens = [confirm(client, apply(client, inbox, n)) for n in "abc"]
    first = archive.publish(store, samples.issue(3))
    assert queue.start(store, first) == 3
    queue.pause(store, first, True)
    assert queue.drain(store) == 0
    manage(client, tokens[0], "pause", days=7)
    manage(client, tokens[1], "unsubscribe")
    manage(client, tokens[2], "preferences", slot="morning")
    queue.pause(store, first, False)
    assert queue.drain(store) == 1
    assert [j["reason"] for j in jobs(store, first)] == ["paused", "unsubscribed", "slot"]
    during = archive.publish(store, samples.issue(5))
    store.freeze(store.now() + timedelta(days=7))
    assert queue.start(store, during) == 0
    after = archive.publish(store, samples.issue(17))
    assert queue.start(store, after) == queue.drain(store) == 1
    assert inbox.messages()[-1]["To"] == "a@example.test"
    assert len(inbox.messages()) == 4


def test_crash_and_lost_response(store, client, inbox):
    for name in "ab":
        confirm(client, apply(client, inbox, name))
    iid = archive.publish(store, samples.issue())
    queue.start(store, iid)
    smtp = store.transport

    class Fault:
        def send(self, msg):
            smtp.send(msg)
            if msg["To"] == "a@example.test":
                raise SystemExit(1)
            raise TimeoutError()

    store.transport = Fault()
    with pytest.raises(SystemExit):
        queue.run_one(store)
    assert queue.drain(store) == 1
    store.transport = smtp
    assert queue.drain(store) == 0
    rows = jobs(store, iid)
    assert [j["status"] for j in rows] == ["unknown", "unknown"]
    with pytest.raises(ValueError):
        queue.retry(store, rows[0]["id"])
    with pytest.raises(ValueError):
        queue.extra(store, iid, rows[0]["subscriber_id"], "investigation")
    assert queue.reconcile(store, inbox) == 2
    mid = rows[0]["message_id"]
    assert not queue.receipt(store, mid, "delayed", "late")
    assert queue.receipt(store, mid, "complaint", "complaint-1")
    assert not queue.receipt(store, mid, "complaint", "complaint-1")
    assert queue.start(store, archive.publish(store, samples.issue(1))) == 1
    assert len(inbox.messages()) == 4


def test_limited_temporary_retries_and_permanent_failure(store, inbox, client):
    confirm(client, apply(client, inbox, "a"))
    iid = archive.publish(store, samples.issue())
    queue.start(store, iid)

    class Refused:
        def send(self, msg):
            raise Rejected(True)

    smtp = store.transport
    store.transport = Refused()
    for interval in (1, 5):
        assert queue.drain(store) == 1
        assert jobs(store, iid)[0]["status"] == "delayed"
        assert queue.drain(store) == 0
        store.freeze(store.now() + timedelta(minutes=interval))
    assert queue.drain(store) == 1
    row = jobs(store, iid)[0]
    assert row["status"] == "failed" and row["attempts"] == 3
    store.transport = smtp
    queue.retry(store, row["id"])
    assert queue.drain(store) == 1
    assert len(inbox.messages()) == 2
    with pytest.raises(ValueError):
        queue.retry(store, row["id"])
    mid = jobs(store, iid)[0]["message_id"]
    assert queue.receipt(store, mid, "delayed", "delay")
    assert queue.drain(store) == 0
    assert queue.receipt(store, mid, "received", "received")
    assert not queue.receipt(store, mid, "delayed", "delay-2")


def test_slow_validation_uses_publication_time(store, inbox, client, monkeypatch):
    token = apply(client, inbox, "during-validation")
    validate = archive._validate

    def approve(*args):
        result = validate(*args)
        store.freeze(store.now() + timedelta(minutes=1))
        confirm(client, token)
        return result

    monkeypatch.setattr(archive, "_validate", approve)
    iid = archive.publish(store, samples.issue(4))
    assert queue.start(store, iid) == queue.drain(store) == 1
    assert len(inbox.messages()) == 2


def test_no_retry_after_manual_copy_or_pause(store, inbox, client):
    class Reject:
        def send(self, msg):
            raise Rejected(False)

    friday = archive.publish(store, samples.issue(4))
    archive.publish(store, samples.issue(8))  # Sunday
    store.freeze(store.now() + timedelta(days=4))
    controls = [confirm(client, apply(client, inbox, name, weekdays=True)) for name in "ab"]
    smtp = store.transport
    store.transport = Reject()
    assert queue.drain(store) == 2
    a, b = jobs(store, friday)
    store.transport = smtp
    queue.extra(store, friday, a["subscriber_id"], "requested by reader")
    assert queue.drain(store) == 1
    with pytest.raises(ValueError):
        queue.retry(store, a["id"])
    manage(client, controls[1], "pause", days=7)
    store.freeze(store.now() + timedelta(days=8))
    queue.retry(store, b["id"])
    assert queue.drain(store) == 1
    assert jobs(store, friday)[1]["status"] == "skipped"
    assert len(inbox.messages()) == 3


def test_no_repeat_after_data_accepted(store, inbox, client):
    from hotrank.newsletter.sandbox import Inbox

    class LateError(Inbox):
        async def handle_QUIT(self, server, session, envelope):
            return "421 Server shutting down"

    confirm(client, apply(client, inbox, "accepted"))
    iid = archive.publish(store, samples.issue(3))
    queue.start(store, iid)
    with LateError(inbox.directory).listen() as server:
        store.transport = server
        assert queue.drain(store) == 1
        assert jobs(store, iid)[0]["status"] == "submitted"
        store.freeze(store.now() + timedelta(hours=1))
        assert queue.drain(store) == 0
        assert len(inbox.messages()) == 2


def test_two_cli_processes_and_restart(store, inbox, client, cli):
    for name in ("left", "right"):
        confirm(client, apply(client, inbox, name))
    iid = archive.publish(store, samples.issue(0))

    def run(_):
        return cli("send", str(iid))

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(run, range(2)))
    assert "Processed 0" in run(None)
    assert [j["attempts"] for j in jobs(store, iid)] == [1, 1]
    assert len(inbox.messages()) == 4
    assert queue.reconcile(store, inbox) == 2
