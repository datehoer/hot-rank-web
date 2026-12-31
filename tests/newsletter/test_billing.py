"""Real HTTP routes, SQL and Stripe signatures. Only provider I/O is simulated."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl

import httpx
import pytest
from fastapi.testclient import TestClient
from stripe import WebhookSignature

from hotrank.newsletter.app import create_app
from hotrank.newsletter.stripe_test import (
    SESSIONS,
    SUBSCRIPTIONS,
    StripeTest,
    Unavailable,
)

from .test_readers import API, EMAIL, post, rows, start, token

SECRET = "whsec_" + "demo" * 8
KEY = "rk_test_" + "mock" * 8


class Sandbox:
    def __init__(self):
        self.prices = {}
        self.checkouts = {}
        self.session = {}
        self.subscription = {}
        self.calls = []
        self.timeout = False
        self.gateway = StripeTest(SECRET, key=KEY, transport=httpx.MockTransport(self.handle))
        self.gateway.catalog(create=True)

    def complete(self, status="trialing"):
        self.session.update(status="complete", subscription="sub_one", url=None)
        self.subscription = {
            "livemode": False,
            "status": status,
            "id": "sub_one",
            "trial_start": int(time.time()),
            "metadata": {"hotday_ref": self.session["client_reference_id"]},
            "cancel_at_period_end": False,
            "items": {
                "data": [
                    {
                        "price": {"id": self.form["line_items[0][price]"]},
                        "quantity": 1,
                        "current_period_end": int(time.time()) + 604800,
                    }
                ]
            },
        }

    def handle(self, request):
        assert request.url.host == "api.stripe.com"
        assert request.headers["Authorization"] == "Bearer " + KEY
        data = dict(parse_qsl(request.content.decode()))
        path = request.url.path
        key = request.headers.get("idempotency-key")
        self.calls.append((path, data, key))
        if path == "/v1/prices":
            if request.method == "GET":
                lookup = request.url.params["lookup_keys[0]"]
                return httpx.Response(
                    200,
                    json={
                        "object": "list",
                        "data": [self.prices[lookup]] if lookup in self.prices else [],
                    },
                )
            assert key == data["lookup_key"] and key not in self.prices
            plan = data["recurring[interval]"]
            assert data.get("product") == (None if plan == "month" else "prod_test")
            item = self.prices[key] = {
                "id": "price_" + plan,
                "livemode": False,
                "active": True,
                "lookup_key": key,
                "product": "prod_test",
                "currency": data["currency"],
                "metadata": {"app": data["metadata[app]"]},
                "unit_amount": int(data["unit_amount"]),
                "recurring": {"interval": plan, "interval_count": 1, "usage_type": "licensed"},
            }
            return httpx.Response(200, json=item)
        if path == SESSIONS:
            self.form = data
            ref = data["client_reference_id"]
            assert ref == data["subscription_data[metadata][hotday_ref]"] and key == "hotday-" + ref
            self.session = self.checkouts.setdefault(
                key,
                {
                    "id": "cs_test_" + str(len(self.checkouts)),
                    "livemode": False,
                    "status": "open",
                    "client_reference_id": ref,
                    "mode": data["mode"],
                    "url": "https://checkout.stripe.com/c/pay/cs_test_example",
                },
            )
            if self.timeout:
                self.timeout = False
                raise httpx.ReadTimeout("test")
        elif path == SUBSCRIPTIONS + "/sub_one":
            if request.method == "POST":
                self.subscription["cancel_at_period_end"] = data["cancel_at_period_end"] == "true"
            return httpx.Response(200, json=self.subscription)
        elif path == SESSIONS + "/" + self.session["id"] + "/expire":
            self.session.update(status="expired", url=None)
        else:
            assert path == SESSIONS + "/" + self.session["id"]
        return httpx.Response(200, json=self.session)


@pytest.fixture
def sandbox():
    return Sandbox()


@pytest.fixture
def api(store, sandbox):
    with TestClient(create_app(store, stripe_test=sandbox.gateway)) as client:
        yield client


def send(api, kind, obj, eid="evt_test", *, live=False, secret=SECRET, timestamp=None):
    body = json.dumps(
        {"object": "event", "livemode": live, "type": kind, "id": eid, "data": {"object": obj}}
    )
    signature = WebhookSignature.generate_signature_header(body, secret, timestamp)
    return api.post(API + "webhooks/stripe", content=body, headers={"Stripe-Signature": signature})


def test_catalog_is_test_only_and_idempotent(tmp_path, sandbox):
    assert StripeTest.from_credentials(tmp_path) is None
    for key in ("", "sk_live_" + "x" * 25, "rk_live_" + "y" * 25, "pk_test_" + "x" * 25):
        with pytest.raises(ValueError):
            StripeTest(SECRET, key=key)
    assert sandbox.gateway.catalog(create=True).ids == {"month": "price_month", "year": "price_year"}
    first = next(iter(sandbox.prices.values()))
    first["livemode"] = True
    with pytest.raises(Unavailable):
        sandbox.gateway.catalog()
    first.update(livemode=False, unit_amount=1)
    with pytest.raises(Unavailable):
        sandbox.gateway.catalog()


def test_disabled_by_default(client, inbox):
    manage = start(client, inbox)
    assert "billing_enabled" not in post(client, "manage", token=manage, action="view")
    for path in ("billing/checkout", "billing/status", "billing/renewal", "webhooks/stripe"):
        assert client.post(API + path, json={}).status_code == 404


def test_checkout_requires_management_and_one_server_price(api, inbox, sandbox, store):
    post(api, "subscribe", 202, email=EMAIL)
    confirm = token(inbox)
    post(api, "billing/checkout", 410, token=confirm, plan="month")
    manage = post(api, "confirm", token=confirm)["manage"]
    for invalid in (
        {"plan": "other"},
        {"plan": "year", "price": 1},
        {"plan": "month", "trial_days": 30},
        {"plan": "month", "locale": "auto"},
        {"plan": "month", "wallet_options": {}},
    ):
        post(api, "billing/checkout", 422, token=manage, **invalid)
    view = post(api, "billing/status", token=manage)
    assert view["tier"] == "free" and view["trial_days"] == 0
    assert view["prices"] == {"month": 299, "year": 2999}
    assert api.get(API + "billing/plans").json() == {"prices": view["prices"], "currency": "usd"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda _: post(api, "billing/checkout", token=manage, plan="year"), range(2))
        )
    assert results[0] == results[1] == {"url": sandbox.session["url"]}
    assert len(sandbox.checkouts) == 1 and sum(path == SESSIONS for path, *_ in sandbox.calls) == 1
    assert sandbox.form["line_items[0][price]"] == "price_year"
    assert sandbox.form["adaptive_pricing[enabled]"] == "false"
    assert sandbox.form["locale"] == "zh"
    assert sandbox.form["wallet_options[link][display]"] == "never"
    assert "subscription_data[trial_period_days]" not in sandbox.form
    assert EMAIL not in str(sandbox.calls) and manage not in str(sandbox.calls)
    post(api, "billing/checkout", 409, token=manage, plan="month")
    for url, marker in (("success_url", "success"), ("cancel_url", "cancel")):
        res = api.get(sandbox.form[url], follow_redirects=False)
        assert res.status_code == 303
        assert res.headers["location"] == "/#live/checkout/" + marker
    status = post(api, "billing/status", token=manage)
    assert status["tier"] == "free" and status["pending"] == "year"
    assert post(api, "billing/abandon", token=manage)["pending"] is None
    assert sandbox.session["status"] == "expired"
    assert post(api, "billing/checkout", token=manage, plan="month")
    assert len(sandbox.checkouts) == 2
    store.migrate()
    assert post(api, "billing/status", token=manage)["pending"] == "month"


@pytest.mark.parametrize("first", ["zh", "legacy", "timeout"])
def test_language_switch_replaces_only_open_checkout(api, inbox, sandbox, store, first):
    manage = start(api, inbox)
    sandbox.timeout = first == "timeout"
    post(api, "billing/checkout", 503 if sandbox.timeout else 200, token=manage, plan="month", locale="zh")
    previous = sandbox.session
    if first == "legacy":
        with store.tx() as cur:
            cur.execute("UPDATE stripe_test_memberships SET checkout_locale=NULL")
    for _ in range(2):
        post(api, "billing/checkout", token=manage, plan="month", locale="en")
    assert previous["status"] == "expired"
    assert len(sandbox.checkouts) == 2
    assert sandbox.form["locale"] == "en"
    assert sandbox.form["wallet_options[link][display]"] == "never"
    creates = [(form, key) for path, form, key in sandbox.calls if path == SESSIONS]
    if first == "timeout":
        assert creates[0] == creates[1]
    assert creates[-1][1] != creates[0][1]
    sandbox.complete(status="active")
    post(api, "billing/checkout", 409, token=manage, plan="month", locale="zh")
    assert post(api, "billing/status", token=manage)["tier"] == "pro"
    assert len(sandbox.checkouts) == 2 and sandbox.session["status"] == "complete"


def test_language_change_obeys_checkout_limit_before_expiry(api, inbox, sandbox):
    manage = start(api, inbox)
    for locale in ("en", "zh", "en", "zh", "en"):
        post(api, "billing/checkout", token=manage, plan="month", locale=locale)
    res = post(api, "billing/checkout", 429, token=manage, plan="month", locale="zh")
    assert res["detail"] == "checkout_limit"
    post(api, "billing/checkout", token=manage, plan="month", locale="en")
    assert len(sandbox.checkouts) == 5 and sandbox.session["status"] == "open"


def test_timeout_and_provider_mismatch(api, inbox, sandbox):
    manage = start(api, inbox)
    sandbox.timeout = True
    post(api, "billing/checkout", 503, token=manage, plan="month")
    post(api, "billing/checkout", token=manage, plan="month")
    assert len(sandbox.checkouts) == 1
    sandbox.session["url"] = "https://other.example.test/"
    post(api, "billing/checkout", 503, token=manage, plan="month")
    sandbox.complete()
    sandbox.subscription["livemode"] = True
    post(api, "billing/status", 503, token=manage)
    sandbox.subscription["livemode"] = False
    sandbox.subscription["metadata"]["hotday_ref"] = "other"
    post(api, "billing/status", 503, token=manage)


def test_stripe_notifications_and_trial_reuse(api, inbox, store, sandbox):
    manage = start(api, inbox)
    post(api, "billing/checkout", token=manage, plan="month")
    sandbox.complete()
    kind = "checkout.session.completed"
    assert send(api, kind, sandbox.session, secret="wrong").status_code == 400
    assert send(api, kind, sandbox.session, timestamp=int(time.time()) - 700).status_code == 400
    assert send(api, kind, sandbox.session, live=True).is_success
    assert send(api, kind, {"id": "cs_test_unrelated"}).is_success
    assert not rows(store, "SELECT * FROM stripe_test_events")
    assert send(api, kind, sandbox.session).is_success
    assert rows(store, "SELECT status FROM stripe_test_memberships")[0]["status"] == "trialing"
    n = len(sandbox.calls)
    assert send(api, kind, sandbox.session).is_success and len(sandbox.calls) == n
    post(api, "billing/checkout", 409, token=manage, plan="year")
    sandbox.subscription["status"] = "active"
    assert send(
        api, "customer.subscription.updated", {"id": "sub_one", "status": "past_due"}, "evt_old"
    ).is_success
    assert rows(store, "SELECT status FROM stripe_test_memberships")[0]["status"] == "active"
    sandbox.subscription["status"] = "past_due"
    invoice = {"parent": {"subscription_details": {"subscription": "sub_one"}}}
    assert send(api, "invoice.payment_failed", invoice, "evt_late").is_success
    assert post(api, "billing/status", token=manage)["tier"] == "free"
    sandbox.subscription["status"] = "canceled"
    assert send(api, "customer.subscription.deleted", sandbox.subscription, "evt_stop").is_success
    assert post(api, "billing/status", token=manage)["trial_days"] == 0
    post(api, "billing/checkout", token=manage, plan="year")
    assert "subscription_data[trial_period_days]" not in sandbox.form


def test_billing_and_mail_are_independent(api, inbox, sandbox):
    manage = start(api, inbox)
    post(api, "billing/checkout", token=manage, plan="month")
    sandbox.complete()
    assert post(api, "billing/status", token=manage)["tier"] == "pro"
    assert post(api, "manage", token=manage, action="pause")["billing_enabled"]
    state = post(api, "billing/status", token=manage)
    assert state["tier"] == "pro" and state["plan"] == "month" and not state["pending"]
    assert "sub_one" not in str(state) and "cs_test" not in str(state)
    for cancel in (True, True, False):
        state = post(api, "billing/renewal", token=manage, cancel_at_period_end=cancel)
        assert state["cancel_at_period_end"] is cancel and state["tier"] == "pro"
    assert sum("cancel_at_period_end" in form for _, form, _ in sandbox.calls) == 2
    assert post(api, "manage", token=manage, action="view")["status"] == "paused"
    assert post(api, "manage", token=manage, action="unsubscribe")["billing_enabled"]
    post(api, "billing/status", 410, token=manage)
    post(api, "request-management", 202, email=EMAIL)
    recovery = token(inbox, "manage")
    assert post(api, "manage", token=recovery, action="view")["billing_only"]
    post(api, "manage", 410, token=recovery, action="resume")
    post(api, "billing/checkout", 410, token=recovery, plan="year")
    assert post(api, "billing/renewal", token=recovery, cancel_at_period_end=True)[
        "cancel_at_period_end"
    ]
    assert post(api, "manage", token=recovery, action="view")["status"] == "unsubscribed"
    new = start(api, inbox)
    post(api, "billing/status", 410, token=recovery)
    assert post(api, "billing/status", token=new)["cancel_at_period_end"]


def test_cli_test_price_filters(monkeypatch):
    from hotrank.newsletter import stripe_test

    calls = []

    def fake(*args):
        calls.append(args)
        return '{"object":"list","data":[]}'

    monkeypatch.setattr(stripe_test, "_run", fake)
    monkeypatch.setenv("STRIPE_API_KEY", "ignored")
    with pytest.raises(Unavailable):
        StripeTest(SECRET).catalog()
    command = stripe_test._cli(*calls[0])
    assert "--live" not in command["args"] and "STRIPE_API_KEY" not in command["env"]
    assert calls[0][:2] == ("get", "/v1/prices")
    assert calls[0][-2:] == ("-d", "lookup_keys[0]=hotday_demo_month_299_v1")


def test_abandon_after_no_checkout_response(api, sandbox, inbox):
    manage = start(api, inbox)
    sandbox.timeout = True
    post(api, "billing/checkout", 503, token=manage, plan="month")
    n = len(sandbox.calls)
    assert post(api, "billing/abandon", token=manage)["pending"] is None
    assert len(sandbox.calls) == n


def test_five_new_checkouts_per_real_hour_even_after_abandon(api, inbox, sandbox, store):
    manage = start(api, inbox)
    for plan in ("month", "year", "month", "year", "month"):
        post(api, "billing/checkout", token=manage, plan=plan)
        assert post(api, "billing/abandon", token=manage)["pending"] is None
    assert len(sandbox.checkouts) == 5
    # Running the mail rate-limit cleanup against a future rehearsal clock
    # must not evict real-time payment counters.
    store.freeze(datetime.now(UTC) + timedelta(days=2))
    post(api, "request-management", 202, email=EMAIL)
    manage = token(inbox, "manage")
    n = len(sandbox.calls)
    with TestClient(create_app(store, stripe_test=sandbox.gateway)) as restarted:
        error = post(restarted, "billing/checkout", 429, token=manage, plan="year")
        assert error["detail"] == "checkout_limit"
        assert post(restarted, "billing/status", token=manage)["pending"] is None
    assert len(sandbox.calls) == n
    with store.tx() as cur:
        cur.execute(
            """UPDATE rate_limits SET created_at=now()-interval '1 hour'
               WHERE key LIKE 'checkout:%'"""
        )
    post(api, "billing/checkout", token=manage, plan="year")
    assert len(sandbox.checkouts) == 6


def test_retries_and_conflicts_consume_quota_before_provider_calls(api, inbox, sandbox):
    manage = start(api, inbox)
    for _ in range(6):
        post(api, "billing/abandon", 409, token=manage)
    sandbox.timeout = True
    post(api, "billing/checkout", 503, token=manage, plan="month")
    for _ in range(9):
        post(api, "billing/checkout", token=manage, plan="month")
    assert len(sandbox.checkouts) == 1
    n = len(sandbox.calls)
    post(api, "billing/checkout", 429, token=manage, plan="month")
    post(api, "billing/abandon", 429, token=manage)
    assert len(sandbox.calls) == n
    assert post(api, "billing/status", token=manage)["pending"] == "month"


def test_status_quota_is_atomic_and_shared_by_same_reader_links(api, inbox, sandbox):
    manage = start(api, inbox)
    post(api, "billing/checkout", token=manage, plan="year")
    post(api, "request-management", 202, email=EMAIL)
    fresh = token(inbox, "manage")
    assert fresh != manage
    for _ in range(14):
        post(api, "billing/status", token=manage)
    n = len(sandbox.calls)
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(
            pool.map(
                lambda link: api.post(API + "billing/status", json={"token": link}),
                (manage, fresh, manage, fresh),
            )
        )
    assert sorted(r.status_code for r in responses) == [200, 429, 429, 429]
    assert len(sandbox.calls) == n + 1
    post(api, "subscribe", 202, email="other@example.test")
    other = post(api, "confirm", token=token(inbox))["manage"]
    assert post(api, "billing/status", token=other)["tier"] == "free"
    assert post(api, "billing/abandon", token=fresh)["pending"] is None


def test_resume_limit_preserves_cancellation_and_single_trial(api, inbox, sandbox, store):
    manage = start(api, inbox)
    post(api, "billing/checkout", token=manage, plan="month")
    sandbox.complete()
    for _ in range(3):
        for cancel in (True, False):
            state = post(api, "billing/renewal", token=manage, cancel_at_period_end=cancel)
            assert state["cancel_at_period_end"] is cancel and state["trial_days"] == 0
    # Reaching the resume limit must not stop the reader from turning renewal off.
    for _ in range(3):
        state = post(api, "billing/renewal", token=manage, cancel_at_period_end=True)
        assert state["cancel_at_period_end"]
    n = len(sandbox.calls)
    post(api, "billing/renewal", 429, token=manage, cancel_at_period_end=False)
    post(api, "billing/renewal", 429, token=manage, cancel_at_period_end=True)
    assert len(sandbox.calls) == n
    assert post(api, "billing/status", token=manage)["cancel_at_period_end"]
    sandbox.subscription["status"] = "canceled"
    assert send(api, "customer.subscription.deleted", sandbox.subscription).is_success
    assert rows(store, "SELECT trial_used FROM stripe_test_memberships")[0]["trial_used"]
    post(api, "billing/checkout", token=manage, plan="year")
    assert "subscription_data[trial_period_days]" not in sandbox.form


def test_single_demo_api_does_not_serve_a_second_homepage(store):
    from hotrank.newsletter.app import mount_admin
    from hotrank.newsletter.demo import BASE

    assert BASE == "https://demo.hotday.uk"
    store.base = BASE
    app = create_app(store)
    mount_admin(app)
    with TestClient(app) as c:
        assert c.get("/").status_code == 404
        assert c.get("/admin").status_code == 200
        assert c.get("/api/press/admin").status_code == 401
        assert c.get("/feed/ranks.json").status_code == 404
        url = API + "request-management"
        assert c.post(url, json={"email": EMAIL}, headers={"origin": BASE}).status_code == 202
        assert (
            c.post(
                url, json={"email": EMAIL}, headers={"origin": "https://other.example.test"}
            ).status_code
            == 403
        )
