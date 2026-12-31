"""Exercise the public reader with the local SMTP inbox and simulated Stripe."""

import re

import pytest
from playwright.sync_api import expect

from .test_billing_browser import checkout_site, no_member_controls, wait_for_mail
from .test_browser import action
from .test_readers import EMAIL, rows


def sign_in(page, inbox, email=EMAIL):
    dialog = page.locator("dialog[open]")
    dialog.locator("#login-email").fill(email)
    action(dialog, "login-send").click()
    message = wait_for_mail(inbox, 1)
    assert str(message["To"]) == email
    body = message.get_body(("plain",)).get_content()
    code = re.search(r"(?<!\d)\d{6}(?!\d)", body)
    assert code
    dialog.locator("#login-code").fill(code[0])
    expect(action(page, "account")).to_be_visible()


def test_full_address_on_account_and_offers(store, inbox):
    with checkout_site(store, 320) as (page, _, base):
        email = "a-long-personal-address-for-checkout+hotday@example.test"
        dialog = page.locator("dialog[open]")
        page.goto(base + "/#live/manage")
        sign_in(page, inbox, email)
        for route, section in (("manage", ".identity"), ("subscribe", ".access")):
            page.goto(base + "/#live/" + route)
            page.reload()
            expect(dialog.locator(section + " bdi")).to_have_text(email)
            assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth")


def choose_from_preview(page, plan):
    home = page.url
    page.locator(".issue-strip .try").click()
    dialog = page.locator("dialog[open]")
    action(dialog, "subscribe").click()
    action(dialog, "choose-" + plan).click()
    expect(page).to_have_url(home)
    assert len(page.context.pages) == 1
    return dialog


@pytest.mark.parametrize("width", [390, 1440])
def test_login_preview_checkout_and_returning_member(store, inbox, width):
    with checkout_site(store, width) as (page, stripe, base):
        page.goto(base + "/")
        action(page, "open-subscription").click()
        dialog = page.locator("dialog[open]")
        expect(dialog).to_contain_text("$2.99")
        expect(dialog).to_contain_text("$29.99")
        action(dialog, "preview").click()
        action(dialog, "pdf").wait_for()
        action(dialog, "archive").click()
        expect(dialog.locator(".archive")).to_be_visible()
        action(dialog, "dialog-back").click()
        action(dialog, "pdf").wait_for()
        dialog.locator(".dialog-page").evaluate("el => el.scrollTop = 130")
        action(dialog, "subscribe").click()
        expect(dialog).to_contain_text("$2.99")
        action(dialog, "dialog-close").click()
        expect(page).to_have_url(base + "/")
        action(page, "login").click()
        sign_in(page, inbox)
        page.reload()
        expect(action(page, "account")).to_be_visible()
        assert not rows(
            store, "SELECT id FROM subscribers WHERE confirmed_at IS NOT NULL"
        )
        assert not rows(store, "SELECT id FROM deliveries")
        assert not stripe.checkouts

        # Closing a preview should reveal the same feed without rebuilding it.
        teaser = page.locator(".issue-strip .teaser")
        expect(teaser).to_contain_text("013")
        original = teaser.element_handle()
        y = page.evaluate("() => { window.scrollTo(0, 12); return window.scrollY }")
        teaser.click()
        expect(page.locator("dialog[open]")).to_contain_text("013")
        expect(page).to_have_url(base + "/")
        page.keyboard.press("Escape")
        expect(page.locator("dialog[open]")).to_have_count(0)
        assert original.evaluate("node => node.isConnected")
        assert page.evaluate("window.scrollY") == y

        dialog = choose_from_preview(page, "year")
        action(dialog, "billing-checkout").wait_for()
        no_member_controls(page)
        assert not stripe.checkouts
        action(dialog, "billing-checkout").click()
        page.wait_for_url("https://checkout.stripe.com/**")
        assert stripe.form["line_items[0][price]"] == "price_year"
        assert len(page.context.pages) == 1
        stripe.complete(status="active")
        page.goto(stripe.form["success_url"])
        expect(page.locator("[data-billing]")).to_have_attribute("data-tier", "pro")
        action(page, "account-mail").click()
        expect(action(page, "preferences")).to_be_visible()
        assert not rows(
            store, "SELECT id FROM subscribers WHERE confirmed_at IS NOT NULL"
        )
        action(page, "preferences").click()
        expect(action(page, "unsubscribe")).to_be_visible()
        assert rows(store, "SELECT id FROM subscribers WHERE status='active'")

        page.goto(base + "/")
        page.reload()
        expect(action(page, "account")).to_be_visible()
        expect(action(page, "open-subscription")).to_have_count(0)
        action(page, "account").click()
        expect(action(page, "choose-month")).to_have_count(0)
        expect(dialog.locator(".identity")).to_contain_text("HotDay Pro")
        expect(action(page, "account-billing")).to_contain_text("每年 $29.99")
        expect(action(page, "account-mail")).to_contain_text("已开启")
        action(page, "account-billing").click()
        expect(page.locator("[data-billing]")).to_have_attribute("data-tier", "pro")
        action(page, "account-mail").click()
        expect(action(page, "preferences")).to_be_visible()
        assert len(inbox.files()) == 1
        action(page, "dialog-back").click()
        action(page, "dialog-back").click()
        action(page, "logout").click()
        expect(action(page, "login")).to_be_visible()
        page.reload()
        expect(action(page, "login")).to_be_visible()
        no_member_controls(page)


