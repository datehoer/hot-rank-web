from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from hotrank.newsletter.db import BJ, Store
from hotrank.newsletter.sandbox import Inbox


@pytest.fixture
def inbox(tmp_path):
    return Inbox(tmp_path / "inbox")


@pytest.fixture
def store(tmp_path, inbox):
    with inbox.listen() as transport:
        store = Store(tmp_path, transport=transport)
        try:
            store.inbox = inbox
            store.migrate()
            store.freeze(datetime(2026, 12, 17, 20, tzinfo=BJ))
            yield store
        finally:
            store.close()


@pytest.fixture
def client(store):
    from hotrank.newsletter.app import create_app

    with TestClient(create_app(store)) as client:
        yield client


@pytest.fixture
def cli(store):
    """Run the actual CLI against the current test's isolated instance."""
    import subprocess
    import sys

    from hotrank.newsletter.db import ROOT

    cmd = [
        sys.executable,
        "-c",
        """from pathlib import Path
from hotrank.newsletter import __main__ as cli
import sys
cli.HOME=Path(sys.argv.pop(1))
cli.main()""",
        str(store.directory),
    ]

    def run(*args):
        return subprocess.run(
            [*cmd, *args], check=True, capture_output=True, text=True, cwd=ROOT, timeout=30
        ).stdout

    return run
