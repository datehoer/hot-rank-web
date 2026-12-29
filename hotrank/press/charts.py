"""Data graphics are optional. Reject a whole graphic if any row lacks support."""
from decimal import Decimal
import re
from .layout.typography import sanitize
from .quantities import MONEY, NUMBER, START, amounts, normalized, numeric

# Unscaled numbers only. The value and its unit must travel together in the
# original paragraph. Do not infer multipliers, missing units, totals or shares.
SUFFIX = {
    '%': r'%(?!\s*(?:p\b|포인트))|per\s*cent(?!age)\b',
    '个百分点': r'个百分点|個百分點|percentage points?\b|%p\b|%포인트',
    '美元': r'美元|美金|US dollars?\b|달러', '欧元': r'欧元|euros?\b',
    '万元': r'万元', '亿元': r'亿元', '元': r'元(?![美欧])|人民币',
    '万美元': r'万美元|만\s*달러', '亿美元': r'亿美元|억\s*달러',
    '亿韩元': r'亿韩元|억\s*원', '韩元': r'韩元|원', '万亿韩元': r'万亿韩元|조\s*원',
    '人': r'人(?!民币)|名|명|people\b|participants\b', '万人': r'万人|만\s*명',
    '家': r'家|곳|companies\b|firms\b', '台': r'台|대', '辆': r'辆|대',
    '次': r'次|회|times\b', '个': r'个|개', '项': r'项|件', '件': r'件|건|cases?\b', '例': r'例|cases?\b', '票': r'票|votes?\b|Stimmen\b',
    '天': r'天|日間|days?\b', '小时': r'小时|시간|hours?\b', '分钟': r'分钟|minutes?\b',
    '秒': r'秒|seconds?\b', '毫秒': r'毫秒|ms\b|milliseconds?\b',
    '公里': r'公里|千米|km\b|kilomet(?:er|re)s?\b', '吨': r'吨|tonnes?\b', '盎司': r'盎司|ounces?\b|oz\b',
    '百万桶/日': r'百万桶/日|(?:m|million)\s*[\u200b\u200c\u2060]*(?:bpd|barrels (?:per |a )day)\b',
    '千瓦时': r'千瓦时|kWh\b', '兆瓦': r'兆瓦|MW\b', '吉瓦': r'吉瓦|GW\b',
    '瓦': r'瓦(?!时)|watts?\b|W\b', 'GB': r'GB\b', 'TB': r'TB\b', '倍': r'倍|x\b',
    '分': r'分(?!钟)|points?\b', '英镑': r'英镑|pounds?\b',
}
INVALID = re.compile(r'[\x00-\x1f\ufffd\u1100-\u11ff\u3130-\u318f\uac00-\ud7af\ua960-\ua97f\ud7b0-\ud7ff\uffa0-\uffdc]|https?://|\*\*|[<>]')


def _case_match(value, unit, text, label):
    """A missing unit in '2021 (3 258)' may only inherit from a parallel case count."""
    if unit not in ('件', '例') or not re.fullmatch(r'(?:19|20)\d\d年', label):
        return None
    for sentence in re.split(r'(?<=[.!?])\s+|[。！？]', text):
        if not re.search(rf'{NUMBER}\s+cases?\b', sentence, re.I):
            continue
        if re.search(r'[%$£€]|(?:deaths?|people|patients?|employees?|hospitals?|tests?)\b', sentence, re.I):
            continue
        match = re.search(rf'\b{label[:-1]}\s*\(\s*({NUMBER})\s*\)', sentence)
        if match and Decimal(numeric(match[1])) == value:
            return match[0]
    return None


def _vote_match(value, unit, text, label):
    if unit != '票' or label not in ('赞成', '反对', '赞成票', '反对票'):
        return None
    for sentence in re.split(r'(?<=[.!?])\s+', text):
        match = re.search(r'\bmit (\d+) zu (\d+) Stimmen\b', sentence, re.I)
        if not match:
            continue
        yes, no = map(int, match.groups())
        if not (('scheiterte' in sentence and yes < no) or ('angenommen' in sentence and yes > no)):
            continue
        if value == (yes if label.startswith('赞成') else no):
            return match[0]
    return None


def witness(value, unit, paragraph, label=''):
    """Return the actual supporting token and match mode, never just a bare number."""
    text = normalized(paragraph)
    n = numeric(value)
    if n is None:
        return None
    target = Decimal(n)
    # A common unit after a paired vote is not evidence for the direction by itself.
    if unit == '票' and re.search(r'\d+\s+zu\s+\d+\s+Stimmen', text):
        if token := _vote_match(target, unit, text, label):
            return 'vote_pair', token
        return None
    if unit.endswith(tuple(MONEY)):
        for printed, printed_unit, _, _, token in amounts(text):
            if printed_unit == unit and Decimal(printed) == target:
                return 'currency', token
    if unit in SUFFIX:
        # Don't accept the last group of a formatted number, or a scale as a bare unit.
        for m in re.finditer(START + rf'(?P<n>{NUMBER})\s*(?:{SUFFIX[unit]})', text, re.I):
            if re.search(r'\d[ ,]\Z', text[:m.start()]) and len(m['n']) == 3:
                continue
            if Decimal(numeric(m['n'])) == target:
                return 'literal', m[0]
    if token := _case_match(target, unit, text, label):
        return 'parallel_cases', token
    return None


def supported(value, unit, paragraph):
    return witness(value, unit, paragraph) is not None


def _clean(s, length, optional=False):
    return (isinstance(s, str) and (optional or bool(s.strip())) and len(s) <= length
            and not INVALID.search(s))


