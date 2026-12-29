"""Offline typesetting for a frozen HotDay issue."""

from __future__ import annotations

import base64
import datetime as dt
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from .typography import compact, sanitize

HERE = Path(__file__).resolve().parent
# Optional fallback on a Codex desktop. A normal Python/Node install takes priority.
RUNTIME = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies"


def _text(value, key, *, optional=False, clean=True):
    if optional and (value is None or isinstance(value, str) and not (sanitize(value) if clean else value.strip())):
        return ""
    if not isinstance(value, str) or "\ufffd" in value or "\0" in value:
        raise ValueError(f"{key} 必须为非空的纯文本")
    text = sanitize(value) if clean else value.strip()
    if not text:
        raise ValueError(f"{key} 必须为非空的纯文本")
    return text


def _array(value, key):
    if not isinstance(value, list) or not value:
        raise ValueError(f"{key} 至少需要一项")
    return value


def _image(folder, value):
    if value is None or value == "":
        return None
    path = (folder / _text(value, "image", clean=False)).resolve()
    if not path.is_relative_to(folder) or not path.is_file():
        raise ValueError(f"插画须位于刊期目录内且文件存在 {value!r}")
    data = path.read_bytes()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    else:
        raise ValueError(f"插画必须为 PNG 或 JPEG {value!r}")
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _source(source):
    if not isinstance(source, dict):
        raise ValueError("来源必须包含原文名称与链接")
    url = _text(source.get("url"), "source.url", clean=False)
    parsed = urlsplit(url)
    host = (parsed.hostname or "").encode("idna").decode("ascii").rstrip(".")
    if (parsed.scheme not in ("https", "http") or not host or parsed.username is not None
            or parsed.port == 0 or re.search(r'[\s\x00-\x1f\x7f<>"\\]|%(?![a-fA-F0-9]{2})', url)
            or (":" not in host and any(not re.fullmatch(
                r"[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?", label
            ) for label in host.split(".")))):
        raise ValueError(f"原文链接无效 {url!r}")
    return {"name": _text(source.get("name"), "source.name"), "url": url,
            "date": _text(source.get("date"), "source.date", optional=True)}


def _trend(rows):
    """Use equally spaced points only for consecutive calendar periods."""
    if len(rows) < 3:
        return False
    labels = [row["label"] for row in rows]
    if all(re.fullmatch(r"(?:19|20)\d\d年", label) for label in labels):
        periods = [int(label[:-1]) for label in labels]
    elif all(re.fullmatch(r"(?:19|20)\d\d年(?:0?[1-9]|1[0-2])月", label) for label in labels):
        periods = [12 * int(label[:4]) + int(label[5:-1]) for label in labels]
    else:
        return False
    return all(b == a + 1 for a, b in zip(periods, periods[1:]))


