"""Find possible primary documents *after* the desk has chosen its stories.

Matches only nominate pairs for independent review. They cannot promote an
unranked item to the front page, or to any other primary or reserve slot.
"""
from collections import Counter
from datetime import date
from itertools import chain
import re
from unicodedata import normalize

from . import editorial, packets

_DOCUMENTS = frozenset('openai anthropic anthropic_research anthropic_engineering deepmind '
                       'google_research deepseek_updates qwen mistral tsmc_ir bls bea meti rbi '
                       'federalreserve stats_cn ons destatis abs_au eurostat worldbank mas uk_cma '
                       'uk_nao esa nvidia_news nature_research'.split())
_COMMON = frozenset('the and they for had was all are one can has our but with new his her how what '
                    'ahead year-old companies them staff announcing building brings response found '
                    'dead scheme finance strike october september november december january february '
                    'march april june july august monday tuesday wednesday thursday friday saturday sunday '
                    'this that from with without more first news about says into back over after before '
                    'their which could still than also against other have were would been they there will '
                    'trump china apple google microsoft openai meta nvidia amazon united states korea '
                    'samsung digital industry market global company government people billion million '
                    'technology artificial intelligence generative model models research report reports '
                    'announces launch launches announced released release available today announces '
                    'introducing introduces platform service users tools world year week international'.split())
_WORD = re.compile(r'[A-Za-z][A-Za-z0-9]{2,}(?:[-.][A-Za-z0-9]+)*|[\u3400-\u9fff]{3,}')
_DATA = {
    'bls_data': r'\b(?:BLS|CPI-U|nonfarm payrolls)\b|美国劳工统计局|美国非农',
    'bcb': r'\b(?:Selic|Copom)\b|巴西央行',
    'mlperf': r'\bMLPerf\b', 'metr': r'\bMETR\b',
}


def _terms(text):
    for m in _WORD.finditer(normalize('NFKC', text)):
        word = m.group().casefold()
        if word in _COMMON:
            continue
        if ord(word[0]) >= 0x3400:
            yield from (word[i:i+3] for i in range(len(word)-2))
        else:
            yield word


def _text(card):
    return card['hot_label'][:200] + ' ' + card['excerpt']


def _background(row, cutoff):
    # Disclosure indexes alone (e.g. HKEX) do not establish the contents of a filing.
    if (row.get('source') not in _DATA or not row.get('tables') or not row.get('content')
            or not row.get('hot_label') or not editorial.event_key(row)[0]):
        return None
    stamp = editorial.timing(row, cutoff)
    if stamp['age_bucket'] == 'future' or 'fetched_after_cutoff' in stamp['time_flags']:
        return None
    if stamp['age_bucket'] == 'unknown' and not stamp['fetched_local']:
        return None
    if stamp['age_bucket'] == 'date_only' and date.fromisoformat(row['article_date']) > cutoff.date():
        return None
    return dict(row, excerpt=row['content'][:250], reason='仅供同口径数据核对', **stamp)


def _dataset_score(lead, other):
    return 6 if re.search(_DATA[other['source']], _text(lead), re.I) else 0


def _match(lead, other, lead_terms, other_terms, counts):
    if other.get('article_kind') == 'dataset':
        return _dataset_score(lead, other)
    shared = {w for w in lead_terms & other_terms if counts[w] <= 15}
    lead_title = set(_terms(lead['hot_label'][:200]))
    other_title = set(_terms(other['hot_label'][:200]))
    anchored = shared & (lead_title | other_title)
    if not anchored:
        return 0
    # One unusual proper name (Skydive, Lyria) can survive translation when
    # almost no other words do. Common publishers or standalone dates cannot.
    single = any(counts[w] <= 6 and len(w) >= 5 and
                 (any(c.isdigit() for c in w) or
                  any(m.group()[0].isupper() and m.group().casefold() == w
                      for m in _WORD.finditer(_text(lead) + ' ' + _text(other)))) for w in anchored)
    if len(shared) < 2 and not single:
        return 0
    return len(shared) + len(anchored) + 2 * len(lead_title & other_title & shared)


