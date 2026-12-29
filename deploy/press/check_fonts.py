"""Verify installed Noto CJK SC font cmaps against sanitizer and PDF readback rules."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unicodedata

from hotrank.press import charts
from hotrank.press.layout import render
from hotrank.press.layout.typography import PRINT_TRANSLATION, sanitize
from hotrank.press.layout.verify import NOTO_SC, RADICALS, _restore_text

EXPECTED_FONTS = frozenset({
    "NotoSerifCJKsc-Regular",
    "NotoSerifCJKsc-Bold",
    "NotoSansCJKsc-Regular",
    "NotoSansCJKsc-Bold",
})

# Explicit BMP shared-glyph exceptions that are intentionally neither stripped
# nor rewritten in NOTO_SC (dingbats, obscure CJK Ext-A/Compat/radical pairs,
# and bullet sharing a glyph with middle dot in Noto Sans).
KNOWN_EXCEPTIONS = frozenset({
    (0x00B7, 0x2022),  # MIDDLE DOT vs BULLET in NotoSansCJKsc
    (0x27A1, 0x2B95),  # BLACK RIGHTWARDS ARROW vs RIGHTWARDS BLACK ARROW
    # Circled digits vs dingbat sans-serif circled digits
    *((0x2460 + i, 0x2780 + i) for i in range(10)),
    *((0x2776 + i, 0x278A + i) for i in range(10)),
    # Obscure radicals, CJK Extension A, and compatibility ideographs
    (0x2E8B, 0x353E),
    (0x2EA4, 0x722B),
    (0x2EA4, 0xFA49),
    (0x2EAB, 0x2EB2),
    (0x2EAB, 0x7F52),
    (0x2EB3, 0x34C1),
    (0x2EBF, 0xFA5E),
    (0x2EC0, 0xFA5D),
    (0x2EC3, 0x8980),
    (0x3588, 0x439B),
    (0x363D, 0x39B3),
    (0x3ADA, 0x66F6),
    (0x3B3A, 0x5E50),
    (0x3B3B, 0x4420),
    (0x3BA3, 0x69E9),
    (0x58AB, 0x58FF),
    (0x90DE, 0xF92C),
})


def _discover_noto_files() -> list[Path]:
    paths: set[Path] = set()
    try:
        out = subprocess.check_output(
            ["fc-list", ":family=Noto Serif CJK SC", "file"], text=True, timeout=10
        ) + subprocess.check_output(
            ["fc-list", ":family=Noto Sans CJK SC", "file"], text=True, timeout=10
        )
        for line in out.splitlines():
            path = Path(line.split(":", 1)[0].strip())
            if path.is_file():
                paths.add(path)
    except (OSError, subprocess.SubprocessError):
        pass
    if not paths:
        for name in (
            "NotoSerifCJK-Regular.ttc",
            "NotoSerifCJK-Bold.ttc",
            "NotoSansCJK-Regular.ttc",
            "NotoSansCJK-Bold.ttc",
        ):
            p = Path("/usr/share/fonts/opentype/noto") / name
            if p.is_file():
                paths.add(p)
    return sorted(paths)


def _read_cmaps(path: Path) -> list[tuple[str, dict[int, list[int]]]]:
    data = path.read_bytes()
    if data[:4] == b"ttcf":
        num_fonts = struct.unpack(">I", data[8:12])[0]
        offsets = struct.unpack(f">{num_fonts}I", data[12 : 12 + 4 * num_fonts])
    else:
        offsets = (0,)
    results = []
    for off in offsets:
        num_tables = struct.unpack(">H", data[off + 4 : off + 6])[0]
        tables = {}
        for i in range(num_tables):
            t_off = off + 12 + i * 16
            ttag, _, toff, tlen = struct.unpack(">4sIII", data[t_off : t_off + 16])
            tables[ttag] = (toff, tlen)
        name_off, _ = tables[b"name"]
        _, count, str_off = struct.unpack(">HHH", data[name_off : name_off + 6])
        ps_name = ""
        for i in range(count):
            rec = name_off + 6 + i * 12
            pid, _, _, nid, length, offset = struct.unpack(">HHHHHH", data[rec : rec + 12])
            if nid == 6:
                raw = data[name_off + str_off + offset : name_off + str_off + offset + length]
                if pid == 3:
                    ps_name = raw.decode("utf-16-be", errors="ignore")
                elif pid == 1 and not ps_name:
                    ps_name = raw.decode("latin1", errors="ignore")
        if ps_name not in EXPECTED_FONTS:
            continue
        cmap_off, _ = tables[b"cmap"]
        _, num_sub = struct.unpack(">HH", data[cmap_off : cmap_off + 4])
        best = None
        for i in range(num_sub):
            _, _, sub_off = struct.unpack(">HHI", data[cmap_off + 4 + i * 8 : cmap_off + 12 + i * 8])
            fmt = struct.unpack(">H", data[cmap_off + sub_off : cmap_off + sub_off + 2])[0]
            if fmt == 12:
                best = (12, cmap_off + sub_off)
                break
            if fmt == 4 and best is None:
                best = (4, cmap_off + sub_off)
        if best is None:
            continue
        gid_to_cps: dict[int, list[int]] = defaultdict(list)
        fmt, soff = best
        if fmt == 12:
            ngroups = struct.unpack(">I", data[soff + 12 : soff + 16])[0]
            for i in range(ngroups):
                start, end, gid = struct.unpack(">III", data[soff + 16 + i * 12 : soff + 28 + i * 12])
                for cp in range(start, end + 1):
                    gid_to_cps[gid + (cp - start)].append(cp)
        else:
            seg_count = struct.unpack(">H", data[soff + 6 : soff + 8])[0] // 2
            ends = struct.unpack(f">{seg_count}H", data[soff + 14 : soff + 14 + 2 * seg_count])
            starts_off = soff + 16 + 2 * seg_count
            starts = struct.unpack(f">{seg_count}H", data[starts_off : starts_off + 2 * seg_count])
            deltas_off = starts_off + 2 * seg_count
            deltas = struct.unpack(f">{seg_count}h", data[deltas_off : deltas_off + 2 * seg_count])
            ranges_off = deltas_off + 2 * seg_count
            ranges = struct.unpack(f">{seg_count}H", data[ranges_off : ranges_off + 2 * seg_count])
            for idx in range(seg_count):
                if starts[idx] == 0xFFFF:
                    break
                for cp in range(starts[idx], ends[idx] + 1):
                    if ranges[idx] == 0:
                        gid = (cp + deltas[idx]) & 0xFFFF
                    else:
                        g_off = ranges_off + 2 * idx + ranges[idx] + 2 * (cp - starts[idx])
                        gid = struct.unpack(">H", data[g_off : g_off + 2])[0]
                        if gid:
                            gid = (gid + deltas[idx]) & 0xFFFF
                    if gid:
                        gid_to_cps[gid].append(cp)
        results.append((ps_name, gid_to_cps))
    return results


def _covered(first_cp: int, other_cp: int) -> bool:
    if other_cp in PRINT_TRANSLATION:
        return True
    first, other = chr(first_cp), chr(other_cp)
    mapped = first
    if first in NOTO_SC:
        mapped = NOTO_SC[first]
    elif 0x2E80 <= first_cp < 0x2FE0:
        mapped = RADICALS.get(first, unicodedata.normalize("NFKC", first))
    if unicodedata.normalize("NFKC", mapped) == unicodedata.normalize("NFKC", other):
        return True
    return (first_cp, other_cp) in KNOWN_EXCEPTIONS


def check_cmap_coverage() -> int:
    """Ensure every BMP shared-glyph collision in installed Noto CJK SC fonts is accounted for."""
    files = _discover_noto_files()
    if not files:
        raise AssertionError("Noto CJK SC fonts not found")
    seen_fonts: set[str] = set()
    uncovered: dict[tuple[int, int], set[str]] = defaultdict(set)
    for path in files:
        for name, gmap in _read_cmaps(path):
            seen_fonts.add(name)
            for cps in gmap.values():
                if len(cps) < 2:
                    continue
                cps.sort()
                first_cp = cps[0]
                if first_cp > 0xFFFF:
                    continue
                for other_cp in cps[1:]:
                    if other_cp > 0xFFFF:
                        continue
                    if unicodedata.normalize("NFKC", chr(first_cp)) == unicodedata.normalize("NFKC", chr(other_cp)):
                        continue
                    if not _covered(first_cp, other_cp):
                        uncovered[(first_cp, other_cp)].add(name)
    missing = EXPECTED_FONTS - seen_fonts
    if missing:
        raise AssertionError(f"Missing expected Noto CJK SC fonts: {sorted(missing)}")
    if uncovered:
        details = [
            f"U+{a:04X}({chr(a)!r} {unicodedata.name(chr(a), '?')}) -> "
            f"U+{b:04X}({chr(b)!r} {unicodedata.name(chr(b), '?')}) in {sorted(fonts)}"
            for (a, b), fonts in sorted(uncovered.items())
        ]
        raise AssertionError("Uncovered Noto CJK SC shared-glyph collisions:\n  " + "\n  ".join(details))
    return len(seen_fonts)


def check_bfrange_restore() -> None:
    """Verify _restore_text handles both beginbfchar and beginbfrange entries."""
    from pypdf import PdfWriter
    from pypdf._cmap import _parse_to_unicode
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    cmap_stream = DecodedStreamObject()
    cmap_stream.set_data(
        b"/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
        b"1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
        b"1 beginbfrange\n<10> <11> <2012>\nendbfrange\n"
        b"1 beginbfchar\n<12> <3B35>\nendbfchar\n"
        b"endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"
    )
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/FontDescriptor"): DictionaryObject({
            NameObject("/FontName"): NameObject("/AAAAAA+NotoSerifCJKsc-Regular"),
        }),
        NameObject("/ToUnicode"): cmap_stream,
    })
    writer = PdfWriter()
    page = writer.add_blank_page(width=100, height=100)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)}),
    })
    _restore_text(writer, {"text": "β–O–4 光刻胶"})
    restored_font = writer.pages[0]["/Resources"]["/Font"]["/F1"].get_object()
    mapping, _ = _parse_to_unicode(restored_font)
    assert mapping.get("\x10") == "–", f"Expected U+2013 in bfrange, got {mapping!r}"
    assert mapping.get("\x12") == "胶", f"Expected 胶 in bfchar, got {mapping!r}"


def check_render_roundtrip() -> dict:
    """Run a real Chromium print + pypdf readback test with known tricky characters."""
    assert sanitize(" GPT\u20116.3\u00ad\u200b\u2060\ufeff 东京・大阪 试验‧点 ") == "GPT-6.3 东京·大阪 试验·点"

    evidence = [{"source": 0, "text": "GPT-6.3 scored 50.9% and Claude scored 46.8% in 2025-2026."}]
    checked, audit = charts.inspect(
        {
            "kind": "bar",
            "title": "模型\u2011得分 2025–2026",
            "unit": "%",
            "note": "范围约10～20，覆盖东京・大阪\u200b样本",
            "rows": [
                {"label": "GPT\u20116.3 Astra", "value": "50.9", "ref": 1},
                {"label": "光刻胶・龙飞", "value": "46.8", "ref": 1},
            ],
        },
        evidence,
        {0},
    )
    assert checked is not None, f"charts.inspect failed: {audit}"
    assert "\u2011" not in json.dumps(checked, ensure_ascii=False)

    issue = {
        "date": "2026-12-23",
        "slot": "evening",
        "number": "999",
        "typography": "compact",
        "variant": "D2 · Sol",
        "articles": [
            {
                "id": "font-smoke-1",
                "section": "科技与产业",
                "title": "光刻胶与龙飞试验：β–O–4 结构约 10～20 纳米",
                "deck": "覆盖 GPT\u20116.3、东京・大阪、突兀测试与——斜杠 a/b。",
                "paragraphs": [
                    "正文包含 β–O–4、纳维–斯托克斯、10～20、光刻胶、突兀、龙、飞、黄、韦、户与——破折号。",
                    "同时包含不可见字符与异体连字符：GPT\u20116.3、软连字\u00ad测试、零宽\u200b空格、连字\u2060符、东京・大阪与试验‧点。",
                ],
                "chart": checked,
                "refs": [[1], [1]],
                "sources": [{"name": "测试来源 1/2", "url": "https://example.org/font-check", "date": "2026-12-23"}],
            }
        ],
    }
    with tempfile.TemporaryDirectory(prefix="hotday-font-check-") as td:
        work = Path(td)
        src = work / "issue.json"
        pdf = work / "edition.pdf"
        src.write_text(json.dumps(issue, ensure_ascii=False), encoding="utf-8")
        return render(src, pdf)


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify HotDay Noto CJK SC font coverage.")
    parser.add_argument("--render", action="store_true", help="Also run Chromium render + PDF readback test.")
    args = parser.parse_args()
    count = check_cmap_coverage()
    check_bfrange_restore()
    if args.render:
        stats = check_render_roundtrip()
        print(f"Font check passed: {count} Noto CJK SC fonts, bfrange restore, and {stats['total_pages']}-page PDF roundtrip")
    else:
        print(f"Font check passed: {count} Noto CJK SC fonts and bfrange restore")


if __name__ == "__main__":
    main()
