"""Double opt-in and passwordless reader controls for the local newsletter."""

from datetime import date, datetime, time, timedelta
from email.parser import BytesParser
from email.policy import default
from hashlib import sha256
from secrets import token_urlsafe
from typing import Literal
from urllib.parse import parse_qs

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from psycopg2.extras import Json
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator
from starlette.concurrency import run_in_threadpool

from . import db, public_mail
from .resend import Resend, address
from .sandbox import Rejected

router = APIRouter()
Slot = Literal["both", "morning", "evening"]
Format = Literal["light", "full", "brief"]
DAYS = {"confirm": 1, "manage": 30, "billing": 1, "unsubscribe": 180, "one_click": 180, "feedback": 90}


class Address(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=320)
    lang: Literal["zh", "en"] = "zh"
    challenge_id: str | None = Field(default=None, max_length=80)
    challenge_answer: str | None = Field(default=None, max_length=10)

    @field_validator("email")
    @classmethod
    def normalize(cls, value: str) -> str:
        try:
            # Syntax only. No DNS queries, and reserved .test domains work offline.
            parsed = validate_email(
                value.strip(), check_deliverability=False, test_environment=True, allow_smtputf8=False
            )
        except EmailNotValidError:
            raise ValueError("invalid email") from None
        if not parsed.ascii_email:
            raise ValueError("invalid email")
        return parsed.ascii_email.lower()


class Application(Address):
    plan: Literal["sample", "month", "year"] | None = None
    slot: Slot = "both"
    format: Format = "light"
    weekdays: StrictBool = False
    correction: str | None = Field(None, max_length=100)


