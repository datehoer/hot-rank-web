"""python -m hotrank.newsletter. Isolated newsletter with optional Stripe test checkout."""

import argparse
import json
import signal
import sys
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from secrets import token_urlsafe
from threading import Thread

import uvicorn

from . import archive, queue, samples
from .app import create_app, mount_reader
from .db import BJ, ROOT, Store
from .sandbox import Inbox

HOME = ROOT / ".press-local/runtime"


def initialize(store, inbox):
    store.migrate()
    store.inbox = inbox
    key = store.directory / "admin.key"
    if not key.exists():
        with key.open("x") as out:
            key.chmod(0o600)
            out.write(token_urlsafe(32))
    store.admin_key = key.read_text().strip()


def server(app, port):
    return uvicorn.Server(
        uvicorn.Config(
            app, host="127.0.0.1", port=port, access_log=False, proxy_headers=False, log_level="warning"
        )
    )


@contextmanager
def background(app, port):
    srv = server(app, port)
    thread = Thread(target=srv.run, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if srv.started:
                break
            if not thread.is_alive():
                raise RuntimeError("local service unavailable")
            time.sleep(0.025)
        else:
            raise RuntimeError("local service timeout")
        yield
    finally:
        srv.should_exit = True
        thread.join(timeout=8)


def serve(store, args):
    store.auto_send = True
    from .stripe_test import local_stripe

    with (
        store.inbox.listen(args.smtp) as transport,
        background(store.inbox.web(), args.inbox),
        local_stripe(store.base) if args.stripe_test else nullcontext() as stripe,
    ):
        app = create_app(store, stripe_test=stripe)
        mount_reader(app, enabled=not args.read_only, snapshot=args.snapshot)
        store.transport = transport
        print(f"Reader {store.base}/#live/read    Admin {store.base}/admin")
        print(
            f"Inbox http://127.0.0.1:{args.inbox}/    admin key file .press-local/runtime/admin.key",
            flush=True,
        )
        try:
            server(app, args.port).run()
        except KeyboardInterrupt:
            # Uvicorn re-raises SIGINT after it has drained active requests.
            pass


def load_manifest(folder):
    """Accept a trusted, editorially approved public package with fixed asset names."""
    try:
        manifest = json.loads((folder / "digest.json").read_text())
    except (ValueError, FileNotFoundError):
        return {}
    if not isinstance(manifest, dict):
        return {}
    manifest["pdf"] = (folder / "issue.pdf").read_bytes() if (folder / "issue.pdf").is_file() else None
    cover = folder / "cover.jpg"
    manifest["cover"] = cover.read_bytes() if cover.is_file() else None
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "command",
        choices=[
            "init",
            "rollback",
            "reset",
            "samples",
            "serve",
            "clock",
            "import",
            "import-ready",
            "publish",
            "withdraw",
            "send",
            "reconcile",
            "receipt",
            "drain",
        ],
    )
    p.add_argument("value", nargs="?")
    p.add_argument("--port", type=int, default=18775)
    p.add_argument("--inbox", type=int, default=18776)
    p.add_argument("--smtp", type=int, default=18777)
    p.add_argument("--snapshot", action="store_true")
    p.add_argument("--read-only", action="store_true")
    p.add_argument("--seed-samples", action="store_true", help="supply missing demo editions at startup")
    p.add_argument("--stripe-test", action="store_true", help="use the hotday-demo Stripe CLI test profile")
    p.add_argument("--large", action="store_true")
    p.add_argument("--private", action="store_true")
    p.add_argument(
        "--state", choices=["received", "delayed", "failed", "bounced", "complaint"], default="received"
    )
    p.add_argument("--revision", type=int, default=1)
    p.add_argument("--enqueue", action="store_true")
    args = p.parse_args()
    if (args.stripe_test or args.seed_samples) and (args.command != "serve" or args.read_only):
        p.error("test checkout and sample seeding require serve with subscriptions enabled")
    if args.command != "import-ready" and (args.enqueue or args.revision != 1):
        p.error("revision and enqueue require import-ready")
    if args.command == "import-ready" and args.private:
        p.error("import-ready only accepts approved public editions")
    if (
        args.command in ("withdraw", "receipt", "publish", "import", "import-ready", "send")
        and not args.value
    ):
        p.error("provide an issue ID, delivery ID, sample index or package directory")
    # Uvicorn re-raises SIGTERM to the original handler after graceful shutdown.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    store = Store(HOME, base=f"http://127.0.0.1:{args.port}")
    inbox = Inbox(HOME / "inbox")
    try:
        if args.command in ("rollback", "reset"):
            store.migrate(rollback=True)
            if args.command == "rollback":
                return
            for eml in inbox.files():
                eml.unlink()
        initialize(store, inbox)
        if args.command == "serve":
            if args.seed_samples:
                from .demo import seed

                seed(store, 4)
            serve(store, args)
        elif args.command == "samples":
            for i in range(4):
                print("Published", archive.publish(store, samples.issue(i)))
            try:
                archive.publish(store, samples.issue(4, bad=True))
            except ValueError as e:
                print("Expected invalid fixture", e)
        elif args.command == "clock":
            if args.value == "real":
                store.freeze(None)
            elif args.value and args.value.startswith("+"):
                store.freeze(store.now() + timedelta(hours=float(args.value)))
            elif args.value:
                stamp = datetime.fromisoformat(args.value)
                store.freeze(stamp if stamp.tzinfo else stamp.replace(tzinfo=BJ))
            print(store.now().isoformat())
        elif args.command == "import-ready":
            from .ready import consume

            try:
                print(
                    "Issue id",
                    consume(store, Path(args.value), version=args.revision, enable_batch=args.enqueue),
                )
            except (OSError, ValueError, KeyError, TypeError):
                p.error("check approved issue, verification report, identity and PDF")
        elif args.command in ("publish", "import"):
            manifest = (
                samples.issue(int(args.value), large=args.large)
                if args.command == "publish"
                else load_manifest(Path(args.value))
            )
            print("Issue id", archive.publish(store, manifest, public=not args.private))
        elif args.command == "withdraw":
            archive.withdraw(store, int(args.value))
        elif args.command in ("send", "drain"):
            iid = int(args.value) if args.value else None
            if args.command == "send":
                print("Queued", queue.start(store, iid))
            # A one-shot worker owns its own capture listener even if the UI is down.
            with inbox.listen() as transport:
                store.transport = transport
                print("Processed", queue.drain(store, issue_id=iid))
        elif args.command == "reconcile":
            print("Matched", queue.reconcile(store, inbox))
        elif args.command == "receipt":
            with store.tx() as cur:
                cur.execute("SELECT message_id FROM deliveries WHERE id=%s", (int(args.value),))
                row = cur.fetchone()
            if not row or not row["message_id"]:
                p.error("no handoff")
            print(
                "Applied",
                queue.receipt(store, row["message_id"], args.state, f"simulation-{args.value}-{args.state}"),
            )
    finally:
        store.close()


if __name__ == "__main__":
    main()
