"""Per-reader feed settings on the local site, without Stripe checkout."""

import re

import pytest
from playwright.sync_api import expect

from .test_billing_browser import checkout_site, wait_for_mail
from .test_browser import action
from .test_readers import EMAIL


def verify(page, inbox, count, email=EMAIL):
    page.locator("dialog[open] #login-email").fill(email)
    action(page, "login-send").click()
    body = wait_for_mail(inbox, count).get_body(("plain",)).get_content()
    page.locator("dialog[open] #login-code").fill(
        re.search(r"(?<!\d)\d{6}(?!\d)", body)[0]
    )
    expect(action(page, "account")).to_be_visible()


def login(page, inbox, count=1):
    action(page, "login").click()
    verify(page, inbox, count)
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


def expire(store):
    with store.tx() as cur:
        cur.execute("UPDATE reader_sessions SET expires_at=now()")


def test_expired_layout_keeps_edits_and_merges_with_newer_cloud_fields(store, inbox):
    with checkout_site(store, 1440) as (page, _, base):
        endpoint = base + "/api/press/auth/layout"
        page.goto(base + "/")
        with page.expect_response(endpoint):
            login(page, inbox)
        tool(page, "显示设置")
        page.locator(".display-form .columns button").nth(1).click()
        expire(store)
        with page.expect_response(endpoint) as expired:
            page.locator(".display-form .save").click()
        assert expired.value.status == 401
        expect(page.locator("dialog[open] #login-email")).to_be_visible()
        grid = page.locator(".platforms-grid")
        expect(grid).to_have_attribute("style", re.compile(r"--columns:\s*2"))
        # A separate edit reached the account while this tab was signed out.
        with store.tx() as cur:
            cur.execute(
                """UPDATE reader_layouts SET layout=layout || '{"wrap":true}'::jsonb"""
            )
        with page.expect_response(endpoint) as recovered:
            verify(page, inbox, 2)
        assert recovered.value.ok
        assert recovered.value.request.post_data_json["changes"] == {"columns": 2}
        assert recovered.value.json()["layout"]["wrap"]
        expect(page.locator(".rank-column ol").first).to_have_class("multiline")
        expect(grid).to_have_attribute("style", re.compile(r"--columns:\s*2"))
        assert page.evaluate("localStorage.getItem('hotday-review-columns')") is None


def test_unsaved_board_order_survives_session_loss_with_open_dialog(store, inbox):
    with checkout_site(store, 1440) as (page, _, base):
        endpoint = base + "/api/press/auth/layout"
        page.goto(base + "/")
        with page.expect_response(endpoint):
            login(page, inbox)
        page.route(endpoint, lambda route: route.fulfill(status=503), times=1)
        with page.expect_response(endpoint) as failed:
            tool(page, "深色模式")
        assert failed.value.status == 503
        tool(page, "板块排序")
        boards = page.locator(".board-sort li[data-name]")
        second = boards.nth(1).get_attribute("data-name")
        boards.first.locator("button").nth(1).click()
        expire(store)
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        with page.expect_response(endpoint) as recovered:
            verify(page, inbox, 2)
        assert recovered.value.request.post_data_json["changes"] == {"dark": True}
        expect(boards.first).to_have_attribute("data-name", second)
        with page.expect_response(endpoint) as saved:
            page.locator(".board-sort footer button").last.click()
        assert saved.value.ok and saved.value.json()["layout"]["order"][0] == second


@pytest.mark.parametrize("exit_path", ["cancel", "switch", "logout"])
def test_abandoned_layout_never_leaks_to_guest_or_next_login(store, inbox, exit_path):
    with checkout_site(store, 1440) as (page, _, base):
        endpoint = base + "/api/press/auth/layout"
        page.goto(base + "/")
        with page.expect_response(endpoint):
            login(page, inbox)
        if exit_path == "logout":
            page.route(endpoint, lambda route: route.fulfill(status=503), times=1)
        else:
            expire(store)
        with page.expect_response(endpoint) as failed:
            page.locator(".issue-strip .dismiss").click()
        assert failed.value.status == (503 if exit_path == "logout" else 401)
        if exit_path == "cancel":
            page.locator("dialog[open] #login-email").wait_for()
            action(page, "dialog-close").click()
        else:
            if exit_path == "switch":
                with page.expect_response(endpoint) as other:
                    verify(page, inbox, 2, "other@example.test")
                assert other.value.json()["layout"]["banner"]
                expect(page.locator(".issue-strip")).to_be_visible()
            action(page, "account").click()
            action(page, "logout").click()
        expect(action(page, "login")).to_be_visible()
        expect(page.locator(".issue-strip")).to_be_visible()
        assert (
            page.evaluate("localStorage.getItem('hotday-review-show-edition')") is None
        )
        writes = []
        page.on(
            "request", lambda req: writes.append(req) if req.url == endpoint else None
        )
        login(page, inbox, len(inbox.files()) + 1)
        expect(page.locator(".issue-strip")).to_be_visible()
        assert not writes