@pytest.mark.parametrize("plan", ["month", "sample"])
def test_anonymous_choice_survives_email_login(store, inbox, plan):
    with checkout_site(store, 390) as (page, stripe, base):
        page.goto(base + "/")
        dialog = choose_from_preview(page, plan)
        sign_in(page, inbox)
        button = action(
            dialog, "claim-free" if plan == "sample" else "billing-checkout"
        )
        button.wait_for()
        no_member_controls(page)
        assert not stripe.checkouts
        assert len(inbox.files()) == 1
        assert not rows(store, "SELECT id FROM deliveries")
        button.click()
        if plan == "sample":
            expect(dialog).to_contain_text("样刊已安排发送")
            sample = wait_for_mail(inbox, 2)
            assert "013" in sample["Subject"]
            assert not list(sample.iter_attachments())
            assert not stripe.checkouts
        else:
            page.wait_for_url("https://checkout.stripe.com/**")
            assert stripe.form["line_items[0][price]"] == "price_month"
            page.goto(stripe.form["cancel_url"])
            expect(action(page, "billing-checkout")).to_be_visible()
            expect(action(page, "billing-abandon")).to_be_visible()
            assert not rows(
                store, "SELECT id FROM subscribers WHERE confirmed_at IS NOT NULL"
            )
            assert len(inbox.files()) == 1
            assert not rows(store, "SELECT id FROM deliveries")
        no_member_controls(page)


def test_reopen_login_and_logout_in_another_tab(store, inbox):
    with checkout_site(store, 320) as (page, stripe, base):
        page.goto(base + "/")
        action(page, "login").click()
        page.locator("#login-email").fill(EMAIL)
        action(page, "login-send").click()
        expect(page.locator("#login-code")).to_be_focused()
        body = wait_for_mail(inbox, 1).get_body(("plain",)).get_content()
        code = re.search(r"(?<!\d)\d{6}(?!\d)", body)[0]
        page.keyboard.press("Escape")
        action(page, "login").click()
        expect(action(page, "login-resend")).to_be_disabled()
        field = page.locator("#login-code")
        expect(field).to_be_focused()
        attempts = []
        page.on(
            "request",
            lambda req: (
                attempts.append(req.url) if req.url.endswith("/auth/verify") else None
            ),
        )
        field.fill("000000" if code != "000000" else "000001")
        expect(page.locator("#login-error")).to_be_visible()
        expect(field).to_have_value("")
        expect(field).to_be_focused()
        field.press_sequentially(code[:5])
        expect(page.locator("#login-error")).to_have_count(0)
        expect(page.locator(".code-entry .filled")).to_have_count(5)
        expect(page.locator(".code-entry .current")).to_have_count(1)
        assert len(attempts) == 1
        field.press_sequentially(code[5:])
        expect(action(page, "account-billing")).to_be_visible()
        action(page, "account-billing").click()
        expect(action(page, "choose-month")).to_be_visible()
        assert len(attempts) == 2
        other = page.context.new_page()
        other.goto(base + "/#live/manage")
        action(other, "logout").click()
        expect(page.locator("#login-email")).to_be_visible()
        expect(action(page, "choose-month")).to_have_count(0)
        assert not stripe.checkouts
        assert len(inbox.files()) == 1
        other.close()


