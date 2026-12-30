"""Test-only Stripe adapter. Local CLI credentials stay in the CLI's own store."""

import json
import os
import re
import signal
import subprocess
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import httpx

PROJECT = "hotday-demo"
VERSION = "2025-06-30.basil"
PRICES = {"month": 299, "year": 2999}
TRIAL_DAYS = 7
SESSIONS = "/v1/checkout/sessions"
SUBSCRIPTIONS = "/v1/subscriptions"
EVENTS = (
    "checkout.session.completed",
    "checkout.session.expired",
    "customer.subscription.created",
    "customer.subscription.updated",
    "customer.subscription.deleted",
    "customer.subscription.paused",
    "customer.subscription.resumed",
    "invoice.paid",
    "invoice.payment_failed",
)


class Unavailable(Exception):
    """Do not expose provider responses, keys or checkout links in errors."""


def check(ok):
    if not ok:
        raise Unavailable()


def _cli(*args):
    # The CLI defaults to test mode. Never inherit a shell API key override.
    bundled = Path(__file__).resolve().parents[2] / ".venv-press/node_modules/.bin/stripe"
    return {
        "args": [
            str(bundled) if bundled.is_file() else "stripe",
            "--project-name",
            PROJECT,
            "--color",
            "off",
            *args,
        ],
        "env": {k: v for k, v in os.environ.items() if not k.startswith("STRIPE_")},
        "stdin": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }


def _run(*args):
    try:
        result = subprocess.run(check=False, **_cli(*args), stdout=subprocess.PIPE, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        raise Unavailable() from None
    check(result.returncode == 0)
    return result.stdout.decode().strip()


class StripeTest:
    def __init__(self, secret: str, *, key: str | None = None, transport=None):
        if not re.fullmatch(r"whsec_[a-zA-Z0-9]{12,}", secret):
            raise ValueError("invalid_test_webhook_secret")
        if key is not None and not re.fullmatch(r"[sr]k_test_[a-zA-Z0-9]{12,}", key):
            raise ValueError("test_api_key_required")
        self.secret = secret
        self._key = key
        self._transport = transport
        self.ids: dict[str, str] = {}

    def request(self, path, data=None, *, idem=None):
        method = "get" if data is None else "post"
        try:
            if self._key is None:
                target = urlsplit(path)
                args = [method, target.path, "--stripe-version", VERSION]
                for name, value in parse_qsl(target.query):
                    args.extend(["-d", f"{name}={value}"])
                if idem:
                    args.extend(["--idempotency", idem])
                for name, value in (data or {}).items():
                    args.extend(["-d", f"{name}={value}"])
                obj = json.loads(_run(*args))
            else:
                headers = {"Authorization": "Bearer " + self._key, "Stripe-Version": VERSION}
                if idem:
                    headers["Idempotency-Key"] = idem
                with httpx.Client(transport=self._transport, timeout=6, trust_env=False) as client:
                    res = client.request(
                        method, "https://api.stripe.com" + path, headers=headers, data=data
                    )
                    check(res.is_success)
                    obj = res.json()
        except (ValueError, httpx.HTTPError):
            raise Unavailable() from None
        check(isinstance(obj, dict) and "error" not in obj)
        if obj.get("object") != "list":
            check(obj.get("livemode") is False)
        return obj

    def catalog(self, *, create=False):
        """Only the explicit setup command may create the two reusable test prices."""
        product = None
        for plan, amount in PRICES.items():
            lookup = f"hotday_demo_{plan}_{amount}_v1"
            rows = self.request("/v1/prices?lookup_keys%5B0%5D=" + lookup).get("data")
            check(isinstance(rows, list) and len(rows) <= 1)
            if not rows and create:
                data = {
                    "currency": "usd",
                    "unit_amount": str(amount),
                    "lookup_key": lookup,
                    "recurring[interval]": plan,
                    "metadata[app]": PROJECT,
                }
                if product:
                    data["product"] = product
                else:
                    data["product_data[name]"] = "HotDay Pro (Test)"
                rows = [self.request("/v1/prices", data, idem=lookup)]
            check(rows)
            price = rows[0]
            check(
                price.get("livemode") is False
                and price.get("active") is True
                and price.get("lookup_key") == lookup
                and price.get("unit_amount") == amount
                and price.get("currency") == "usd"
                and price.get("metadata", {}).get("app") == PROJECT
                and price.get("recurring", {}).get("interval") == plan
                and price["recurring"].get("interval_count") == 1
                and price["recurring"].get("usage_type") == "licensed"
                and re.fullmatch(r"price_\w+", price.get("id", ""))
                and price.get("product")
                and (not product or product == price["product"])
            )
            product = price["product"]
            self.ids[plan] = price["id"]
        return self

    @classmethod
    def from_credentials(cls, directory: Path):
        key, secret = directory / "stripe-test", directory / "stripe-webhook"
        if not key.exists() and not secret.exists():
            return None
        return cls(secret.read_text().strip(), key=key.read_text().strip()).catalog()


@contextmanager
def local_stripe(base):
    """Start and stop a scoped Stripe CLI listener with the local reader."""
    try:
        stripe = StripeTest(_run("listen", "--print-secret")).catalog()
        listener = subprocess.Popen(
            **_cli(
                "listen",
                "--skip-update",
                "--events-from",
                "@self",
                "--events",
                ",".join(EVENTS),
                "--forward-to",
                base + "/api/press/webhooks/stripe",
            ),
            stdout=subprocess.DEVNULL,
            start_new_session=True,
        )
    except (Unavailable, ValueError, OSError):
        raise SystemExit(
            "Stripe test unavailable. Run stripe login -p hotday-demo and the test setup."
        ) from None
    try:
        yield stripe
    finally:
        # npm wraps the native CLI in a Node shim. Stop both together.
        if listener.poll() is None:
            os.killpg(listener.pid, signal.SIGTERM)
        try:
            listener.wait(timeout=4)
        except subprocess.TimeoutExpired:
            os.killpg(listener.pid, signal.SIGKILL)
            listener.wait()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Prepare or check HotDay test prices on Stripe.")
    parser.add_argument("action", choices=("setup", "check"))
    try:
        args = parser.parse_args()
        StripeTest(_run("listen", "--print-secret")).catalog(create=args.action == "setup")
    except (Unavailable, ValueError):
        parser.error("Check the hotday-demo Stripe CLI login, test price settings and network.")
    print("Stripe test prices verified. HotDay Pro USD 2.99/month and USD 29.99/year.")
