"""Reader loading, legacy trial and distinct controls for mail and renewal."""

import pytest
from playwright.sync_api import expect

from .test_account_browser import sign_in
from .test_account_layout import check_dialog
from .test_billing_browser import checkout_site
from .test_browser import action
from .test_readers import rows


def geometry(dialog):
    return dialog.evaluate("""async d => {
        await document.fonts.ready
        const pane = d.querySelector('.dialog-page')
        const button = d.querySelector('[data-action="billing-checkout"]')
        return [d.getBoundingClientRect().toJSON(), pane.scrollTop, pane.scrollHeight,
                pane.clientWidth, button?.getBoundingClientRect().toJSON()]
    }""")


@pytest.mark.parametrize("width", [320, 390, 1440])
def test_checkout_preserves_geometry_and_legacy_trial(store, inbox, width):
    with checkout_site(store, width) as (page, stripe, base):
        en = width == 320
        price = "$29.99/year" if en else "每月 $2.99"
        dialog = page.locator("dialog[open]")
        page.goto(base + "/#live/subscribe")
        action(dialog, "choose-year" if en else "choose-month").click()
        sign_in(page, inbox)
        checkout = action(dialog, "billing-checkout")
        checkout.click()
        page.wait_for_url("https://checkout.stripe.com/**")
        assert not any("trial_period_days" in k for k in stripe.form)
        page.goto(stripe.form["cancel_url"])
        expect(action(dialog, "billing-abandon")).to_be_enabled()
        checkout.scroll_into_view_if_needed()
        held = []
        endpoint = base + "/api/press/auth/billing/checkout"
        page.route(endpoint, lambda route: held.append(route), times=1)
        before = geometry(dialog)
        with page.expect_request(endpoint):
            checkout.click()
        expect(checkout).to_have_attribute("aria-busy", "true")
        expect(checkout).to_be_disabled()
        assert before == geometry(dialog)
        assert len(held) == 1
        held[0].continue_()
        page.wait_for_url("https://checkout.stripe.com/**")
        assert len(stripe.checkouts) == 1
        stripe.complete(status="trialing")
        page.goto(stripe.form["success_url"])
        billing = dialog.locator("[data-billing]")
        expect(billing).to_have_attribute("data-status", "trialing")
        end = stripe.subscription["items"]["data"][0]["current_period_end"]
        date = page.evaluate(
            """([ts,en]) => new Date(ts * 1000).toLocaleDateString(en ? 'en-GB' : 'zh-CN',
              { year: 'numeric', month: en ? 'short' : 'long', day: 'numeric' })""",
            [end, en],
        )
        expect(billing.locator(".plan-summary")).to_have_text(
            "Free trial" if en else "免费试用中"
        )
        expect(billing).to_contain_text(("Trial ends " if en else "试用至 ") + date)
        expect(billing).to_contain_text(price)
        expect(billing).to_contain_text("No real charges" if en else "不会实际扣款")
        expect(billing).not_to_contain_text("$0")
        expect(billing).not_to_contain_text("payment complete" if en else "付款成功")
        action(dialog, "account-mail").click()
        action(dialog, "preferences").click()
        mail = action(dialog, "unsubscribe")
        expect(mail).to_have_attribute("aria-checked", "true")
        mail.click()
        action(dialog, "confirm-unsubscribe").click()
        expect(action(dialog, "reactivate")).to_have_attribute("aria-checked", "false")
        assert not stripe.subscription["cancel_at_period_end"]
        action(dialog, "reactivate").click()
        expect(mail).to_be_visible()
        action(dialog, "dialog-back").click()
        expect(billing).to_have_attribute("data-tier", "pro")
        action(dialog, "billing-cancel").click()
        prompt = billing.locator("#renewal-prompt")
        expect(prompt).to_contain_text(date)
        expect(prompt).to_contain_text("trial will end" if en else "到期不再续费")
        action(dialog, "billing-confirm").click()
        expect(action(dialog, "billing-resume")).to_be_visible()
        expect(billing).to_contain_text(
            "No charge after the trial" if en else "试用结束后不会扣款"
        )
        expect(billing).to_contain_text(date)
        expect(billing).not_to_contain_text(price)
        action(dialog, "billing-resume").click()
        expect(prompt).to_contain_text(price)
        expect(prompt).to_contain_text(date)
        check_dialog(dialog, "billing-confirm", "billing-back")
        action(dialog, "billing-back").click()
        assert stripe.subscription["cancel_at_period_end"]
        action(dialog, "account-mail").click()
        expect(mail).to_have_attribute("aria-checked", "true")
        assert rows(store, "SELECT id FROM subscribers WHERE status='active'")
        action(dialog, "dialog-close").click()
        # A slow background status check must keep the whole panel on screen.
        check = base + "/api/press/auth/billing/status"
        page.route(check, lambda route: held.append(route), times=1)
        action(page, "account").click()
        with page.expect_request(check):
            action(dialog, "account-billing").click()
        expect(billing).to_have_attribute("aria-busy", "true")
        expect(dialog).not_to_contain_text(
            "Loading subscription" if en else "正在读取订阅信息"
        )
        expect(action(dialog, "billing-resume")).to_be_visible()
        before = geometry(dialog)
        held[1].continue_()
        expect(billing).to_have_attribute("aria-busy", "false")
        assert before == geometry(dialog)
        action(dialog, "dialog-back").click()
        action(dialog, "layout-display").click()
        page.locator(".display-form footer button").first.click()
        expect(action(dialog, "logout")).to_be_visible()
        action(dialog, "layout-sort").click()
        expect(page.locator("dialog.board-sort[open]")).to_be_visible()