def test_paste_code_once_and_retry_network_failure(store, inbox):
    with checkout_site(store, 390) as (page, _, base):
        page.goto(base + "/")
        action(page, "login").click()
        page.locator("#login-email").fill(EMAIL)
        action(page, "login-send").click()
        field = page.locator("#login-code")
        expect(field).to_be_focused()
        body = wait_for_mail(inbox, 1).get_body(("plain",)).get_content()
        code = re.search(r"(?<!\d)\d{6}(?!\d)", body)[0]
        field.fill("12")
        attempts = []
        page.route("**/auth/verify", lambda route: attempts.append(route))
        # Paste a whole code over two digits, then immediately press Enter.
        with page.expect_request("**/auth/verify"):
            field.evaluate(
                """(input, text) => {
                    const data = new DataTransfer()
                    data.setData('text/plain', text)
                    input.dispatchEvent(new ClipboardEvent('paste', {
                        clipboardData: data, bubbles: true, cancelable: true
                    }))
                }""",
                code[:3] + " " + code[3:],
            )
        field.evaluate("input => input.form.requestSubmit()")
        expect(field).to_have_value(code)
        expect(field).not_to_be_editable()
        assert len(attempts) == 1
        attempts[0].abort()
        expect(page.locator("#login-error")).to_be_visible()
        expect(field).to_have_value(code)
        page.unroute("**/auth/verify")
        action(page, "login-retry").click()
        expect(action(page, "account")).to_be_visible()
        assert len(inbox.files()) == 1


@pytest.mark.parametrize("width", [320, 390, 1440])
def test_overview_distinguishes_trial_renewal_and_sample_delivery(store, inbox, width):
    from .test_account_layout import check_dialog

    with checkout_site(store, width) as (page, stripe, base):
        en = width == 320
        dialog = page.locator("dialog[open]")
        page.goto(base + "/#live/manage")
        sign_in(page, inbox)
        bill = action(dialog, "account-billing")
        mail = action(dialog, "account-mail")
        identity = dialog.locator(".identity")
        expect(identity).to_contain_text("Free reader" if en else "免费读者")
        expect(mail).to_contain_text("Off" if en else "未开启")
        expect(dialog.locator("header [data-action=logout]")).to_have_count(0)
        expect(dialog.locator("footer [data-action=logout]")).to_be_visible()
        bill.click()
        action(dialog, "choose-year" if en else "choose-month").click()
        action(dialog, "billing-checkout").click()
        page.wait_for_url("https://checkout.stripe.com/**")
        stripe.complete(status="trialing")
        page.goto(stripe.form["success_url"])
        action(dialog, "billing-cancel").wait_for()
        mail.click()
        action(dialog, "claim-sample").click()
        expect(action(dialog, "unsubscribe")).to_have_attribute("aria-checked", "true")
        expect(dialog).to_contain_text("Sample claimed" if en else "已领取样刊")
        wait_for_mail(inbox, 2)
        action(dialog, "dialog-back").click()
        action(dialog, "dialog-back").click()
        price = "$29.99/year" if en else "每月 $2.99"
        trial = "Free trial" if en else "免费试用中"
        expect(identity).to_contain_text(trial)
        expect(bill).to_contain_text("Test mode" if en else "测试模式")
        assert bill.evaluate("""el => {
            const title = el.querySelector("strong").getBoundingClientRect()
            const arrow = el.querySelector("svg").getBoundingClientRect()
            return arrow.right > title.right && arrow.top >= title.top && arrow.bottom <= title.bottom
        }""")
        expect(bill).to_contain_text(price)
        expect(bill).not_to_contain_text("$0")
        expect(mail).to_contain_text("On" if en else "已开启")
        expect(mail).not_to_contain_text("Sample claimed" if en else "已领取样刊")
        expect(action(dialog, "layout-devices")).to_contain_text("1")
        check_dialog(
            dialog,
            "account-billing",
            "layout-following",
            "layout-sort",
            "layout-display",
            "account-mail",
            "layout-devices",
            "logout",
        )
        bill.click()
        action(dialog, "billing-cancel").click()
        action(dialog, "billing-confirm").click()
        action(dialog, "billing-resume").wait_for()
        action(dialog, "dialog-back").click()
        expect(identity).to_contain_text(trial)
        expect(bill).to_contain_text("No further charges" if en else "不会扣款")
        expect(bill).not_to_contain_text(price)
        expect(mail).to_contain_text("On" if en else "已开启")
        mail.click()
        action(dialog, "unsubscribe").click()
        action(dialog, "confirm-unsubscribe").click()
        expect(action(dialog, "reactivate")).to_have_attribute("aria-checked", "false")
        action(dialog, "dialog-back").click()
        expect(mail).to_contain_text("Off" if en else "已关闭")
        expect(bill).to_contain_text("No further charges" if en else "不会扣款")
        assert len(stripe.checkouts) == 1
        assert len(inbox.files()) == 2
