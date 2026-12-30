"""Abuse controls for the public Demo, separate from the local inbox and proof runs."""

from datetime import timedelta
from hashlib import sha256
from ipaddress import ip_address
from math import ceil
from secrets import randbelow, token_urlsafe

from fastapi.responses import JSONResponse

from .resend import Resend


def enabled(store) -> bool:
    return isinstance(store.transport, Resend) and store.transport.public is True


def _client(request):
    # The Demo only listens on loopback. Its Nginx location replaces this
    # header with $remote_addr, including trusted Cloudflare real-IP handling.
    peer = request.client.host if request.client else "local"
    if peer in {"127.0.0.1", "::1"}:
        try:
            return str(ip_address(request.headers.get("x-real-ip", "")))
        except ValueError:
            pass
    return peer


def _key(*parts):
    return sha256("\0".join(parts).encode()).hexdigest()


def _wait(code, seconds):
    retry = max(1, ceil(seconds))
    return JSONResponse(
        {"detail": code, "retry_after": retry},
        status_code=429,
        headers={"Retry-After": str(retry)},
    )


def _challenge(cur, now, client, request, data):
    # A short-lived, single-use question provides friction, not a quota bypass.
    # Each new question replaces this address's previous one on the same route.
    scope = "puzzle:" + _key(client, data.email, request.url.path) + ":"
    cur.execute(
        "DELETE FROM rate_limits WHERE key LIKE %s RETURNING key", (scope + "%",)
    )
    previous = cur.fetchone()
    if (
        previous
        and data.challenge_id
        and data.challenge_answer
        and previous["key"]
        == scope + _key(data.challenge_id, data.challenge_answer.strip())
    ):
        return None

    attempts = "questions:" + _key(client)
    cur.execute(
        "SELECT count(*) AS n, min(created_at) AS oldest FROM rate_limits WHERE key=%s",
        (attempts,),
    )
    history = cur.fetchone()
    if history["n"] >= 20:
        return _wait(
            "too_many_requests", 3600 - (now - history["oldest"]).total_seconds()
        )

    left, right = 10 + randbelow(40), 1 + randbelow(9)
    nonce = token_urlsafe(24)
    cur.execute(
        "INSERT INTO rate_limits(key,created_at) VALUES (%s,%s),(%s,%s)",
        (scope + _key(nonce, str(left + right)), now, attempts, now),
    )
    return JSONResponse(
        {
            "detail": "challenge_required",
            "challenge": {"id": nonce, "question": f"{left} + {right} = ?"},
        },
        status_code=429,
    )


def check(cur, now, request, data):
    """Called under db.serial. Return responses so challenge state commits on 429."""
    transport = request.app.state.store.transport
    client = _client(request)
    email_key = _key("mail:" + data.email)
    host_key = _key("host:" + client)
    cur.execute(
        """DELETE FROM rate_limits WHERE
              ((strpos(key, ':')=0 OR key LIKE 'questions:%%') AND created_at<=%s)
           OR (key LIKE 'puzzle:%%' AND created_at<=%s)""",
        (now - timedelta(hours=1), now - timedelta(minutes=5)),
    )
    cur.execute(
        """SELECT key, count(*) AS n, min(created_at) AS oldest, max(created_at) AS latest
           FROM rate_limits WHERE key IN (%s,%s) GROUP BY key""",
        (email_key, host_key),
    )
    counts = {r["key"]: r for r in cur.fetchall()}
    for key, capacity in ((email_key, 3), (host_key, 10)):
        if key in counts and counts[key]["n"] >= capacity:
            return _wait(
                "too_many_requests",
                3600 - (now - counts[key]["oldest"]).total_seconds(),
            )

    if email_key in counts:
        seconds = (now - counts[email_key]["latest"]).total_seconds()
        if seconds < 60:
            return _wait("mail_cooldown", 60 - seconds)

    if not transport.budget_available(cur, now):
        cur.execute(
            "SELECT min(created_at) AS oldest FROM events WHERE action='pilot_send' AND created_at>%s",
            (now - timedelta(days=1),),
        )
        oldest = cur.fetchone()["oldest"]
        return _wait(
            "mail_budget_exhausted",
            86400 - (now - oldest).total_seconds() if oldest else 60,
        )

    if any(r["n"] >= 2 for r in counts.values()):
        blocked = _challenge(cur, now, client, request, data)
        if blocked is not None:
            return blocked

    # Count management recovery even for unknown recipients to keep it private.
    cur.execute(
        "INSERT INTO rate_limits(key,created_at) VALUES (%s,%s),(%s,%s)",
        (email_key, now, host_key, now),
    )
    return None
