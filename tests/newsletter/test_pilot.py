import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from hotrank.newsletter import queue
from hotrank.newsletter.app import create_app, mount_reader
from hotrank.newsletter.demo import Pilot, seed
from hotrank.newsletter.sandbox import Rejected


def test_isolation_and_delivery(store):
    rid = str(uuid4())
    address = "reader@example.org"
    messages = []

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"id": rid, "to": [address], "last_event": "delivered"})
        body = json.loads(request.content)
        assert body["to"] == [address]
        messages.append(body)
        return httpx.Response(200, json={"id": rid})

    transport = Pilot(store, "re_mock", address, transport=httpx.MockTransport(handler))
    store.transport = transport
    store.base = "https://press-demo.hotday.uk"
    store.auto_send = True
    store.admin_key = "sample"
    seed(store, 3)
    app = create_app(store)
    mount_reader(app, pilot=True)
    with TestClient(app) as c:
        assert 'data-pilot="on"' in c.get("/").text
        assert c.get("/api/press/admin").status_code == 401
        for route in ("subscribe", "request-management"):
            assert c.post("/api/press/" + route, json={"email": "other@example.org"}).status_code == 403
        with store.tx() as cur:
            cur.execute("SELECT 1 FROM subscribers")
            assert not cur.fetchall()
        assert not messages
        assert c.post("/api/press/subscribe", json={"email": address, "format": "full"}).status_code == 202
        token = messages[0]["text"].split(store.base + "/#live/confirm/")[1].split()[0]
        response = c.post("/api/press/confirm", json={"token": token})
        assert response.status_code == 200 and len(messages) == 2
        assert "012" in messages[1]["subject"] and "List-Unsubscribe" in messages[1]["headers"]
        assert queue.drain(store) == 0
        assert transport.reconcile() == 1 and transport.reconcile() == 0
        assert c.post(
            "/api/press/manage", json={"token": response.json()["manage"], "action": "unsubscribe"}
        ).is_success
        seed(store, 4)
        assert c.get("/api/press/issues/latest").json()["number"] == "013"
        assert len(messages) == 2
        with store.tx() as cur:
            cur.execute(
                "INSERT INTO events(action,created_at) SELECT 'pilot_send',%s FROM generate_series(1,13)",
                (store.now(),),
            )
        from hotrank.newsletter.proof import message

        with pytest.raises(Rejected):
            transport.send(message(address, "check"))
        assert len(messages) == 2
