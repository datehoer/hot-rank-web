"""Offline source audit. Read saved issues and never fetch, rank with AI or send."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import json
from pathlib import Path
from statistics import median

from . import copydesk, editorial
from .records import read


def materials(run):
    """Keep the original shortlist separate from supporting evidence."""
    def index(filename):
        values = read(run / filename)
        if not isinstance(values, list):
            raise ValueError(f'expected an array in {filename}')
        lookup = {}
        for card in values:
            key = card.get('id') if isinstance(card, dict) else None
            if type(key) is not int or key < 1 or key in lookup:
                raise ValueError(f'invalid or duplicate material ID in {filename}')
            lookup[key] = card
        return lookup

    candidates = index('candidates.json')
    supplements = index('supplements.json') if (run / 'supplements.json').is_file() else {}
    if candidates.keys() & supplements.keys():
        raise ValueError('conflicting candidate and supplement IDs')
    return candidates, supplements


def packets(articles, candidates, supplements, *, allow_missing=False):
    """Only a shortlisted article can lead. Preserve packet order for evidence IDs."""
    all_cards = candidates | supplements
    lead_ids = {str(i) for i in candidates}
    seen = set()
    for article in articles:
        lead = article.get('id')
        if not isinstance(lead, str) or lead not in lead_ids or lead in seen:
            raise ValueError('unknown or duplicate article ID')
        seen.add(lead)
        if allow_missing and 'packet' not in article:
            # Some early coverage exports only recorded URLs.
            yield article, candidates.values()
            continue
        ids = article.get('packet')
        if (not isinstance(ids, list) or not ids or str(ids[0]) != lead
                or any(type(i) is not int or i not in all_cards for i in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError('unknown, duplicate or conflicting packet ID')
        yield article, [all_cards[i] for i in ids]


def _addresses(reference, classic):
    """A manuscript and its journal record are two links for one cited source."""
    if classic:
        return {editorial.event_key(reference)}
    # Matching a published manuscript requires its exact version. Editorial
    # event deduplication deliberately collapses distinct arXiv version URLs.
    return {(reference[key], str(reference.get('event_key') or ''))
            for key in ('url', 'fulltext_url', 'journal_url') if reference.get(key)}


def _cited_sources(article, packet, classic):
    origins = [(row['source'], _addresses(copydesk.source(row, classic=classic), classic)) for row in packet]
    cited = set()
    for ref in article['sources']:
        keys = _addresses(ref, classic)
        matches = {source for source, addresses in origins if keys and keys <= addresses}
        if len(matches) != 1:
            raise ValueError('unknown or ambiguous source in published packet')
        cited.update(matches)
    return cited


def _owner(key, names):
    # Feed keys suffix the source ID with the channel. IDs may themselves contain "_".
    return max((name for name in names if key == name or key.startswith(name + '_')),
               default=key, key=len)


def report(path):
    folder = Path(path)
    run = folder / 'run'
    with (folder / 'sources.jsonl').open(encoding='utf8') as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
    snapshot = read(run / 'snapshot.json')
    collection = read(folder / 'sources.report.json')
    if datetime.fromisoformat(snapshot['cutoff']) != datetime.fromisoformat(collection['cutoff']):
        raise ValueError('source and publication cutoffs differ')
    classic = not snapshot.get('newsroom')
    candidates, supplements = materials(run)
    cards = candidates.values()
    selection = read(run / 'selection.json')
    articles = read(run / 'issue.json')['articles']
    if (run / 'previous_urls.json').is_file():
        urls = read(run / 'previous_urls.json')
    elif (folder / 'history.json').is_file():
        historical = read(folder / 'history.json')
        urls = historical['previous'] if isinstance(historical, dict) else historical
    elif snapshot.get('history'):
        raise ValueError('archive has no previous URL list')
    else:
        urls = []
    previous = {key for ref in urls for key in editorial.event_keys(ref)}
    current = editorial.prepare(rows, cutoff=datetime.fromisoformat(snapshot['cutoff']),
                                previous=urls, limit=len(cards))
    publishers = {r['source'] for r in rows + list(cards) + list(supplements.values())}
    names = set(copydesk.PUBLISHERS) | publishers
    by_source = defaultdict(Counter)
    for key, counts in collection['sources'].items():
        source = _owner(key, names)
        # New reports also carry run state, origin and an array of per-URL failures.
        totals = Counter({k: v for k, v in counts.items() if type(v) is int})
        errors = Counter(e.get('stage') for e in counts.get('errors', []) if isinstance(e, dict))
        for stage, stages in [('index', ('index', 'index_parse', 'release')), ('detail', ('detail',))]:
            legacy = sum(v for k, v in totals.items() if k.startswith(stage + '_'))
            totals[stage] = max(legacy, sum(errors[k] for k in stages))
        by_source[source].update(totals)
    selected = {str(c['id']): c['source'] for c in cards}
    recommendations = Counter(selected[str(i)] for i in set(selection.get('recommended', [])))
    primary, citations = Counter(), Counter()
    for article, packet in packets(articles, candidates, supplements, allow_missing=classic):
        primary[selected[article['id']]] += 1
        citations.update(_cited_sources(article, packet, classic))
    results = []
    for key in sorted(set(by_source) | publishers):
        stats = by_source[key]
        sample = [r for r in rows if r['source'] == key]
        prior = sum(not previous.isdisjoint(editorial.event_keys(r)) for r in sample)
        results.append({
            '来源': key, '名称': copydesk.PUBLISHERS.get(key, key),
            '索引错误': stats['index'],
            '尝试读取': stats['attempted'],
            '详情错误': stats['detail'],
            '缺标题或正文': stats['missing_text_or_title'] + stats['missing_text'] + stats['missing_title'],
            '访问受限': stats['restricted'] + stats['unconfirmed_access'],
            '仅线索': stats['lead'], '数据集': stats['dataset'],
            '无日期': stats['undated'] + stats['missing_date'], '超时': stats['source_timeout'] + stats['timeout'],
            '早于窗口': stats['old'] + stats['feed_old'],
            '快照有效材料': len(sample),
            '其中仅摘要': sum(r.get('article_kind') == 'abstract' for r in sample),
            '仅有日期': sum(not (r.get('article_published_at') or r.get('feed_published_at')) for r in sample),
            '正文字符中位数': median([len(r.get('content') or '') for r in sample]) if sample else '',
            '往期同链接': prior, '排除往期同链接后': len(sample) - prior,
            '原候选': sum(c['source'] == key for c in cards),
            '补充材料': sum(c['source'] == key for c in supplements.values()),
            '原推荐': recommendations[key], '原刊主稿': primary[key], '原刊实际引用篇数': citations[key],
            '现规则同规模候选': sum(c['source'] == key for c in current)})
    return results


def export(rows, target):
    target = Path(target)
    if target.suffix.lower() != '.csv':
        raise ValueError('output must be a new .csv file')
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('x', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: "'" + v if isinstance(v, str) and v.lstrip().startswith(('=', '+', '-', '@'))
                             else v for k, v in row.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--issue', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    export(report(args.issue), args.output)


if __name__ == '__main__':
    main()
