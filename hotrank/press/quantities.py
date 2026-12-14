"""Source amounts with explicit currency and scale. Values never cross exchange rates."""
from decimal import Decimal
import re
from unicodedata import normalize

# A thousands separator must group exactly three digits. Never strip arbitrary spaces,
# signs, decimal commas, or the first digits of a longer amount.
NUMBER = r'[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,3}(?: [0-9]{3})+|[0-9]{1,14})(?:\.[0-9]{1,6})?'
START = r'(?<![0-9+\-])(?<![0-9][.,])'
END = r'(?![0-9]|[.,][0-9])'
CURRENCY = {'US$': '美元', 'USD': '美元', '$': '美元', '€': '欧元', 'EUR': '欧元',
            '£': '英镑', 'GBP': '英镑', '₦': '奈拉', 'NGN': '奈拉', 'KES': '肯尼亚先令',
            'KSH': '肯尼亚先令', 'KSHS': '肯尼亚先令', 'KRW': '韩元', '₩': '韩元'}
SCALES = {'': 1, '千': 1000, '万': 10**4, '百万': 10**6, '千万': 10**7,
          '亿': 10**8, '十亿': 10**9, '万亿': 10**12}
ENGLISH = {'million': '百万', 'm': '百万', 'mn': '百万', 'billion': '十亿', 'bn': '十亿',
           'b': '十亿', 'trillion': '万亿', 'tn': '万亿', 'thousand': '千', 'k': '千'}
NAMES = {'US dollars': '美元', 'euros': '欧元', 'pounds': '英镑', 'naira': '奈拉',
         'Kenyan shillings': '肯尼亚先令'}
MONEY = set(CURRENCY.values()) | {'元'}
_PREFIX = re.compile(r'(?<![A-Za-z0-9+\-])(?P<sign>[+-]?)(?P<code>US\$|USD|EUR|GBP|NGN|KES|KShs?|KRW|[$₦€£₩])\s*'
                     rf'(?P<n>{NUMBER}){END}\s*(?P<scale>thousand|million|billion|trillion|mn|bn|tn|[mbk])?'
                     r'(?![a-zA-Z万亿千百])', re.I)
_SUFFIX = re.compile(START + rf'(?P<n>{NUMBER})\s*(?P<scale>千万|百万|十亿|万亿|千|万|亿)?\s*'
                     r'(?P<currency>美元|欧元|英镑|奈拉|肯尼亚先令|韩元|元|人民币)')
_NAMED = re.compile(START + rf'(?P<n>{NUMBER})\s*(?P<scale>million|billion|trillion|thousand)?\s*'
                    r'(?P<currency>US dollars|euros|pounds|naira|Kenyan shillings)\b', re.I)


def normalized(text):
    return normalize('NFKC', text).replace('−', '-')


def numeric(value):
    if not isinstance(value, str) or re.search(r'[\r\n\t]', value):
        return None
    token = normalized(value).strip()
    if not re.fullmatch(NUMBER, token):
        return None
    return token.replace(',', '').replace(' ', '')


def amounts(text):
    """Yield the printed number, unit as printed, currency, base value and a short witness."""
    text = normalized(text)
    for pattern in (_PREFIX, _SUFFIX, _NAMED):
        for m in pattern.finditer(text):
            n = numeric(m['n'])
            scale = m['scale'] or ''
            if pattern is _PREFIX:
                if m['sign'] and n[0] in '+-':
                    continue
                n = m['sign'] + n
                currency = CURRENCY[m['code'].upper()]
                scale = ENGLISH.get(scale.lower(), '')
            elif pattern is _NAMED:
                currency = next(v for k, v in NAMES.items() if k.lower() == m['currency'].lower())
                scale = ENGLISH.get(scale.lower(), '')
            else:
                currency = '元' if m['currency'] == '人民币' else m['currency']
            yield n, scale + currency, currency, Decimal(n) * SCALES[scale], m[0].strip()


