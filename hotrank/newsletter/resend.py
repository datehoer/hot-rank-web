"""Opt-in Resend transport. The local SMTP application never reads its key."""

import re
from base64 import b64encode
from email.message import EmailMessage
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import httpx
from email_validator import EmailNotValidError, validate_email

from .sandbox import Rejected

SENDER = "newsletter@email.hotday.uk"
FROM = f"HotDay 全球早晚刊 <{SENDER}>"
KEY_FILE = Path.home() / ".config/hotday-press/resend.key"


def private_value(path: Path) -> str:
    import os
    import stat

    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("private_file_permissions")
    return path.read_text().strip()


def address(value: str) -> str:
    try:
        result = validate_email(value, check_deliverability=False, allow_smtputf8=False)
    except EmailNotValidError:
        raise ValueError("invalid_address") from None
    if not result.ascii_email:
        raise ValueError("invalid_address")
    return result.ascii_email


def reference(mid: str) -> str:
    return sha256(mid.encode()).hexdigest()


def payload(msg: EmailMessage, recipient: str) -> dict:
    if (
        msg.get_all("To") != [recipient]
        or any(msg.get_all(h) for h in ("Cc", "Bcc", "Resent-To"))
        or not msg["Message-ID"]
        or not msg["Subject"]
    ):
        raise ValueError("invalid_envelope")
    plain, rich = msg.get_body(("plain",)), msg.get_body(("html",))
    if not plain or not rich:
        raise ValueError("missing_body")
    html, text = rich.get_content(), plain.get_content()
    headers = {k: str(msg[k]) for k in ("List-Unsubscribe", "List-Unsubscribe-Post") if msg[k]}
    if headers and (
        headers.get("List-Unsubscribe-Post") != "List-Unsubscribe=One-Click"
        or not re.fullmatch(r"<https://[^<>\s]+>", headers.get("List-Unsubscribe", ""))
    ):
        raise ValueError("invalid_unsubscribe")
    if re.search(
        r"https?://(?:localhost|127\.|\[::1\]|[^/\s]+\.test\b)|http://[^/\s]+/(?:#live|api/press)/",
        html + text,
        re.IGNORECASE,
    ):
        raise ValueError("local_link")
    files = []
    for part in msg.walk():
        if part.is_multipart() or part is plain or part is rich:
            continue
        mime = part.get_content_type()
        raw = part.get_payload(decode=True)
        if not isinstance(raw, bytes) or not raw:
            raise ValueError("invalid_attachment")
        file = {
            "content": b64encode(raw).decode(),
            "content_type": mime,
        }
        if mime == "image/jpeg" and part["Content-ID"]:
            cid = str(part["Content-ID"]).strip("<>")
            if "cid:" + cid not in html:
                raise ValueError("unlinked_image")
            new_id = "cover-" + reference(cid)[:24]
            html = html.replace("cid:" + cid, "cid:" + new_id)
            file.update(filename="cover.jpg", content_id=new_id)
        elif mime == "application/pdf":
            file["filename"] = part.get_filename() or "HotDay.pdf"
        else:
            raise ValueError("unsupported_attachment")
        files.append(file)
    body = {
        "from": FROM,
        "to": [recipient],
        "subject": str(msg["Subject"]),
        "html": html,
        "text": text,
        "tags": [{"name": "hd_ref", "value": reference(str(msg["Message-ID"]))}],
    }
    if headers:
        body["headers"] = headers
    if files:
        body["attachments"] = files
    return body


class Uncertain(OSError):
    """No definitive provider response. Never blindly resubmit."""


class _Client:
    """Only the official origin. No redirects or HTTP retries."""

    def __init__(self, key: str, *, transport=None):
        if not re.fullmatch(r"re_[a-zA-Z0-9_-]+", key):
            raise ValueError("invalid_key_format")
        self._key = key
        self._transport = transport

    def _request(self, method: str, endpoint: str, **kwargs):
        if not re.fullmatch(r"/[a-zA-Z0-9_/-]+", endpoint) or endpoint.startswith("//"):
            raise ValueError("invalid_endpoint")
        try:
            with httpx.Client(
                base_url="https://api.resend.com",
                timeout=20,
                trust_env=False,
                follow_redirects=False,
                transport=self._transport,
                headers={
                    "Authorization": "Bearer " + self._key,
                    "User-Agent": "HotDay/1.0",
                },
            ) as client:
                res = client.request(method, endpoint, **kwargs)
            if 400 <= res.status_code < 500 and res.status_code not in (408, 409):
                raise Rejected(res.status_code == 429)
            if not 200 <= res.status_code < 300:
                raise Uncertain("provider_response_unknown")
            data = res.json()
            if not isinstance(data, dict):
                raise Uncertain("malformed_response")
            return data
        except (httpx.HTTPError, ValueError):
            raise Uncertain("provider_response_unknown") from None


class Resend(_Client):
    """Single-recipient adapter for an explicitly authorized pilot."""

    public = False

    def __init__(self, key: str, recipient: str, *, transport=None):
        super().__init__(key, transport=transport)
        self.recipient = address(recipient)

    def send(self, msg: EmailMessage) -> str:
        try:
            body = payload(msg, self.recipient)
        except ValueError:
            raise Rejected(False) from None
        key = "hotday/" + reference(str(msg["Message-ID"]))
        data = self._request("POST", "/emails", json=body, headers={"Idempotency-Key": key})
        try:
            return str(UUID(str(data.get("id"))))
        except ValueError:
            raise Uncertain("missing_provider_id") from None

    def status(self, provider_id: str) -> str:
        pid = str(UUID(provider_id))
        data = self._request("GET", "/emails/" + pid)
        if data.get("id") != pid or data.get("to") != [self.recipient]:
            raise Uncertain("provider_record_mismatch")
        state = data.get("last_event")
        return (
            state
            if state
            in (
                "sent",
                "queued",
                "delivered",
                "bounced",
                "complained",
                "delivery_delayed",
                "failed",
                "suppressed",
                "opened",
                "clicked",
            )
            else "unknown"
        )
