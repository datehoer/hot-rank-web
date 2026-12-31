"""Manage independent browser logins using the local reader and SMTP inbox."""

import pytest
from playwright.sync_api import expect

from .test_account_layout import check_dialog
from .test_billing_browser import checkout_site
from .test_browser import action
from .test_layout_browser import login


def check_confirmation_on_return(page, dialog, endpoint):
    """A foreground session check must not refresh or confirm a pending sign-out."""
    requests = []
    device_urls = {endpoint + key for key in ("devices", "revoke", "logout-all")}

    def record(request):
        if request.url in device_urls:
            requests.append(request.url)

    expect(action(dialog, "devices-refresh")).to_be_disabled()
    page.on("request", record)
    try:
        with page.expect_response(endpoint + "session"):
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(action(dialog, "device-confirm")).to_be_enabled()
        expect(dialog.locator("#device-prompt")).to_be_visible()
        assert not requests
    finally:
        page.remove_listener("request", record)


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
                    route.continue_()
                    if route.request.url.startswith(base + "/")
                    else route.abort()
                ),
            )
            other = device.new_page()
            other.goto(base + "/")
            login(other, inbox, 2)
            dialog = page.locator("dialog[open]")
            current = dialog.locator('article[data-current="true"]')
            remote = dialog.locator('article[data-current="false"]')
            open_devices = action(dialog, "layout-devices")
            count = dialog.locator('.list-tools [role="status"]')
            refresh = action(dialog, "devices-refresh")
            page.bring_to_front()
            action(page, "account").click()
            expect(open_devices).to_contain_text("2")
            page.route(
                endpoint + "devices", lambda route: route.fulfill(status=503), times=1
            )
            open_devices.click()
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
            expect(count).to_have_text(
                "2 active sessions" if width == 320 else "共 2 个登录会话"
            )
            expect(dialog.locator(".devices .hint")).to_contain_text(
                "same device" if width == 320 else "同一设备"
            )
            expect(dialog.locator(".devices .note")).to_contain_text("30")
            expect(dialog.locator(".devices .note")).to_contain_text("90")
            check_dialog(
                dialog, "devices-refresh", "device-revoke", "device-logout-all"
            )

            # Older logins can lack browser metadata until the next activity.
            old = listing.value.json()
            old["devices"][1].update(browser="Unknown", platform="Unknown")
            page.route(
                endpoint + "devices", lambda route: route.fulfill(json=old), times=1
            )
            refresh.click()
            expect(remote).to_contain_text(
                "Device details unavailable" if width == 320 else "设备信息暂缺"
            )
            expect(remote.locator("time[datetime]")).to_have_count(3)
            with page.expect_response(endpoint + "devices") as refreshed:
                refresh.click()
            assert refreshed.value.ok and refreshed.value.request.post_data_json == {}
            expect(remote).to_contain_text("Safari · iOS")

            # Keep the old rows visible but disable actions on a stale list.
            revoke = action(remote, "device-revoke")
            page.route(
                endpoint + "devices", lambda route: route.fulfill(status=503), times=1
            )
            refresh.click()
            expect(action(dialog, "devices-retry")).to_be_visible()
            expect(revoke).to_be_disabled()
            expect(action(dialog, "device-logout-all")).to_be_disabled()
            action(dialog, "devices-retry").click()
            expect(revoke).to_be_enabled()

            # A canceled confirmation leaves both devices signed in.
            revoke.click()
            expect(dialog.locator("#device-prompt")).to_contain_text("Safari · iOS")
            check_confirmation_on_return(page, dialog, endpoint)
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
            expect(count).to_have_text(
                "1 active session" if width == 320 else "共 1 个登录会话"
            )
            other.reload()
            expect(action(other, "login")).to_be_visible()

            # The overview and the already open list both reflect session changes.
            action(dialog, "dialog-back").click()
            expect(open_devices).to_contain_text("1")
            with page.expect_response(endpoint + "devices"):
                open_devices.click()
            expect(refresh).to_be_enabled()
            login(other, inbox, 3)
            with page.expect_response(endpoint + "devices") as visible:
                if page.evaluate("document.hidden"):
                    page.bring_to_front()
                else:
                    page.evaluate(
                        "document.dispatchEvent(new Event('visibilitychange'))"
                    )
            assert visible.value.ok and visible.value.request.post_data_json == {}
            expect(remote).to_have_count(1)
            sign_out = action(dialog, "device-logout-all")
            sign_out.click()
            expect(dialog.locator("#device-prompt")).to_contain_text(
                "including this one" if width == 320 else "当前设备也会退出"
            )
            check_confirmation_on_return(page, dialog, endpoint)
            action(dialog, "device-cancel").click()
            expect(sign_out).to_be_focused()
            sign_out.click()
            check_dialog(dialog, "device-cancel", "device-confirm")

            # A failed sign-out must leave the list and the signed-in UI intact.
            page.route(
                endpoint + "logout-all",
                lambda route: route.fulfill(status=503),
                times=1,
            )
            confirm.click()
            expect(dialog.locator('[role="alert"]')).to_be_visible()
            check_confirmation_on_return(page, dialog, endpoint)
            expect(action(page, "account")).to_be_visible()
            expect(remote).to_be_visible()
            sibling = page.context.new_page()
            try:
                sibling.goto(base + "/")
                expect(action(sibling, "account")).to_be_visible()
                with page.expect_response(endpoint + "logout-all") as all_devices:
                    confirm.click()
                assert (
                    all_devices.value.ok
                    and all_devices.value.request.post_data_json == {}
                )
                expect(action(sibling, "login")).to_be_visible()
            finally:
                sibling.close()
            expect(action(page, "login")).to_be_visible()
            for tab in (other, page):
                tab.reload()
                expect(action(tab, "login")).to_be_visible()
        finally:
            device.close()
