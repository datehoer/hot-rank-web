from datetime import timedelta
from email.message import EmailMessage

from fastapi.testclient import TestClient

from hotrank.newsletter.samples import issue


def test_empty_clock_and_migration(store):
    now = store.now()
    store.freeze(now + timedelta(days=1))
    assert store.now().weekday() == 4
    store.migrate(rollback=True)
    with store.tx() as cur:
        cur.execute("SELECT to_regclass('newsletter.subscribers') AS t")
        assert cur.fetchone()["t"] is None
    store.migrate()
    store.migrate()
    with store.tx() as cur:
        cur.execute("SELECT * FROM subscribers")
        assert not cur.fetchall()


def test_samples_and_smtp(store, inbox):
    issues = [issue(i) for i in range(4)]
    assert len({(i["date"], i["slot"]) for i in issues}) == 4
    assert len(issue(large=True)["pdf"]) > store.max_bytes
    assert not issue(bad=True)["validated"]
    msg = EmailMessage()
    msg["To"], msg["From"], msg["Subject"] = "a@example.test", "b@example.test", "本地样刊"
    msg.set_content("plain")
    msg.add_alternative("<body>reader</body>", subtype="html")
    msg.add_attachment(issues[0]["pdf"], maintype="application", subtype="pdf", filename="issue.pdf")
    store.transport.send(msg)
    assert inbox.messages()[0]["Subject"] == "本地样刊"
    with TestClient(inbox.web()) as c:
        assert "本地样刊" in c.get("/").text
        url = "/" + inbox.files()[0].stem
        assert "plain" in c.get(url + "/plain").text
        assert "reader" in c.get(url + "/html").text
        assert c.get(url + "/pdf").content == issues[0]["pdf"]


def test_cli_approved_package(tmp_path, client, cli):
    import json

    package = tmp_path / "approved"
    package.mkdir()
    data = issue(3)
    pdf, cover = data.pop("pdf"), data.pop("cover")
    (package / "issue.pdf").write_bytes(pdf)
    (package / "cover.jpg").write_bytes(cover)
    (package / "digest.json").write_text(json.dumps(data))
    endpoint = "/api/press/issues/1"
    assert "Issue id 1" in cli("import", str(package), "--private")
    assert client.get(endpoint + "/pdf").status_code == 404
    assert "Issue id 1" in cli("import", str(package))
    assert client.get(endpoint + "/pdf").content == pdf
    assert client.get(endpoint + "/cover").content == cover
    assert "Issue id 1" in cli("import", str(package))
    assert len(client.get("/api/press/issues").json()["issues"]) == 1
    cli("withdraw", "1")
    assert client.get(endpoint + "/pdf").status_code == 410
