"""Deliberate one-off proof. No access to subscriber lists, trial queues or live tasks."""

import argparse
import json
import os
from datetime import datetime
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path
from uuid import uuid4

from hotrank.press.mail_preview import render

from . import samples
from .db import BJ, ROOT
from .resend import KEY_FILE, Resend, private_value
from .sandbox import Rejected

HOME = ROOT / ".press-local/resend-proof"


def message(recipient: str, nonce: str) -> EmailMessage:
    item = samples.issue(3)
    msg = EmailMessage(policy=SMTP)
    msg["To"] = recipient
    msg["Message-ID"] = f"<{nonce}@email.hotday.uk>"
    msg["Subject"] = f"HotDay 全球晚刊 · 测试样刊 013｜{item['items'][0]['title']} · {nonce[:8]}"
    metrics = {k: item[k] for k in ("number", "date", "slot")}
    metrics["articles"] = len(item["items"])
    cid = f"cover-{nonce}@email.hotday.uk"
    intro = "本次为单封投递测试，选自公开样刊。含 8 条新闻和 PDF 附件，未为你开通订阅。"
    text, html = render(item, metrics, {"cover": "cid:" + cid}, reader_intro=intro)
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    rich = msg.get_body(("html",))
    if rich is None:
        raise ValueError("missing_body")
    rich.add_related(item["cover"], maintype="image", subtype="jpeg", cid=f"<{cid}>")
    msg.add_attachment(item["pdf"], maintype="application", subtype="pdf", filename="HotDay-013.pdf")
    return msg


def run(folder: Path, provider: Resend, submit=False):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker, receipt = folder / "started", folder / "receipt"
    if receipt.exists():
        saved = json.loads(receipt.read_text())
        return provider.status(saved["id"])
    if marker.exists():
        return "locked"
    if not submit:
        return "not_started"
    nonce = uuid4().hex
    msg = message(provider.recipient, nonce)
    with marker.open("x") as f:
        json.dump({"nonce": nonce, "started": datetime.now(BJ).isoformat()}, f)
        f.flush()
        os.fsync(f.fileno())
    pid = provider.send(msg)
    with receipt.open("x") as f:
        json.dump({"id": pid, "submitted": datetime.now(BJ).isoformat()}, f)
        f.flush()
        os.fsync(f.fileno())
    return "accepted"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["status", "submit"])
    p.add_argument("--recipient-file", type=Path, required=True)
    args = p.parse_args()
    try:
        provider = Resend(private_value(KEY_FILE), private_value(args.recipient_file))
        print(run(HOME, provider, args.action == "submit"))
    except Rejected:
        p.exit(1, "Provider rejected the request. Check the dashboard.\n")
    except (ValueError, OSError):
        p.exit(1, "Check private configuration and existing delivery before any retry.\n")


if __name__ == "__main__":
    main()
