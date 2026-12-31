"""Manage independent browser logins using the local reader and SMTP inbox."""

import pytest
from playwright.sync_api import expect

from .test_account_layout import check_dialog
from .test_billing_browser import checkout_site
from .test_browser import action
from .test_layout_browser import login


@pytest.mark.parametrize("width", [320, 1440])
def test_sign_out_one_device_then_everywhere(store, inbox, width):
    with checkout_site(store, width) as (page, _, base):
        endpoint = base + "/api/press/auth/"
        page.goto(base + "/")
        login(page, inbox)
        device = page.context.browser.new_context(
            user_agent="Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Version/17.0 Mobile Safari/604.1"
        )
        try:
            device.set_default_timeout(6000)
            device.route(
                "**/*",
                lambda route: (
                    route.continue_() if route.request.url.startswith(base + "/") else route.abort()
                ),
            )
            other = device.new_page()
            other.goto(base + "/")
            login(other, inbox, 2)
            dialog = page.locator("dialog[open]")
            current = dialog.locator('article[data-current="true"]')
            remote = dialog.locator('article[data-current="false"]')
            action(page, "account").click()
            page.route(endpoint + "devices", lambda route: route.fulfill(status=503), times=1)
            action(dialog, "layout-devices").click()
            expect(action(dialog, "devices-retry")).to_be_visible()
            expect(current.locator("time[datetime]")).to_have_count(3)
            expect(remote).to_have_count(0)
            with page.expect_response(endpoint + "devices") as listing:
                action(dialog, "devices-retry").click()
            assert listing.value.ok and listing.value.request.post_data_json == {}
            expect(current).to_contain_text("Chrome")
            expect(current.locator("time[datetime]")).to_have_count(3)
            expect(action(current, "device-revoke")).to_have_count(0)
            expect(remote).to_contain_text("Safari · iOS")
            expect(remote.locator("time[datetime]")).to_have_count(3)
            expect(dialog.locator(".devices .note")).to_contain_text("30")
            expect(dialog.locator(".devices .note")).to_contain_text("90")
            check_dialog(dialog, "device-revoke", "device-logout-all")

            # A canceled confirmation leaves both devices signed in.
            revoke = action(remote, "device-revoke")
            revoke.click()
            expect(dialog.locator("#device-prompt")).to_contain_text("Safari · iOS")
            action(dialog, "device-cancel").click()
            expect(revoke).to_be_focused()
            revoke.click()
            pending = []
            page.route(endpoint + "revoke", lambda route: pending.append(route))
            confirm = action(dialog, "device-confirm")
            bounds = dialog.bounding_box()
            with page.expect_request(endpoint + "revoke"):
                confirm.evaluate("button => { button.click(); button.click() }")
            expect(confirm).to_be_disabled()
            expect(action(dialog, "device-cancel")).to_be_disabled()
            assert dialog.bounding_box() == bounds
            assert len(pending) == 1
            with page.expect_response(endpoint + "revoke") as single:
                pending[0].continue_()
            assert single.value.ok
            expect(remote).to_have_count(0)
            expect(current).to_be_visible()
            other.reload()
            expect(action(other, "login")).to_be_visible()

            # A new session in the other browser appears the next time the list opens.
            action(dialog, "dialog-back").click()
            login(other, inbox, 3)
            with page.expect_response(endpoint + "devices"):
                action(dialog, "layout-devices").click()
            expect(remote).to_have_count(1)
            sign_out = action(dialog, "device-logout-all")
            sign_out.click()
            expect(dialog.locator("#device-prompt")).to_contain_text(
                "including this one" if width == 320 else "当前设备也会退出"
            )
            action(dialog, "device-cancel").click()
            expect(sign_out).to_be_focused()
            sign_out.click()
            check_dialog(dialog, "device-cancel", "device-confirm")

            # A failed sign-out must leave the list and the signed-in UI intact.
            page.route(endpoint + "logout-all", lambda route: route.fulfill(status=503), times=1)
            confirm.click()
            expect(dialog.locator('[role="alert"]')).to_be_visible()
            expect(action(page, "account")).to_be_visible()
            expect(remote).to_be_visible()
            sibling = page.context.new_page()
            try:
                sibling.goto(base + "/")
                expect(action(sibling, "account")).to_be_visible()
                with page.expect_response(endpoint + "logout-all") as all_devices:
                    confirm.click()
                assert all_devices.value.ok and all_devices.value.request.post_data_json == {}
                expect(action(sibling, "login")).to_be_visible()
            finally:
                sibling.close()
            expect(action(page, "login")).to_be_visible()
            for tab in (other, page):
                tab.reload()
                expect(action(tab, "login")).to_be_visible()
        finally:
            device.close()
