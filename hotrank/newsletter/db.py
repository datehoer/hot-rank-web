"""Isolated newsletter store. Never import the live app's configuration."""

from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pgserver
import psutil
import psycopg2
from psycopg2.extras import RealDictCursor

from .sandbox import Transport

ROOT = Path(__file__).resolve().parents[2]
BJ = ZoneInfo("Asia/Shanghai")


def serial(cur):
    """Order subscription changes, publication, and the final handoff."""
    cur.execute("SELECT pg_advisory_xact_lock(7041106)")


class Store:
    def __init__(
        self, directory: Path, base="http://127.0.0.1:18775", transport: Transport | None = None
    ):
        self.directory = directory.resolve()
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.server = pgserver.get_server(self.directory / "pg")
        self.base = base
        self.transport = transport
        self.max_bytes = 2_000_000
        self.auto_send = False
        self.admin_key: str | None = None

    @contextmanager
    def tx(self):
        connection = psycopg2.connect(self.server.get_uri())
        try:
            with connection, connection.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SET LOCAL search_path = newsletter")
                cur.execute("SET LOCAL timezone = 'Asia/Shanghai'")
                yield cur
        finally:
            connection.close()

    def migrate(self, rollback=False):
        suffix = "down" if rollback else "up"
        sql = ROOT / "migrations" / f"press_subscription.{suffix}.sql"
        with self.tx() as cur:
            serial(cur)
            cur.execute(sql.read_text())

    def now(self) -> datetime:
        with self.tx() as cur:
            cur.execute("SELECT frozen FROM clock")
            row = cur.fetchone()
            if row and row["frozen"]:
                return row["frozen"].astimezone(BJ)
        return datetime.now(BJ)

    def freeze(self, when: datetime | None):
        if when and when.tzinfo is None:
            raise ValueError("clock requires a timezone")
        with self.tx() as cur:
            cur.execute(
                """INSERT INTO clock(frozen) VALUES (%s)
                ON CONFLICT(singleton) DO UPDATE SET frozen=excluded.frozen""",
                (when,),
            )

    def close(self):
        # pgserver 0.1.4 tracks processes in this isolated data directory.
        # SIGKILL leaves a stale reference, which otherwise keeps Postgres alive.
        with self.server._lock:
            owners = self.server.global_process_id_list
            for pid in owners.get():
                if not psutil.pid_exists(pid):
                    owners.get_and_remove(pid)
        self.server.cleanup()
