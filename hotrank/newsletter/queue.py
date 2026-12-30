"""Durable email outbox. Hold the local dispatch lock across SMTP.

Before touching SMTP, commit the Message-ID and the uncertain state. A killed
worker therefore cannot cause a blind repeat, even after the socket accepted
the message but before the application observed a reply.
"""

from datetime import timedelta

from .db import BJ, serial
from .resend import Resend, reference
from .sandbox import Rejected


def event(cur, now, action, *, job=None, issue_id=None, reason="", receipt=None):
    job = job or {}
    cur.execute(
        """INSERT INTO events(created_at,action,subscriber_id,issue_id,delivery_id,reason,receipt)
        VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(receipt) DO NOTHING""",
        (
            now,
            action,
            job.get("subscriber_id"),
            issue_id or job.get("issue_id"),
            job.get("id"),
            reason,
            receipt,
        ),
    )
    return cur.rowcount == 1


def _skip(cur, store, reason, *, subscriber_id=None, issue_id=None):
    cur.execute(
        """UPDATE deliveries SET status='skipped',reason=%s,retry_at=NULL
        WHERE (status='queued' OR (status='delayed' AND retry_at IS NOT NULL))
        AND (%s IS NULL OR subscriber_id=%s) AND (%s IS NULL OR issue_id=%s)
        RETURNING *""",
        (reason, subscriber_id, subscriber_id, issue_id, issue_id),
    )
    now = store.now()
    for job in cur.fetchall():
        event(cur, now, "skipped", job=job, reason=reason)


def cancel(cur, store, subscriber_id, reason):
    _skip(cur, store, reason, subscriber_id=subscriber_id)


def withdraw(cur, store, issue_id):
    _skip(cur, store, "withdrawn", issue_id=issue_id)


def exclusion(s, issue, now, kind):
    if s["suppressed"]:
        return "suppressed"
    if s["status"] != "active" or not s["confirmed_at"]:
        return s["status"]
    if s["slot"] not in ("both", issue["slot"]):
        return "slot"
    if s["weekdays"] and (now.astimezone(BJ).weekday() >= 5 or issue["date"].weekday() >= 5):
        return "weekend"
    if kind == "regular" and (
        issue["publication"] <= s["eligible_after_issue"]
        or issue["published_at"] < (s["eligible_since"] or s["confirmed_at"])
    ):
        return "before_subscription"
    return None


def _published(cur, issue_id):
    cur.execute(
        """SELECT id,slot,date,publication,published_at FROM issues
                   WHERE id=%s AND state='published' AND validated""",
        (issue_id,),
    )
    return cur.fetchone()


def _enqueue(cur, now, issue_id, subscriber_id, kind, reason=""):
    cur.execute(
        """INSERT INTO deliveries(issue_id,subscriber_id,kind,created_at,reason)
                   VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING *""",
        (issue_id, subscriber_id, kind, now, reason),
    )
    job = cur.fetchone()
    if job:
        event(cur, now, kind, job=job, reason=reason)
        return job["id"]
    return None


def _requested_sample(s, sample):
    # A reader asking for one copy now is independent of the regular schedule.
    if sample == "free_sample":
        return dict(s, slot="both", weekdays=False, format="light")
    if sample == "sample":
        return dict(s, weekdays=False)
    return s


def first(cur, store, subscriber_id, *, sample=""):
    cur.execute("SELECT * FROM subscribers WHERE id=%s", (subscriber_id,))
    s = _requested_sample(cur.fetchone(), sample)
    cur.execute(
        """SELECT id,slot,date,publication,published_at FROM issues WHERE validated AND state='published'
                AND (slot=%s OR %s='both') AND (NOT %s OR extract(isodow FROM date)<=5)
                ORDER BY date DESC, slot='evening' DESC LIMIT 1""",
        (s["slot"], s["slot"], s["weekdays"]),
    )
    issue = cur.fetchone()
    now = store.now()
    if issue and not exclusion(s, issue, now, "first"):
        return _enqueue(cur, now, issue["id"], subscriber_id, "first", reason=sample)
    return None


def candidates(cur, issue, now):
    cur.execute(
        """SELECT * FROM subscribers s WHERE status='active' AND confirmed_at IS NOT NULL
        AND suppressed IS NULL AND NOT EXISTS (SELECT FROM deliveries d
        WHERE d.subscriber_id=s.id AND d.issue_id=%s AND kind IN ('regular','first'))
        ORDER BY id""",
        (issue["id"],),
    )
    return [s["id"] for s in cur.fetchall() if not exclusion(s, issue, now, "regular")]


def start(store, issue_id):
    from .readers import refresh

    if isinstance(store.transport, Resend) and store.transport.public:
        raise ValueError("sample_only")
    with store.tx() as cur:
        serial(cur)
        now = store.now()
        refresh(cur, now)
        issue = _published(cur, issue_id)
        if not issue:
            raise ValueError("not_published")
        cur.execute(
            """INSERT INTO batches(issue_id,created_at) VALUES (%s,%s)
                       ON CONFLICT DO NOTHING""",
            (issue_id, now),
        )
        if not cur.rowcount:
            return 0
        ids = candidates(cur, issue, now)
        for sid in ids:
            _enqueue(cur, now, issue_id, sid, "regular")
        event(cur, now, "start", issue_id=issue_id, reason=str(len(ids)))
        return len(ids)


