"""Use the real reader and server. Never send browser traffic to external sites."""

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from hotrank.newsletter import archive, samples
from hotrank.newsletter.__main__ import background
from hotrank.newsletter.app import create_app, mount_reader
from hotrank.newsletter.sandbox import free_port

from .test_billing import Sandbox
from .test_browser import action, check
from .test_readers import EMAIL, post, start, token


@pytest.mark.parametrize("width", [320, 390, 1440])
def test_management_checkout_and_recovery(store, inbox, width):
    fake = Sandbox()
    port = free_port()
    store.base = base = f"http://127.0.0.1:{port}"
    archive.publish(store, samples.issue(3))
    app = create_app(store, stripe_test=fake.gateway)
    mount_reader(app, pilot=True)
    with TestClient(app) as client, background(app, port), sync_playwright() as p:
        manage = start(client, inbox)
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
        ctx.set_default_timeout(5500)

        def local(route):
            if route.request.url.startswith(base + "/"):
                route.continue_()
            elif route.request.url.startswith("https://checkout.stripe.com/"):
                route.fulfill(status=200, body="Test checkout", content_type="text/plain")
            else:
                route.abort()

        ctx.route("**/*", local)
        if width == 320:
            ctx.add_init_script("""localStorage.setItem('hotday-review-dark','true')
                                  localStorage.setItem('hotday-review-locale','en')""")
        page = ctx.new_page()
        page.goto(base + "/#live/manage/" + manage)
        block = page.locator("[data-billing]")
        expect(block).to_have_attribute("data-tier", "free")
        page.locator('input[name="billing-plan"][value="year"]').check()
        check(page, "membership")
        with ctx.expect_page() as popup:
            action(page, "billing-checkout").click()
        popup.value.wait_for_url("https://checkout.stripe.com/**")
        assert popup.value.evaluate("window.opener === null")
        assert fake.form["line_items[0][price]"] == "price_year"
        fake.complete()
        popup.value.goto(fake.form["success_url"])
        expect(popup.value.locator("h1")).to_have_text("已提交测试付款")
        popup.value.close()
        page.bring_to_front()
        action(page, "billing-refresh").click()
        expect(block).to_have_attribute("data-status", "trialing")
        expect(block).to_have_attribute("data-tier", "pro")
        action(page, "billing-cancel").click()
        action(page, "billing-back").click()
        assert not fake.subscription["cancel_at_period_end"]
        action(page, "billing-cancel").click()
        action(page, "billing-confirm").click()
        action(page, "billing-resume").wait_for()
        check(page, "membership-stop")
        action(page, "unsubscribe").click()
        action(page, "confirm-unsubscribe").click()
        action(page, "billing-recover").click()
        action(page, "request-management").wait_for()
        post(client, "request-management", 202, email=EMAIL)
        page.goto(base + "/#live/manage/" + token(inbox, "manage"))
        expect(action(page, "preferences")).to_have_count(0)
        action(page, "billing-resume").click()
        action(page, "billing-confirm").click()
        action(page, "billing-cancel").wait_for()
        check(page, "membership-only")
        assert not fake.subscription["cancel_at_period_end"]
        page.goto(base + "/#live")
        expect(page.locator(".teaser")).to_contain_text("013")
        expect(block).to_have_count(0)
        ctx.close()
        browser.close()