def years(rows):
    if not all(re.fullmatch(r'(?:19|20)\d\d年', r['label']) for r in rows):
        return []
    return [int(r['label'][:-1]) for r in rows]


def _wrong_year(label, token, text):
    """Veto an explicit year/value reversal, without guessing dates from article metadata."""
    year = re.search(r'((?:19|20)\d\d)年$', label)
    if not year:
        return False
    literal = re.escape(token)
    found = set()
    for pattern in (rf'{START}{literal}\s+in\s+((?:19|20)\d\d)\b',
                    rf'\b((?:19|20)\d\d)\s*(?:[(,]|年)\s*{literal}'):
        found.update(re.findall(pattern, normalized(text), re.I))
    return bool(found and year[1] not in found)


def period_conflict(title, note):
    return (re.search(r'(?:19|20)\d{2}年|本季度|上半年|下半年|前[一二三四五六七八九十\d]+个月', title)
            and re.search(r'(?:未(?:注明|说明|披露|给出|标明|提供)|不详|不明).{0,8}(?:期间|时期|年份|时段|时间|统计期)'
                          r'|(?:统计期|期间|年份|时段|时间).{0,4}(?:不详|不明|未披露|未知)', note))


def inspect(chart, evidence, sources):
    """Inspect every row even after one failure. Retain the complete audit outside the PDF."""
    audit = dict(status='none', rows=[])

    def stop(reason):
        audit['status'] = reason
        return None, audit

    if not chart or isinstance(chart, dict) and chart.get('kind') == 'none':
        return stop('none')
    if not isinstance(chart, dict) or chart.get('kind') not in ('bar', 'table', 'line'):
        return stop('invalid')
    rows = chart.get('rows')
    if not isinstance(rows, list) or not 2 <= len(rows) <= 5:
        return stop('size')
    title, unit, note = chart.get('title'), chart.get('unit'), chart.get('note', '')
    if not _clean(title, 32) or not _clean(unit, 8) or not _clean(note, 55, True):
        return stop('caption')
    unit = sanitize(unit).replace('％', '%')
    clean_title = sanitize(title)
    if not clean_title or not unit:
        return stop('caption')
    result = dict(title=clean_title, unit=unit, note=sanitize(note), kind=chart['kind'], rows=[])
    labels = set()
    for index, row in enumerate(rows, 1):
        check = dict(index=index, status='row')
        audit['rows'].append(check)
        if not isinstance(row, dict):
            continue
        label, ref = row.get('label'), row.get('ref')
        value = numeric(row.get('value'))
        if not _clean(label, 16) or not value or len(value) > 12:
            continue
        label = sanitize(label)
        if not label or label in labels:
            continue
        labels.add(label)
        check.update(label=label, ref=ref, value=value, unit=unit)
        if type(ref) is not int or not 1 <= ref <= len(evidence) or evidence[ref - 1]['source'] not in sources:
            check['status'] = 'reference'
            continue
        text = evidence[ref - 1]['text']
        match = witness(value, unit, text, label)
        if not match:
            check['status'] = 'unit_or_value'
            continue
        check.update(status='ok', mode=match[0], token=match[1])
        if _wrong_year(label, match[1], text):
            check['status'] = 'year_conflict'
            continue
        result['rows'].append(dict(label=label, value=value, ref=ref))
    if failure := next((row['status'] for row in audit['rows'] if row['status'] != 'ok'), None):
        return stop(failure)
    if re.search(r'口径(?:不一|不同|各异)|不可(?:直接)?比较|不宜(?:直接)?(?:横向)?(?:比较|对比)', note):
        return stop('not_comparable')
    if period_conflict(title, note):
        return stop('period_conflict')
    periods = years(result['rows'])
    if len(periods) >= 3 and all(b == a + 1 for a, b in zip(periods, periods[1:])):
        if result['kind'] == 'bar':
            result['kind'] = 'line'
    elif result['kind'] == 'line':
        return stop('irregular_periods')
    audit['status'] = result['kind']
    return result, audit


def verify(chart, evidence, sources):
    checked, audit = inspect(chart, evidence, sources)
    return checked, audit['status']


# These are leads for the author. A repeated unit alone cannot establish comparability.
_HINT_UNITS = ('个百分点', '%', '例', '件', '人', '家', '台', '吨', '盎司', '百万桶/日', '兆瓦', '吉瓦', '小时', '毫秒', '票')
_HINT_PATTERNS = [(unit, re.compile(START + rf'(?P<n>{NUMBER})\s*(?:{SUFFIX[unit]})', re.I))
                  for unit in _HINT_UNITS]


def hints(material):
    """Locate small same-source, same-unit groups in exactly what the writer receives."""
    groups = {}
    for line in material:
        text = normalized(line['text'])
        found = [(number, unit, token) for number, unit, _, _, token in amounts(text)]
        for unit, pattern in _HINT_PATTERNS:
            for m in pattern.finditer(text):
                if unit == '件' and 'case' in m[0].lower():
                    continue
                if re.search(r'\d[ ,]$', text[:m.start()]) and len(m['n']) == 3:
                    continue
                found.append((numeric(m['n']), unit, m[0]))
        for number, unit, token in found:
            if not number or len(number) > 12:
                continue
            values = groups.setdefault((line['source'], unit), {})
            values.setdefault(Decimal(number), dict(value=number, ref=line['id'], raw=token))
    result = [dict(source=source, unit=unit, examples=list(values.values())[:5])
              for (source, unit), values in groups.items() if len(values) >= 2]
    result.sort(key=lambda group: (-int(len({row['ref'] for row in group['examples']}) == 1),
                                   -len(group['examples'])))
    return result[:4]