def pause(store, issue_id, paused):
    with store.tx() as cur:
        serial(cur)
        cur.execute("UPDATE batches SET paused=%s WHERE issue_id=%s", (paused, issue_id))
        if not cur.rowcount:
            raise ValueError("no_batch")
        event(cur, store.now(), "pause_batch" if paused else "resume_batch", issue_id=issue_id)


def extra(store, issue_id, subscriber_id=None, reason=""):
    from .readers import refresh

    if subscriber_id is not None and isinstance(store.transport, Resend) and store.transport.public:
        raise ValueError("sample_only")
    with store.tx() as cur:
        serial(cur)
        now = store.now()
        refresh(cur, now)
        issue = _published(cur, issue_id)
        if not issue:
            raise ValueError("not_published")
        if subscriber_id is None:
            return _enqueue(cur, now, issue_id, None, "test")
        if not reason.strip():
            raise ValueError("reason_required")
        cur.execute("SELECT * FROM subscribers WHERE id=%s", (subscriber_id,))
        s = cur.fetchone()
        if not s or exclusion(s, issue, now, "manual"):
            raise ValueError("ineligible")
        cur.execute(
            """SELECT status FROM deliveries WHERE issue_id=%s AND subscriber_id=%s
                       ORDER BY id DESC LIMIT 1""",
            (issue_id, subscriber_id),
        )
        last = cur.fetchone()
        if not last or last["status"] not in ("received", "submitted", "failed", "skipped"):
            raise ValueError("check_original_first")
        return _enqueue(cur, now, issue_id, subscriber_id, "manual", reason)


def retry(store, delivery_id):
    with store.tx() as cur:
        serial(cur)
        cur.execute(
            """UPDATE deliveries SET status='queued',reason='operator_retry',retry_at=NULL
            WHERE id=%s AND status='failed' AND submitted_at IS NULL
            AND NOT EXISTS (SELECT FROM deliveries newer WHERE newer.subscriber_id=deliveries.subscriber_id
              AND newer.issue_id=deliveries.issue_id AND newer.id>deliveries.id)
            RETURNING *""",
            (delivery_id,),
        )
        job = cur.fetchone()
        if not job:
            raise ValueError("not_retryable")
        event(cur, store.now(), "retry", job=job)


def _finish(cur, now, job, state, reason="", retry_at=None):
    cur.execute(
        """UPDATE deliveries SET status=%s,reason=%s,retry_at=%s,
        submitted_at=CASE WHEN %s='submitted' THEN %s ELSE submitted_at END WHERE id=%s""",
        (state, reason, retry_at, state, now, job["id"]),
    )
    event(cur, now, state, job=job, reason=reason)


def _message(cur, store, job, s):
    from . import archive, mail, readers

    iid, sid = job["issue_id"], job["subscriber_id"]
    issue = archive.get_issue(cur, iid)
    pdf, cover = archive.assets(cur, iid)
    links = None
    if sid is not None:
        links = {
            purpose: f"{store.base}/#live/{purpose}/" + readers.issue_token(cur, store, sid, purpose, iid)
            for purpose in ("manage", "unsubscribe", "feedback")
        }
        links["one_click"] = (
            store.base + "/api/press/one-click/" + readers.issue_token(cur, store, sid, "one_click", iid)
        )
    return mail.edition(store, issue, pdf, cover, s["email"], s, links)


