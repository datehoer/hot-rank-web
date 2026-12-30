"""Offline fixture editions built exclusively from the public archive."""

from datetime import date, timedelta
from functools import lru_cache
from io import BytesIO
from textwrap import wrap

from bs4 import BeautifulSoup
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from .db import ROOT

SAMPLE = ROOT / "vue-ui/src/preview/public/sample"


@lru_cache
def articles():
    soup = BeautifulSoup((SAMPLE / "013.html").read_bytes(), "html.parser", from_encoding="utf-8")
    section = "科学现场"
    items = []
    for h in soup.select("h1,h2,h3"):
        if h.name == "h2":
            section = h.get_text(strip=True)
            continue
        p = h.find_next("p")
        if not p or not (links := p.find_next("div")):
            raise ValueError("missing_public_copy")
        sources = [
            {"name": a.get_text(strip=True).rstrip(" ↗"), "url": a["href"]}
            for a in links.select("a[href]")
        ]
        items.append(
            {
                "title": h.get_text(strip=True),
                "sentence": p.get_text(strip=True),
                "section": section,
                "sources": sources,
            }
        )
    return items


def sample_pdf(number, stamp, slot, items, large=False):
    out = BytesIO()
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    c = Canvas(out, invariant=True)
    c.setTitle(f"HotDay {number}")
    for i, item in enumerate(items):
        c.setFillColorRGB(0.06, 0.14, 0.24)
        c.setFont("Times-Bold", 42)
        c.drawString(48, 755, "HotDay")
        c.setFont("Times-Roman", 15)
        c.drawRightString(545, 758, f"{stamp}   /   {slot.upper()}   /   No. {number}")
        c.line(48, 735, 545, 735)
        y = 670.0
        for content, size in [(item["section"], 15), (item["title"], 24), (item["sentence"], 16)]:
            c.setFont("STSong-Light", size)
            for line in wrap(content, 480 // size):
                c.drawString(48, y, line)
                y -= size * 1.65
            y -= 22
        c.setFillColorRGB(0.7, 0.2, 0.13)
        c.setFont("STSong-Light", 14)
        for src in item["sources"]:
            c.drawString(48, y, src["name"])
            c.linkURL(src["url"], (48, y - 4, 530, y + 15))
            y -= 24
        c.drawString(48, 65, f"本地样刊   /   选自第 013 期   /   {i + 1}")
        if large and i == 0:
            c.setPageCompression(0)
            c.addLiteral("%" + "x" * 2_100_000)
        c.showPage()
    c.save()
    return out.getvalue()


def issue(index=0, *, bad=False, large=False):
    from copy import deepcopy

    number = f"{10 + index:03}"
    stamp = (date(2026, 12, 16) + timedelta(days=index // 2)).isoformat()
    slot = ("morning", "evening")[index % 2]
    pool = articles()
    start = ((index - 3) * 8) % len(pool)
    items = deepcopy((pool + pool)[start : start + 8])
    return {
        "number": number,
        "date": stamp,
        "slot": slot,
        "version": 1,
        "validated": not bad,
        "items": items,
        "pdf": sample_pdf(number, stamp, slot, items, large),
        "cover": sample_cover(number, stamp, slot) if start == 0 else None,
    }


@lru_cache
def sample_cover(number, stamp, slot):
    """Typeset a local masthead. The legacy JPEG has a different date baked in."""
    from PIL import Image, ImageDraw, ImageFont

    canvas = Image.new("RGB", (566, 800), "#ffedc9")
    page = ImageDraw.Draw(canvas)
    ink, red = "#11243e", "#b7321e"

    def line(y, text, size, bold=False, color=ink):
        face = "DejaVuSerif-Bold.ttf" if bold else "DejaVuSerif.ttf"
        font: ImageFont.FreeTypeFont | ImageFont.ImageFont
        try:
            font = ImageFont.truetype(face, size)
        except OSError:
            font = ImageFont.load_default(size)
        page.text((283, y), text, font=font, anchor="mm", fill=color)

    line(42, stamp + "    /    " + slot.upper(), 21, True)
    line(147, "HotDay", 100, True)
    line(296, slot.title() + " Edition", 32)
    line(450, number, 185, color=red)
    line(675, "THE DAILY BRIEFING", 26, True)
    line(731, "Local edition   /   Beijing", 20)
    for y in (75, 225, 610, 765):
        page.line((32, y, 534, y), fill=ink, width=3)
    out = BytesIO()
    canvas.save(out, format="JPEG", quality=92)
    return out.getvalue()
