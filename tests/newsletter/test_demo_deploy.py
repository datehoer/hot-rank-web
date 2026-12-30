"""Exercise the deployed updater against the offline Vue renderer and local data."""

import json
import os
import shutil
import subprocess
from urllib.parse import quote

from bs4 import BeautifulSoup

from hotrank.newsletter.db import ROOT


def test_demo_preserves_live_rankings_and_enables_invited_subscriptions(tmp_path):
    renderer = ROOT / ".press-local/renderer"
    for name in ("snapshot.mjs", "index.html"):
        shutil.copy(renderer / name, tmp_path)
    script = shutil.copy(ROOT / "deploy/demo/update.mjs", tmp_path)
    feed = tmp_path / "feed"
    feed.mkdir()
    boards = [
        {
            "name": f"Platform {i}",
            "data": [{"hot_label": f"Story {i}", "hot_url": f"https://example.test/{i}"}],
        }
        for i in range(7)
    ]

    def update(data):
        url = "data:application/json," + quote(json.dumps({"code": 200, "data": data}))
        return subprocess.run(
            ["node", script],
            check=False,
            env={**os.environ, "DEMO_FEED_DIR": str(feed), "HOTDAY_RANK_URL": url},
            timeout=20,
            capture_output=True,
            text=True,
        )

    result = update(boards)
    assert result.returncode == 0, result.stderr
    html = (feed / "index.html").read_text()
    ranks = (feed / "ranks.json").read_text()
    page = BeautifulSoup(html, "html.parser")
    assert page.html["data-newsletter"] == page.html["data-pilot"] == "on"
    assert len(page.select(".rank-column")) == 6
    assert json.loads(page.select_one("#initial-boards").string) == boards[:6]
    assert json.loads(ranks)["boards"] == boards
    template = BeautifulSoup((tmp_path / "index.html").read_text(), "html.parser")
    assert "data-newsletter" not in template.html.attrs
    assert update(boards[:1]).returncode != 0
    assert (feed / "index.html").read_text() == html
    assert (feed / "ranks.json").read_text() == ranks
