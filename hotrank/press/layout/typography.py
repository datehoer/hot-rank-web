"""Print-only spacing and manuscript character sanitization."""
import re


# Characters that either share a Noto CJK glyph with a common punctuation mark
# (breaking PDF text readback when both appear in the same font subset) or are
# invisible line-break/BOM hints dropped by Chromium during PDF export.
PRINT_TRANSLATION = str.maketrans({
    "\u2011": "-",       # NON-BREAKING HYPHEN -> HYPHEN-MINUS
    "\u00ad": "",        # SOFT HYPHEN
    "\u200b": "",        # ZERO WIDTH SPACE
    "\u2060": "",        # WORD JOINER
    "\ufeff": "",        # ZERO WIDTH NO-BREAK SPACE / BOM
    "\u30fb": "\u00b7",  # KATAKANA MIDDLE DOT -> MIDDLE DOT
    "\u2027": "\u00b7",  # HYPHENATION POINT -> MIDDLE DOT
})


def sanitize(text: str) -> str:
    """Normalize print-hostile invisible and glyph-colliding characters."""
    return text.strip().translate(PRINT_TRANSLATION)


# Latin text and numerals take a normal word space next to Han text. Do not
# add one inside values, English names, initialisms, or in front of punctuation.
_HAN = r"\u3400-\u9fff\uf900-\ufaff"
_BOUNDARY = re.compile(
    rf"(?<=[{_HAN}])(?=[A-Za-z0-9])|(?<=[A-Za-z0-9%％])(?=[{_HAN}])"
)
_PUNCT = re.compile(r"[，；][ \t\u3000]*")
_CLOSERS = "”’」』）》】、。？！…"


def compact(text):
    def punct(match):
        mark = ',' if match[0][0] == '，' else ';'
        return mark if match.end() == len(text) or text[match.end()] in _CLOSERS else mark + ' '

    return _BOUNDARY.sub(' ', _PUNCT.sub(punct, text))
