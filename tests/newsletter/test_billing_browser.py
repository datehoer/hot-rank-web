"""Real plans, email, checkout and member UI, with Stripe and SMTP kept local."""

import re
import time
from contextlib import contextmanager

import pytest
from playwright.sync_api import expect, sync_playwright

from hotrank.newsletter import archive, samples
from hotrank.newsletter.__main__ import background
from hotrank.newsletter.app import create_app, mount_reader
from hotrank.newsletter.sandbox import free_port

from .test_billing import Sandbox
from .test_browser import action, check
from .test_readers import EMAIL, rows, token


@contextmanager
def checkout_site(store, width):
    fake = Sandbox()
    port = free_port()
    store.base = base = f"http://127.0.0.1:{port}"
    store.auto_send = True
    for index in (2, 3):
        archive.publish(store, samples.issue(index))
    app = create_app(store, stripe_test=fake.gateway)
    mount_reader(app, pilot=True)
    with background(app, port), sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            ctx = browser.new_context(viewport={"width": width, "height": 844}, reduced_motion="reduce")
            ctx.set_default_timeout(6000)
            errors = []
            ctx.on("page", lambda page: page.on("pageerror", lambda exc: errors.append(exc.message)))

            def local(route):
                if route.request.url.startswith(base + "/"):
                    route.continue_()
                elif route.request.url.startswith("https://checkout.stripe.com/"):
                    route.fulfill(status=200, body="Test checkout", content_type="text/plain")
                else:
                    route.abort()

            ctx.route("**/*", local)
            if width == 320:
                ctx.add_init_script(f"""if (location.origin === "{base}") {{
                                      localStorage.setItem('hotday-review-dark','true')
                                      localStorage.setItem('hotday-review-locale','en') }}""")
            yield ctx.new_page(), fake, base
            assert not errors
        finally:
            browser.close()


def wait_for_mail(inbox, count):
    # FastAPI sends after delivering the HTTP response to the browser.
    end = time.monotonic() + 5
    while len(inbox.files()) < count and time.monotonic() < end:
        time.sleep(0.03)
    assert len(inbox.files()) == count
    return inbox.messages()[-1]


def no_member_controls(page):
    expect(page.locator('input[name="slot"], input[name="format"], #weekdays')).to_have_count(0)
    for key in ("preferences", "pause", "claim-sample"):
        expect(action(page, key)).to_have_count(0)


def apply(page, base, inbox, plan, letter=1):
    page.goto(base + "/#live/subscribe")
    action(page, "choose-" + plan).wait_for()
    expect(page.locator("#login-email")).to_have_count(0)
    no_member_controls(page)
    if plan == "year":
        expect(page.locator(".membership")).to_contain_text("$2.99")
        expect(page.locator(".membership")).to_contain_text("$29.99")
        check(page, "plans")
    action(page, "choose-" + plan).click()
    expect(page.locator("#login-email")).to_be_visible()
    no_member_controls(page)
    # Exercise links issued by the previous version. The new login never sends one.
    assert page.request.post(
        base + "/api/press/subscribe", data={"email": EMAIL, "plan": plan}
    ).ok
    wait_for_mail(inbox, letter)
    purpose = "confirm" if letter == 1 else "manage"
    # Follow the actual link in a fresh tab, without relying on the signup tab's state.
    linked = page.context.new_page()
    linked.goto(base + "/#live/" + purpose + "/" + token(inbox, purpose))
    action(linked, "confirm" if purpose == "confirm" else "billing-checkout").wait_for()
    no_member_controls(linked)
    return linked