def _window(rows, cards, cutoff, previous):
    """Reserve the entire candidate ID and URL space, including rejected and retired cards."""
    seen = {editorial.event_key(u) for u in previous}
    for card in cards:
        seen.update(editorial.event_keys(card))
    pool = []
    for row in rows:
        kind = row.get('article_kind', 'article')
        if kind not in ('article', 'dataset') or editorial.event_keys(row) & seen:
            continue
        card = _background(row, cutoff) if kind == 'dataset' else editorial.make_card(row, cutoff)
        if not card or editorial.unsuitable(card) or card.get('content_status') in ('lead', 'abstract', 'retracted'):
            continue
        seen.update(editorial.event_keys(card))
        pool.append(card)
    first = max((r['id'] for r in cards), default=0) + 1
    for index, card in enumerate(pool, first):
        card['id'] = index
    return pool


def propose(rows, cards, bundles, cutoff, previous, *, cap=25):
    """Return bounded candidate pairs with stable IDs outside the selected ID space."""
    pool = _window(rows, cards, cutoff, previous)
    terms = {c['id']: set(_terms(_text(c))) for c in cards + pool}
    counts = Counter(w for words in terms.values() for w in words)
    options = []
    for order, bundle in enumerate(bundles):
        lead = bundle[0]
        if (len(bundle) >= 4 or lead.get('article_kind') == 'abstract' or lead.get('development')
                or lead.get('content_status') in ('preprint', 'accepted_manuscript')):
            continue
        for other in pool:
            score = _match(lead, other, terms[lead['id']], terms[other['id']], counts)
            if not score or any(packets._overlap(row, other) for row in bundle):
                continue
            priority = score + 3 * (other['source'] in _DOCUMENTS)
            options.append((-priority, order, other['id'], other))
    return _choose(options, bundles, cap)


def _choose(options, bundles, cap):
    chosen, owners, per_lead = [], set(), Counter()
    for negative, order, i, other in sorted(options):
        lead = bundles[order][0]
        if i in owners or per_lead[order] >= min(3, 5 - len(bundles[order])):
            continue
        owners.add(i)
        per_lead[order] += 1
        chosen.append((lead, other))
        if len(chosen) >= cap:
            break
    return chosen


_GENERIC = frozenset('bank banks branch branches banking central reserve chairman ministry authority '
                     'minister president commerce senate national business summit final declaration '
                     'agency committee congress mobile competition local capital public coverage '
                     'economic regulator regulatory financial federal court chief managing director '
                     'group general official statement decision grid energy security digital next '
                     'review details according highlights accurate following through api app pro'.split())
_RESPONSE = re.compile(r'\b(?:responds?|denies|rejects?|refuses?|opposes?|disputes?|criticizes?|'
                       r'recusa|rejeita|nega|critica|não (?:assina|reconhece|aceita)|'
                       r'rechaza|niega|lehnt ab)\b|回应|反对|否认|拒绝', re.I)


def _signals(card):
    """Find possible names in the heading and opening, including model numbers across languages."""
    title = card['hot_label'][:200]
    text = normalize('NFKC', title + ' ' + card['content'][:900])
    words = set(_terms(text)) - _GENERIC
    names = {w.casefold() for w in _WORD.findall(text)
             if w[0].isupper() or (w.isascii() and any(c.isdigit() for c in w))}
    # A country alone cannot tie a local incident to an unrelated policy story.
    names = {w for w in names & words if not editorial._PLACE.fullmatch(w)}
    return words, set(_terms(title)) & words, names


def _score(left, right, counts, direct):
    words, title, names = left
    other_words, other_title, other_names = right
    shared = {w for w in words & other_words if counts[w] <= 20}
    named = {w for w in shared & names & other_names if counts[w] <= 9}
    # A summit acronym alone may refer to any decision at the meeting. Require
    # another name, e.g. the document/place being discussed, in both openings.
    codes = {w for w in title & other_title & names & other_names if re.fullmatch('[a-z]+[0-9]+', w)}
    same_code = bool(codes and named - codes)
    model = any(len(w) >= 6 and re.search(r'\d', w) and not re.fullmatch('[a-z]+20[0-9]{2}', w)
                for w in named)
    headlines = named & title & other_title
    rare = any(counts[w] <= 4 and len(w) >= 5 for w in headlines - codes)
    # Two reports can mention the same official while describing different
    # negotiations. Require support from both headings, unless an original
    # document or response identifies the subject only in its opening.
    subjects = bool(named & title), bool(named & other_title)
    linked = len(named) >= 2 and len(shared) >= 4 and (all(subjects) or direct and any(subjects))
    if not (same_code or model or rare or linked):
        return 0
    return 5 * model + 5 * same_code + min(6, len(shared)) + 2 * min(4, len(named)) + 3 * len(headlines)


