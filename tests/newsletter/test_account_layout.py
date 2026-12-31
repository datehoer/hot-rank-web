"""Check reader dialogs on narrow dark English and wide light Chinese screens."""

import re

import pytest
from playwright.sync_api import expect

from .test_billing_browser import checkout_site, wait_for_mail
from .test_browser import action


def check_dialog(dialog, *controls):
    expect(dialog).to_be_visible()
    for name in (*controls, "dialog-close"):
        control = action(dialog, name)
        # Allow normal vertical scrolling, but require an unobstructed click target.
        control.click(trial=True)
        expect(control).to_be_in_viewport(ratio=0.99)

    overflow = dialog.evaluate(
        """async dialog => {
            await document.fonts.ready
            const scrollers = [...dialog.querySelectorAll('*')].filter(el =>
                ['auto', 'scroll'].includes(getComputedStyle(el).overflowX))
            return [document.documentElement, dialog, ...scrollers]
                .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1)
                .map(el => [el.tagName, el.className, el.clientWidth, el.scrollWidth])
        }"""
    )
    assert not overflow, (controls, overflow)


@pytest.mark.parametrize("width", [320, 1440])
def test_reader_dialog_layout_and_keyboard_exit(store, inbox, width):
    with checkout_site(store, width) as (page, stripe, base):
        page.goto(base + "/")
        login = action(page, "login")
        # The account entry and the display settings share the same sheet shell.
        page.locator(".brand-row .options").click()
        page.locator("#reader-tools .display").click()
        dialog = page.locator("dialog[open]")
        expect(dialog).to_be_visible()

        def appearance():
            return dialog.evaluate("""d => {
                const s = getComputedStyle(d)
                return [s.backgroundColor, s.borderRadius, s.padding, getComputedStyle(d.querySelector("h2")).font]
            }""")

        settings = appearance()
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        login.press("Enter")
        expect(dialog.locator("#login-email")).to_be_focused()
        assert appearance() == settings
        check_dialog(dialog, "login-send")
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        expect(login).to_be_focused()

        # A long toolbar used to push the close button off the right edge on phones.
        page.locator(".issue-strip .try").click()
        check_dialog(dialog, "archive", "subscribe")
        action(dialog, "archive").click()
        check_dialog(dialog, "dialog-back", "subscribe")
        action(dialog, "dialog-close").click()

        action(page, "open-subscription").click()
        check_dialog(dialog, "choose-month", "choose-year", "choose-sample")
        action(dialog, "choose-month").click()
        # The verification step must wrap even an address wider than the screen.
        dialog.locator("#login-email").fill("reader-" + "a" * 48 + "@example.test")
        action(dialog, "login-send").click()
        field = dialog.locator("#login-code")
        expect(field).to_be_focused()
        expect(field).to_have_attribute("autocomplete", "one-time-code")
        expect(dialog.locator(".code-entry > span")).to_have_count(6)
        expect(dialog.locator(".code-entry .current")).to_have_count(1)
        expect(dialog.locator("form.reader-login button[type=submit]")).to_have_count(0)
        check_dialog(dialog, "login-edit")
        message = wait_for_mail(inbox, 1).get_body(("plain",)).get_content()
        code = re.search(r"(?<!\d)\d{6}(?!\d)", message)
        assert code
        field.fill(code[0])
        check_dialog(dialog, "billing-checkout", "dialog-back")

        action(dialog, "billing-checkout").click()
        page.wait_for_url("https://checkout.stripe.com/**")
        stripe.complete(status="active")
        page.goto(stripe.form["success_url"])
        check_dialog(dialog, "billing-cancel", "account-mail")
        action(dialog, "dialog-back").click()
        check_dialog(
            dialog,
            "logout",
            "account-billing",
            "layout-sort",
            "layout-devices",
            "account-mail",
        )
        action(dialog, "account-mail").click()
        check_dialog(dialog, "claim-sample", "preferences")
        action(dialog, "preferences").press("Escape")
        expect(dialog).to_have_count(0)
        expect(action(page, "account")).to_be_visible()
