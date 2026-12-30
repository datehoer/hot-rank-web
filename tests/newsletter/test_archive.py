from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import BytesIO

import pytest
from pypdf import PdfReader

from hotrank.newsletter import archive, samples

ROOT = "/api/press/issues"


def test_new_edition_history_and_downloads(store, client):
    assert client.get(ROOT + "/latest").status_code == 404
    assert client.get(ROOT).json() == {"issues": [], "next": None}
    packages = [samples.issue(i) for i in range(4)]
    ids = [archive.publish(store, pkg) for pkg in packages[:3]]
    assert client.get(ROOT + "/latest").json()["id"] == ids[2]
    ids.append(archive.publish(store, packages[3]))
    latest = client.get(ROOT + "/latest").json()
    assert latest["id"] == ids[3]
    assert latest["title"] == packages[3]["items"][0]["title"]
    assert latest["articles"] == len(packages[3]["items"]) and latest["minutes"] > 0
    assert client.get(latest["cover"]).content == packages[3]["cover"]
    morning = client.get(ROOT + "/latest?slot=morning").json()
    assert morning["id"] == ids[2] and morning["cover"] is None
    assert client.get(f"{ROOT}/{ids[2]}/cover").status_code == 404
    assert client.get(f"{ROOT}/{ids[2]}").json() == morning
    assert client.get(ROOT + "?limit=0").status_code == 422
    assert client.get(ROOT + "?slot=bad").status_code == 422
    first = client.get(ROOT + "?limit=1").json()
    assert first == {"issues": [latest, morning], "next": morning["date"]}
    older = client.get(ROOT, params={"before": first["next"], "limit": 1}).json()
    assert [i["id"] for i in older["issues"]] == [ids[1], ids[0]]
    assert older["next"] is None
    even = client.get(ROOT + "?slot=evening").json()
    assert [i["id"] for i in even["issues"]] == [ids[3], ids[1]]
    store.freeze(store.now() + timedelta(days=10))
    assert client.get(ROOT + "/latest").json() == latest
    pdf = client.get(latest["pdf"])
    assert pdf.content == packages[3]["pdf"]
    assert len(PdfReader(BytesIO(pdf.content)).pages) == latest["articles"]
    with store.tx() as cur:
        cur.execute("SELECT issue_id FROM downloads")
        assert cur.fetchall() == [{"issue_id": ids[3]}]


def test_invalid_package_cannot_displace_published_edition(store):
    pkg = samples.issue()
    issue_id = archive.publish(store, pkg)
    for patch, reason in [
        ({"version": 2, "validated": False}, "not_validated"),
        ({"version": 2, "items": []}, "missing_articles"),
        ({"version": 2, "pdf": b"%PDF-no"}, "invalid_pdf"),
        ({"version": 2, "cover": b"bad"}, "invalid_cover"),
        ({"items": samples.issue(1)["items"]}, "version_conflict"),
        ({"number": "135"}, "identity_conflict"),
        ({"slot": "evening"}, "identity_conflict"),
        (
            {"items": [dict(pkg["items"][0], sources=[{"url": "file:///etc/passwd", "name": "a"}])]},
            "invalid_source_url",
        ),
    ]:
        with pytest.raises(ValueError, match=reason):
            archive.publish(store, {**pkg, **patch})
    with store.tx() as cur:
        assert archive.get_issue(cur, issue_id)["version"] == 1
        cur.execute("SELECT count(*) AS n FROM rejections")
        assert cur.fetchone()["n"] == 8
        for table in ("batches", "deliveries"):
            cur.execute("SELECT 1 FROM " + table)
            assert not cur.fetchall()


def test_replay_and_revision_preserve_original_publication(store):
    pkg = samples.issue(3)
    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(lambda _: archive.publish(store, pkg), range(2)))
    assert ids[0] == ids[1]
    with store.tx() as cur:
        original = archive.get_issue(cur, ids[0])
    store.freeze(store.now() + timedelta(days=1))
    revision = samples.issue(3)
    revision["version"] = 2
    revision["items"][0]["sentence"] = "更正后的内容"
    assert archive.publish(store, revision) == ids[0]
    with pytest.raises(ValueError, match="stale_version"):
        archive.publish(store, pkg)
    with store.tx() as cur:
        updated = archive.get_issue(cur, ids[0])
        assert updated["summary"] == "更正后的内容"
        assert updated["version"] == 2 and updated["published_at"] == original["published_at"]


def test_private_material_and_withdrawal(store, client):
    pkg = samples.issue(3)
    pkg["summary"] = ["内部试读版"]
    pkg["items"][0]["note"] = "模型费用"
    pkg["items"][0]["sources"][0]["recipient"] = "private@example.test"
    issue_id = archive.publish(store, pkg, public=False)
    routes = [f"{ROOT}/{issue_id}" + suffix for suffix in ("", "/pdf", "/cover", "/html")]
    for url in routes:
        assert client.get(url).status_code == 404
    assert client.get(ROOT).json()["issues"] == []
    assert archive.publish(store, pkg) == issue_id
    for url in (ROOT, ROOT + "/latest", routes[0]):
        response = client.get(url)
        assert response.status_code == 200
        assert not any(s in response.text for s in ("内部试读版", "模型费用", "private@example.test"))
    previous = archive.publish(store, samples.issue(2))
    archive.withdraw(store, issue_id)
    assert archive.publish(store, pkg) == issue_id
    for url in routes:
        assert client.get(url).status_code == 410
    assert client.get(ROOT + "/latest").json()["id"] == previous
    with store.tx() as cur:
        assert archive.get_issue(cur, issue_id) is None
        with pytest.raises(ValueError, match="not_published"):
            archive.assets(cur, issue_id)
        cur.execute("SELECT * FROM downloads")
        assert not cur.fetchall()


def test_staging_and_revision_preserve_publication_order(store):
    draft = samples.issue(3)
    staged = archive.publish(store, draft, public=False)
    with store.tx() as cur:
        cur.execute("SELECT publication FROM issues WHERE id=%s", (staged,))
        assert cur.fetchone()["publication"] is None
    public = archive.publish(store, samples.issue(2))
    assert archive.publish(store, draft) == staged
    with store.tx() as cur:
        cur.execute("SELECT id,publication FROM issues ORDER BY publication")
        order = cur.fetchall()
        assert [r["id"] for r in order] == [public, staged]
    archive.publish(store, dict(draft, version=2))
    with store.tx() as cur:
        cur.execute("SELECT id,publication FROM issues ORDER BY publication")
        assert cur.fetchall() == order
