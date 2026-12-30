"""Real browser, FastAPI, isolated PostgreSQL, SMTP and local inbox HTTP UI."""

import os
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from hotrank.newsletter import archive, samples
from hotrank.newsletter.__main__ import background, initialize
from hotrank.newsletter.app import create_app, mount_reader
from hotrank.newsletter.db import ROOT
from hotrank.newsletter.sandbox import free_port

from .test_queue import jobs


@contextmanager
def site(store, inbox):
    port, mailport = free_port(), free_port()
    store.base = f"http://127.0.0.1:{port}"
    store.auto_send = True
    initialize(store, inbox)
    app = create_app(store)
    mount_reader(app)
    with background(app, port), background(inbox.web(), mailport):
        yield store.base + "/", f"http://127.0.0.1:{mailport}/"


def check(page, name):
    page.evaluate("document.fonts.ready")
    page.evaluate("window.scrollTo(0,0)")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"), name
    dest = Path(os.environ.get("PRESS_SHOTS", ROOT / ".press-local/screens"))
    dest.mkdir(exist_ok=True, parents=True)
    page.screenshot(
        path=dest / f"{name}-{page.viewport_size['width']}.png", full_page=True, animations="disabled"
    )


def action(page, name):
    return page.locator(f'[data-action="{name}"]').first


def open_letter(box, mailbox):
    box.goto(mailbox)
    box.locator("li a").first.click()
    box.locator("body").wait_for()


def from_mail(box, purpose):
    with box.context.expect_page() as tab:
        box.locator('a[href*="#live/' + purpose + '/"]').first.click()
    page = tab.value
    page.wait_for_load_state()
    return page


@pytest.mark.parametrize(
    "width,english,dark", [(1440, False, False), (390, True, False), (320, True, True)]
)
def test_full_browser_path(store, inbox, width, english, dark):
    for i in range(4):
        latest = archive.publish(store, samples.issue(i))
    with site(store, inbox) as (base, mailbox), sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
        ctx.set_default_timeout(6000)
        errors = []
        outside = []

        def local(route):
            if route.request.url.startswith((base, mailbox)):
                route.continue_()
            else:
                outside.append(route.request.resource_type)
                route.abort()

        ctx.route("**/*", local)
        ctx.on(
            "page", lambda page: page.on("pageerror", lambda error: errors.append(error.message[:100]))
        )
        ctx.add_init_script(f"""if (location.origin === "{base[:-1]}") {{ localStorage.setItem('hotday-review-locale','{"en" if english else "zh"}')
                localStorage.setItem('hotday-review-dark','{str(dark).lower()}') }}""")
        page = ctx.new_page()
        page.goto(base)
        expect(page.locator(".teaser")).to_contain_text("013")
        assert page.locator("html").get_attribute("lang") == ("en" if english else "zh-CN")
        assert page.evaluate("document.documentElement.classList.contains('dark')") == dark
        check(page, "home")
        page.locator(".teaser").focus()
        page.keyboard.press("Enter")
        action(page, "read").wait_for()
        check(page, "read")
        action(page, "archive").click()
        expect(page.locator(".entry")).to_have_count(4)
        check(page, "archive")
        page.locator(".entry").nth(1).click()
        page.reload()
        expect(page.locator(".press-view")).to_contain_text("012")
        assert page.locator('.press-view a[href^="https://"]').count() >= 8
        page.go_back()
        expect(page.locator(".entry")).to_have_count(4)
        page.go_back()
        action(page, "subscribe").click()
        page.locator("#reader-email").wait_for()
        page.locator('input[value="full"]').check()
        check(page, "subscribe")
        address = "r" * 60 + "@example.test"
        page.locator("#reader-email").fill(address)
        page.locator("#reader-email").press("Enter")
        action(page, "resend").wait_for()
        check(page, "pending")
        box = ctx.new_page()
        open_letter(box, mailbox)
        expect(box.locator("body")).to_contain_text("HotDay")
        box.locator('a[href*="#live/confirm/"]').click()
        action(box, "confirm").wait_for()
        assert not jobs(store, latest)
        action(box, "confirm").click()
        action(box, "manage").click()
        action(box, "pause").wait_for()
        box.reload()
        expect(box.locator(".record h1")).to_have_text("r***@example.test")
        check(box, "manage")
        box.locator('input[value="morning"]').check()
        action(box, "preferences").click()
        expect(box.locator(".management")).to_have_attribute("aria-busy", "false")
        box.reload()
        expect(box.locator('input[value="morning"]')).to_be_checked()
        box.locator("select[name=duration]").select_option("manual")
        action(box, "pause").click()
        action(box, "resume").wait_for()
        box.reload()
        action(box, "resume").click()
        action(box, "pause").wait_for()
        assert len(inbox.messages()) == 2 and jobs(store, latest)[0]["status"] == "submitted"
        letter = ctx.new_page()
        open_letter(letter, mailbox)
        expect(letter.locator("h1")).to_contain_text(samples.issue(3)["items"][0]["title"])
        assert "模型费用" not in letter.locator("body").inner_text()
        check(letter, "mail")
        with letter.expect_download() as event:
            letter.locator('a[href$="/pdf"]').last.click()
        assert event.value.path().read_bytes() == samples.issue(3)["pdf"]
        article = from_mail(letter, "issue")
        with article.expect_download() as event:
            action(article, "pdf").click()
        assert event.value.path().read_bytes() == samples.issue(3)["pdf"]
        feedback = from_mail(letter, "feedback")
        expect(feedback.locator('input[value="3"]')).to_be_checked()
        feedback.locator('input[value="2"]').check()
        feedback.locator("textarea").fill("Useful sources")
        action(feedback, "feedback").click()
        feedback.locator("form [role=status]").wait_for()
        feedback.reload()
        expect(feedback.locator("textarea")).to_have_value("Useful sources")
        expect(feedback.locator('input[value="2"]')).to_be_checked()
        check(feedback, "feedback")
        admin = ctx.new_page()
        admin.goto(base + "admin")
        admin.locator("#admin-key").fill(store.admin_key)
        admin.locator("#admin-key").press("Enter")
        action(admin, "reconcile").click()
        expect(admin.locator(".desk")).to_have_attribute("aria-busy", "false")
        assert jobs(store, latest)[0]["status"] == "received"
        box.reload()
        expect(box.locator(".record dd").nth(1)).to_contain_text("013")
        store.freeze(store.now() + timedelta(hours=12))
        new = archive.publish(store, samples.issue(4))
        page.goto(base)
        page.reload()
        expect(page.locator(".teaser")).to_contain_text("014")
        admin.reload()
        admin.locator("#admin-key").fill(store.admin_key)
        admin.locator("#admin-key").press("Enter")
        for operation in ("test", "start", "pause", "resume", "drain", "reconcile"):
            action(admin, operation).click()
            expect(admin.locator(".desk")).to_have_attribute("aria-busy", "false")
        assert [j["status"] for j in jobs(store, new)] == ["received", "received"]
        assert len(inbox.messages()) == 4
        check(admin, "admin")
        admin.locator("[data-tab=events]").click()
        check(admin, "history")
        stop = from_mail(letter, "unsubscribe")
        action(stop, "unsubscribe").wait_for()
        with store.tx() as cur:
            cur.execute("SELECT status FROM subscribers")
            assert cur.fetchone()["status"] == "active"
        action(stop, "unsubscribe").click()
        action(stop, "resubscribe").wait_for()
        action(stop, "resubscribe").click()
        stop.locator("#reader-email").wait_for()
        assert not errors and not outside
        browser.close()


