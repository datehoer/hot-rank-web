import re

import pytest

from hotrank.newsletter import archive, queue, samples
from hotrank.newsletter.sandbox import Rejected

from .test_queue import API, apply, confirm, jobs

ADMIN = API + "admin"


def test_admin_workflow_and_counts(client, store, inbox):
    confirm(client, apply(client, inbox, "verified"))
    iid = archive.publish(store, samples.issue(3))
    url = f"{ADMIN}/{iid}"
    store.admin_key = "sandbox-test"
    headers = {"Authorization": "Bearer " + store.admin_key}
    for auth in ({}, {"Authorization": "Bearer wrong"}):
        for path in (ADMIN, url):
            assert client.get(path, headers=auth).status_code == 401
        assert client.post(url, json={"action": "test"}, headers=auth).status_code == 401
    assert not jobs(store, iid)
    assert (
        client.post(
            url, json={"action": "start"}, headers={**headers, "Origin": "https://example.test"}
        ).status_code
        == 403
    )

    def act(action, code=200, **params):
        res = client.post(url, headers=headers, json=dict(action=action, **params))
        assert res.status_code == code, res.text
        return res.json().get("count")

    assert act("test") == 1
    assert inbox.messages()[-1]["To"] == "proof@example.test"
    assert act("start") == 1 and act("start") == 0
    assert act("pause") == 1 and act("drain") == 0
    assert act("resume") == 1
    smtp = store.transport

    class Refusal:
        def send(self, msg):
            raise Rejected(False)

    store.transport = Refusal()
    assert act("drain") == 1
    summary = client.get(ADMIN, headers=headers).json()["issues"][0]
    assert summary["failed"] == summary["expected"] == summary["tests"] == 1
    assert summary["submitted"] == summary["received"] == 0
    job = client.get(url, headers=headers).json()["deliveries"][0]
    assert job["email"] == "v***@example.test" and job["reason"] == "rejected"
    store.transport = smtp
    assert act("retry", delivery_id=job["id"]) == 1
    act("retry", 409, delivery_id=job["id"])
    assert act("reconcile") == 2
    links = inbox.messages()[-1].get_body(("plain",)).get_content()
    token = re.search(r"#live/feedback/([\w-]+)", links)[1]
    for rating in (3, 1):
        assert client.post(API + "feedback", json={"token": token, "rating": rating}).status_code == 200
    client.get(API + f"issues/{iid}/pdf")
    for reason in [" ", "mail@example.test", "http://example.test/"]:
        act("manual", 409, subscriber_id=job["subscriber_id"], reason=reason)
    assert act("manual", subscriber_id=job["subscriber_id"], reason="reader requested another copy") == 1
    assert act("reconcile") == 1
    summary = client.get(ADMIN, headers=headers).json()["issues"][0]
    assert summary["manual"] == summary["tests"] == summary["received"] == summary["submitted"] == 1
    assert summary["downloads"] == 1 and summary["ratings"] == [1, 0, 0]
    assert summary["expected"] == 1 and summary["failed"] == 0
    data = client.get(url, headers=headers)
    assert "verified@example.test" not in data.text and token not in data.text
    assert any(e["reason"] == "reader requested another copy" for e in data.json()["events"])
    assert len(data.json()["deliveries"]) == len(inbox.messages()) - 1 == 3
    assert client.get(ADMIN + "?end=2026-12-16", headers=headers).json()["issues"] == []
    assert client.get(ADMIN + "?start=2026-12-18&end=2026-12-17", headers=headers).status_code == 422
    archive.withdraw(store, iid)
    act("start", 409)
    act("test", 409)
    with pytest.raises(ValueError):
        archive.publish(store, samples.issue(4, bad=True))
    assert client.get(ADMIN, headers=headers).json()["rejections"][0]["reason"] == "not_validated"


def test_publication_after_private_stage_and_withdraw(store, client, inbox):
    iid = archive.publish(store, samples.issue(3), public=False)
    archive.publish(store, samples.issue(2))
    confirm(client, apply(client, inbox, "staged"))
    assert queue.drain(store) == 1
    assert archive.publish(store, samples.issue(3)) == iid
    assert queue.start(store, iid) == 1
    archive.withdraw(store, iid)
    assert queue.drain(store) == 0
    assert jobs(store, iid)[0]["status"] == "skipped"
