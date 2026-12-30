"""Invite-only API for the HotDay demo. No trial tasks, broadcast path or local inbox."""

import os
import signal
import sys
from datetime import timedelta
from pathlib import Path
from threading import Event, Thread

import uvicorn

from . import archive, queue, samples
from .app import create_app, mount_admin
from .db import Store
from .resend import Resend
from .sandbox import Rejected

BASE = "https://demo.hotday.uk"


class Pilot(Resend):
    """One fixed address, with a persistent budget even across restarts."""

    def __init__(self, store, key, recipient, *, transport=None):
        super().__init__(key, recipient, transport=transport)
        self.store = store

    def send(self, msg):
        if msg.get_all("To") != [self.recipient]:
            raise Rejected(False)
        with self.store.tx() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(7041107)")
            now = self.store.now()
            cur.execute(
                "SELECT COUNT(*) AS n FROM events WHERE action='pilot_send' AND created_at > %s",
                (now - timedelta(days=1),),
            )
            if cur.fetchone()["n"] >= 15:
                raise Rejected(False)
            queue.event(cur, now, "pilot_send")
        return super().send(msg)

    def reconcile(self, iid=None):
        with self.store.tx() as cur:
            cur.execute(
                """SELECT message_id,resend_id FROM deliveries WHERE resend_id IS NOT NULL
                AND status IN ('submitted','unknown','delayed') AND (%s IS NULL OR issue_id=%s)
                ORDER BY created_at DESC LIMIT 15""",
                (iid, iid),
            )
            jobs = cur.fetchall()
        count = 0
        for row in jobs:
            rid = row["resend_id"]
            try:
                event = self.status(rid)
            except (OSError, ValueError, Rejected):
                break
            state = {
                "delivered": "received",
                "delivery_delayed": "delayed",
                "suppressed": "bounced",
                "complained": "complaint",
                "bounced": "bounced",
                "failed": "failed",
            }.get(event)
            if state:
                count += queue.receipt(
                    self.store, row["message_id"], state, "poll:" + rid + ":" + state, resend_id=rid
                )
        return count


def seed(store, count):
    if count not in (3, 4):
        raise ValueError("unknown_sample_set")
    for i in range(count):
        data = samples.issue(i)
        with store.tx() as cur:
            cur.execute("SELECT 1 FROM issues WHERE number=%s", (data["number"],))
            if cur.fetchone():
                continue
        archive.publish(store, data)


def main():
    creds = Path(os.environ["CREDENTIALS_DIRECTORY"])
    # systemd grants read access via an ACL on its private, read-only mount.
    # The regular user-owned key loader intentionally rejects that file mode.
    if creds != Path("/run/credentials/hotday-preview.service"):
        raise ValueError("unexpected_credential_directory")
    store = Store(Path(os.environ["STATE_DIRECTORY"]), base=BASE)
    stop = Event()

    def poll():
        while not stop.wait(20):
            try:
                transport.reconcile()
            except Exception:  # noqa: BLE001 - diagnostics must not contain addresses or provider data
                print("Receipt lookup deferred", flush=True)

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    worker = Thread(target=poll, daemon=True)
    try:
        store.migrate()
        transport = Pilot(
            store, (creds / "resend").read_text().strip(), (creds / "recipient").read_text().strip()
        )
        store.transport = transport
        store.auto_send = True
        store.admin_key = (creds / "admin").read_text().strip()
        if len(store.admin_key) < 32:
            raise ValueError("invalid_admin_key")
        seed(store, int(os.environ.get("HOTDAY_DEMO_ISSUES", "4")))
        from .stripe_test import StripeTest, Unavailable

        try:
            stripe = StripeTest.from_credentials(creds)
        except (ValueError, OSError, Unavailable):
            print("Test billing disabled. Check Stripe test credentials and prices.", flush=True)
            stripe = None
        app = create_app(store, stripe_test=stripe)
        mount_admin(app)
        worker.start()
        uvicorn.run(
            app, host="127.0.0.1", port=18875, proxy_headers=False, access_log=False, log_level="critical"
        )
    finally:
        stop.set()
        if worker.is_alive():
            worker.join(timeout=22)
        store.close()


if __name__ == "__main__":
    main()
