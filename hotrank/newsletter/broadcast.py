"""Explicit, bounded marketing batches. No automatic enrollment or contact uploads."""

import re
from uuid import UUID, uuid4

from . import archive, mail, queue, readers
from .db import serial
from .resend import FROM, Uncertain, _Client
from .sandbox import Rejected


def draft(store, issue, segment, language, mode):
    if not re.fullmatch(r"https://(?:[a-z0-9-]+\.)*hotday\.uk", store.base):
        raise ValueError("public_reader_required")
    if mode not in ("brief", "light") or language not in ("zh", "en"):
        raise ValueError("unsupported_broadcast")
    english = language == "en"
    controls = mail._reader_links(store, issue, None, english)
    # Substitute only our placeholder, never evaluate merge tags in editorial text.
    placeholder = store.base + "/__resend_stop__"
    controls.extend(
        [
            ("Manage" if english else "管理订阅", store.base + "/#live/manage"),
            ("Unsubscribe" if english else "退订", placeholder),
        ]
    )
    cover = store.base + issue["cover"] if issue["cover"] and mode != "brief" else None
    text, html = mail._bodies(issue, cover, controls, english, mode)
    label = (
        ("Morning" if english else "早刊")
        if issue["slot"] == "morning"
        else ("Evening" if english else "晚刊")
    )
    subject = f"HotDay {label} · {issue['date']} · Nº {issue['number']}｜{issue['title'][:64]}"
    if "{{" in text + html + subject or text.count(placeholder) != 1 or html.count(placeholder) != 1:
        raise ValueError("unexpected_merge_field")
    unsubscribe = "{{{RESEND_UNSUBSCRIBE_URL}}}"
    return {
        "segment_id": segment,
        "from": FROM,
        "subject": subject,
        "html": html.replace(placeholder, unsubscribe),
        "text": text.replace(placeholder, unsubscribe),
        "send": False,
    }


class Broadcasts(_Client):
    """Require a dedicated segment that exactly matches a reviewed set of queued jobs."""

    def _contacts(self, segment):
        found: dict[str, str] = {}
        after = None
        while True:
            params = {"segment_id": segment, "limit": "100"}
            if after:
                params["after"] = after
            page = self._request("GET", "/contacts", params=params)
            rows = page.get("data")
            if not isinstance(rows, list) or not rows:
                raise ValueError("empty_segment")
            for contact in rows:
                if contact.get("unsubscribed") is not False:
                    raise ValueError("unsubscribed_member")
                address = contact["email"]
                if address in found or len(found) >= 1000:
                    raise ValueError("invalid_segment")
                after = str(UUID(contact["id"]))
                found[address] = after
            if page.get("has_more") is False:
                return found
            if page.get("has_more") is not True:
                raise ValueError("incomplete_segment")

    def dispatch(
        self, store, iid: int, segment_id: str, approved: frozenset[str], *, mode="light", language="zh"
    ):
        if not approved or len(approved) > 1000:
            raise ValueError("empty_or_large_batch")
        segment = str(UUID(segment_id))
        with store.tx() as cur:
            serial(cur)
            issue = archive.get_issue(cur, iid)
            if not issue:
                raise ValueError("not_published")
            payload = draft(store, issue, segment, language, mode)
            rows = self._eligible(cur, store, iid, approved, mode, language)
            if not rows:
                return 0
        contacts = self._contacts(segment)
        if contacts.keys() != approved:
            raise ValueError("segment_mismatch")
        result = self._request("POST", "/broadcasts", json=payload)
        bid = str(UUID(result["id"]))
        with store.tx() as cur:
            # Order the final handoff against pause, withdrawal, revision and unsubscribe.
            cur.execute("SELECT pg_advisory_lock(7041106)")
            if self._contacts(segment) != contacts or archive.get_issue(cur, iid) != issue:
                raise ValueError("draft_changed")
            rows = self._eligible(cur, store, iid, approved, mode, language)
            if not rows:
                return 0
            for job in rows:
                cur.execute(
                    "UPDATE subscribers SET resend_contact=%s WHERE id=%s",
                    (contacts[job["email"]], job["subscriber_id"]),
                )
                cur.execute(
                    """UPDATE deliveries SET status='unknown',message_id=%s,broadcast_id=%s,
                    attempts=attempts+1,reason='awaiting_receipt' WHERE id=%s""",
                    ("<" + uuid4().hex + "@email.hotday.uk>", bid, job["id"]),
                )
                queue.event(cur, store.now(), "handoff", job=job)
            cur.connection.commit()
            cur.execute("SET LOCAL search_path = newsletter")
            try:
                response = self._request("POST", f"/broadcasts/{bid}/send", json={})
                if response.get("id") != bid:
                    raise Uncertain("broadcast_result_unknown")
            except Rejected:
                state, reason = "failed", "rejected"
            else:
                state, reason = "submitted", "broadcast_accepted"
            now = store.now()
            for job in rows:
                queue._finish(cur, now, job, state, reason)
            if state == "submitted":
                return len(rows)
            return 0

    @staticmethod
    def _eligible(cur, store, iid, approved, mode, language):
        now = store.now()
        readers.refresh(cur, now)
        issue = queue._published(cur, iid)
        if not issue:
            raise ValueError("not_published")
        cur.execute(
            """SELECT s.status,s.slot,s.email,s.confirmed_at,s.suppressed,s.weekdays,
            s.eligible_after_issue,s.eligible_since,d.id,d.subscriber_id,d.issue_id FROM deliveries d
            JOIN subscribers s ON s.id=d.subscriber_id JOIN batches b USING(issue_id)
            WHERE d.issue_id=%s AND d.kind='regular' AND d.status='queued'
            AND NOT b.paused AND s.format=%s AND s.lang=%s AND s.email=ANY(%s)""",
            (iid, mode, language, list(approved)),
        )
        rows = cur.fetchall()
        if not rows:
            return []
        if {row["email"] for row in rows} != approved or any(
            queue.exclusion(row, issue, now, "regular") for row in rows
        ):
            raise ValueError("eligibility_changed")
        return rows
