"""Recheck a published edition in a separate folder, without selecting articles again."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import shutil

from . import copydesk, coverage, editorial, gateway, layout, pipeline
from .layout.typography import sanitize
from .records import read, write, fingerprint


def _key(title, text, refs):
    # The print copy normalizes nonbreaking hyphens and trims edge whitespace.
    # Apply exactly those changes when matching the original model response.
    def plain(value):
        return sanitize(value) if isinstance(value, str) else value
    return fingerprint([plain(title), [plain(p) for p in text], refs])


def original_charts(folder):
    """Old issues only retained rejected proposals in the request cache. Never join by title alone."""
    matches = defaultdict(dict)
    for path in sorted((folder / 'responses').glob('*.json')):
        answer = read(path).get('data')
        if not isinstance(answer, dict) or 'paragraphs' not in answer or 'chart' not in answer:
            continue
        pieces = answer['paragraphs']
        if not isinstance(pieces, list) or not all(isinstance(p, dict) for p in pieces):
            continue
        key = _key(answer.get('title'), [p.get('text') for p in pieces], [p.get('refs') for p in pieces])
        matches[key][fingerprint(answer['chart'])] = answer['chart']
    return matches


def examine(source, output, *, client=None, writer='gpt-6.2-sol', brief='gpt-6-luna', workers=3):
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output or source.is_relative_to(output) or output.is_relative_to(source):
        raise ValueError('use an independent folder for the audit')
    if not 1 <= workers <= 6:
        raise ValueError('invalid worker count')
    issue = read(source / 'issue.json')
    archive = read(source / 'snapshot.json')
    cutoff = datetime.fromisoformat(archive['cutoff'])
    classic = not archive.get('newsroom')
    cards, supplements = coverage.materials(source)
    original = original_charts(source)
    tasks = []
    for i, (article, packet) in enumerate(coverage.packets(issue['articles'], cards, supplements)):
        rows = [dict(card) for card in packet]
        rows[0]['category'], rows[0]['section'] = editorial.classify(rows[0])
        if archive.get('newsroom') == 3:
            rows[0].update(_desk_v3=True, section=article['section'])
            if article['section'] == '最后一页' and i == len(issue['articles']) - 1:
                rows[0]['_closing'] = True
        raw = dict(title=article['title'], paragraphs=[dict(text=t, refs=ids) for t, ids in zip(
            article['paragraphs'], article['refs'], strict=True)])
        matches = original.get(_key(article['title'], article['paragraphs'], article['refs']), {})
        if 'chart' in article:
            raw['chart'] = article['chart']
        elif len(matches) == 1:
            raw['chart'] = next(iter(matches.values()))
        elif article.get('chart_check', 'none') != 'none':
            raise ValueError(f"missing or ambiguous archived proposal for {article['id']}")
        check = copydesk.checked_story(rows, raw, classic=classic)
        check.update({k: article[k] for k in ('packet', 'image', 'deck', 'region', 'country') if k in article})
        if check['id'] != article['id'] or check['sources'] != article['sources']:
            raise ValueError('archive source or ID mismatch')
        tasks.append((i, rows, check, raw.get('chart')))
    snapshot = dict(source=fingerprint(issue), materials=fingerprint(cards), cutoff=cutoff.isoformat(),
                    proposals=fingerprint([t[-1] for t in tasks]))
    if not classic:
        snapshot['newsroom'] = archive['newsroom']
    if supplements:
        snapshot['supplements'] = fingerprint(supplements)
    if (output / 'snapshot.json').exists() and read(output / 'snapshot.json') != snapshot:
        raise ValueError('audit inputs changed')
    if (output / 'issue.json').exists() and not (output / 'snapshot.json').exists():
        raise ValueError('audit destination already contains an issue')
    write(output / 'snapshot.json', snapshot)

    def recheck(task):
        i, rows, check, proposal = task
        before = issue['articles'][i]
        previous = issue['articles'][i-1:i] if i else []
        initial = check['chart_audit']
        if client:
            result, response, proof = pipeline._proof(output, rows, check, cutoff=cutoff, previous=previous,
                feature=i == 0, writer=writer, brief=brief, client=client, fixed=False, classic=classic)
        else:
            flags = copydesk.findings(check, copydesk.evidence(rows, classic=classic), cutoff.date(), previous,
                                      desk_v3=bool(rows[0].get('_desk_v3')))
            proof = dict(initial=flags, final=flags, action='inspect')
            result, response = check, None
        entry = dict(id=before['id'], packet=before['packet'], title=before['title'], old_section=before['section'],
                     section=rows[0]['section'], category=rows[0]['category'],
                     old_chart=before.get('chart_check', 'none'), proposal=proposal,
                     initial_chart=initial, proof=proof)
        if result:
            entry['final_chart'] = copydesk.finish_chart(result, rows, classic=classic)
            entry['final_title'] = result['title']
            entry['changed'] = [n for n, (a, b) in enumerate(zip(before['paragraphs'], result['paragraphs']), 1)
                                if a != b]
            entry['paragraph_delta'] = len(result['paragraphs']) - len(before['paragraphs'])
        return result, entry, response

    with ThreadPoolExecutor(max_workers=workers) as pool:
        replies = list(pool.map(recheck, tasks))
    entries = [entry for _, entry, _ in replies]
    write(output / 'audit.json', entries)
    report = dict(articles=len(entries), candidates=len(cards), supplements=len(supplements),
                  sections_changed=sum(e['old_section'] != e['section'] for e in entries),
                  topics=dict(Counter(e['category'] for e in entries)),
                  initial_chart=dict(Counter(e['initial_chart']['status'] for e in entries)),
                  final_chart=dict(Counter(e['final_chart']['status'] for e in entries if e.get('final_chart'))),
                  actions=dict(Counter(e['proof']['action'] for e in entries)),
                  usage=pipeline._counts([r for _, _, r in replies if r]),
                  remaining=dict(Counter(f['label'] for e in entries for f in e['proof']['final'])),
                  status='inspection')
    write(output / 'audit-report.json', report)
    if client is None:
        return report
    if any(not item for item, _, _ in replies):
        raise pipeline.Incomplete('unresolved blocking finding in the original selection')
    issue['articles'] = [item for item, _, _ in replies]
    for item in [issue.get('cover'), *(s.get('image') for s in issue['articles'])]:
        if not item:
            continue
        src, dest = (source / item).resolve(), (output / item).resolve()
        if not src.is_relative_to(source) or not dest.is_relative_to(output) or not src.is_file():
            raise ValueError('invalid issue artwork path')
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    write(output / 'issue.json', issue)
    report['layout'] = layout.render(output / 'issue.json', output / 'proof.pdf')
    report['status'] = 'comparison'
    write(output / 'audit-report.json', report)
    return report


def main():
    parser = argparse.ArgumentParser(description='独立复核旧刊，默认离线，只输出诊断记录')
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--live', action='store_true', help='允许为命中问题的稿件各付费修订一次')
    mode.add_argument('--replay', action='store_true', help='只用已保存的校样响应复排')
    args = parser.parse_args()
    from .__main__ import cache_only
    client = gateway.call if args.live else cache_only if args.replay else None
    print(json.dumps(examine(args.source, args.output, client=client), ensure_ascii=False))


if __name__ == '__main__':
    main()
