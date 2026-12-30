"""Exercise the hosted reader UI with local, simulated mail responses only."""

import pytest
from playwright.sync_api import expect, sync_playwright

from hotrank.newsletter.__main__ import background
from hotrank.newsletter.app import create_app, mount_reader
from hotrank.newsletter.sandbox import free_port

from .test_billing import Sandbox
from .test_browser import action


@pytest.mark.parametrize("recover", [False, True])
def test_public_mail_controls(store, recover):
    port = free_port()
    store.base = base = f"http://127.0.0.1:{port}"
    app = create_app(store, stripe_test=Sandbox().gateway)
    mount_reader(app, pilot=True)
    endpoint = "request-management" if recover else "subscribe"
    address = "reader+one@example.org"
    sent = []
    responses = iter(
        [
            (202, {"request": "one"}),
            (429, {"detail": "challenge_required", "challenge": {"id": "a", "question": "12 + 3 = ?"}}),
            (429, {"detail": "challenge_required", "challenge": {"id": "b", "question": "4 + 7 = ?"}}),
            (202, {"request": "two"}),
            (429, {"detail": "challenge_required", "challenge": {"id": "c", "question": "9 + 5 = ?"}}),
            (429, {"detail": "mail_cooldown", "retry_after": 25}),
            (429, {"detail": "too_many_requests", "retry_after": 190}),
            (429, {"detail": "mail_budget_exhausted", "retry_after": 3600}),
        ]
    )

    def local(route):
        if route.request.url == base + "/api/press/" + endpoint:
            sent.append(route.request.post_data_json)
            status, data = next(responses)
            route.fulfill(status=status, json=data)
        elif route.request.url.startswith(base + "/") and route.request.method == "GET":
            route.continue_()
        else:
            route.abort()

    with background(app, port), sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(
                viewport={"width": 320 if recover else 1440, "height": 860}, reduced_motion="reduce"
            )
            page.set_default_timeout(5500)
            page.clock.install()
            page.route("**/*", local)
            if recover:
                page.add_init_script("localStorage.setItem('hotday-review-locale', 'en')")
            page.goto(base + "/#live/" + ("manage" if recover else "subscribe"))
            email = page.locator("#reader-email")
            if not recover:
                expect(action(page, "choose-sample")).to_be_visible()
                expect(email).to_have_count(0)
                action(page, "choose-sample").click()
            verify = page.locator("#mail-answer")
            submit = action(page, endpoint)
            resend = action(page, "resend")
            email.fill(address)
            form = page.locator(".signup form")
            expect(form).not_to_contain_text("invited" if recover else "测试邮箱")
            expect(form.locator('input[name="format"], input[name="slot"], #weekdays')).to_have_count(0)
            expect(verify).to_have_count(0)
            submit.click()
            expect(resend).to_be_disabled()
            expect(resend).to_contain_text("Resend in" if recover else "秒后可重发")
            expect(action(page, "correct")).to_be_enabled()
            assert "challenge_id" not in sent[0]
            page.clock.fast_forward(61000)
            resend.click()
            expect(verify).to_be_focused()
            expect(form).to_contain_text("12 + 3 = ?")
            verify.fill("0")
            submit.click()
            expect(form).to_contain_text("4 + 7 = ?")
            expect(verify).to_have_value("")
            expect(email).to_have_value(address)
            assert sent[2]["challenge_id"] == "a" and sent[2]["challenge_answer"] == "0"
            verify.fill("11")
            verify.press("Enter")
            expect(resend).to_be_disabled()
            assert sent[3]["challenge_id"] == "b" and sent[3]["challenge_answer"] == "11"
            if not recover:
                assert sent[3]["correction"] == "one"
                assert all(request["plan"] == "sample" for request in sent)
            action(page, "correct").click()
            expect(submit).to_be_disabled()
            email.fill("reader+two@example.org")
            submit.click()
            expect(form).to_contain_text("9 + 5 = ?")
            verify.fill("14")
            email.fill("reader+three@example.org")
            expect(verify).to_have_count(0)
            submit.click()
            alert = form.locator("[role=alert]")
            expect(alert).to_contain_text("just requested" if recover else "刚刚")
            assert "challenge_id" not in sent[5] and "challenge_answer" not in sent[5]
            expect(submit).to_be_disabled()
            page.clock.fast_forward(26000)
            submit.click()
            expect(alert).to_contain_text("Too many" if recover else "过于频繁")
            page.clock.fast_forward(191000)
            submit.click()
            expect(alert).to_contain_text("daily email" if recover else "额度已用完")
            expect(submit).to_be_disabled()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            assert len(sent) == 8
        finally:
            browser.close()