def _comparison_style(chart):
    """Select a print form for verified comparisons without changing the source data."""
    rows = chart["rows"]
    labels = [row["label"] for row in rows]
    values = [float(row["value"]) for row in rows]
    if _trend(rows) and all(len(r["display"]) * len(rows) <= 35 for r in rows):
        return "line"
    # A shared unit or a sum of 100 is not evidence of a partition. Only
    # draw a ring for explicit complementary counts from a common reference.
    partitions = ({"全职就业", "兼职就业"}, {"全职", "兼职"}, {"城镇", "农村"},
                  {"男性", "女性"}, {"境内", "境外"})
    if (len(rows) == 2 and set(labels) in partitions and chart["unit"] in ("人", "万人")
            and rows[0]["ref"] == rows[1]["ref"] and min(values) > 0
            and re.search(r"按.+(?:划分|分类|分组)|构成|组成", chart["note"] + chart["title"])
            and not re.search(r"变化|新增|增加|减少|增量|净增|重叠|部分群体", chart["note"] + chart["title"])):
        return "donut"
    if (len(rows) <= 4 and min(values) >= 0 and max(values) > 0
            and all(v == 0 or v >= max(values) / 20 for v in values)
            and all(len(label) <= min(6, 18 // len(rows)) and len(row["display"]) <= 32 // len(rows)
                    for label, row in zip(labels, rows))):
        return "column"
    return "bar"


def _chart(value):
    if not isinstance(value, dict) or value.get("kind") not in ("bar", "table", "line"):
        raise ValueError("图表类型须为 bar、table 或 line")
    rows = value.get("rows")
    if not isinstance(rows, list) or not 2 <= len(rows) <= 5:
        raise ValueError("图表须有 2 至 5 行数据")
    result = {"kind": value["kind"], "title": _text(value.get("title"), "chart.title"),
              "unit": _text(value.get("unit"), "chart.unit", optional=True),
              "note": _text(value.get("note"), "chart.note", optional=True), "rows": []}
    for row in rows:
        if not isinstance(row, dict) or type(row.get("ref")) is not int or row["ref"] < 1:
            raise ValueError("图表行缺少有效的资料编号")
        number = _text(row.get("value"), "chart.value")
        if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", number) or not math.isfinite(float(number)):
            raise ValueError(f"图表数值无效 {number!r}")
        integer, dot, fraction = number.partition(".")
        display = re.sub(r"(?<=\d)(?=(?:\d{3})+$)", ",", integer) + dot + fraction
        result["rows"].append({"label": _text(row.get("label"), "chart.label"),
                               "value": number, "display": display, "ref": row["ref"]})
    if value["kind"] == "table" and value.get("published_balance") is True:
        note = result["note"].rstrip("。")
        result["note"] = (note + "。" if note else "") + "正文差额取自原文，与表中两项直接相减的结果略有出入。"
    if value["kind"] == "line" and not _trend(result["rows"]):
        raise ValueError("趋势图须按时间顺序提供至少三个连续年份或连续年月")
    if value["kind"] == "bar":
        result["kind"] = _comparison_style(result)
    if value["kind"] == "table" and len(rows) == 4:
        matrix = {}
        for row in result["rows"]:
            match = re.fullmatch(r"(.{1,10}?)\s*((?:19|20)\d\d年)", row["label"])
            if match:
                matrix.setdefault(match[1], {})[match[2]] = row["display"]
        if len(matrix) == 2:
            a, b = matrix.values()
            if len(a) == 2 and a.keys() == b.keys():
                periods = sorted(a)
                result["matrix"] = [["项目", *periods], *[
                    [label, *(items[y] for y in periods)] for label, items in matrix.items()]]
    return result


def read_issue(path: Path) -> dict:
    """Accept data only. Never interpolate manuscript text into HTML or JavaScript."""
    path = path.resolve()
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("slot") not in ("morning", "evening"):
        raise ValueError("slot 必须为 morning 或 evening")
    date = dt.date.fromisoformat(_text(raw.get("date"), "date"))
    issue = {"date": date.isoformat(), "slot": raw["slot"],
             "number": _text(raw.get("number"), "number"),
             "cover": _image(path.parent, raw.get("cover")), "articles": []}
    style = raw.get("typography", "classic")
    if style not in ("classic", "compact"):
        raise ValueError("未知的排印样式")
    if style == "compact":
        issue["typography"] = style
    variant = raw.get("variant")
    if variant in ("自动版", "主编版", "D2.1 · 修订") or (
        isinstance(variant, str) and re.fullmatch(r"(?:C[1-9][0-9]?|D[12]) · [A-Za-z][A-Za-z0-9-]{0,11}", variant)
    ):
        issue["variant"] = variant
    seen = set()
    for entry in _array(raw.get("articles"), "articles"):
        if not isinstance(entry, dict):
            raise ValueError("文章必须为对象")
        story = {key: _text(entry.get(key), key) for key in ("section", "title")}
        key = entry.get("id")
        story["id"] = str(key) if type(key) is int else _text(key, "id")
        if story["id"] in seen:
            raise ValueError(f"文章 id 重复 {story['id']!r}")
        seen.add(story["id"])
        story["deck"] = _text(entry.get("deck"), "deck", optional=True)
        story["paragraphs"] = [_text(p, "paragraph") for p in _array(entry.get("paragraphs"), "paragraphs")]
        story["sources"] = [_source(s) for s in _array(entry.get("sources"), "sources")]
        story["image"] = _image(path.parent, entry.get("image"))
        if entry.get("chart") is not None:
            story["chart"] = _chart(entry["chart"])
            refs = entry.get("refs")
            if isinstance(refs, list) and len(refs) == len(story["paragraphs"]):
                wanted = {row["ref"] for row in story["chart"]["rows"]}
                scores = [len(wanted.intersection(group)) if isinstance(group, list) else 0 for group in refs]
                if any(scores):
                    story["chart_after"] = scores.index(max(scores)) + 1
        if style == "compact":
            for field in ("title", "deck"):
                story[field] = compact(story[field])
            story["paragraphs"] = [compact(p) for p in story["paragraphs"]]
            if "chart" in story:
                for field in ("title", "note"):
                    story["chart"][field] = compact(story["chart"][field])
        issue["articles"].append(story)
    return issue


def _run(command, data, **kwargs):
    result = subprocess.run(command, input=json.dumps(data, ensure_ascii=False),
                            encoding="utf-8", capture_output=True, **kwargs)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"{command[0]} 退出码 {result.returncode}")
    return json.loads(result.stdout)


def render(issue_file: Path, output: Path) -> dict:
    """Publish the PDF and its summary only after reading the saved PDF back."""
    issue = read_issue(issue_file)
    output = output.absolute()
    if output.suffix.lower() != ".pdf" or issue_file.resolve() in (
            output.resolve(), output.with_name("summary.json").resolve()):
        raise ValueError("请使用独立的输出 PDF 文件，刊期清单不能与 summary.json 同名同路径")
    node = shutil.which("node") or RUNTIME / "node/bin/node"
    python = sys.executable if importlib.util.find_spec("pypdf") else RUNTIME / "python/bin/python3"
    if not Path(python).is_file() or not Path(node).is_file():
        raise RuntimeError("离线排印需要 Node.js、Playwright、Chromium、中文字体与 Python pypdf")
    env = os.environ.copy()
    env["NODE_PATH"] = os.pathsep.join(filter(None, (
        env.get("NODE_PATH"), str(RUNTIME / "node/node_modules"))))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".hotday-") as workdir:
        work = Path(workdir)
        layout = _run([node, HERE / "render.cjs", work], issue, env=env)
        issue.pop("cover")
        for article in issue["articles"]:
            article.pop("image")
        summary = _run([python, HERE / "verify.py", work], {"issue": issue, "layout": layout})
        manifest = work / "summary.json"
        manifest.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (work / "edition.pdf").replace(output)
        manifest.replace(output.with_name("summary.json"))
    return summary