def test_loading_missing_error_and_retry(store, inbox):
    with site(store, inbox) as (base, _), sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 320, "height": 720}, reduced_motion="reduce")
        page.set_default_timeout(6000)
        page.goto(base + "#live/read")
        expect(page.locator(".state")).to_contain_text("暂无")
        issue = archive.publish(store, samples.issue(0))
        page.route("**/issues/latest", lambda route: route.abort(), times=1)
        page.reload()
        expect(page.locator(".state")).to_contain_text("暂时无法加载")
        check(page, "failure")
        page.get_by_text("重试", exact=True).first.click()
        action(page, "read").wait_for()
        action(page, "read").click()
        action(page, "pdf").wait_for()
        archive.withdraw(store, issue)
        page.reload()
        expect(page.locator(".state")).to_contain_text("已撤回")
        page.goto(base + "#live/confirm/expired")
        expect(page.locator(".press-view")).to_contain_text("失效")
        page.goto(base + "#live/subscribe")
        page.locator("#reader-email").fill("qa@example.test")
        pending = []
        page.route("**/subscribe", lambda route: pending.append(route), times=1)
        action(page, "subscribe").click()
        expect(action(page, "subscribe")).to_be_disabled()
        expect(action(page, "subscribe")).to_contain_text("提交中")
        pending[0].abort()
        page.locator("form [role=alert]").wait_for()
        action(page, "subscribe").click()
        action(page, "resend").click()
        expect(action(page, "correct")).to_be_enabled()
        action(page, "correct").click()
        page.locator("#reader-email").fill("corrected@example.test")
        action(page, "subscribe").click()
        action(page, "resend").wait_for()
        for _ in range(60):
            if len(inbox.files()) == 3:
                break
            page.wait_for_timeout(50)
        assert len(inbox.messages()) == 3
        browser.close()
