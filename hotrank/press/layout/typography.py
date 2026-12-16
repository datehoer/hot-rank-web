"""Print-only spacing. Evidence, links, decimals and thousands separators stay intact."""
import re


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
