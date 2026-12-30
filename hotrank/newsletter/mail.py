"""Reader mail built independently from trial envelopes and their delivery limits."""

import re
from base64 import b64encode
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import format_datetime, make_msgid
from html import escape
from urllib.parse import urlsplit

from hotrank.press.mail_preview import FONT, INK, PAPER, RED, SERIF, render

from .archive import check_pdf


def _message(store, recipient, subject):
    msg = EmailMessage(policy=SMTP)
    msg["From"] = "HotDay <editions@hotday.test>"
    msg["To"] = recipient
    msg["Date"] = format_datetime(store.now())
    msg["Message-ID"] = make_msgid(domain="hotday.test")
    msg["Subject"] = subject
    return msg


def _personal_link(store, url, purpose):
    prefix = store.base + ("/api/press/one-click/" if purpose == "one_click" else f"/#live/{purpose}/")
    parsed = urlsplit(store.base)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or not isinstance(url, str)
        or not url.startswith(prefix)
        or not re.fullmatch(r"[a-zA-Z0-9_-]+", url[len(prefix) :])
    ):
        raise ValueError("invalid_link")
    return url


def notice(store, recipient, purpose, url, lang="zh", *, plan=None) -> EmailMessage:
    if purpose not in ("confirm", "manage", "billing"):
        raise ValueError("invalid_purpose")
    _personal_link(store, url, "manage" if purpose == "billing" else purpose)
    if purpose == "billing":
        label = "Manage test membership" if lang == "en" else "管理测试会员"
        hint = (
            "Your emails stay unsubscribed. Use this private link within 24 hours to manage test renewal."
            if lang == "en" else "邮件仍处于退订状态。请在 24 小时内使用此私人链接管理测试会员续订。"
        )
    elif plan in ("month", "year"):
        monthly = plan == "month"
        if lang == "en":
            label = "Continue to HotDay Pro · " + ("Monthly" if monthly else "Annual")
            hint = (
                "Verify your email within 24 hours to continue to Stripe test checkout. "
                if purpose == "confirm" else "Open your private link to continue or check your membership. "
            ) + "Use a test card only. No real charge."
        else:
            label = "继续订阅 HotDay Pro · " + ("月付" if monthly else "年付")
            hint = (
                "请在 24 小时内确认邮箱，再前往 Stripe 测试结账。"
                if purpose == "confirm" else "请打开私人链接继续订阅或查看会员状态。"
            ) + "仅限测试卡，不会实际扣款。请勿分享此链接。"
    elif plan == "sample":
        if purpose == "confirm":
            label = "Confirm your free sample" if lang == "en" else "确认领取免费样刊"
            hint = (
                "Verify your email within 24 hours. One free issue per address, no daily emails."
                if lang == "en" else "请在 24 小时内确认邮箱。每个邮箱限领一期免费样刊，不会每天发刊。"
            )
        else:
            label = "View your free sample" if lang == "en" else "查看免费样刊"
            hint = (
                "Open your private link to check your sample. Each email can receive one copy."
                if lang == "en" else "请打开私人链接查看样刊。每个邮箱限领一期，请勿分享此链接。"
            )
    elif purpose == "confirm":
        label = "Confirm subscription" if lang == "en" else "确认订阅"
        hint = (
            "Open this link and confirm on the page to start receiving HotDay."
            if lang == "en"
            else "请打开链接，在网页上确认后开始收取全球早晚刊。"
        )
    else:
        label = "Manage subscription" if lang == "en" else "管理订阅"
        hint = (
            "Check your subscription or unsubscribe. Keep this link private."
            if lang == "en"
            else "可在网页上查看订阅状态或退订。请勿分享这条私人链接。"
        )
    ignore = (
        "If you did not request this, ignore this email."
        if lang == "en"
        else "如果不是你本人申请，请忽略这封邮件。"
    )
    subject = f"HotDay · {label}"
    msg = _message(store, recipient, subject)
    msg.set_content(f"{subject}\n\n{hint}\n{url}\n\n{ignore}")
    msg.add_alternative(
        f"""<!doctype html><html lang="{"en" if lang == "en" else "zh-CN"}">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{subject}</title></head><body style="color:{INK};font:17px/1.7 {FONT};margin:0">
<div style="max-width:540px;padding:30px 6%;margin:auto;background:{PAPER}">
<div style="font:bold 52px/1.5 {SERIF};border-bottom:2px solid {INK}">HotDay</div>
<p>{hint}</p><a href="{escape(url)}" style="display:inline-block;color:white;background:{RED};padding:10px 22px;font-weight:bold;text-decoration:none">{label}</a>
<p style="font-size:14px">{ignore}</p></div></body></html>""",
        subtype="html",
    )
    return msg


