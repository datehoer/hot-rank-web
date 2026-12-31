"""Email sign-in is independent of permission to send issues or access Pro."""

import hmac
from secrets import randbelow, token_urlsafe
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
)
from fastapi.responses import JSONResponse
from psycopg2.extras import Json
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import db, mail, public_mail, readers
from .sandbox import Rejected

COOKIE = "hotday_reader"
COOKIE_PATH = "/api/press/auth"
LIFETIME = 30 * 24 * 3600


class Verification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$")
    code: str = Field(pattern=r"^[0-9]{6}$")


class Enrollment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: Literal["sample", "month", "year"]
    lang: Literal["zh", "en"] = "zh"


Board = Annotated[
    str, Field(min_length=1, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$")
]
Boards = Annotated[list[Board], Field(max_length=256)]


class Layout(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    order: Boards = Field(default_factory=list)
    hidden: Boards = Field(default_factory=list)
    following: Boards = Field(default_factory=list)
    columns: int = Field(default=0, ge=0, le=6)
    wrap: bool = False
    dark: bool = False
    banner: bool = True
    locale: Literal["zh", "en"] = "zh"

    @field_validator("order", "hidden", "following")
    @classmethod
    def valid_boards(cls, names: list[str]) -> list[str]:
        if any(not name.strip() for name in names) or len(names) != len(set(names)):
            raise ValueError("invalid board list")
        return names


class LayoutUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    changes: Layout
    initialize: bool = False


def login_digest(challenge, code):
    # The high-entropy challenge stays with the initiating browser, separately
    # from the emailed digits. The DB contains neither half of the proof.
    return hmac.digest(challenge.encode(), code.encode(), "sha256").hex()


def _send(store, sid, data, challenge, code):
    try:
        if public_mail.enabled(store):
            store.transport.send_login(sid, challenge, code, data.lang)
        else:
            store.transport.send(mail.login_code(store, data.email, code, data.lang))
    except (Rejected, OSError, ValueError):
        with store.tx() as cur:
            readers._event(cur, store.now(), sid, "notice_failed")


def _start(request, tasks, data):
    store = request.app.state.store
    readers.check_mail_address(store, data)
    challenge = token_urlsafe(32)
    with store.tx() as cur:
        db.serial(cur)
        now = store.now()
        if public_mail.enabled(store):
            blocked = public_mail.check(cur, now, request, data)
            if blocked is not None:
                return blocked
        else:
            readers._rate_limit(cur, now, request, data.email)
        cur.execute(
            """INSERT INTO subscribers(email,status,lang,created_at)
               VALUES (%s,'pending',%s,%s) ON CONFLICT(email) DO NOTHING""",
            (data.email, data.lang, now),
        )
        cur.execute(
            "SELECT id,suppressed FROM subscribers WHERE email=%s", (data.email,)
        )
        reader = cur.fetchone()
        if not reader["suppressed"]:
            sid = reader["id"]
            code = f"{randbelow(1000000):06d}"
            # Account validity always uses real DB time, not the publication clock.
            cur.execute(
                "DELETE FROM reader_logins WHERE expires_at <= statement_timestamp()"
            )
            cur.execute(
                """INSERT INTO reader_logins(subscriber_id,request_digest,code_digest,attempts_left,expires_at)
                   VALUES (%s,%s,%s,5,statement_timestamp()+interval '10 minutes')
                   ON CONFLICT (subscriber_id) DO UPDATE SET request_digest=excluded.request_digest,
                   code_digest=excluded.code_digest,attempts_left=5,expires_at=excluded.expires_at""",
                (sid, readers._digest(challenge), login_digest(challenge, code)),
            )
            tasks.add_task(_send, store, sid, data, challenge, code)
    return {"request": challenge}


def _layout(cur, sid):
    cur.execute("SELECT layout FROM reader_layouts WHERE subscriber_id=%s", (sid,))
    row = cur.fetchone()
    return row["layout"] if row else None


def _snapshot(cur, reader, billing_enabled):
    sid = reader["id"]
    summary = readers._summary(cur, sid)
    summary["billing_enabled"] = billing_enabled
    membership = None
    if billing_enabled:
        from .billing import _view

        cur.execute(
            "SELECT * FROM stripe_test_memberships WHERE subscriber_id=%s",
            (sid,),
        )
        membership = _view(cur.fetchone())
        if summary["status"] == "unsubscribed" and readers._has_membership(cur, sid):
            summary["billing_only"] = True
    return {
        "authenticated": True,
        "account_id": reader["account_id"],
        "email": summary["email"],
        "mail_status": summary["status"],
        "suppressed": summary["suppressed"],
        "sample_claimed": summary["sample_claimed"],
        "billing_enabled": billing_enabled,
        "membership": membership,
        "reader": summary,
        "layout": _layout(cur, sid),
    }


def _cookie_digest(request):
    return readers._digest(request.cookies.get(COOKIE, ""))


def _session(cur, request, *, read_only=False):
    # Lock the session until each change is committed. A stale tab must never
    # apply the previous reader's actions to a new account in this browser.
    cur.execute(
        """SELECT s.*, a.account_id FROM reader_sessions a JOIN subscribers s ON s.id=a.subscriber_id
           WHERE a.digest=%s AND a.expires_at>statement_timestamp()"""
        + ("" if read_only else " FOR SHARE OF a"),
        (_cookie_digest(request),),
    )
    reader = cur.fetchone()
    if not read_only and (
        not reader or reader["account_id"] != request.headers.get("x-hotday-account")
    ):
        raise HTTPException(401, "session_changed")
    return reader


def _verify(request, response, data):
    store = request.app.state.store
    with store.tx() as cur:
        db.serial(cur)
        cur.execute(
            """SELECT s.*, l.code_digest FROM reader_logins l JOIN subscribers s ON s.id=l.subscriber_id
               WHERE l.request_digest=%s AND l.attempts_left>0 AND l.expires_at>statement_timestamp()
               AND s.suppressed IS NULL FOR UPDATE OF l""",
            (readers._digest(data.request),),
        )
        reader = cur.fetchone()
        if not reader or not hmac.compare_digest(
            reader["code_digest"], login_digest(data.request, data.code)
        ):
            if reader:
                cur.execute(
                    "UPDATE reader_logins SET attempts_left=attempts_left-1 WHERE subscriber_id=%s",
                    (reader["id"],),
                )
            # Returning a response commits the failed attempt as well.
            return JSONResponse({"detail": "invalid_code"}, status_code=400)
        cur.execute("DELETE FROM reader_logins WHERE subscriber_id=%s", (reader["id"],))
        cur.execute(
            "DELETE FROM reader_sessions WHERE digest=%s OR expires_at<=statement_timestamp()",
            (_cookie_digest(request),),
        )
        cookie = token_urlsafe(32)
        reader["account_id"] = token_urlsafe(18)
        cur.execute(
            """INSERT INTO reader_sessions(digest,subscriber_id,account_id,expires_at)
               VALUES (%s,%s,%s,statement_timestamp()+%s*interval '1 second')""",
            (readers._digest(cookie), reader["id"], reader["account_id"], LIFETIME),
        )
        snapshot = _snapshot(cur, reader, request.app.state.billing_enabled)
    response.set_cookie(
        COOKIE,
        cookie,
        max_age=LIFETIME,
        path=COOKIE_PATH,
        secure=store.base.startswith("https://"),
        httponly=True,
        samesite="lax",
    )
    return snapshot


def _enroll(request, data):
    store = request.app.state.store
    with store.tx() as cur:
        db.serial(cur)
        reader = _session(cur, request)
        if data.plan != "sample" and not request.app.state.billing_enabled:
            raise HTTPException(503, "billing_unavailable")
        if reader["suppressed"]:
            raise HTTPException(409, "delivery_inactive")
        if reader["status"] in ("pending", "unsubscribed"):
            readers.activate_reader(
                cur, store.now(), reader, {**reader, "lang": data.lang}
            )
            reader["status"] = "active"
        return _snapshot(cur, reader, request.app.state.billing_enabled)


def router(store, stripe):
    def same_origin(request: Request):
        if request.method != "GET" and request.headers.get("origin") != store.base:
            raise HTTPException(403, "origin")

    routes = APIRouter(dependencies=[Depends(same_origin)])

    @routes.post("/start", status_code=202)
    def start(request: Request, tasks: BackgroundTasks, data: readers.Address):
        return _start(request, tasks, data)

    @routes.post("/verify")
    def verify(request: Request, response: Response, data: Verification):
        return _verify(request, response, data)

    @routes.get("/session")
    def session(request: Request):
        if not request.cookies.get(COOKIE):
            return {"authenticated": False}
        with store.tx() as cur:
            reader = _session(cur, request, read_only=True)
            if not reader:
                return {"authenticated": False}
            return _snapshot(cur, reader, request.app.state.billing_enabled)

    @routes.post("/logout")
    def logout(request: Request, response: Response):
        with store.tx() as cur:
            cur.execute(
                """DELETE FROM reader_sessions WHERE digest=%s AND account_id=%s
                   AND expires_at>statement_timestamp()""",
                (_cookie_digest(request), request.headers.get("x-hotday-account")),
            )
            if not cur.rowcount:
                raise HTTPException(401, "session_changed")
        response.delete_cookie(
            COOKIE,
            path=COOKIE_PATH,
            secure=store.base.startswith("https://"),
            httponly=True,
            samesite="lax",
        )
        return {"authenticated": False}

    @routes.post("/enroll")
    def enroll(request: Request, data: Enrollment):
        return _enroll(request, data)

    @routes.post("/layout")
    def layout(request: Request, data: LayoutUpdate):
        with store.tx() as cur:
            sid = _session(cur, request)["id"]
            # Only a new row gets defaults. Applying the patch inside the upsert
            # preserves unrelated edits made concurrently by another device.
            cur.execute(
                """INSERT INTO reader_layouts(subscriber_id, layout) VALUES (%s, %s)
                   ON CONFLICT (subscriber_id) DO UPDATE
                   SET layout=reader_layouts.layout || %s::jsonb WHERE NOT %s
                   RETURNING layout""",
                (
                    sid,
                    Json(data.changes.model_dump()),
                    Json(data.changes.model_dump(exclude_unset=True)),
                    data.initialize,
                ),
            )
            row = cur.fetchone()
            # A late first-login import never overwrites an existing layout.
            return {"layout": row["layout"] if row else _layout(cur, sid)}

    @routes.post("/manage")
    def manage(request: Request, tasks: BackgroundTasks, data: readers.ReaderAction):
        def lookup(cur, now):
            reader = _session(cur, request)
            if data.action != "view" and reader["status"] not in ("active", "paused"):
                raise HTTPException(409, "delivery_inactive")
            billing_only = reader[
                "status"
            ] == "unsubscribed" and readers._has_membership(cur, reader["id"])
            return dict(
                reader,
                purpose="billing" if billing_only else "manage",
                preferences=None,
            )

        return readers.reader_controls(request, tasks, data, lookup, demo=True)

    if stripe is None:
        return routes

    from . import billing

    def order(request, data, action):
        def lookup(cur):
            reader = _session(cur, request)
            # Checkout is independent of the reader's opt-in to email delivery.
            if action == "checkout" and reader["suppressed"]:
                raise HTTPException(409, "delivery_inactive")
            return reader

        return billing._action(store, stripe, data, action, account=lookup)

    @routes.post("/billing/status")
    def status(request: Request, data: billing.OrderRequest):
        return order(request, data, "status")

    @routes.post("/billing/checkout")
    def checkout(request: Request, data: billing.PlanSelection):
        return order(request, data, "checkout")

    @routes.post("/billing/abandon")
    def abandon(request: Request, data: billing.OrderRequest):
        return order(request, data, "abandon")

    @routes.post("/billing/renewal")
    def renewal(request: Request, data: billing.RenewalSelection):
        return order(request, data, "renewal")

    return routes