@pytest.mark.parametrize("width", [320, 390, 1440])
def test_management_checkout_and_recovery(store, inbox, width):
    with checkout_site(store, width) as (signup, fake, base):
        page = apply(signup, base, inbox, "year")
        assert not fake.checkouts
        action(page, "confirm").click()
        page.wait_for_url("https://checkout.stripe.com/**")
        assert page.evaluate("window.opener === null")
        assert fake.form["line_items[0][price]"] == "price_year"
        assert fake.form["locale"] == ("en" if width == 320 else "zh")
        assert fake.form["wallet_options[link][display]"] == "never"
        assert "subscription_data[trial_period_days]" not in fake.form
        assert not rows(store, "SELECT id FROM deliveries")

        page.goto(fake.form["cancel_url"])
        action(page, "billing-checkout").wait_for()
        action(page, "billing-abandon").wait_for()
        no_member_controls(page)
        check(page, "checkout-canceled")
        action(page, "billing-checkout").click()
        page.wait_for_url("https://checkout.stripe.com/**")
        assert len(fake.checkouts) == 1
        assert len(inbox.files()) == 1

        fake.complete(status="active")
        page.goto(fake.form["success_url"])
        block = page.locator("[data-billing]")
        expect(block).to_have_attribute("data-status", "active")
        expect(block).to_have_attribute("data-tier", "pro")
        expect(page).to_have_url(re.compile(re.escape(base) + r"/#live/manage/[\w-]+$"))
        action(page, "preferences").wait_for()
        assert not rows(store, "SELECT id FROM deliveries")
        check(page, "membership")
        page.locator('input[value="morning"]').check()
        page.locator('input[value="full"]').check()
        with page.expect_response(base + "/api/press/manage") as saved:
            action(page, "preferences").click()
        assert saved.value.ok
        page.reload()
        expect(page.locator('input[value="morning"]')).to_be_checked()
        expect(page.locator('input[value="full"]')).to_be_checked()
        action(page, "claim-sample").click()
        issue = wait_for_mail(inbox, 2)
        assert "012" in issue["Subject"]
        assert next(issue.iter_attachments()).get_content() == samples.issue(2)["pdf"]

        action(page, "billing-cancel").click()
        action(page, "billing-back").click()
        assert not fake.subscription["cancel_at_period_end"]
        action(page, "billing-cancel").click()
        action(page, "billing-confirm").click()
        action(page, "billing-resume").wait_for()
        assert fake.subscription["cancel_at_period_end"]
        check(page, "membership-stop")
        action(page, "unsubscribe").click()
        action(page, "confirm-unsubscribe").click()
        action(page, "billing-recover").click()
        expect(page.locator("#login-email")).to_be_visible()
        assert page.request.post(
            base + "/api/press/request-management", data={"email": EMAIL}
        ).ok
        wait_for_mail(inbox, 3)
        page.goto(base + "/#live/manage/" + token(inbox, "manage"))
        action(page, "billing-resume").wait_for()
        no_member_controls(page)
        action(page, "billing-resume").click()
        action(page, "billing-confirm").click()
        action(page, "billing-cancel").wait_for()
        check(page, "membership-only")
        assert not fake.subscription["cancel_at_period_end"]
        page.goto(base + "/#live")
        expect(page.locator(".teaser")).to_contain_text("013")
        expect(block).to_have_count(0)


def test_free_sample_then_existing_reader_checkout(store, inbox):
    with checkout_site(store, 390) as (signup, fake, base):
        page = apply(signup, base, inbox, "sample")
        action(page, "confirm").click()
        action(page, "read-sample").wait_for()
        no_member_controls(page)
        assert not fake.checkouts
        letter = wait_for_mail(inbox, 2)
        assert "013" in letter["Subject"]
        assert not list(letter.iter_attachments())

        action(signup, "dialog-close").click()
        page = apply(signup, base, inbox, "month", letter=3)
        assert not fake.checkouts
        expect(page.locator("[data-sample-claimed]")).to_be_visible()
        action(page, "billing-checkout").click()
        page.wait_for_url("https://checkout.stripe.com/**")
        assert fake.form["line_items[0][price]"] == "price_month"
        page.goto(fake.form["cancel_url"])
        action(page, "billing-abandon").click()
        action(page, "choose-year").wait_for()
        no_member_controls(page)
        assert fake.session["status"] == "expired"
        assert len(inbox.files()) == 3

def test_unpaid_return_never_unlocks_preferences(store, inbox):
    with checkout_site(store, 390) as (signup, fake, base):
        page = apply(signup, base, inbox, "month")
        action(page, "confirm").click()
        page.wait_for_url("https://checkout.stripe.com/**")
        page.goto(fake.form["success_url"])
        action(page, "billing-checkout").wait_for()
        no_member_controls(page)
        assert not rows(store, "SELECT id FROM deliveries")
        # A return in a different tab needs its own email verification.
        other = page.context.new_page()
        other.goto(fake.form["success_url"])
        other.locator("#login-email").wait_for()
        no_member_controls(other)
        other.close()


def test_change_plan_while_original_checkout_pending(store, inbox):
    with checkout_site(store, 390) as (signup, fake, base):
        page = apply(signup, base, inbox, "month")
        action(page, "confirm").click()
        page.wait_for_url("https://checkout.stripe.com/**")
        page.go_back()
        action(page, "billing-checkout").wait_for()
        expect(action(page, "confirm")).to_have_count(0)
        other = page.context.new_page()
        other.goto(base + "/#live/subscribe")
        action(other, "choose-year").click()
        expect(other.locator("#login-email")).to_be_visible()
        assert other.request.post(
            base + "/api/press/subscribe", data={"email": EMAIL, "plan": "year"}
        ).ok
        wait_for_mail(inbox, 2)
        other.goto(base + "/#live/manage/" + token(inbox, "manage"))
        action(other, "billing-switch").wait_for()
        expect(action(other, "billing-checkout")).to_have_count(0)
        no_member_controls(other)
        action(other, "billing-switch").click()
        action(other, "billing-checkout").wait_for()
        assert fake.session["status"] == "expired"
        expect(other.locator("[data-billing]")).to_contain_text("$29.99")
        action(other, "billing-checkout").click()
        other.wait_for_url("https://checkout.stripe.com/**")
        assert fake.form["line_items[0][price]"] == "price_year"
