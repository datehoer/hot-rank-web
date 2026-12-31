"""Per-reader feed settings on the local site, without Stripe checkout."""

import re

from playwright.sync_api import expect

from .test_billing_browser import checkout_site, wait_for_mail
from .test_browser import action
from .test_readers import EMAIL


def login(page, inbox, count=1):
    action(page, "login").click()
    page.locator("#login-email").fill(EMAIL)
    action(page, "login-send").click()
    body = wait_for_mail(inbox, count).get_body(("plain",)).get_content()
    page.locator("#login-code").fill(re.search(r"(?<!\d)\d{6}(?!\d)", body)[0])
    expect(action(page, "account")).to_be_visible()
    action(page, "dialog-close").click()


def tool(page, name):
    page.locator(".brand-row .options").click()
    page.locator("#reader-tools button").filter(has_text=name).click()


def test_guest_import_and_same_reader_on_another_device(store, inbox):
    with checkout_site(store, 1440) as (page, stripe, base):
        endpoint = base + "/api/press/auth/layout"
        page.goto(base + "/")
        tool(page, "显示设置")
        page.locator(".display-form .columns button").nth(1).click()
        page.locator(".display-form [role=switch]").first.click()
        page.locator(".display-form .save").click()
        with page.expect_response(endpoint) as initial:
            login(page, inbox)
        assert initial.value.ok and initial.value.request.post_data_json["initialize"]
        imported = initial.value.json()["layout"]
        assert imported["columns"] == 2 and imported["wrap"]

        tool(page, "板块排序")
        boards = page.locator(".board-sort li[data-name]")
        first, second, third = [
            boards.nth(i).get_attribute("data-name") for i in range(3)
        ]
        boards.first.locator("button").nth(1).click()
        boards.nth(2).locator("button").last.click()
        with page.expect_response(endpoint) as saved:
            page.locator(".board-sort footer button").last.click()
        patch = saved.value.request.post_data_json["changes"]
        assert saved.value.ok and set(patch) == {"order", "hidden"}
        assert patch["order"][:2] == [second, first] and patch["hidden"] == [third]
        tool(page, "管理关注")
        with page.expect_response(endpoint) as followed:
            page.locator(".choices button").first.click()
        assert followed.value.request.post_data_json["changes"] == {
            "following": [second]
        }
        action(page, "dialog-close").click()
        with page.expect_response(endpoint) as language:
            tool(page, "切换到英文")
        assert language.value.json()["layout"]["locale"] == "en"

        # A separate context shares neither the session nor local preferences.
        device = page.context.browser.new_context(
            viewport={"width": 1440, "height": 844}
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
            writes = []
            other.on(
                "request",
                lambda req: writes.append(req) if req.url == endpoint else None,
            )
            other.goto(base + "/")
            login(other, inbox, 2)
            expect(other.locator("html")).to_have_attribute("lang", "en")
            expect(other.locator(".platforms-grid")).to_have_attribute(
                "style", re.compile(r"--columns:\s*2")
            )
            expect(other.locator(".rank-column ol").first).to_have_class("multiline")
            titles = other.locator(".rank-column h2 span")
            expect(titles.first).to_have_text(second)
            expect(titles.filter(has_text=third)).to_have_count(0)
            tool(other, "Manage following")
            expect(other.locator(".choices [aria-pressed=true]")).to_have_text(second)
            assert not writes
            action(other, "dialog-close").click()
            action(other, "account").click()
            action(other, "logout").click()
            expect(action(other, "login")).to_be_visible()
            expect(other.locator("html")).to_have_attribute("lang", "zh-CN")
            expect(other.locator(".platforms-grid.custom-columns")).to_have_count(0)
            expect(titles.first).to_have_text(first)
        finally:
            device.close()
        assert not stripe.checkouts


def test_retry_sync_and_restore_guest_across_tabs(store, inbox):
    with checkout_site(store, 1440) as (page, _, base):
        endpoint = base + "/api/press/auth/layout"
        page.goto(base + "/")
        with page.expect_response(endpoint):
            login(page, inbox)
        sibling = page.context.new_page()
        sibling.goto(base + "/")
        expect(action(sibling, "account")).to_be_visible()
        page.route(endpoint, lambda route: route.fulfill(status=503), times=1)
        with page.expect_response(endpoint) as failed:
            page.locator(".issue-strip .dismiss").click()
        assert failed.value.status == 503
        action(page, "account").click()
        with page.expect_response(endpoint) as retried:
            action(page, "layout-retry").click()
        assert retried.value.ok
        assert retried.value.request.post_data_json["changes"] == {"banner": False}
        expect(sibling.locator(".issue-strip")).to_have_count(0)
        action(page, "logout").click()
        for tab in (page, sibling):
            expect(action(tab, "login")).to_be_visible()
            expect(tab.locator(".issue-strip")).to_be_visible()
            assert (
                tab.evaluate("localStorage.getItem('hotday-review-show-edition')")
                is None
            )
        sibling.close()