class Link(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(max_length=100)


class Inspect(Link):
    purpose: Literal["confirm", "unsubscribe", "feedback"]


class ReaderAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["view", "preferences", "pause", "resume", "unsubscribe", "sample", "free_sample"]
    slot: Slot | None = None
    format: Format | None = None
    weekdays: StrictBool | None = None
    days: Literal[7, 30] | None = None
    until: date | None = None


class Control(ReaderAction, Link):
    pass


class Rating(Link):
    rating: int = Field(ge=1, le=3, strict=True)
    comment: str = Field("", max_length=1000, pattern=r"^[^\x00]*$")


def _digest(raw: str) -> str:
    return sha256(raw.encode()).hexdigest()


def _mask(address: str) -> str:
    first, domain = address.split("@")
    return f"{first[0]}***@{domain}"


def issue_token(cur, store, subscriber_id, purpose, issue_id=None, *, preferences=None, correction=None):
    """Only a hash goes to Postgres. The original is returned once for the mail link."""
    now = store.now()
    raw = token_urlsafe(32)
    cur.execute(
        """INSERT INTO tokens(digest, subscriber_id, purpose, issue_id, expires_at,
                                      created_at, preferences, correction_digest)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            _digest(raw),
            subscriber_id,
            purpose,
            issue_id,
            now + timedelta(days=DAYS[purpose]),
            now,
            Json(preferences) if preferences else None,
            _digest(correction) if correction else None,
        ),
    )
    return raw


def _lookup(cur, raw, purpose, now, *, billing=False):
    cur.execute(
        """SELECT s.*, t.issue_id, t.preferences, t.purpose FROM tokens t JOIN subscribers s ON s.id=t.subscriber_id
                   WHERE t.digest=%s AND t.purpose=ANY(%s) AND t.used_at IS NULL AND t.expires_at>%s""",
        (_digest(raw), [purpose, "billing"] if billing else [purpose], now),
    )
    reader = cur.fetchone()
    allowed: tuple[str, ...] = ("pending", "unsubscribed") if purpose == "confirm" else ("active", "paused")
    if reader and reader["purpose"] == "billing":
        allowed = ("unsubscribed",)
    if not reader or reader["status"] not in allowed:
        raise HTTPException(410, "expired_link")
    return reader


def _has_membership(cur, sid):
    cur.execute(
        """SELECT 1 FROM stripe_test_memberships WHERE subscriber_id=%s
           AND plan IS NOT NULL AND status NOT IN ('canceled','incomplete_expired')""",
        (sid,),
    )
    return bool(cur.fetchone())


def _event(cur, now, sid, action):
    cur.execute(
        "INSERT INTO events(created_at,subscriber_id,action) VALUES (%s,%s,%s)", (now, sid, action)
    )


def refresh(cur, now):
    """Eligibility resumes at the planned time, even if a job runs hours later."""
    cur.execute(
        """WITH resumed AS (
        UPDATE subscribers SET status='active', eligible_since=paused_until, paused_until=NULL
        WHERE status='paused' AND paused_until<=%s RETURNING id
    ) INSERT INTO events(created_at,subscriber_id,action) SELECT %s,id,'expired_pause' FROM resumed""",
        (now, now),
    )


def _rate_limit(cur, now, request, email):
    client = request.client.host if request.client else "local"
    # Only mail uses the simulated clock. Billing buckets use database time.
    cur.execute(
        "DELETE FROM rate_limits WHERE strpos(key, ':')=0 AND created_at<=%s",
        (now - timedelta(hours=1),),
    )
    for key, limit in [(_digest("mail:" + email), 5), (_digest("host:" + client), 120)]:
        cur.execute("SELECT count(*) AS n FROM rate_limits WHERE key=%s", (key,))
        if cur.fetchone()["n"] >= limit:
            raise HTTPException(429, "too_many_requests")
        cur.execute("INSERT INTO rate_limits(key,created_at) VALUES (%s,%s)", (key, now))


def _deliver_notice(store, sid, email, purpose, raw, lang, plan=None):
    from . import mail

    page = "manage" if purpose == "billing" else purpose
    url = f"{store.base}/#live/{page}/{raw}"
    try:
        if public_mail.enabled(store):
            store.transport.send_notice(sid, purpose, raw, lang)
        else:
            store.transport.send(mail.notice(store, email, purpose, url, lang, plan=plan))
    except (Rejected, OSError, ValueError):
        # Keep SMTP diagnostics (which may contain a recipient) out of the logs.
        with store.tx() as cur:
            _event(cur, store.now(), sid, "notice_failed")


def check_mail_address(store, data: Address):
    if store.transport is None:
        raise HTTPException(503, "mail_not_configured")
    if public_mail.enabled(store):
        # The offline inbox accepts reserved .test domains. The hosted Demo must not.
        try:
            address(data.email)
        except ValueError:
            raise HTTPException(422, "invalid_input") from None
    elif isinstance(store.transport, Resend) and data.email != store.transport.recipient:
        raise HTTPException(403, "invited_address_required")


def _apply(request, tasks, data: Address):
    store = request.app.state.store
    public = public_mail.enabled(store)
    plan = data.plan if isinstance(data, Application) else None
    if plan in ("month", "year") and not request.app.state.billing_enabled:
        raise HTTPException(503, "billing_unavailable")
    if isinstance(data, Application) and (plan or public or request.app.state.billing_enabled):
        # The plan is an intention, never proof of membership. Old no-plan
        # requests retain their edition choice but cannot unlock PDF attachments.
        data = data.model_copy(
            update={"slot": "both" if plan else data.slot, "format": "light", "weekdays": False}
        )
    check_mail_address(store, data)
    receipt = token_urlsafe(32)
    with store.tx() as cur:
        db.serial(cur)
        now = store.now()
        if public:
            blocked = public_mail.check(cur, now, request, data)
            if blocked is not None:
                return blocked
        else:
            _rate_limit(cur, now, request, data.email)
        if isinstance(data, Application):
            # A correction receipt only revokes this browser's unconfirmed request.
            # Never give a person who knows an address control over another session.
            if data.correction:
                cur.execute(
                    """UPDATE tokens SET used_at=%s WHERE correction_digest=%s
                               AND purpose='confirm' AND used_at IS NULL""",
                    (now, _digest(data.correction)),
                )
            cur.execute(
                """INSERT INTO subscribers(email,status,slot,format,weekdays,lang,created_at)
                           VALUES (%s,'pending',%s,%s,%s,%s,%s) ON CONFLICT(email) DO NOTHING""",
                (data.email, data.slot, data.format, data.weekdays, data.lang, now),
            )
        cur.execute("SELECT id,status,suppressed FROM subscribers WHERE email=%s", (data.email,))
        row = cur.fetchone()
        if row and not row["suppressed"]:
            sid = row["id"]
            if row["status"] in ("active", "paused"):
                raw = issue_token(cur, store, sid, "manage", preferences={"plan": plan} if plan else None)
                tasks.add_task(_deliver_notice, store, sid, data.email, "manage", raw, data.lang, plan)
            elif (request.app.state.billing_enabled and row["status"] == "unsubscribed"
                  and not isinstance(data, Application) and _has_membership(cur, sid)):
                # Only on explicit management recovery. This link cannot restart email.
                raw = issue_token(cur, store, sid, "billing")
                tasks.add_task(_deliver_notice, store, sid, data.email, "billing", raw, data.lang)
            elif isinstance(data, Application):
                # Preferences travel with the exact link confirmed by the recipient.
                prefs = data.model_dump(include={"slot", "format", "weekdays", "lang"})
                if plan:
                    prefs["plan"] = plan
                raw = issue_token(cur, store, sid, "confirm", preferences=prefs, correction=receipt)
                tasks.add_task(_deliver_notice, store, sid, data.email, "confirm", raw, data.lang, plan)
    return {"request": receipt} if isinstance(data, Application) else {"status": "accepted"}


@router.post("/subscribe", status_code=202)
def subscribe(request: Request, tasks: BackgroundTasks, data: Application):
    return _apply(request, tasks, data)


@router.post("/request-management", status_code=202)
def request_management(request: Request, tasks: BackgroundTasks, data: Address):
    return _apply(request, tasks, data)


@router.post("/inspect")
def inspect_link(request: Request, data: Inspect):
    store = request.app.state.store
    with store.tx() as cur:
        reader = _lookup(cur, data.token, data.purpose, store.now())
        result: dict = {"email": _mask(reader["email"])}
        if data.purpose == "confirm":
            result.update(reader["preferences"])
            if result.get("plan") in ("month", "year"):
                result["sample_claimed"] = _sample_claimed(cur, reader["id"])
        if (data.purpose == "unsubscribe" and request.app.state.billing_enabled
                and _has_membership(cur, reader["id"])):
            result["billing_enabled"] = True
        if data.purpose == "feedback":
            result["issue_id"] = reader["issue_id"]
            cur.execute(
                "SELECT rating,comment FROM feedback WHERE subscriber_id=%s AND issue_id=%s",
                (reader["id"], reader["issue_id"]),
            )
            result.update(cur.fetchone() or {})
        return result


def activate_reader(cur, now, reader, prefs):
    """Explicit opt-in, via a confirmation link or a verified reader's own action."""
    sid = reader["id"]
    cur.execute(
        """UPDATE subscribers SET status='active', confirmed_at=COALESCE(confirmed_at,%s),
                   eligible_since=%s, unsubscribed_at=NULL, paused_until=NULL,
                   eligible_after_issue=(SELECT COALESCE(MAX(publication),0) FROM issues WHERE state='published'),
                   slot=%s, format=%s, weekdays=%s, lang=%s WHERE id=%s""",
        (now, now, prefs["slot"], prefs["format"], prefs["weekdays"], prefs["lang"], sid),
    )
    cur.execute(
        "UPDATE tokens SET used_at=%s WHERE subscriber_id=%s AND purpose IN ('confirm','billing') AND used_at IS NULL",
        (now, sid),
    )
    _event(cur, now, sid, "resubscribed" if reader["confirmed_at"] else "confirmed")


@router.post("/confirm")
def confirm(request: Request, tasks: BackgroundTasks, data: Link):
    from . import queue

    store = request.app.state.store
    with store.tx() as cur:
        db.serial(cur)
        now = store.now()
        reader = _lookup(cur, data.token, "confirm", now)
        public = public_mail.enabled(store)
        if public and reader["suppressed"]:
            raise HTTPException(410, "expired_link")
        sid, prefs = reader["id"], reader["preferences"]
        plan = prefs.get("plan")
        demo = public or request.app.state.billing_enabled or bool(plan)
        if demo:
            # Outstanding Demo links may still carry old weekday preferences.
            prefs.update(weekdays=False, format="light")
        activate_reader(cur, now, reader, prefs)
        manage = issue_token(cur, store, sid, "manage", preferences={"plan": plan} if plan else None)
        first_id = None
        if (
            plan not in ("month", "year")
            and (not demo or not _sample_claimed(cur, sid))
            and (not public or store.transport.budget_available(cur, now))
        ):
            first_id = queue.first(cur, store, sid, sample="free_sample" if plan == "sample" else "")
    if store.auto_send and first_id:
        tasks.add_task(queue.run_one, store, only=first_id)
    result = {"status": "confirmed", "manage": manage}
    if demo:
        result["sample_queued"] = first_id is not None
    if plan:
        result["plan"] = plan
    return result


def _unsubscribe(cur, store, sid, now):
    from . import queue

    cur.execute(
        """UPDATE subscribers SET status='unsubscribed', unsubscribed_at=%s,
                   paused_until=NULL, eligible_since=NULL WHERE id=%s""",
        (now, sid),
    )
    cur.execute("UPDATE tokens SET used_at=%s WHERE subscriber_id=%s AND used_at IS NULL", (now, sid))
    queue.cancel(cur, store, sid, "unsubscribed")
    _event(cur, now, sid, "unsubscribed")


def _sample_claimed(cur, sid):
    cur.execute("SELECT 1 FROM deliveries WHERE subscriber_id=%s AND kind='first' LIMIT 1", (sid,))
    return bool(cur.fetchone())


def _require_pro(cur, sid):
    # Only Stripe reconciliation can grant access. The newsletter clock may be
    # frozen, so compare the confirmed period with the real database time.
    cur.execute(
        """SELECT 1 FROM stripe_test_memberships WHERE subscriber_id=%s AND subscription_id IS NOT NULL
           AND status IN ('active','trialing') AND period_end>statement_timestamp() FOR SHARE""",
        (sid,),
    )
    if not cur.fetchone():
        raise HTTPException(403, "pro_required")


def _summary(cur, sid):
    cur.execute(
        """SELECT email,status,slot,format,weekdays,paused_until,confirmed_at,
                   suppressed IS NOT NULL AS suppressed FROM subscribers WHERE id=%s""",
        (sid,),
    )
    summary = cur.fetchone()
    summary["email"] = _mask(summary["email"])
    cur.execute(
        """SELECT count(submitted_at) AS submitted, count(received_at) AS received,
                   count(*) FILTER (WHERE kind='first')>0 AS sample_claimed,
                   (array_agg(i.number ORDER BY received_at DESC,d.id DESC)
                    FILTER (WHERE received_at IS NOT NULL))[1] AS last_issue
                   FROM deliveries d JOIN issues i ON d.issue_id=i.id
                   WHERE d.subscriber_id=%s AND kind<>'test'""",
        (sid,),
    )
    summary.update(cur.fetchone())
    return dict(summary)


@router.post("/manage")
def manage(request: Request, tasks: BackgroundTasks, data: Control):
    def lookup(cur, now):
        return _lookup(cur, data.token, "manage", now,
                       billing=request.app.state.billing_enabled and data.action == "view")

    return reader_controls(request, tasks, data, lookup, demo=request.app.state.billing_enabled)


def reader_controls(request: Request, tasks: BackgroundTasks, data: ReaderAction, lookup, *, demo: bool):
    from . import queue

    store = request.app.state.store
    with store.tx() as cur:
        db.serial(cur)
        now = store.now()
        refresh(cur, now)
        reader = lookup(cur, now)
        sid = reader["id"]
        first_id = None
        public = public_mail.enabled(store)
        demo = demo or public
        claim = False
        if data.action == "sample" or (demo and data.action in ("preferences", "pause", "resume")):
            _require_pro(cur, sid)
        if data.action in ("sample", "free_sample"):
            if reader["suppressed"] or reader["status"] != "active" or not reader["confirmed_at"]:
                raise HTTPException(409, "delivery_inactive")
            if not demo:
                raise HTTPException(403, "sample_unavailable")
            claim = not _sample_claimed(cur, sid)
            if claim and public and not store.transport.budget_available(cur, now):
                raise HTTPException(429, "mail_budget_exhausted")
        if data.action == "preferences" or (data.action == "sample" and claim):
            cur.execute(
                """UPDATE subscribers SET slot=COALESCE(%s,slot), format=COALESCE(%s,format),
                           weekdays=COALESCE(%s,weekdays) WHERE id=%s""",
                (data.slot, data.format, data.weekdays, sid),
            )
            _event(cur, now, sid, "preferences")
        if claim:
            first_id = queue.first(cur, store, sid, sample=data.action)
        elif data.action == "pause":
            if data.until and (data.days or data.until <= now.date()):
                raise HTTPException(422, "invalid_pause")
            until = None
            if data.until:
                until = datetime.combine(data.until, time.min, tzinfo=db.BJ)
            elif data.days:
                until = now + timedelta(days=data.days)
            cur.execute(
                "UPDATE subscribers SET status='paused', paused_until=%s WHERE id=%s", (until, sid)
            )
            queue.cancel(cur, store, sid, "paused")
            _event(cur, now, sid, "paused")
        elif data.action == "resume" and reader["status"] == "paused":
            cur.execute(
                """UPDATE subscribers SET status='active', paused_until=NULL,
                           eligible_since=%s,
                           eligible_after_issue=(SELECT COALESCE(MAX(publication),0) FROM issues WHERE state='published')
                           WHERE id=%s""",
                (now, sid),
            )
            _event(cur, now, sid, "resumed")
        elif data.action == "unsubscribe":
            _unsubscribe(cur, store, sid, now)
        result = _summary(cur, sid)
        if data.action in ("sample", "free_sample"):
            result["sample_queued"] = first_id is not None
        if data.action == "view" and reader["preferences"] and reader["preferences"].get("plan"):
            result["plan"] = reader["preferences"]["plan"]
        if request.app.state.billing_enabled:
            if data.action != "unsubscribe" or _has_membership(cur, sid):
                result["billing_enabled"] = True
            if reader["purpose"] == "billing":
                result["billing_only"] = True
    if store.auto_send and first_id:
        tasks.add_task(queue.run_one, store, only=first_id)
    return result


def _stop(store, raw, purpose):
    with store.tx() as cur:
        db.serial(cur)
        now = store.now()
        reader = _lookup(cur, raw, purpose, now)
        _unsubscribe(cur, store, reader["id"], now)
    return {"status": "unsubscribed"}


@router.post("/unsubscribe")
def unsubscribe(request: Request, data: Link):
    return _stop(request.app.state.store, data.token, "unsubscribe")


@router.post("/one-click/{token}")
async def one_click(request: Request, token: str):
    """An ordinary GET or an empty POST from a previewer must do nothing."""
    content_type = request.headers.get("content-type", "")
    body = b""
    async for chunk in request.stream():
        if len(body) + len(chunk) > 8192:
            raise HTTPException(413, "too_large")
        body += chunk
    mime = content_type.partition(";")[0].strip().lower()
    if mime == "application/x-www-form-urlencoded":
        valid = parse_qs(body.decode("utf-8", "replace")).get("List-Unsubscribe") == ["One-Click"]
    elif mime == "multipart/form-data":
        form = BytesParser(policy=default).parsebytes(
            b"Content-Type: " + content_type.encode("latin1") + b"\r\n\r\n" + body
        )
        valid = any(
            part.get_param("name", header="content-disposition") == "List-Unsubscribe"
            and part.get_payload(decode=True) == b"One-Click"
            for part in form.iter_parts()
        )
    else:
        valid = False
    if not valid:
        raise HTTPException(422, "invalid_one_click")
    return await run_in_threadpool(_stop, request.app.state.store, token, "one_click")


@router.post("/feedback")
def feedback(request: Request, data: Rating):
    store = request.app.state.store
    with store.tx() as cur:
        db.serial(cur)
        now = store.now()
        reader = _lookup(cur, data.token, "feedback", now)
        cur.execute(
            """INSERT INTO feedback(subscriber_id, issue_id, rating, comment, updated_at)
                       VALUES (%s,%s,%s,%s,%s) ON CONFLICT(subscriber_id,issue_id)
                       DO UPDATE SET rating=excluded.rating,comment=excluded.comment,updated_at=excluded.updated_at""",
            (reader["id"], reader["issue_id"], data.rating, data.comment.strip(), now),
        )
    return {"status": "saved"}