def run_one(store, *, only=None, issue_id=None):
    from .readers import refresh

    if store.transport is None:
        raise ValueError("local_smtp_required")
    with store.tx() as cur:
        # Session lock intentionally outlives the first commit, released on close.
        cur.execute("SELECT pg_advisory_lock(7041106)")
        now = store.now()
        refresh(cur, now)
        cur.execute(
            """SELECT d.* FROM deliveries d LEFT JOIN batches b USING(issue_id)
            WHERE (status='queued' OR (status='delayed' AND retry_at<=%s))
            AND (%s IS NULL OR d.id=%s) AND (%s IS NULL OR d.issue_id=%s)
            AND (kind='test' OR NOT coalesce(b.paused,false))
            ORDER BY d.id LIMIT 1 FOR UPDATE OF d""",
            (now, only, only, issue_id, issue_id),
        )
        job = cur.fetchone()
        if not job:
            return False
        issue = _published(cur, job["issue_id"])
        reason = None if issue else "not_published"
        if (
            isinstance(store.transport, Resend)
            and store.transport.public
            and job["kind"] not in ("first", "test")
        ):
            _finish(cur, now, job, "skipped", "sample_only")
            return True
        proof = store.transport.recipient if isinstance(store.transport, Resend) else "proof@example.test"
        s = {"email": proof, "format": "full", "lang": "zh"}
        if job["subscriber_id"] is not None:
            cur.execute("SELECT * FROM subscribers WHERE id=%s", (job["subscriber_id"],))
            s = cur.fetchone()
            if job["kind"] == "first":
                sample = job["reason"]
                if sample in ("temporary", "operator_retry"):
                    # A retry changed the delivery reason. Recover the original request.
                    cur.execute(
                        "SELECT reason FROM events WHERE delivery_id=%s AND action='first'",
                        (job["id"],),
                    )
                    initial = cur.fetchone()
                    sample = initial["reason"] if initial else ""
                s = _requested_sample(s, sample)
            reason = reason or exclusion(s, issue, now, job["kind"])
            if not reason and job["kind"] == "first" and job["created_at"] < s["eligible_since"]:
                reason = "old_confirmation"
        if reason:
            _finish(cur, now, job, "skipped", reason)
            return True
        try:
            msg = _message(cur, store, job, s)
        except ValueError as error:
            import re

            code = str(error)
            _finish(
                cur, now, job, "failed", code if re.fullmatch("[a-z_]{1,64}", code) else "invalid_mail"
            )
            return True
        mid = str(msg["Message-ID"])
        ref = reference(mid) if isinstance(store.transport, Resend) else None
        cur.execute(
            """UPDATE deliveries SET status='unknown',message_id=%s,resend_ref=%s,attempts=attempts+1,
                       retry_at=NULL,reason='awaiting_receipt' WHERE id=%s""",
            (mid, ref, job["id"]),
        )
        event(cur, now, "handoff", job=job)
        cur.connection.commit()
        cur.execute("SET LOCAL search_path = newsletter")
        try:
            provider_id = store.transport.send(msg)
        except Rejected as error:
            if error.temporary and job["attempts"] < 2:
                _finish(
                    cur, now, job, "delayed", "temporary", now + timedelta(minutes=5 ** job["attempts"])
                )
            else:
                _finish(cur, now, job, "failed", "retry_limit" if error.temporary else "rejected")
        except Exception:  # noqa: BLE001 - unknown adapter outcomes must never auto-retry
            _finish(cur, now, job, "unknown", "awaiting_receipt")
        else:
            if ref and provider_id:
                cur.execute("UPDATE deliveries SET resend_id=%s WHERE id=%s", (provider_id,job["id"]))
            _finish(cur, now, job, "submitted", "resend_accepted" if ref else "smtp_accepted")
        return True


def drain(store, limit=100, issue_id=None):
    count = 0
    while count < limit and run_one(store, issue_id=issue_id):
        count += 1
    return count


def receipt(store, mid, state, key, *, resend_id=None):
    """Provider facts can arrive late. A weaker fact never undoes a stronger one."""
    rank = {
        "unknown": 0,
        "submitted": 1,
        "delayed": 2,
        "failed": 3,
        "received": 4,
        "bounced": 5,
        "complaint": 6,
    }
    if state not in ("submitted", "delayed", "failed", "received", "bounced", "complaint"):
        raise ValueError("invalid_receipt")
    with store.tx() as cur:
        serial(cur)
        now = store.now()
        cur.execute("SELECT * FROM deliveries WHERE message_id=%s FOR UPDATE", (mid,))
        job = cur.fetchone()
        if not job or job["status"] not in rank or job["retry_at"]:
            return False
        if resend_id:
            if job["resend_id"] and job["resend_id"] != resend_id:
                return False
            if not job["resend_id"]:
                cur.execute("UPDATE deliveries SET resend_id=%s WHERE id=%s", (resend_id,job["id"]))
        if rank[state] <= rank[job["status"]]:
            return False
        if not event(cur, now, "receipt", job=job, reason=state, receipt=key):
            return False
        cur.execute(
            """UPDATE deliveries SET status=%s,reason='receipt',submitted_at=coalesce(submitted_at,%s),
                    received_at=CASE WHEN %s='received' THEN %s ELSE received_at END WHERE id=%s""",
            (state, now, state, now, job["id"]),
        )
        if state in ("bounced", "complaint") and job["subscriber_id"]:
            cur.execute("UPDATE subscribers SET suppressed=%s WHERE id=%s", (state, job["subscriber_id"]))
            cancel(cur, store, job["subscriber_id"], state)
        return True


def reconcile(store, inbox, issue_id=None):
    """A captured MIME document is the local equivalent of a receiver receipt."""
    with store.tx() as cur:
        cur.execute(
            """SELECT message_id FROM deliveries WHERE status IN ('submitted','unknown','delayed')
                       AND retry_at IS NULL AND (%s IS NULL OR issue_id=%s)""",
            (issue_id, issue_id),
        )
        waiting = {row["message_id"] for row in cur.fetchall()}
    return sum(
        receipt(store, mid, "received", "inbox:" + mid)
        for msg in inbox.messages()
        if (mid := str(msg["Message-ID"])) in waiting
    )
