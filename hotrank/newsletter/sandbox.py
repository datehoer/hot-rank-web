"""Loopback SMTP capture with a separate, read-only HTTP inbox."""

import time
import uuid
from contextlib import contextmanager
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import SMTP
from html import escape
from pathlib import Path
from smtplib import SMTP as SMTPClient
from smtplib import SMTPRecipientsRefused, SMTPResponseException
from socket import socket
from typing import Protocol

from aiosmtpd.controller import Controller
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

from hotrank.press.mail_preview import browser_preview


class Transport(Protocol):
    def send(self, msg: EmailMessage) -> str | None: ...


class Rejected(Exception):
    """Only an explicit rejection can be retried."""

    def __init__(self, temporary: bool):
        self.temporary = temporary


class LocalSMTP:
    def __init__(self, port: int):
        if not 1024 <= port <= 65535:
            raise ValueError("configure local SMTP port")
        self.port = port

    def send(self, msg: EmailMessage) -> None:
        try:
            smtp = SMTPClient("127.0.0.1", self.port, timeout=8)
            try:
                smtp.send_message(msg)
            finally:
                # DATA acceptance is final. A failed QUIT must never schedule another copy.
                smtp.close()
        except SMTPRecipientsRefused as exc:
            raise Rejected(next(iter(exc.recipients.values()))[0] // 100 == 4) from None
        except SMTPResponseException as exc:
            raise Rejected(exc.smtp_code // 100 == 4) from None


def free_port():
    with socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Inbox:
    def __init__(self, directory: Path):
        self.directory = directory
        directory.mkdir(exist_ok=True, parents=True, mode=0o700)

    async def handle_DATA(self, server, session, envelope):
        dest = self.directory / f"{time.time_ns()}-{uuid.uuid4().hex}.eml"
        tmp = dest.with_suffix(".part")
        tmp.write_bytes(envelope.original_content)
        tmp.rename(dest)
        return "250 Stored locally"

    @contextmanager
    def listen(self, port=None):
        port = port or free_port()
        controller = Controller(self, hostname="127.0.0.1", port=port)
        controller.start()
        try:
            yield LocalSMTP(port)
        finally:
            controller.stop()

    def files(self):
        return sorted(self.directory.glob("*.eml"))

    def messages(self):
        return [BytesParser(policy=SMTP).parsebytes(f.read_bytes()) for f in self.files()]

    def web(self):
        app = FastAPI(openapi_url=None)
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

        @app.middleware("http")
        async def private(request, call_next):
            res = await call_next(request)
            res.headers["Referrer-Policy"] = "no-referrer"
            res.headers["Cache-Control"] = "no-store"
            res.headers["Content-Security-Policy"] = (
                "default-src 'none'; img-src data:; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
            )
            return res

        def page(body):
            return HTMLResponse(
                '<!doctype html><meta charset=utf-8><meta name="viewport" content="width=device-width, initial-scale=1">'
                "<title>HotDay · 本地收件箱</title><style>body{max-width:900px;margin:2em auto;padding:0 1em;"
                "color:#11243e;font:17px/1.65 system-ui;overflow-wrap:anywhere}a{color:#a63424}li{padding:1em 0;"
                "border-bottom:1px solid #ccc}pre{white-space:pre-wrap}</style>" + body
            )

        @app.get("/")
        def index():
            rows = []
            for f in reversed(self.files()):
                msg = BytesParser(policy=SMTP).parsebytes(f.read_bytes(), headersonly=True)
                rows.append(
                    f'<li>{escape(str(msg["To"]))}<br><a href="/{f.stem}/html">{escape(str(msg["Subject"]))}</a>'
                    f' · <a href="/{f.stem}/plain">纯文本</a> · <a href="/{f.stem}/raw">EML</a></li>'
                )
            return page('<h1>HotDay · 本地收件箱</h1><a href="/">刷新</a><ol>' + "".join(rows) + "</ol>")

        @app.get("/{key}/{part}")
        def read(key: str, part: str):
            f = next((f for f in self.files() if f.stem == key), None)
            if not f:
                raise HTTPException(404)
            data = f.read_bytes()
            msg = BytesParser(policy=SMTP).parsebytes(data)
            if part == "raw":
                return Response(
                    data,
                    media_type="message/rfc822",
                    headers={"Content-Disposition": 'attachment; filename="issue.eml"'},
                )
            if part == "plain":
                plain = msg.get_body(("plain",))
                if not plain:
                    raise HTTPException(404)
                return page("<pre>" + escape(plain.get_content()) + "</pre>")
            if part == "html":
                if not msg.get_body(("html",)):
                    raise HTTPException(404)
                body = browser_preview(msg)
                if any(a.get_content_type() == "application/pdf" for a in msg.iter_attachments()):
                    body = body.replace("</body>", f'<p><a href="/{key}/pdf">附件 · PDF</a></p></body>')
                return HTMLResponse(body)
            if part == "pdf":
                for a in msg.iter_attachments():
                    if a.get_content_type() == "application/pdf":
                        return Response(a.get_content(), media_type="application/pdf")
            raise HTTPException(404)

        return app
