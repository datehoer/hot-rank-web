"""Offline nominations for the chief editor. Search never attaches evidence.

Outside articles still need a history check. All matches need editorial review,
and a second report from the same publisher can supply context only.
"""
from collections import Counter, defaultdict
from itertools import chain
import re
from unicodedata import normalize

from . import copydesk, editorial, packets as grouping, research


# Preserve accented words, model numbers and compact ratios across languages.
_TOKEN = re.compile(r'[a-zÀ-ÿ][a-zÀ-ÿ0-9]{2,}(?:[-.][a-zÀ-ÿ0-9]+)*|\d+[x×]\d+|[\u3400-\u9fff]{3,}', re.I)
_FIGURE = re.compile(r'\b\d+(?:[.,]\d+)*\s*%|\b\d{1,3}(?:[.,]\d{3})+\b')
_SKIP = {'lead', 'abstract', 'retracted', 'preprint', 'accepted_manuscript'}


def _signals(card):
    # A name or document number may first occur several paragraphs below the lede.
    terms, names = set(), set()
    for index, part in enumerate((card['hot_label'][:200], card['content'][:3000])):
        for token in _TOKEN.findall(normalize('NFKC', part)):
            word = token.casefold()
            if word in research._COMMON or word in research._GENERIC:
                continue
            if ord(word[0]) >= 0x3400:
                terms.update(research._terms(word))
            else:
                terms.add(word)
                if (token[0].isupper() or any(c.isdigit() for c in token)) and not editorial._PLACE.fullmatch(token):
                    names.add(word)
        if index == 0:
            heading = terms.copy()
    return terms, heading, names


def _score(left, right, counts, document):
    words, title, names = left
    other, headline, entities = right
    shared = {w for w in words & other if counts[w] <= 20}
    named = {w for w in names & entities & shared if counts[w] <= 10}
    both = shared & title & headline
    # Names buried in body text can link articles with different headlines.
    # A primary document can be identified by a single distinctive headline name.
    if not (len(both) >= 2 and len(named) >= 2 and len(shared) >= 6
            or named & title and len(named) >= 3 and len(shared) >= 8
            or named & both and len(named) >= 2 and len(shared) >= 4
            or len(both) >= 2 and named & both and len(shared) >= 3
            or document and any(len(w) >= 5 and counts[w] <= 5 for w in named & both)):
        return 0
    return min(len(shared), 12) + 2 * min(len(named), 5) + 4 * len(both) + 3 * document


def _context(lead, other):
    """Conservative exception for a separately reported set of figures."""
    if (lead['source'] != other['source'] or lead.get('original_publisher') or other.get('original_publisher')
            or any(grouping._origin(c) != grouping._words(c['source']) for c in (lead, other))):
        return False
    if editorial.wire_headline(lead['hot_label']) == editorial.wire_headline(other['hot_label']):
        return False

    def figures(c):
        return set(_FIGURE.findall(c['content'][:4500]))
    if len(figures(other) - figures(lead)) < 2:
        return False

    # Same-source wire updates can have an extra paragraph of figures while
    # repeating most of the original. Reject even partial reprints here.
    def shingles(c):
        text = grouping._words(c['content'][:18000])
        return {text[i:i+18] for i in range(len(text)-17)}
    a, b = shingles(lead), shingles(other)
    return bool(a and b and len(a & b) < .2 * min(len(a), len(b)))


def _pool(rows, cards, bundles, cutoff, previous, allowed):
    assigned = list(chain.from_iterable(bundles))
    occupied = {c['id'] for c in assigned}
    available = set(allowed) - occupied
    blocked = [c for c in cards if c['id'] not in available] + assigned
    seen = {key for ref in chain(previous, blocked) for key in editorial.event_keys(ref)}
    bodies = {grouping._words(c['content']) for c in blocked}
    # Reuse the edition's outside IDs, including gaps from later exclusions.
    window = research._window([editorial.resolve_publication(r) for r in rows], cards, cutoff, previous)
    unused = (editorial.make_card(editorial.resolve_publication(c), cutoff)
              for c in cards if c['id'] in available)
    for c in chain(unused, window):
        if (not c or c['id'] in occupied or c.get('development') or c.get('companion_role')
                or c.get('content_status') in _SKIP or editorial.unsuitable(c)
                or not copydesk._public_url(c['hot_url']) or editorial.event_keys(c) & seen
                or c['age_bucket'] == 'unknown' and not c['fetched_local']
                or {'publication_after_fetch', 'brasil_unverified'} & set(c['time_flags'])):
            continue
        kind = c.get('article_kind', 'article')
        if kind != 'article' and not (kind == 'dataset' and any(copydesk._tables(c))):
            continue
        body = grouping._words(c['content'])
        if body in bodies:
            continue
        bodies.add(body)
        seen.update(editorial.event_keys(c))
        yield c


def search(rows, cards, packets, cutoff, previous, *, allowed_ids, cap=12):
    """Return (lead, candidate) pairs, with at most one per publisher per lead."""
    if cap <= 0 or not packets:
        return []
    pool = list(_pool(rows, cards, packets, cutoff, previous, allowed_ids))
    signals = {c['id']: _signals(c) for c in chain((b[0] for b in packets), pool)}
    counts = Counter(w for words, _, _ in signals.values() for w in words)
    options = []
    for order, bundle in enumerate(packets):
        lead = bundle[0]
        if (len(bundle) >= 4 or lead.get('article_kind', 'article') != 'article'
                or lead.get('content_status') in _SKIP or editorial.unsuitable(lead)):
            continue
        for other in pool:
            if lead.get('development') and other['age_bucket'] not in ('under_12h', '12_to_24h'):
                continue
            if other.get('article_kind') == 'dataset':
                score = research._dataset_score(lead, other)
            else:
                score = _score(signals[lead['id']], signals[other['id']], counts,
                               other['source'] in research._DOCUMENTS)
            if not score or any(grouping._overlap(c, other) for c in bundle[1:]):
                continue
            overlap = grouping._overlap(lead, other)
            if overlap:
                _, title, names = signals[lead['id']]
                _, headline, entities = signals[other['id']]
                if (overlap != 'same_origin' or not title & headline & names & entities
                        or not _context(lead, other)):
                    continue
                other = dict(other, same_publisher=True)
            options.append((-score, order, other['id'], other))
    # Several publishers may have run an uncredited copy of the same report.
    # Compare shortlisted articles with one another as well as with the lead.
    distinct = defaultdict(list)
    for option in sorted(options):
        _, order, _, other = option
        if not any(grouping._overlap(o[-1], other) for o in distinct[order]):
            distinct[order].append(option)
    return research._choose(chain.from_iterable(distinct.values()), packets, cap)