def propose_v3(rows, cards, bundles, cutoff, previous, *, allowed_ids, cap=25):
    """Revisit cleared, unused cards and outside sources without changing the first shortlist.

    allowed_ids is the first-round history allowlist, minus retired/assigned cards.
    Only confirmed follow-ups reach bundles with a development field. New outside
    article IDs still require a separate history check before combine().
    """
    if cap <= 0:
        return []
    occupied = {c['id'] for bundle in bundles for c in bundle}
    available = set(allowed_ids) - occupied
    blocked = {key for ref in previous for key in editorial.event_keys(ref)}
    for card in cards:
        if card['id'] not in available:
            blocked.update(editorial.event_keys(card))
    pool = []
    for card in cards:
        if (card['id'] not in available or card.get('article_kind', 'article') != 'article'
                or card.get('development') or card.get('companion_role')
                or card.get('content_status') in ('lead', 'abstract', 'retracted')
                or editorial.event_keys(card) & blocked or editorial.unsuitable(card)):
            continue
        if checked := editorial.make_card(card, cutoff):
            pool.append(checked)
            blocked.update(editorial.event_keys(checked))
    pool.extend(card for card in _window(rows, cards, cutoff, previous)
                if not editorial.event_keys(card) & blocked)
    signals = {card['id']: _signals(card) for card in chain((b[0] for b in bundles), pool)}
    counts = Counter(w for words, _, _ in signals.values() for w in words)
    bonuses = {c['id']: 3 * (c['source'] in _DOCUMENTS) + 2 * bool(_RESPONSE.search(c['hot_label'][:200]))
               for c in pool}
    options = []
    for order, bundle in enumerate(bundles):
        lead = bundle[0]
        if (len(bundle) >= 4 or lead.get('article_kind', 'article') != 'article'
                or lead.get('content_status') in ('preprint', 'accepted_manuscript')):
            continue
        for other in pool:
            if lead.get('development') and other.get('age_bucket') not in ('under_12h', '12_to_24h'):
                continue
            bonus = bonuses[other['id']]
            if other.get('article_kind') == 'dataset':
                score = _dataset_score(lead, other)
            else:
                score = _score(signals[lead['id']], signals[other['id']], counts, direct=bool(bonus))
            if not score or any(packets._overlap(row, other) for row in bundle):
                continue
            priority = score + bonus
            options.append((-priority, order, other['id'], other))
    return _choose(options, bundles, cap)


def combine(bundles, pairs, review, *, pool_ids=None):
    """Local nominations need a real extra fact, independently checked against the text."""
    candidates = {c['id']: c for pair in pairs for c in pair}
    decisions = []
    for lead, other in pairs:
        if pool_ids is None:
            shared = sorted(set(_terms(_text(lead))) & set(_terms(_text(other))))
        else:
            shared = sorted(_signals(lead)[2] & _signals(other)[2])
        origin = 'candidate' if pool_ids is not None and other['id'] in pool_ids else 'window'
        decisions.append(dict(lead=lead['id'], other=other['id'], origin=origin,
                              terms=shared[:10], status=packets._overlap(lead, other) or 'review'))
    _, attachments, decisions = packets.resolve(list(candidates.values()), decisions, review)
    lookup = {b[0]['id']: b for b in bundles}
    checks = {d['other']: d for d in decisions}
    saved = []
    for lead, others in attachments.items():
        bundle = lookup[lead]
        for card in others:
            if len(bundle) >= 4:
                checks[card['id']]['status'] = 'capacity'
            elif any(packets._overlap(existing, card) for existing in bundle):
                checks[card['id']]['status'] = 'same_origin'
            else:
                bundle.append(card)
                saved.append(card)
    return saved, decisions