def flow_difference(story, material):
    """Flag a small non-additivity only if the balance itself is quoted in the evidence."""
    chart = story.get('chart')
    if not chart or chart['kind'] != 'table':
        return None
    pair = {}
    for row in chart['rows']:
        label = re.fullmatch(r'(流出|对外|流入)\s*((?:19|20)\d\d)年', row['label'])
        if not label:
            return None
        year = label[2]
        for printed, unit, currency, base, _ in amounts(material[row['ref'] - 1]['text']):
            number = Decimal(printed)
            if unit == chart['unit'] and number == Decimal(row['value']):
                precision = SCALES[unit.removesuffix(currency)] * Decimal(1).scaleb(number.as_tuple().exponent)
                pair.setdefault(year, {})[label[1] == '流入'] = base, precision, currency
                break
    for year, items in pair.items():
        if len(items) != 2:
            continue
        incoming, a, currency = items[True]
        outgoing, b, _ = items[False]
        for paragraph, refs in zip(story['paragraphs'], story['refs']):
            if not re.search(r'差额|逆差|顺差|净流[入出]', paragraph):
                continue
            cited = '\n'.join(material[n-1]['text'] for n in refs)
            for sentence in re.split(r'(?<=[.!?])\s+|[。！？]', cited):
                if not re.search(r'\bbalance\b|差额|逆差|顺差', sentence, re.I):
                    continue
                for _, _, cur, balance, token in amounts(sentence):
                    if cur != currency or not re.search(re.escape(token) + r'\s+in\s+' + year + r'\b', sentence, re.I):
                        continue
                    gap = abs(abs(balance) - abs(incoming - outgoing))
                    if 0 < gap <= max(a, b) and any(
                            c == cur and abs(value) == abs(balance) for _, _, c, value, _ in amounts(paragraph)):
                        return dict(year=year, source=token, currency=cur, gap=str(gap))
    return None


def amount_findings(story, material):
    """Check the conversions the writer made, separately from the chart's literal figures."""
    groups = story.get('refs') or []
    if len(groups) != len(story['paragraphs']) or not material:
        return []
    result = []
    citations = [sorted({idx for group in groups for idx in group}), *groups]
    for i, (text, refs) in enumerate(zip([story['title'], *story['paragraphs']], citations)):
        if not refs or any(type(j) is not int or not 1 <= j <= len(material) for j in refs):
            continue
        facts = [fact for j in refs for fact in amounts(material[j-1]['text'])]
        for _, unit, currency, value, printed in amounts(text):
            candidates = [fact for fact in facts if fact[2] == currency]
            if not candidates:
                # Don't invent an exchange rate. Catch a literal currency swap
                # only where the cited amount has one unambiguous currency.
                other = {fact[2] for fact in facts if fact[3] == value}
                if value and len(other) == 1:
                    result.append(dict(position=i, label='金额币种', level='block', excerpt=printed,
                                       note=f'引用段落里这个金额只见于{other.pop()}。核对币种，勿自行折算。'))
                continue
            if any(f[3] == value for f in candidates):
                continue
            # Chinese prose may round a value, or explicitly compute a difference.
            nearest = min(candidates, key=lambda f: abs(f[3] - value))
            rounded = bool(re.search(r'(?:约(?:为|合)?|接近|近|超过|逾|不到|不足|超过了|大约|多于)\s*$',
                                     text[:text.find(printed)][-5:]))
            close = abs(nearest[3] - value) <= abs(value) * Decimal('0.05')
            # A larger discrepancy must never lower the severity of the same conflict.
            competing = (i == 1 and any(
                f[2] == currency and f[3] == nearest[3] for f in amounts(story['title'])))
            if rounded and close:
                level = 'note'
            elif competing or i == 0 or not close:
                level = 'block'
            else:
                level = 'revise'
            divisor = SCALES[unit.removesuffix(currency)]
            conversions = '，'.join(dict.fromkeys(
                f"{fact[4]} = {format((fact[3] / divisor).normalize(), 'f')}{unit}"
                for fact in candidates[:8]))
            result.append(dict(position=i, label='金额换算', level=level, excerpt=printed,
                               note=f'按原文逐项换算为正文单位，{conversions}。'
                                    '按年份、对象、流向选择对应的金额，并与标题和图表核对。无依据的金额应删去。'))
    return result
