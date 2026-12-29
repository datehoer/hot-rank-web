"""Finish and reread a Chromium print job in the Python environment with pypdf."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import unicodedata

from pypdf import PdfReader, PdfWriter
from pypdf.constants import PageLabelStyle
from pypdf.generic import DecodedStreamObject, NameObject


# Some macOS Chinese fonts expose shape aliases as radicals in Chromium's text
# map. Restore the searchable character without changing the printed glyph.
# Most fonts normalize U+2F1C and U+2F1D to 又 and 口 respectively.
RADICALS = dict(zip("⻓⻄⻋⻚⻨⻢⻣⻆⻔⺟⺠⻁⻝⻛⻬⻅⻉⻥", "长西车页麦马骨角门母民虎食风齐见贝鱼", strict=True))


def _fonts(obj):
    resources = obj.get("/Resources", {})
    yield from resources.get("/Font", {}).values()
    for ref in resources.get("/XObject", {}).values():
        form = ref.get_object()
        if form.get("/Subtype") == "/Form":
            yield from _fonts(form)


# Chromium can export the radical code point for a shared glyph (e.g. ⻰
# instead of 龙 in issue 010). These additional pairs share a glyph in both
# regular and bold Noto Serif/Sans CJK SC on the print host. NFKC leaves
# them distinct. Keep the repair in the PDF text map, never in _clean().
NOTO_SC = dict((
    "⼾户 ⻜飞 ⻩黄 ⻙韦 ―— ‒– ∕/ 〜～ ‵｀ •‧ …⋯ ⺎兀 㬵胶 "
    "⺂乛 ⺃乚 ⺅亻 ⺉刂 ⺏尣 ⺐尢 ⺒巳 ⺓幺 ⺔彑 ⺕彐 ⺖忄 ⺘扌 ⺙攵 ⺛旡 ⺞歺 "
    "⺡氵 ⺣灬 ⺦丬 ⺨犭 ⺭礻 ⺯糹 ⺰纟 ⺱罓 ⺹耂 ⺺肀 ⺾艹 ⻂衤 ⻈讠 ⻌辶 ⻐钅 "
    "⻑長 ⻒镸 ⻖阝 ⻘青 ⻟飠 ⻠饣 ⻤鬼 ⻦鸟 ⻧卤 ⻪黾 ⻫斉 ⻮齿 ⻯竜 ⻰龙 ⻱龜 ⻲亀"
).split())


# macOS Chromium uses these radicals for PingFang SC chart labels.
# Only repair observed aliases, and only when the manuscript disambiguates them.
PINGFANG_SC = {"⻰": "龙", "⻜": "飞"}


def _restore_text(writer, issue=None):
    original = json.dumps(issue, ensure_ascii=False) if issue else ""

    def mapped_char(c, aliases, songti):
        if c in aliases and c not in original and aliases[c] in original:
            return aliases[c]
        if not 0x2E80 <= ord(c) < 0x2FE0:
            return c
        # STSongti maps its mouth glyph to U+2F1C. Applying this exception to
        # other fonts would turn, for example, 又回到队里 into 口回到队里.
        return "口" if c == "⼜" and songti else RADICALS.get(c, unicodedata.normalize("NFKC", c))

    def replace_char(match, aliases, songti):
        c = chr(int(match[2], 16))
        mapped = mapped_char(c, aliases, songti)
        return match[0] if mapped == c else match[1] + f"<{ord(mapped):04X}>"

    def replace_range(match, aliases, songti):
        lo, hi, base = int(match[2], 16), int(match[3], 16), int(match[4], 16)
        chars = [chr(base + i) for i in range(hi - lo + 1)]
        mapped = [mapped_char(c, aliases, songti) for c in chars]
        if mapped == chars:
            return match[0]
        return match[1] + "[" + " ".join(f"<{ord(c):04X}>" for c in mapped) + "]"

    seen = set()
    for page in writer.pages:
        for ref in _fonts(page):
            font = ref.get_object()
            if "/ToUnicode" not in font or id(font) in seen:
                continue
            seen.add(id(font))
            raw = font["/ToUnicode"].get_data().decode("latin1")
            descriptor = font.get("/FontDescriptor")
            name = str(descriptor.get_object().get("/FontName", "")) if descriptor else ""
            aliases = {}
            if "Noto" in name and "CJKsc" in name:
                aliases = NOTO_SC
            elif name.rsplit("+", 1)[-1].lstrip("/").startswith("PingFangSC-"):
                aliases = PINGFANG_SC
            songti = "STSongti-SC" in str(font.get("/BaseFont", ""))
            fixed = re.sub(r"^(<[0-9a-fA-F]+>\s+)<([0-9a-fA-F]{4})>$",
                           lambda match: replace_char(match, aliases, songti), raw, flags=re.M)
            fixed = re.sub(r"^(<([0-9a-fA-F]+)>\s+<([0-9a-fA-F]+)>\s+)<([0-9a-fA-F]{4})>$",
                           lambda match: replace_range(match, aliases, songti), fixed, flags=re.M)
            if fixed != raw:
                cmap = DecodedStreamObject()
                cmap.set_data(fixed.encode("latin1"))
                font[NameObject("/ToUnicode")] = writer._add_object(cmap.flate_encode())


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _clean(text):
    # Chromium can export a zero-width space (line break opportunity) as
    # an ordinary space. Keep other format characters, including joiners.
    return re.sub(r"[\s\u200b]+", "", unicodedata.normalize("NFKC", text))


def _annotations(page):
    targets, urls = set(), set()
    for ref in page.get("/Annots", []):
        item = ref.get_object()
        if dest := item.get("/Dest"):
            targets.add(str(dest))
        if url := item.get("/A", {}).get("/URI"):
            urls.add(str(url))
    return targets, urls


def _verify_text(reader, issue, layout, offset):
    expected = [(f"{i}-{j}", p) for i, s in enumerate(issue["articles"])
                for j, p in enumerate(s["paragraphs"])]
    charts = {f"chart-{i}": (s["chart"], layout["toc"][i])
              for i, s in enumerate(issue["articles"]) if s.get("chart")}
    actual = []
    pages = [_clean(page.extract_text()) for page in reader.pages]
    _require(all("\ufffd" not in text for text in pages), "PDF 有缺字")
    if issue.get("variant", "").startswith(("C", "D")):
        _require(_clean(issue["variant"]) in pages[0] and _clean(issue["articles"][0]["title"]) in pages[0],
                 "封面版别或标题回读失败")
    for article, entry in zip(issue["articles"], layout["toc"]):
        heading = pages[offset + entry["start"] - 1]
        if issue.get("variant", "").startswith("D") and "image_page" in entry:
            objects = reader.pages[offset + entry["start"] - 1]["/Resources"].get("/XObject", {})
            _require(entry["image_page"] == entry["start"] and entry["opening_lines"] > 0
                     and any(obj.get_object().get("/Subtype") == "/Image" for obj in objects.values()),
                     f"开篇插图回读失败 {entry['id']}")
        _require(_clean(article["title"]) in pages[entry["toc_page"]] and
                 all(_clean(article[key]) in heading for key in ("title", "section", "deck")),
                 f"标题或导语回读失败 {entry['id']}")
    for i, page in enumerate(layout["readback"]):
        text = pages[offset + i]
        cursor = 0
        for key, part in page["parts"]:
            if key.startswith("chart-"):
                _require(key in charts, f"图表重复或来源不明 {key}")
                chart, entry = charts.pop(key)
                caption = chart["title"] + ("单位　" + chart["unit"] if chart["unit"] else "")
                if "matrix" in chart:
                    values = "".join("".join(row) for row in chart["matrix"])
                elif chart["kind"] == "line":
                    values = "".join(row[k] for k in ("label", "display") for row in chart["rows"])
                else:
                    values = "".join(row["label"] + row["display"] for row in chart["rows"])
                _require(part == caption + values + chart["note"]
                         and entry["start"] <= i + 1 <= entry["end"],
                         f"图表内容或位置不符 {entry['id']}")
                entry["chart_page"] = i + 1
                entry["chart_style"] = chart["kind"]
            elif not actual or actual[-1][0] != key:
                actual.append((key, part))
            else:
                actual[-1] = (key, actual[-1][1] + part)
            target = _clean(part)
            pos = text.find(target, cursor)
            _require(pos >= 0, f"正文第 {i+1} 页段落 {key} 回读不一致，开头为 {part[:20]!r}")
            cursor = pos + len(target)
    _require(not charts, f"图表有遗漏 {', '.join(charts)}")
    _require(actual == expected, "正文段落有遗漏、重复或顺序错误")
    return len(actual), sum(len(re.sub(r"\s", "", text)) for _, text in actual)


def finish(folder, issue, layout):
    stories = issue["articles"]
    toc = layout["toc"]
    count = layout["total_pages"]
    offset = 1 + layout["toc_pages"]
    _require(len(stories) == len(toc) and layout["body_pages"] == len(layout["readback"])
             and count == offset + layout["body_pages"] + 1, "刊期页数或篇数不一致")
    writer = PdfWriter(clone_from=str(folder / "raw.pdf"))
    _require(len(writer.pages) == count, "印刷分页发生变化")
    _restore_text(writer, issue)
    edition = "全球早刊" if issue["slot"] == "morning" else "全球晚刊"
    writer.add_metadata({"/Title": f"HotDay {edition} {issue['number']}　{stories[0]['title']}",
                         "/Author": "HotDay", "/Subject": issue["date"]})
    writer.add_outline_item("封面", 0)
    for i in range(1, offset):
        writer.add_outline_item(f"目录 {i}", i)
    for i, (story, entry) in enumerate(zip(stories, toc)):
        _require(entry["id"] == story["id"], "目录稿件顺序错误")
        writer.add_outline_item(f"{i+1:02d}　{story['title']}", offset + entry["start"] - 1)
    writer.add_outline_item("封底", count - 1)
    writer.set_page_label(0, 0, prefix="封面")
    writer.set_page_label(1, offset - 1, style=PageLabelStyle.DECIMAL, prefix="目录 ")
    writer.set_page_label(offset, count - 2, style=PageLabelStyle.DECIMAL)
    writer.set_page_label(count - 1, count - 1, prefix="封底")
    final = folder / "edition.pdf"
    writer.write(str(final))

    reader = PdfReader(final)
    _require(len(reader.pages) == count, "PDF 页数错误")
    labels = reader.page_labels
    _require(labels[offset:-1] == [str(i + 1) for i in range(layout["body_pages"])], "正文页码错误")
    destinations = reader.named_destinations
    annotations = [_annotations(p) for p in reader.pages]
    for i, (links, urls) in enumerate(annotations):
        _require(links <= set(destinations), f"PDF 第 {i+1} 页存在无效跳转")
        if offset <= i < count - 1:
            _require(urls == set(layout["readback"][i - offset]["urls"]),
                     f"PDF 第 {i+1} 页原文链接不一致")
        else:
            _require(not urls, f"PDF 第 {i+1} 页出现非预期外链")
    bookmarks = reader.outline[offset:-1]
    _require(len(bookmarks) == len(toc), "文章书签数量不匹配")
    for i, (entry, bookmark) in enumerate(zip(toc, bookmarks)):
        anchor = f"/story-{i+1}"
        start = entry["start"] + offset - 1
        _require(anchor in annotations[entry["toc_page"]][0]
                 and reader.get_destination_page_number(destinations[anchor]) == start
                 and reader.get_destination_page_number(bookmark) == start,
                 f"目录或书签指向了错误的页面 {entry['id']}")
    paragraphs, chars = _verify_text(reader, issue, layout, offset)
    return {"body_pages": layout["body_pages"], "total_pages": count, "toc_pages": offset - 1,
            "articles": len(stories), "paragraphs": paragraphs, "characters": chars,
            "charts": sum("chart_page" in entry for entry in toc),
            "source_links": sum(len(s["sources"]) for s in stories),
            "unique_urls": len(set().union(*(urls for _, urls in annotations))), "toc": toc}


if __name__ == "__main__":
    payload = json.load(sys.stdin)
    try:
        print(json.dumps(finish(Path(sys.argv[1]), **payload), ensure_ascii=False))
    except ValueError as exc:
        sys.exit(str(exc))