def login_code(store, recipient, code, lang):
    if not re.fullmatch(r"[0-9]{6}", code):
        raise ValueError("invalid_code")
    subject = "HotDay · Sign-in code" if lang == "en" else "HotDay · 登录验证码"
    hint = (
        "Use this code within 10 minutes. Do not share it with anyone. "
        "If you did not request a code, ignore this email."
        if lang == "en" else "请在 10 分钟内输入验证码。请勿分享给任何人。如果不是你本人申请，请忽略这封邮件。"
    )
    msg = _message(store, recipient, subject)
    msg.set_content(f"{subject}\n\n{code}\n\n{hint}")
    msg.add_alternative(
        f"""<!doctype html><html lang="{"en" if lang == "en" else "zh-CN"}"><meta charset="utf-8">
<title>{subject}</title><body style="color:{INK};font:17px/1.7 {FONT};margin:0">
<div style="max-width:540px;padding:30px 6%;margin:auto;background:{PAPER}">
<div style="font:bold 46px/1.5 {SERIF};border-bottom:2px solid {INK}">HotDay</div>
<p>{subject}</p><strong style="font-size:32px;letter-spacing:4px">{code}</strong>
<p>{hint}</p></div></body></html>""", subtype="html",
    )
    return msg


def _reader_links(store, issue, links, english):
    if issue.get("pdf") != f"/api/press/issues/{issue['id']}/pdf":
        raise ValueError("invalid_download")
    controls = [
        ("Read online" if english else "网页阅读", f"{store.base}/#live/issue/{issue['id']}"),
        ("Archive" if english else "历史刊物", store.base + "/#live/archive"),
        ("Download PDF" if english else "下载 PDF", store.base + issue["pdf"]),
    ]
    if links is not None:
        for purpose in ("manage", "unsubscribe", "one_click", "feedback"):
            _personal_link(store, links.get(purpose), purpose)
        ratings = ("Helpful", "Neutral", "Not helpful") if english else ("有帮助", "一般", "没有帮助")
        controls.extend(
            (label, f"{links['feedback']}/{rating}") for label, rating in zip(ratings, (3, 2, 1))
        )
        controls.extend(
            [
                ("Manage" if english else "管理订阅", links["manage"]),
                ("Unsubscribe" if english else "退订", links["unsubscribe"]),
            ]
        )
    return controls


def _bodies(issue, cover_src, controls, english, mode, fallback=False):
    count, minutes = issue["articles"], issue["minutes"]
    if not issue["items"] or count != len(issue["items"]):
        raise ValueError("invalid_digest")
    intro = (
        f"{count} stories · {minutes} min read"
        if english
        else f"本期 {count} 条新闻 · 约 {minutes} 分钟读完"
    )
    if fallback:
        intro += (
            " · PDF too large to attach. Use the download link below."
            if english
            else " · PDF 超出附件限制，请使用下方下载链接。"
        )
    elif mode == "full":
        intro += " · PDF attached" if english else " · 随信附上 PDF"
    elif mode == "brief":
        intro += (
            " · Highlights only. Read the full issue online."
            if english
            else " · 简报版，完整内容请点网页阅读。"
        )
    items = issue["items"][:1] if mode == "brief" else issue["items"]
    metrics = {k: issue[k] for k in ("number", "slot", "date")}
    images = {"cover": cover_src} if cover_src else {}
    return render(
        dict(metrics, items=items),
        dict(metrics, articles=len(items)),
        images,
        reader_intro=intro,
        reader_links=controls,
    )


def preview(store, issue, cover) -> str:
    """The public mail-layout page has no personal tokens or external image requests."""
    src = "data:image/jpeg;base64," + b64encode(cover).decode() if cover else None
    return _bodies(issue, src, _reader_links(store, issue, None, False), False, "light")[1]


def edition(store, issue, pdf, cover, recipient, preferences, links) -> EmailMessage:
    check_pdf(pdf)
    mode = preferences.get("format", "light")
    if mode not in ("brief", "light", "full"):
        raise ValueError("invalid_format")
    english = preferences.get("lang") == "en"
    controls = _reader_links(store, issue, links, english)
    slot = "早刊" if issue["slot"] == "morning" else "晚刊"
    if english:
        slot = "Morning" if issue["slot"] == "morning" else "Evening"
    subject = f"HotDay {slot} · {issue['date']} · Nº {issue['number']}｜{issue['title'][:64]}"

    def build(fallback=False):
        msg = _message(store, recipient, subject)
        if links is not None:
            msg["List-Unsubscribe"] = f"<{links['one_click']}>"
            msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        cid = make_msgid(domain="hotday.test") if cover and mode != "brief" else None
        src = "cid:" + cid[1:-1] if cid else None
        plain, html = _bodies(issue, src, controls, english, mode, fallback)
        msg.set_content(plain)
        msg.add_alternative(html, subtype="html")
        if cid:
            msg.get_body(("html",)).add_related(
                cover, maintype="image", subtype="jpeg", cid=cid, disposition="inline"
            )
        if mode == "full" and not fallback:
            msg.add_attachment(
                pdf,
                maintype="application",
                subtype="pdf",
                filename=f"HotDay-{issue['number']}-{issue['date']}.pdf",
            )
        # Size the exact wire envelope. Keep the URL header ASCII rather than
        # letting the email library turn a long URI into encoded words.
        msg.policy = SMTP.clone(max_line_length=160)
        return msg

    msg = build()
    if len(msg.as_bytes()) > store.max_bytes:
        if mode == "full":
            msg = build(fallback=True)
        if len(msg.as_bytes()) > store.max_bytes:
            raise ValueError("message_too_large")
    return msg
