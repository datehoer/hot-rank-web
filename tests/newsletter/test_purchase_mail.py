"""Checkout and sample rights use the public Demo with in-memory mail and Stripe providers."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from . import test_public_mail
from .test_readers import EMAIL, post, rows

public = test_public_mail.public


def link(sent, purpose="confirm"):
    return sent[-1]["text"].split(f"/#live/{purpose}/")[1].split()[0]


def has_pdf(message):
    return any(a["content_type"] == "application/pdf" for a in message.get("attachments", []))


def test_unavailable_billing_does_not_accept_pro(client, inbox):
    for plan in ("month", "year"):
        post(client, "subscribe", 503, email=EMAIL, plan=plan)
    post(client, "subscribe", 422, email=EMAIL, plan="unknown")
    assert not inbox.messages()


def test_selected_plan_belongs_only_to_the_matching_link(public, store):
    client, sent, stripe = public
    email = "reader@example.org"
    post(client, "subscribe", 202, email=email, plan="month", format="full", slot="morning")
    month = link(sent)
    assert "月付" in sent[-1]["subject"] and "测试卡" in sent[-1]["text"]
    store.freeze(store.now() + timedelta(minutes=1))
    post(client, "subscribe", 202, email=email, plan="year", lang="en")
    year = link(sent)
    assert "Annual" in sent[-1]["subject"] and "No real charge" in sent[-1]["html"]
    info = post(client, "inspect", purpose="confirm", token=month)
    assert (info["plan"], info["slot"], info["format"]) == ("month", "both", "light")
    assert post(client, "inspect", purpose="confirm", token=year)["plan"] == "year"
    confirmed = post(client, "confirm", token=month)
    assert confirmed["plan"] == "month" and not confirmed["sample_queued"]
    post(client, "confirm", 410, token=year)
    assert len(sent) == 2 and not stripe.checkouts
    assert not rows(store, "SELECT id FROM deliveries")
    store.freeze(store.now() + timedelta(hours=1))
    post(client, "subscribe", 202, email=email, plan="year")
    new = link(sent, "manage")
    assert "年付" in sent[-1]["subject"]
    assert post(client, "manage", token=new, action="view")["plan"] == "year"
    assert post(client, "manage", token=confirmed["manage"], action="view")["plan"] == "month"
    store.freeze(store.now() + timedelta(minutes=1))
    post(client, "request-management", 202, email=email)
    assert "plan" not in post(client, "manage", token=link(sent, "manage"), action="view")
    assert len(sent) == 4 and not stripe.checkouts


@pytest.mark.parametrize("status", ["active", "trialing"])
def test_only_current_pro_may_choose_and_receive_a_personalized_sample(public, store, status):
    client, sent, stripe = public
    store.freeze(store.now() + timedelta(days=2))  # Saturday
    post(client, "subscribe", 202, email="reader@example.org", plan="year")
    token = post(client, "confirm", token=link(sent))["manage"]

    def control(action, code=200, **fields):
        return post(client, "manage", code, token=token, action=action, **fields)

    assert not control("view")["sample_claimed"]
    for action in ("preferences", "pause", "resume", "sample"):
        assert control(action, 403)["detail"] == "pro_required"
    post(client, "billing/checkout", token=token, plan="year")
    control("sample", 403, format="full")
    assert len(sent) == 1
    stripe.complete(status=status)
    assert post(client, "billing/status", token=token)["tier"] == "pro"
    control("pause")
    control("sample", 409)
    control("free_sample", 409)
    control("resume")
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(
                lambda _: control("sample", slot="morning", format="full", weekdays=True),
                range(2),
            )
        )
    assert sorted(r["sample_queued"] for r in results) == [False, True]
    assert all(r["sample_claimed"] and r["weekdays"] for r in results)
    assert "012" in sent[-1]["subject"] and has_pdf(sent[-1])
    assert not control("sample", slot="evening")["sample_queued"]
    assert not control("free_sample")["sample_queued"]
    assert len(sent) == 2
    stripe.subscription["status"] = "past_due"
    assert post(client, "billing/status", token=token)["tier"] == "free"
    control("preferences", 403)
    stripe.subscription["status"] = "active"
    stripe.subscription["items"]["data"][0]["current_period_end"] = 1
    assert post(client, "billing/status", token=token)["tier"] == "free"
    control("pause", 403)
    assert control("unsubscribe")["status"] == "unsubscribed"


def test_abandoned_checkout_can_request_one_free_light_sample(public, store):
    client, sent, stripe = public
    email = "reader@example.org"
    post(client, "subscribe", 202, email=email, plan="year")
    token = post(client, "confirm", token=link(sent))["manage"]
    post(client, "billing/checkout", token=token, plan="year")
    post(client, "billing/abandon", token=token)
    assert stripe.session["status"] == "expired"
    store.freeze(store.now() + timedelta(minutes=1))
    post(client, "subscribe", 202, email=email, plan="sample")
    token = link(sent, "manage")
    assert post(client, "manage", token=token, action="view")["plan"] == "sample"
    result = post(client, "manage", token=token, action="free_sample", format="full", slot="morning")
    assert result["sample_queued"] and result["sample_claimed"]
    assert len(sent) == 3 and "013" in sent[-1]["subject"] and not has_pdf(sent[-1])
    post(client, "billing/checkout", token=token, plan="month")
    stripe.complete("active")
    assert post(client, "billing/status", token=token)["tier"] == "pro"
    assert not post(client, "manage", token=token, action="sample", slot="morning")["sample_queued"]
    assert len(sent) == 3


def test_free_sample_and_older_weekday_confirmation_on_weekend(public, store):
    client, sent, _ = public
    store.freeze(store.now() + timedelta(days=2))
    post(
        client,
        "subscribe",
        202,
        email="reader@example.org",
        plan="sample",
        format="full",
        slot="morning",
        weekdays=True,
    )
    assert "免费样刊" in sent[-1]["subject"] and "不会每天发刊" in sent[-1]["text"]
    result = post(client, "confirm", token=link(sent))
    assert result["plan"] == "sample" and result["sample_queued"]
    assert "013" in sent[-1]["subject"] and not has_pdf(sent[-1])
    post(client, "manage", 403, token=result["manage"], action="preferences", format="full")
    post(client, "subscribe", 202, email="older@example.org", slot="morning")
    # Old links created before deployment sometimes carried a weekday-only schedule.
    with store.tx() as cur:
        cur.execute("""UPDATE tokens SET preferences=jsonb_set(preferences, '{weekdays}', 'true'::jsonb)
                       WHERE purpose='confirm' AND used_at IS NULL""")
    post(client, "confirm", token=link(sent))
    assert len(sent) == 4 and "012" in sent[-1]["subject"]


def test_confirmation_at_daily_limit_does_not_consume_sample(public, store):
    client, sent, _ = public
    with store.tx() as cur:
        cur.execute(
            "INSERT INTO events(action,created_at) SELECT 'pilot_send',%s FROM generate_series(1,99)",
            (store.now(),),
        )
    post(client, "subscribe", 202, email="reader@example.org", plan="sample")
    result = post(client, "confirm", token=link(sent))
    assert not result["sample_queued"]
    token = result["manage"]
    post(client, "manage", 429, token=token, action="free_sample")
    assert not post(client, "manage", token=token, action="view")["sample_claimed"]
    assert len(sent) == 1
    store.freeze(store.now() + timedelta(days=1))
    assert post(client, "manage", token=token, action="free_sample")["sample_queued"]
    assert len(sent) == 2
