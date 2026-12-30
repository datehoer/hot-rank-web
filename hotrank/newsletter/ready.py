"""Read an explicitly approved issue folder without touching the production trial."""

import json
import re
from pathlib import Path

from hotrank.press.trial_mail import cover_image

from . import archive, queue


def from_press(folder: Path, version: int) -> dict:
    folder = folder.resolve()

    def file(rel):
        p = (folder / rel).resolve()
        if not p.is_relative_to(folder) or not p.is_file():
            raise ValueError("missing_issue_asset")
        return p

    def read(rel):
        data = json.loads(file(rel).read_text())
        if not isinstance(data, dict):
            raise TypeError("invalid_issue_metadata")
        return data

    metrics = read("metrics.json")
    n = folder.name
    if not re.fullmatch("[0-9]{1,12}", n) or metrics.get("number") != n or metrics.get("status") != "ready":
        raise ValueError("not_ready")
    run = metrics.get("run")
    if not isinstance(run, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", run):
        raise ValueError("invalid_run")
    report = read(run + "/report.json")
    if report.get("status") != "verified" or metrics.get("need_review") or report.get("need_review"):
        raise ValueError("editorial_review_required")
    digest = read(run + "/briefing/digest.json")
    issue = read(run + "/issue.json")
    identity = ("number", "date", "slot")
    if any(metrics.get(k) != digest.get(k) or metrics.get(k) != issue.get(k) for k in identity):
        raise ValueError("issue_mismatch")
    items = digest.get("items")
    if not isinstance(items, list) or not items or len(items) != metrics.get("articles"):
        raise ValueError("incomplete_digest")
    stories = issue.get("articles")
    if not isinstance(stories, list) or len(stories) != len(items):
        raise ValueError("incomplete_issue")
    ids = []
    for story, entry in zip(stories, items, strict=True):
        if (
            not isinstance(story, dict)
            or not isinstance(entry, dict)
            or not story.get("id")
            or any(story.get(k) != entry.get(k) for k in ("id", "title", "section", "sources"))
        ):
            raise ValueError("stale_digest")
        ids.append(story["id"])
    if len(set(ids)) != len(ids) or ("included" in report and report["included"] != ids):
        raise ValueError("report_mismatch")
    pdf = file("HotDay-" + n + ".pdf").read_bytes()
    if pdf != file(run + "/edition.pdf").read_bytes():
        raise ValueError("pdf_mismatch")
    archive.check_pdf(pdf)
    return {
        **{k: metrics[k] for k in identity},
        "version": version,
        "validated": True,
        "items": items,
        "pdf": pdf,
        "cover": cover_image(pdf),
    }


def consume(store, folder: Path, *, version=1, enable_batch=False):
    """For callers of the post-production hook. Queue creation never sends mail."""
    manifest = from_press(folder, version)
    iid = archive.publish(store, manifest)
    if enable_batch:
        queue.start(store, iid)
    return iid
