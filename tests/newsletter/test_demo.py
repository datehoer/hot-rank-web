"""Run the unmodified demo interaction suites with the feature disabled."""

import os
import subprocess
from contextlib import ExitStack

from hotrank.newsletter.__main__ import background
from hotrank.newsletter.app import create_app, mount_reader
from hotrank.newsletter.db import ROOT
from hotrank.newsletter.sandbox import free_port


def test_closed_demo(store):
    def run(script, target):
        env = os.environ.copy()
        env.setdefault("NODE_PATH", str(ROOT / ".venv-press/node_modules"))
        subprocess.run(
            ["node", str(ROOT / f"tests/hotday_demo_{script}.cjs"), str(target)],
            env=env,
            check=True,
            timeout=180,
            cwd=ROOT,
        )

    with ExitStack() as context:
        for snapshot, names in [(False, ["reader", "tools", "motion"]), (True, ["width", "live"])]:
            port = free_port()
            app = create_app(store)
            mount_reader(app, enabled=False, snapshot=snapshot)
            context.enter_context(background(app, port))
            for name in names:
                run(name, f"http://127.0.0.1:{port}/")
        run("press", ROOT / ".press-local/reader")
