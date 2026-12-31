"""Real reader UI with the isolated subscription database and simulated providers."""

from datetime import datetime, timedelta

import pytest
from playwright.sync_api import expect

from .test_billing_browser import checkout_site
from .test_browser import action
from .test_layout_browser import expire, login, verify
from .test_readers import EMAIL


def test_read_only_checks_do_not_renew_but_visible_interaction_does(store, inbox):
    with checkout_site(store, 390) as (page, _, base):
        url = base + "/api/press/auth/"
        page.goto(base + "/")
        login(page, inbox)
        requests = []
        page.on("request", lambda req: requests.append(req.url))
        with store.tx() as cur:
            cur.execute(
                """UPDATE reader_sessions SET signed_in_at=now()-interval '25 days',
                    last_active_at=now()-interval '25 days', expires_at=now()+interval '5 days',
                    cookie_expires_at=now()+interval '5 days'"""
            )
        with page.expect_response(url + "session") as passive:
            page.reload()
        expect(action(page, "account")).to_be_visible()
        earlier = passive.value.json()
        assert "set-cookie" not in passive.value.all_headers()
        assert url + "activity" not in requests
        with page.expect_response(url + "activity") as renewal:
            action(page, "account").click()
        fresh = renewal.value.json()
        assert renewal.value.ok
        assert "Max-Age=2592000" in renewal.value.all_headers()["set-cookie"]
        assert fresh["absolute_expires_at"] == earlier["absolute_expires_at"]
        end = datetime.fromisoformat(fresh["expires_at"])
        now = datetime.fromisoformat(fresh["server_time"])
        assert end == now + timedelta(days=30)
        action(page, "layout-devices").click()
        expect(action(page, "device-logout-all")).to_be_visible()
        action(page, "dialog-back").click()
        assert requests.count(url + "activity") == 1


def test_expiry_timer_preserves_editor_then_rereads_changes(store, inbox):
    with checkout_site(store, 1440) as (page, _, base):
        page.goto(base + "/")
        login(page, inbox)
        action(page, "account").click()
        action(page, "layout-display").click()
        page.locator(".display-form .columns button").nth(1).click()
        with store.tx() as cur:
            cur.execute(
                "UPDATE reader_sessions SET expires_at=now()+interval '2 seconds'"
            )
        with page.expect_response(base + "/api/press/auth/session"):
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(page.locator(".reader-recovery #login-email")).to_be_focused(
            timeout=8000
        )
        expect(page.locator(".reader-recovery .caption bdi")).to_have_text(
            "r***@example.test"
        )
        expect(page.locator(".reader-recovery")).not_to_contain_text(EMAIL)
        verify(page, inbox, 2)
        expect(page.locator(".display-form .columns button").nth(1)).to_have_attribute(
            "aria-pressed", "true"
        )
        with page.expect_response(base + "/api/press/auth/layout") as saved:
            page.locator(".display-form .save").click()
        assert saved.value.request.post_data_json["changes"] == {"columns": 2}


@pytest.mark.parametrize("save", [True, False])
def test_expiry_on_mail_form_keeps_selection_and_only_retries_submitted_save(
    store, inbox, save
):
    with checkout_site(store, 390) as (page, stripe, base):
        page.goto(base + "/#live/subscribe")
        action(page, "choose-month").click()
        verify(page, inbox, 1)
        action(page, "billing-checkout").click()
        page.wait_for_url("https://checkout.stripe.com/**")
        stripe.complete(status="active")
        page.goto(stripe.form["success_url"])
        action(page, "account-mail").click()
        morning = page.locator('input[value="morning"]')
        morning.check()
        expire(store)
        if save:
            action(page, "preferences").click()
        else:
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(page.locator(".reader-recovery #login-email")).to_be_visible()
        writes = []
        page.on(
            "request",
            lambda r: (
                writes.append(r.post_data_json)
                if r.url.endswith("/auth/manage")
                else None
            ),
        )
        verify(page, inbox, 2)
        expect(morning).to_be_checked()
        if save:
            expect(action(page, "unsubscribe")).to_be_visible()
            assert [r["action"] for r in writes] == ["preferences"]
            assert writes[0]["slot"] == "morning"
        else:
            expect(action(page, "preferences")).to_be_enabled()
            assert not writes
        assert len(stripe.checkouts) == 1 and len(inbox.files()) == 2
        action(page, "dialog-back").click()
        expect(action(page, "billing-cancel")).to_be_visible()
        action(page, "dialog-back").click()
        expect(action(page, "layout-devices")).to_be_visible()
        expect(page.locator(".identity bdi")).to_have_text(EMAIL)


def test_expired_checkout_requires_fresh_confirmation(store, inbox):
    with checkout_site(store, 390) as (page, stripe, base):
        page.goto(base + "/")
        login(page, inbox)
        action(page, "account").click()
        action(page, "account-billing").click()
        action(page, "choose-year").click()
        expect(action(page, "billing-checkout")).to_be_visible()
        expire(store)
        action(page, "billing-checkout").click()
        expect(page.locator(".reader-recovery #login-email")).to_be_visible()
        verify(page, inbox, 2)
        expect(action(page, "billing-checkout")).to_be_enabled()
        expect(page.locator("[data-billing]")).to_contain_text("$29.99")
        assert not stripe.checkouts
