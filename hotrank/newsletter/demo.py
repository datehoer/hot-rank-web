"""Demo subscription API. Public sign-ups require an explicit deployment flag."""

import os
import signal
import sys
from datetime import timedelta
from pathlib import Path
from threading import Event, Thread

import uvicorn

from . import archive, mail, queue, samples
from .app import create_app, mount_admin
from .db import Store, serial
from .resend import Resend, reference
from .sandbox import Rejected

BASE = "https://demo.hotday.uk"


class Pilot(Resend):
    """Keep the proof recipient fixed. Public sends must originate from the database."""

    def __init__(self, store, key, recipient, *, public=False, transport=None):
        super().__init__(key, recipient, transport=transport)
        self.store = store
        self.public = public is True

    def budget_available(self, cur, now) -> bool:
        cur.execute(
            "SELECT COUNT(*) AS n FROM events WHERE action='pilot_send' AND created_at > %s",
            (now - timedelta(days=1),),
        )
        return cur.fetchone()["n"] < (100 if self.public else 15)

    def _reserve(self, cur, receipt):
        # queue.run_one holds 7041106 on another connection. Never reacquire
        # it here. Commit the attempt before HTTP, including uncertain outcomes.
        cur.execute("SELECT pg_advisory_xact_lock(7041107)")
        now = self.store.now()
        if not self.budget_available(cur, now) or not queue.event(
            cur, now, "pilot_send", receipt=receipt
        ):
            raise Rejected(False)

    def _channel(self, email):
        # A separate immutable envelope per request prevents concurrent sends
        # or receipt checks from changing another reader's expected address.
        return Resend(self._key, email, transport=self._transport)

    def send_notice(self, sid, purpose, raw, lang):
        from .readers import _digest

        allowed = {
            "confirm": ("pending", "unsubscribed"),
            "manage": ("active", "paused"),
            "billing": ("unsubscribed",),
        }
        if not self.public or purpose not in allowed:
            raise Rejected(False)
        with self.store.tx() as cur:
            serial(cur)
            now = self.store.now()
            cur.execute(
                """SELECT s.email,s.status,s.confirmed_at,t.preferences
                   FROM tokens t JOIN subscribers s ON s.id=t.subscriber_id
                   WHERE s.id=%s AND s.suppressed IS NULL AND t.digest=%s AND t.purpose=%s
                   AND t.issue_id IS NULL AND t.used_at IS NULL AND t.expires_at>%s""",
                (sid, _digest(raw), purpose, now),
            )
            row = cur.fetchone()
            if not row or row["status"] not in allowed[purpose]:
                raise Rejected(False)
            if purpose != "confirm" and not row["confirmed_at"]:
                raise Rejected(False)
            channel = self._channel(row["email"])
            self._reserve(cur, "notice:" + reference("demo:" + raw))
        page = "manage" if purpose == "billing" else purpose
        url = f"{self.store.base}/#live/{page}/{raw}"
        plan = (row["preferences"] or {}).get("plan")
        if purpose == "confirm" and not plan:
            plan = "sample"
        rid = channel.send(mail.notice(self.store, channel.recipient, purpose, url, lang, plan=plan))
        return self._track_notice(rid, sid, now)

    def send_login(self, sid, challenge, code, lang):
        from .account import login_digest
        from .readers import _digest

        if not self.public:
            raise Rejected(False)
        with self.store.tx() as cur:
            serial(cur)
            now = self.store.now()
            cur.execute(
                """SELECT s.email FROM reader_logins l JOIN subscribers s ON s.id=l.subscriber_id
                   WHERE s.id=%s AND s.suppressed IS NULL AND l.request_digest=%s AND l.code_digest=%s
                   AND l.attempts_left>0 AND l.expires_at>statement_timestamp()""",
                (sid, _digest(challenge), login_digest(challenge, code)),
            )
            row = cur.fetchone()
            if not row:
                raise Rejected(False)
            channel = self._channel(row["email"])
            self._reserve(cur, "login:" + reference(challenge))
        rid = channel.send(mail.login_code(self.store, channel.recipient, code, lang))
        return self._track_notice(rid, sid, now)

    def _track_notice(self, rid, sid, now):
        with self.store.tx() as cur:
            cur.execute(
                """INSERT INTO demo_notices(resend_id, subscriber_id, created_at, next_check)
                   VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                (rid, sid, now, now),
            )
        return rid

    def send(self, msg):
        recipient = self.recipient
        mid = str(msg["Message-ID"])
        with self.store.tx() as cur:
            if self.public:
                # The queue committed this handoff while holding its session
                # lock. Direct transport calls cannot choose a destination.
                cur.execute(
                    """SELECT d.kind,s.email FROM deliveries d
                       LEFT JOIN subscribers s ON s.id=d.subscriber_id
                       WHERE d.message_id=%s AND d.status='unknown' AND d.resend_id IS NULL
                       AND (d.kind='test' OR (d.kind='first' AND s.status='active'
                            AND s.confirmed_at IS NOT NULL AND s.suppressed IS NULL))""",
                    (mid,),
                )
                row = cur.fetchone()
                if not row:
                    raise Rejected(False)
                if row["kind"] == "first":
                    recipient = row["email"]
            if msg.get_all("To") != [recipient]:
                raise Rejected(False)
            self._reserve(cur, "edition:" + reference(mid))
        return self._channel(recipient).send(msg)

    def _due(self, iid):
        with self.store.tx() as cur:
            # Claim a small batch before doing network I/O. A failed lookup
            # must not permanently block newer readers behind one old message.
            cur.execute("SELECT pg_advisory_xact_lock(7041108)")
            now = self.store.now()
            cutoff = now - timedelta(days=30)
            cur.execute(
                """SELECT d.message_id,d.resend_id,d.subscriber_id,coalesce(s.email,%s) AS email,
                          d.created_at,coalesce(d.demo_next_check,d.created_at) AS due
                   FROM deliveries d LEFT JOIN subscribers s ON s.id=d.subscriber_id
                   WHERE d.resend_id IS NOT NULL AND d.created_at>%s
                     AND d.status IN ('submitted','unknown','delayed','received')
                     AND (%s IS NULL OR d.issue_id=%s)
                     AND (d.demo_next_check IS NULL OR d.demo_next_check<=%s)
                   UNION ALL
                   SELECT NULL,n.resend_id,n.subscriber_id,s.email,n.created_at,n.next_check
                   FROM demo_notices n JOIN subscribers s ON s.id=n.subscriber_id
                   WHERE %s IS NULL AND s.suppressed IS NULL AND n.created_at>%s AND n.next_check<=%s
                   ORDER BY due LIMIT 3""",
                (self.recipient, cutoff, iid, iid, now, iid, cutoff, now),
            )
            jobs = cur.fetchall()
            for row in jobs:
                age = now - row["created_at"]
                delay = (
                    timedelta(minutes=2)
                    if age < timedelta(minutes=10)
                    else timedelta(hours=2)
                    if age < timedelta(days=1)
                    else timedelta(days=1)
                )
                cur.execute(
                    "UPDATE deliveries SET demo_next_check=%s WHERE resend_id=%s"
                    if row["message_id"]
                    else "UPDATE demo_notices SET next_check=%s WHERE resend_id=%s",
                    (now + delay, row["resend_id"]),
                )
            return jobs

    def _suppress(self, row, state):
        with self.store.tx() as cur:
            serial(cur)
            sid = row["subscriber_id"]
            cur.execute(
                """UPDATE subscribers SET suppressed=%s WHERE id=%s AND email=%s
                   AND suppressed IS NULL AND EXISTS (SELECT FROM demo_notices
                   WHERE subscriber_id=%s AND resend_id=%s)""",
                (state, sid, row["email"], sid, row["resend_id"]),
            )
            if not cur.rowcount:
                return False
            queue.cancel(cur, self.store, sid, state)
            return queue.event(
                cur,
                self.store.now(),
                "notice_suppressed",
                job={"subscriber_id": sid},
                reason=state,
            )

    def reconcile(self, iid=None, *, stop=None):
        count = 0
        for index, row in enumerate(self._due(iid)):
            # Leave headroom for outgoing mail and stop promptly on shutdown.
            if stop is not None and stop.wait(1 if index else 0):
                break
            rid = row["resend_id"]
            try:
                event = self._channel(row["email"]).status(rid)
            except Rejected as exc:
                if exc.temporary:
                    break
                continue
            except (OSError, ValueError):
                continue
            state = {
                "delivered": "received",
                "opened": "received",
                "clicked": "received",
                "delivery_delayed": "delayed",
                "suppressed": "bounced",
                "complained": "complaint",
                "bounced": "bounced",
                "failed": "failed",
            }.get(event)
            if row["message_id"] and state:
                count += queue.receipt(
                    self.store,
                    row["message_id"],
                    state,
                    "poll:" + rid + ":" + state,
                    resend_id=rid,
                )
            elif state in ("bounced", "complaint"):
                count += self._suppress(row, state)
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
                transport.reconcile(stop=stop)
            except Exception:  # noqa: BLE001 - diagnostics must not contain addresses or provider data
                print("Receipt lookup deferred", flush=True)

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    worker = Thread(target=poll, daemon=True)
    try:
        store.migrate()
        transport = Pilot(
            store,
            (creds / "resend").read_text().strip(),
            (creds / "recipient").read_text().strip(),
            public=os.environ.get("HOTDAY_DEMO_PUBLIC_MAIL") == "1",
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
