"""Email account flows use loopback mail and in-memory Stripe/Resend providers."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from hotrank.newsletter.account import COOKIE, COOKIE_PATH
from hotrank.newsletter.demo import BASE

from . import test_public_mail
from .test_readers import API, EMAIL, rows, token

public = test_public_mail.public
HEADER = "X-HotDay-Account"
ANONYMOUS = {"authenticated": False}


def post(client, path, expected=200, **data):
    result = client.post(API + path, json=data)
    assert result.status_code == expected, path
    return result.json()


def digits(text):
    return re.search(r"(?m)^[0-9]{6}\r?$", text)[0].strip()


def begin(client, inbox, email=EMAIL):
    result = post(client, "auth/start", 202, email=email)
    msg = inbox.messages()[-1]
    code = digits(msg.get_body(("plain",)).get_content())
    assert msg["To"] == email and code in msg.get_body(("html",)).get_content()
    assert result["request"] not in str(msg)
    return {**result, "code": code}


@pytest.fixture
def online(public):
    client, sent, stripe = public
    with TestClient(
        client.app, base_url="https://testserver", headers={"Origin": BASE}
    ) as api:
        yield api, sent, stripe


def login(api, sent, email="reader@example.org"):
    info = post(api, "auth/start", 202, email=email)
    auth = post(api, "auth/verify", **info, code=digits(sent[-1]["text"]))
    api.headers[HEADER] = auth["account_id"]
    return auth


def test_code_signin_does_not_subscribe_and_is_single_use(client, store, inbox):
    assert client.get(API + "auth/session").json() == ANONYMOUS
    assert client.post(API + "auth/start", json={"email": EMAIL}).status_code == 403
    client.headers["Origin"] = store.base
    proof = begin(client, inbox)
    db = rows(store, "SELECT * FROM reader_logins")[0]
    assert proof["request"] not in str(db) and "code" not in db
    assert db["attempts_left"] == 5
    store.migrate()
    result = post(client, "auth/verify", **proof)
    raw = client.cookies.get(COOKIE)
    assert (
        raw
        and raw not in str(result)
        and raw not in str(rows(store, "SELECT * FROM reader_sessions"))
    )
    assert result["authenticated"] and result["mail_status"] == "pending"
    assert result["membership"] is None and result["email"] == "r***@example.test"
    assert result["layout"] is None and result["reader"]["billing_enabled"] is False
    assert result["reader"]["email"] == result["email"] and EMAIL not in str(result)
    assert rows(store, "SELECT status, confirmed_at FROM subscribers") == [
        {"status": "pending", "confirmed_at": None}
    ]
    assert not rows(store, "SELECT * FROM reader_logins")
    assert not rows(store, "SELECT * FROM tokens")
    assert not rows(store, "SELECT * FROM deliveries")
    assert len(inbox.messages()) == 1
    assert post(client, "auth/verify", 400, **proof)["detail"] == "invalid_code"
    profile = client.get(API + "auth/session")
    assert profile.json() == result and profile.headers["Cache-Control"] == "no-store"
    assert COOKIE not in client.get(API + "issues/latest").request.headers.get(
        "cookie", ""
    )
    post(client, "auth/logout", 401)
    client.headers[HEADER] = result["account_id"]
    post(client, "auth/enroll", 503, plan="month")
    assert post(client, "auth/logout") == ANONYMOUS
    assert not rows(store, "SELECT * FROM reader_sessions") and not client.cookies.get(
        COOKIE
    )
    assert client.get(API + "auth/session").json() == ANONYMOUS
    post(client, "auth/manage", 401, action="view")


def test_replacement_attempts_expiry_and_concurrent_confirmation(client, store, inbox):
    client.headers["Origin"] = store.base
    first = begin(client, inbox)
    latest = begin(client, inbox)
    post(client, "auth/verify", 400, **first)
    wrong = "000001" if latest["code"] == "000000" else "000000"
    for _ in range(5):
        post(client, "auth/verify", 400, request=latest["request"], code=wrong)
    post(client, "auth/verify", 400, **latest)
    assert (
        rows(store, "SELECT attempts_left FROM reader_logins")[0]["attempts_left"] == 0
    )
    old = begin(client, inbox)
    with store.tx() as cur:
        cur.execute("UPDATE reader_logins SET expires_at=now()")
    post(client, "auth/verify", 400, **old)
    proof = begin(client, inbox)
    with ThreadPoolExecutor(2) as pool:
        outcomes = list(
            pool.map(
                lambda _: client.post(API + "auth/verify", json=proof).status_code,
                range(2),
            )
        )
    assert sorted(outcomes) == [200, 400]
    assert len(rows(store, "SELECT * FROM reader_sessions")) == 1
    with store.tx() as cur:
        cur.execute("UPDATE reader_sessions SET expires_at=now()")
    assert client.get(API + "auth/session").json() == ANONYMOUS


def test_public_code_limits_cookie_and_suppression(online, store):
    api, sent, _ = online
    data = {"email": "customer@example.org", "lang": "en"}
    post(api, "auth/start", 422, email=EMAIL)
    a = post(api, "auth/start", 202, **data)
    assert "Sign-in code" in sent[-1]["subject"] and "10 minutes" in sent[-1]["text"]
    assert a["request"] not in str(sent)
    assert rows(store, "SELECT count(*) FROM demo_notices")[0]["count"] == 1
    assert post(api, "subscribe", 429, **data)["detail"] == "mail_cooldown"
    r = api.post(API + "auth/verify", json={**a, "code": digits(sent[-1]["text"])})
    cookie = r.headers["set-cookie"]
    assert all(
        item in cookie
        for item in ["HttpOnly", "Secure", "Max-Age=2592000", "SameSite=lax"]
    )
    assert "Domain=" not in cookie and "Path=" + COOKIE_PATH in cookie
    store.freeze(store.now() + timedelta(minutes=1))
    with store.tx() as cur:
        cur.execute("UPDATE subscribers SET suppressed='bounced'")
    api.headers[HEADER] = r.json()["account_id"]
    assert (
        post(api, "auth/billing/checkout", 409, plan="month")["detail"]
        == "delivery_inactive"
    )
    assert not rows(store, "SELECT * FROM stripe_test_memberships")
    assert post(api, "auth/start", 202, **data)["request"]
    assert len(sent) == 1
    store.freeze(store.now() + timedelta(minutes=1))
    challenge = test_public_mail._solve(api.post(API + "auth/start", json=data))
    post(api, "auth/start", 202, **data, **challenge)
    assert len(sent) == 1
    assert post(api, "auth/start", 429, **data)["detail"] == "too_many_requests"


def test_account_rotation_and_same_origin(online, store):
    api, sent, _ = online
    first = login(api, sent)
    initial_cookie = api.cookies.get(COOKIE)
    other = login(api, sent, email="other@example.org")
    assert first["account_id"] != other["account_id"]
    assert api.cookies.get(COOKIE) != initial_cookie
    assert [
        r["account_id"] for r in rows(store, "SELECT account_id FROM reader_sessions")
    ] == [other["account_id"]]
    invalid = {
        "auth/layout": {"changes": {"dark": True}},
        "auth/enroll": {"plan": "sample"},
        "auth/manage": {"action": "view"},
        "auth/billing/status": {},
        "auth/billing/checkout": {"plan": "month"},
        "auth/billing/abandon": {},
        "auth/billing/renewal": {"cancel_at_period_end": True},
        "auth/logout": {},
    }
    for endpoint, body in invalid.items():
        stale = api.post(
            API + endpoint, json=body, headers={HEADER: first["account_id"]}
        )
        assert stale.status_code == 401
        wrong = api.post(
            API + endpoint, json=body, headers={"Origin": "https://other.example.org"}
        )
        assert wrong.status_code == 403
    assert api.get(API + "auth/session").json() == other
    assert len(sent) == 2


def test_layout_follows_reader_across_devices_and_account_switches(
    client, store, inbox
):
    client.headers["Origin"] = store.base
    post(client, "auth/layout", 401, changes={"dark": True})
    first = post(client, "auth/verify", **begin(client, inbox))
    client.headers[HEADER] = first["account_id"]
    layout = {
        "order": ["少数派", "B站", "Hacker News"],
        "hidden": ["B站"],
        "following": ["Hacker News"],
        "columns": 5,
        "wrap": True,
        "dark": True,
        "banner": False,
        "locale": "en",
    }
    initial = post(client, "auth/layout", initialize=True, changes=layout)
    assert initial == {"layout": layout}
    assert client.get(API + "auth/session").json() == {**first, "layout": layout}
    assert not rows(store, "SELECT * FROM deliveries")
    assert not rows(store, "SELECT * FROM stripe_test_memberships")
    assert len(inbox.messages()) == 1
    store.migrate()
    with TestClient(client.app, headers={"Origin": store.base}) as second:
        same = post(second, "auth/verify", **begin(second, inbox))
        second.headers[HEADER] = same["account_id"]
        assert same["account_id"] != first["account_id"] and same["layout"] == layout
        assert (
            post(second, "auth/layout", initialize=True, changes={"dark": False})
            == initial
        )
        # Explicit default values and empty lists must clear existing settings.
        changes = {"following": [], "dark": False, "columns": 0, "locale": "zh"}
        expected = {**layout, **changes}
        assert post(second, "auth/layout", changes=changes) == {"layout": expected}
        assert client.get(API + "auth/session").json()["layout"] == expected
        post(second, "auth/logout")
        post(second, "auth/layout", 401, changes={"order": []})
    other = post(client, "auth/verify", **begin(client, inbox, "other@example.test"))
    assert other["layout"] is None
    client.headers[HEADER] = other["account_id"]
    assert post(client, "auth/layout", changes={"columns": 6}) == {
        "layout": {
            "order": [],
            "hidden": [],
            "following": [],
            "columns": 6,
            "dark": False,
            "wrap": False,
            "banner": True,
            "locale": "zh",
        }
    }
    assert len(rows(store, "SELECT * FROM reader_layouts")) == 2


def test_layout_validates_patches_and_merges_concurrent_edits(online, store):
    api, sent, _ = online
    account = login(api, sent)
    for change in [
        {"following": ["name"] * 2},
        {"order": [""]},
        {"hidden": [" "]},
        {"hidden": ["a\x00b"]},
        {"order": ["x" * 121]},
        {"following": [str(n) for n in range(257)]},
        {"order": [123]},
        {"order": "board"},
        {"columns": "1"},
        {"columns": -1},
        {"columns": 7},
        {"columns": True},
        {"banner": 1},
        {"dark": None},
        {"wrap": "true"},
        {"locale": "fr"},
        {"email": "bad@example.org"},
        {"mail_status": "active"},
    ]:
        post(api, "auth/layout", 422, changes=change)
    post(api, "auth/layout", 422, changes={}, initialize="yes")
    post(api, "auth/layout", 422, changes={}, subscriber_id=1)
    assert api.get(API + "auth/session").json() == account
    updates = [{"order": ["x" * 120]}, {"following": [str(n) for n in range(256)]}]
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda patch: post(api, "auth/layout", changes=patch), updates))
    current = api.get(API + "auth/session").json()["layout"]
    assert current["order"] == updates[0]["order"]
    assert current["following"] == updates[1]["following"]
    assert not rows(store, "SELECT id FROM subscribers WHERE confirmed_at IS NOT NULL")


@pytest.mark.parametrize("mail_status", ["pending", "unsubscribed"])
def test_checkout_never_enrolls_reader(online, store, mail_status):
    api, sent, stripe = online
    login(api, sent)
    if mail_status == "unsubscribed":
        post(api, "auth/enroll", plan="sample")
        post(api, "auth/manage", action="unsubscribe")
    before = rows(store, "SELECT * FROM subscribers")
    assert before[0]["status"] == mail_status
    checkout = post(api, "auth/billing/checkout", plan="year")
    assert api.get(API + "auth/session").json()["mail_status"] == mail_status
    assert post(api, "auth/billing/checkout", plan="year") == checkout
    assert len(stripe.checkouts) == 1
    assert post(api, "auth/billing/abandon")["pending"] is None
    assert rows(store, "SELECT * FROM subscribers") == before

    post(api, "auth/billing/checkout", plan="month")
    stripe.complete(status="active")
    assert post(api, "auth/billing/status")["tier"] == "pro"
    assert api.get(API + "auth/session").json()["mail_status"] == mail_status
    assert post(api, "auth/manage", action="view")["status"] == mail_status
    post(api, "auth/manage", 409, action="sample")
    assert rows(store, "SELECT * FROM subscribers") == before
    assert post(api, "auth/enroll", plan="month")["mail_status"] == "active"
    assert len(sent) == 1 and not rows(store, "SELECT * FROM deliveries")


def test_login_checkout_and_unsubscribed_recovery(online, store):
    api, sent, stripe = online
    account = login(api, sent)
    assert account["membership"]["tier"] == "free"
    assert account["reader"] == post(api, "auth/manage", action="view")
    assert account["reader"]["status"] == "pending"
    assert "reader@example.org" not in str(account)
    saved = post(api, "auth/layout", changes={"hidden": ["微博"]})
    assert post(api, "auth/billing/status") == account["membership"]
    post(api, "auth/manage", 409, action="free_sample")
    active = post(api, "auth/enroll", plan="year")
    assert active["mail_status"] == "active"
    assert active["layout"] == saved["layout"]
    assert active["reader"] == post(api, "auth/manage", action="view")
    assert not rows(store, "SELECT * FROM deliveries") and not stripe.checkouts
    post(api, "auth/manage", 403, action="preferences", format="full")
    post(api, "auth/billing/checkout", 422, token="invalid", plan="year")
    post(api, "auth/billing/checkout", plan="year")
    assert api.get(API + "auth/session").json()["membership"]["pending"] == "year"
    assert post(api, "auth/billing/abandon")["pending"] is None
    post(api, "auth/billing/checkout", plan="month")
    stripe.complete(status="active")
    assert post(api, "auth/billing/status")["tier"] == "pro"
    calls = len(stripe.calls)
    assert api.get(API + "auth/session").json()["membership"]["plan"] == "month"
    assert len(stripe.calls) == calls
    post(api, "auth/manage", action="preferences", slot="morning", format="full")
    assert post(api, "auth/manage", action="sample")["sample_queued"]
    assert sent[-1]["attachments"] and len(sent) == 2
    assert post(api, "auth/manage", action="unsubscribe")["status"] == "unsubscribed"
    assert post(api, "auth/manage", action="view")["billing_only"]
    assert api.get(API + "auth/session").json()["mail_status"] == "unsubscribed"
    post(api, "auth/logout")
    store.freeze(store.now() + timedelta(minutes=1))
    again = login(api, sent)
    assert again["layout"] == saved["layout"]
    assert again["reader"] == post(api, "auth/manage", action="view")
    assert again["reader"]["billing_only"] and again["reader"]["format"] == "full"
    assert (
        again["membership"]["tier"] == "pro" and again["mail_status"] == "unsubscribed"
    )
    post(api, "auth/manage", 409, action="resume")
    post(api, "auth/billing/checkout", 409, plan="year")
    assert post(api, "auth/billing/renewal", cancel_at_period_end=True)[
        "cancel_at_period_end"
    ]
    assert post(api, "auth/enroll", plan="sample")["sample_claimed"]
    info = post(api, "auth/manage", action="view")
    assert info["format"] == "full" and info["slot"] == "morning"
    assert not post(api, "auth/manage", action="free_sample")["sample_queued"]
    assert len(sent) == 3 and len(rows(store, "SELECT * FROM subscribers")) == 1


def test_existing_link_and_session_remain_independent(store, client, inbox):
    post(client, "subscribe", 202, email=EMAIL)
    manage = post(client, "confirm", token=token(inbox))["manage"]
    client.headers["Origin"] = store.base
    logged = post(client, "auth/verify", **begin(client, inbox))
    client.headers[HEADER] = logged["account_id"]
    assert logged["mail_status"] == "active"
    assert post(client, "auth/manage", action="view") == post(
        client, "manage", token=manage, action="view"
    )
    post(client, "auth/logout")
    assert post(client, "manage", token=manage, action="view")["status"] == "active"


def test_local_free_sample_after_explicit_enrollment(client, store, inbox):
    from hotrank.newsletter import archive, samples

    archive.publish(store, samples.issue(3))
    store.auto_send = True
    client.headers["Origin"] = store.base
    post(client, "subscribe", 202, email=EMAIL)
    old = token(inbox)
    logged = post(client, "auth/verify", **begin(client, inbox))
    client.headers[HEADER] = logged["account_id"]
    assert len(inbox.messages()) == 2
    assert post(client, "auth/enroll", plan="sample")["mail_status"] == "active"
    post(client, "confirm", 410, token=old)
    assert not rows(store, "SELECT * FROM deliveries")
    assert post(client, "auth/manage", action="free_sample")["sample_queued"]
    assert not post(client, "auth/manage", action="free_sample")["sample_queued"]
    assert len(inbox.messages()) == 3
    assert not list(inbox.messages()[-1].iter_attachments())
    assert client.get(API + "auth/session").json()["sample_claimed"]


def test_login_otp_and_subscription_mail_use_one_budget(online, store):
    api, sent, _ = online
    with store.tx() as cur:
        cur.execute(
            "INSERT INTO events(action,created_at) SELECT 'pilot_send',%s FROM generate_series(1,99)",
            (store.now(),),
        )
    post(api, "auth/start", 202, email="one@example.org")
    assert (
        post(api, "auth/start", 429, email="two@example.org")["detail"]
        == "mail_budget_exhausted"
    )
    assert (
        post(api, "subscribe", 429, email="two@example.org")["detail"]
        == "mail_budget_exhausted"
    )
    assert rows(store, "SELECT count(*) FROM reader_logins")[0]["count"] == 1
    assert len(sent) == 1
