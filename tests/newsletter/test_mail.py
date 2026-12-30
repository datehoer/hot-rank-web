from io import BytesIO

import pytest
from bs4 import BeautifulSoup
from pypdf import PdfReader

from hotrank.newsletter import archive, mail, samples

RECIPIENT = "proof@example.test"


def personal(store):
    token = "f" * 43
    urls = {p: f"{store.base}/#live/{p}/{token}" for p in ("manage", "unsubscribe", "feedback")}
    urls["one_click"] = f"{store.base}/api/press/one-click/{token}"
    return urls


def package(store, index=3, **kwargs):
    manifest = samples.issue(index, **kwargs)
    issue_id = archive.publish(store, manifest)
    with store.tx() as cur:
        return (archive.get_issue(cur, issue_id), *archive.assets(cur, issue_id))


def bodies(msg):
    return msg.get_body(("plain",)).get_content(), msg.get_body(("html",)).get_content()


def test_notice_links_survive_smtp(store, inbox):
    for purpose, lang, text in [("confirm", "zh", "确认订阅"), ("manage", "en", "Manage subscription")]:
        url = f"{store.base}/#live/{purpose}/abc_DEF-9"
        msg = mail.notice(store, RECIPIENT, purpose, url, lang)
        store.transport.send(msg)
        delivered = inbox.messages()[-1]
        plain, html = bodies(delivered)
        assert "HotDay" in delivered["Subject"] and text in delivered["Subject"]
        assert url in plain and BeautifulSoup(html, "html.parser").a["href"] == url
        assert not list(delivered.iter_attachments())
    with pytest.raises(ValueError, match="invalid_link"):
        mail.notice(store, RECIPIENT, "confirm", "https://example.test/#live/confirm/abc", "zh")


def test_three_variants_use_real_content_and_local_controls(store, inbox, client):
    issue, pdf, cover = package(store)
    links = personal(store)
    for mode in ("light", "full", "brief"):
        msg = mail.edition(store, issue, pdf, cover, RECIPIENT, {"format": mode}, links)
        store.transport.send(msg)
        delivered = inbox.messages()[-1]
        assert all(
            part in delivered["Subject"] for part in ("HotDay", "晚刊", issue["date"], issue["title"])
        )
        assert delivered["List-Unsubscribe"] == "<" + links["one_click"] + ">"
        assert delivered["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
        assert f"List-Unsubscribe: <{links['one_click']}>".encode() in inbox.files()[-1].read_bytes()
        plain, html = bodies(delivered)
        soup = BeautifulSoup(html, "html.parser")
        for body in (plain, html):
            assert all(
                s in body
                for s in (
                    issue["title"],
                    issue["summary"],
                    issue["items"][0]["sources"][0]["url"],
                    f"{issue['articles']} 条新闻",
                    f"{issue['minutes']} 分钟",
                )
            )
            assert (issue["items"][1]["title"] in body) is (mode != "brief")
            assert not any(
                s in body for s in ("内部试读版", "模型费用", "制作耗时", "List-Unsubscribe", RECIPIENT)
            )
        assert len(soup.select("h1,h3")) == (1 if mode == "brief" else issue["articles"])
        for dest in (
            links["manage"],
            links["unsubscribe"],
            *(f"{links['feedback']}/{i}" for i in (1, 2, 3)),
            store.base + "/#live/archive",
            store.base + f"/#live/issue/{issue['id']}",
            store.base + issue["pdf"],
        ):
            assert dest in plain and soup.find("a", href=dest)
        attachments = list(delivered.iter_attachments())
        if mode == "full":
            assert len(attachments) == 1
            assert attachments[0].get_content() == pdf == client.get(issue["pdf"]).content
            assert len(PdfReader(BytesIO(pdf)).pages) == issue["articles"]
        else:
            assert not attachments
    public = client.get(f"/api/press/issues/{issue['id']}/html")
    assert public.status_code == 200 and "data:image/jpeg;base64," in public.text
    assert not any(
        s in public.text
        for s in ("cid:", "内部试读版", "模型费用", RECIPIENT, "#live/manage", "#live/feedback")
    )
    assert issue["title"] in public.text
    admin = mail.edition(store, issue, pdf, cover, RECIPIENT, {"format": "full"}, None)
    assert not admin["List-Unsubscribe"]
    assert "#live/unsubscribe" not in bodies(admin)[1]


def test_encoded_size_limit_and_error_handling(store, inbox):
    issue, pdf, cover = package(store, index=1, large=True)
    links = personal(store)
    # Raw PDF fits, encoded multipart message does not.
    store.max_bytes = len(pdf) + 200_000
    msg = mail.edition(store, issue, pdf, cover, RECIPIENT, {"format": "full"}, links)
    assert len(msg.as_bytes()) <= store.max_bytes
    store.transport.send(msg)
    delivered = inbox.messages()[0]
    assert not list(delivered.iter_attachments())
    for body in bodies(delivered):
        assert "超出附件限制" in body and "随信附上" not in body
        assert store.base + issue["pdf"] in body
    with pytest.raises(ValueError, match="invalid_pdf"):
        mail.edition(store, issue, None, cover, RECIPIENT, {}, links)
    with pytest.raises(ValueError, match="invalid_download"):
        mail.edition(store, dict(issue, pdf=None), pdf, cover, RECIPIENT, {}, links)
    with pytest.raises(ValueError, match="invalid_link"):
        mail.edition(store, issue, pdf, cover, RECIPIENT, {}, dict(links, manage=""))
    store.max_bytes = 10
    with pytest.raises(ValueError, match="message_too_large"):
        mail.edition(store, issue, pdf, cover, RECIPIENT, {}, links)
