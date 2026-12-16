"""Make an independently replayable editor's edition from a sealed automatic issue."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
from threading import Lock
import time

from . import (art, chiefcopy, chiefplan, chiefproof, chiefresearch, continuity,
               copydesk, coverage, editorial, gateway, layout, pipeline, records)
from .records import fingerprint, read, write


class BudgetExceeded(pipeline.Incomplete):
    pass


class Desk:
    """Only explicitly enabled, previously unseen jobs can cross the network boundary."""

    def __init__(self, client, *, illustrator=None, calls=22):
        if not 1 <= calls <= 60:
            raise ValueError('expected 1–60 maximum new requests')
        self.client, self.illustrator = client, illustrator
        self.limit = calls
        self.lock = Lock()
        self.events = []
        self.used = 0

    def request(self, stage, *, image=False):
        def paid(**job):
            fn = self.illustrator if image else self.client
            if not fn:
                raise pipeline.Incomplete('no cached result for ' + stage)
            with self.lock:
                if self.used >= self.limit:
                    raise BudgetExceeded('new request cap reached before ' + stage)
                self.used += 1
                entry = dict(stage=stage, job=fingerprint(job), model=job['model'], start=time.time())
                self.events.append(entry)
            try:
                result = fn(**job)
                if result.get('model') != job['model']:
                    raise gateway.ModelError('unexpected gateway model')
                entry.update({k: result.get(k) for k in ('request_id', 'input_tokens', 'output_tokens')})
                return result
            except gateway.ModelError as exc:
                entry['error'] = str(exc)
                raise
            finally:
                entry['end'] = time.time()
        return paid

    def ask(self, folder, job, stage):
        def validate(reply):
            if (not isinstance(reply, dict) or reply.get('model') != job['model']
                    or not gateway._matches(reply.get('data'), job['schema'])):
                raise gateway.ModelError('invalid or mismatched ' + stage + ' answer')
            return reply

        def fetch(**query):
            return validate(self.request(stage)(**query))

        return validate(records.checkpoint(folder, job, fetch))['data']


def _freeze(folder, snapshot):
    path = folder / 'snapshot.json'
    if path.exists() and read(path) != snapshot:
        raise ValueError('edition has different inputs or models, use an independent output folder')
    if (folder / 'issue.json').exists() and not path.exists():
        raise ValueError('refusing to overwrite an untracked issue')
    write(path, snapshot)


def source(base, rows):
    """Verify both the original window and the exact eligible population, before spending."""
    base = Path(base)
    snap = read(base / 'snapshot.json')
    report = read(base / 'report.json')
    issue = read(base / 'issue.json')
    cards, supplements = coverage.materials(base)
    if (snap.get('newsroom') != 3 or report['status'] != 'verified' or report['has_editorial_input']
            or issue.get('variant') != '自动版' or len(issue['articles']) < 3):
        raise ValueError('expected a verified automatic --magazine edition')
    if fingerprint([editorial.resolve_publication(r) for r in rows]) != snap.get('window'):
        raise ValueError('source window fingerprint mismatch')
    if (fingerprint(list(cards.values())) != snap['candidates'] or
            [x['id'] for x in issue['articles']] != report['included']):
        raise ValueError('candidate list or publication order changed')
    previous = read(base / 'previous_urls.json')
    history = read(base / 'history.json') if (base / 'history.json').is_file() else []
    if (history or previous or 'history' in snap) and fingerprint([previous, history]) != snap.get('history'):
        raise ValueError('history fingerprint mismatch')
    for story, packet in coverage.packets(issue['articles'], cards, supplements):
        coverage._cited_sources(story, packet, False)
    screening = read(base / 'screening.json') if history else [
        dict(id=k, decision='new') for k in cards]
    selected = read(base / 'selection.json')
    options = chiefplan.options(list(cards.values()), issue, selected, screening)
    return dict(base=base, snap=snap, cutoff=datetime.fromisoformat(snap['cutoff']), rows=rows,
                issue=issue, cards=cards, supplements=supplements, selection=selected,
                previous=previous, history=history, screening=screening, options=options)


def new_story(card, cutoff, folder, desk, *, routine='gpt-6-luna', writer='gpt-6.2-sol'):
    """Use the existing reporter checks. Repeated promotions reuse identical reporter jobs."""
    lead = dict(card, _desk_v3=True)
    important = (lead.get('tables') or len(lead['content']) > 6500 or
                 lead.get('content_status') in ('preprint', 'accepted_manuscript'))
    model = writer if important else routine
    packet = [lead]
    reporter = desk.request('reporter')
    story, response, error = pipeline._draft(folder, packet, False, model, model, reporter, {}, cutoff)
    if not story:
        raise pipeline.Incomplete('new draft failed for ' + str(lead['id']) + ': ' + str(error))
    story, revision, checks = pipeline._proof(folder, packet, story, cutoff=cutoff, previous=[],
        feature=False, writer=model, brief=model, client=reporter, fixed=False)
    if not story:
        raise pipeline.Incomplete('unresolved new story ' + str(lead['id']))
    checks['chart_final'] = copydesk.finish_chart(story, packet)
    story['region'], story['country'] = editorial.geography(lead)
    return story, dict(model=model, calls=[r.get('request_id') for r in (response, revision) if r],
                       action=checks['action'])


def assemble(src, plan, newsroom, desk, *, routine, writer, workers):
    def report(i):
        return new_story(src['cards'][i], src['cutoff'], newsroom, desk, routine=routine, writer=writer)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        new = dict(zip(plan['added'], pool.map(report, plan['added'])))
    all_cards = src['cards'] | src['supplements']
    stories, bundles = {}, {}
    for i in plan['order']:
        s = deepcopy(new[i][0] if i in new else src['options']['printed'][i])
        s.pop('image', None)
        s.pop('deck', None)
        s['section'] = plan['sections'][s['id']]
        stories[i] = s
        bundles[i] = [dict(all_cards[k]) for k in s['packet']]
        bundles[i][0].update(section=s['section'], _desk_v3=True)
        if src['snap'].get('typography') == 'compact':
            bundles[i][0]['_reader_copy'] = True
    return stories, bundles, {k: v[1] for k, v in new.items()}


def research(src, bundles, newsroom, desk, chooser):
    pairs = chiefresearch.search(src['rows'], list(src['cards'].values()), list(bundles.values()),
                                src['cutoff'], src['previous'], allowed_ids=src['options']['allowed'])
    # Do not reinstate a candidate the first edition has already rejected.
    forbidden = {(x['lead'], x['other']) for x in src['selection'].get('research', [])
                 if x['status'] != 'attached'}
    inner = set(list(bundles)[1:-1])
    pairs = [(lead, other) for lead, other in pairs if (lead['id'], other['id']) not in forbidden
             and lead['id'] in inner and len(bundles[lead['id']]) == 1 and not lead.get('tables')]
    new = sorted((b for _, b in pairs if b['id'] not in src['cards'] and b.get('article_kind') != 'dataset'),
                 key=lambda row: row['id'])
    checked = []
    if src['history'] and new:
        result = desk.ask(newsroom, continuity.screen(new, src['history'], chooser), 'history')
        _, checked = continuity.adjudicate(new, src['history'], result)
        rejected = {x['id'] for x in checked if x['decision'] != 'new'}
        pairs = [(a, b) for a, b in pairs if b['id'] not in rejected]
    return pairs, checked


def _rewrite(root, desk, model, packet, story, role, cutoff, rounds):
    attempts = []
    for turn in range(rounds):
        job = chiefcopy.job(packet, story, role, model, cutoff)
        # The shorter budgets returned incomplete replies for both roles on this route.
        if model == 'models/gemini-4-neon' and role in ('focus', 'closing'):
            job['max_tokens'] = 10000
        if turn:
            job['prompt'] += ('\n请重新交完整成稿。上次未通过的原因如下，请逐一修正，特别核对每段句号、'
                              '数字、引语、正文总字数及所引材料编号。' +
                              json.dumps(attempts[-1], ensure_ascii=False))
        data = desk.ask(root, job, role)
        result, audit = chiefcopy.apply(packet, story, role, data, cutoff)
        attempts.append(dict(audit, characters=sum(len(p['text']) for p in data['paragraphs'])))
        if audit['action'] == 'accepted':
            break
    return result, dict(role=role, id=story['id'], attempts=attempts, action=audit['action'],
                        body_changed=result['paragraphs'] != story['paragraphs'],
                        title_changed=result['title'] != story['title'])


def edit(src, plan, root, newsroom, desk, editor, *, routine='gpt-6-luna', writer='gpt-6.2-sol',
         chooser='models/gemini-3.8-flash', rounds=2, workers=3):
    """One chief per edition. Supplemental reporting and history checks are cacheable across editions."""
    if rounds not in (1, 2, 3):
        raise ValueError('expected 1–3 rounds')
    stories, packets, authors = assemble(src, plan, newsroom, desk, routine=routine, writer=writer,
                                          workers=workers)
    pairs, checked = research(src, packets, newsroom, desk, chooser)
    decision = desk.ask(root, chiefplan.review_job(list(stories.values()), pairs, editor, src['cutoff']),
                        'review')
    order = plan['order']
    special = {order[0]: 'cover', order[-1]: 'closing'}
    lead, other = decision['focus'], decision['source']
    extra = next((b for a, b in pairs if (a['id'], b['id']) == (lead, other)), None)
    if lead in order[1:-1] and (extra or (other == 0 and len(packets[lead]) > 1)):
        special[lead] = 'focus'
    else:
        extra = None

    def rewrite(i):
        packet = packets[i] + ([extra] if i == lead and extra else [])
        return _rewrite(root, desk, editor, packet, stories[i], special[i], src['cutoff'], rounds)

    large, small, seen = [], [], set()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, (story, audit) in zip(special, pool.map(rewrite, special)):
            stories[i] = story
            large.append(audit)
            if i == lead and extra and audit['action'] == 'accepted':
                packets[i].append(extra)

    for j, change in enumerate(decision['edits']):
        i = change['id']
        log = dict(id=i, action='skipped')
        small.append(log)
        if i not in stories or i in seen or i in special or j >= 12:
            log['reason'] = 'unavailable, duplicate, reserved or over limit'
            continue
        seen.add(i)
        old = stories[i]
        try:
            candidate = chiefplan.trim(old, packets[i], change, src['cutoff'],
                                       [stories[k] for k in order[:order.index(i)]])
            if candidate == old:
                log['reason'] = 'unchanged'
                continue
            stories[i] = candidate
            log.update(action='accepted', retitled=old['title'] != candidate['title'],
                       dropped=sorted(set(change['drop'])))
        except ValueError as exc:
            log['reason'] = str(exc)

    supplements = {row['id']: row for packet in packets.values() for row in packet
                   if row['id'] not in src['cards']}
    articles = list(stories.values())
    audit = dict(model=editor, plan=plan, reporters=authors, screened=checked, focus=lead, source=other,
                 reason=chiefplan.excerpt(decision['reason'], 220), rewrites=large, cuts=small)
    write(root / 'editor.json', audit)
    write(root / 'supplements.json', list(supplements.values()))
    write(root / 'text.json', articles)
    return articles, audit


def illustrate(src, plan, root, desk, editor, image_model, workers):
    job = chiefplan.artwork_job(plan, src['cards'], editor)
    directions = chiefplan.directions(plan, desk.ask(root, job, 'artdesk'))
    topics = chiefplan.picture_topics(plan, src['cards'])
    write(root / 'directions.json', directions)
    errors = art.illustrate_issue(root, {}, topics, image_model, desk.request('art', image=True),
                                  workers=workers, directions=directions)
    if errors:
        raise pipeline.Incomplete('missing illustrations: ' + ', '.join(errors))
    return read(root / 'artwork.json')


def _inspect(src, root, articles, audit):
    prior = read(src['base'] / 'checks.json')
    supplements = {c['id']: c for c in read(root / 'supplements.json')}
    checks, previous = {}, []
    rewrites = {str(r['id']): r for r in audit['rewrites'] if r['action'] == 'accepted'}
    cuts = {str(r['id']) for r in audit['cuts'] if r['action'] == 'accepted'}
    for story, packet in coverage.packets(articles, src['cards'], supplements):
        key = story['id']
        coverage._cited_sources(story, packet, False)
        raw = dict(title=story['title'], chart=story.get('chart'),
                   paragraphs=[dict(text=t, refs=g) for t, g in zip(story['paragraphs'], story['refs'],
                                                                   strict=True)])
        checked = copydesk.checked_story(packet, raw)
        if checked['sources'] != story['sources'] or ('chart' in checked) != ('chart' in story):
            raise ValueError('sources or chart changed during proof: ' + key)
        # An inherited discarded chart proposal belongs to the previous edition's audit only.
        initial = prior.get(key, {}).get('chart_initial', dict(status=story['chart_check']))
        story['chart_check'] = checked['chart_check']
        findings = copydesk.findings(story, copydesk.evidence(packet), src['cutoff'].date(),
                                     previous, desk_v3=True)
        if any(f['level'] == 'block' for f in findings):
            raise pipeline.Incomplete('unresolved final proof: ' + key)
        action = ('rewritten' if key in rewrites and rewrites[key]['body_changed'] else
                  'body_retained' if key in rewrites else 'trimmed' if key in cuts else
                  'commissioned' if int(key) in audit['plan']['added'] else 'inherited')
        checks[key] = dict(action=action, final=findings, chart_initial=initial,
                           chart_final=checked['chart_audit'], offered_sources=len(packet))
        previous.append(story)
    return checks


def render(src, root, articles, audit, variant, artwork):
    """Prepare a new proof without writing any data to the automatic edition."""
    issue = {k: src['issue'][k] for k in ('date', 'slot', 'number')}
    issue.update(variant=variant, articles=articles)
    # A frozen pre-change proof must retain its visual-review cache key.
    prior = root / 'issue.json'
    if not prior.exists() or read(prior).get('typography') == 'compact':
        issue['typography'] = 'compact'
    if artwork:
        if 'recut' in audit:
            keys = {pic['id'] for pic in artwork}
            positions = [story for story in articles if story['id'] in keys]
            if len(positions) < 3 or positions[0] is not articles[0] or positions[-1] is not articles[-1]:
                raise ValueError('missing cover, opening or ending illustration')
        else:
            positions = [articles[0], articles[len(articles) // 2], articles[-1]]
        if [(x['id'], x['placement']) for x in artwork] != [
                (s['id'], 'image' if j else 'cover') for j, s in enumerate(positions)]:
            raise ValueError('image or placement mismatch')
        for j, entry in enumerate(artwork):
            (positions[j] if j else issue)[entry['placement']] = entry['file']
    checks = _inspect(src, root, articles, audit)
    for name in ('candidates', 'history', 'previous_urls', 'screening'):
        values = list(src['cards'].values()) if name == 'candidates' else src[
            'previous' if name == 'previous_urls' else name]
        write(root / (name + '.json'), values)
    write(root / 'selection.json', dict(selected=audit['plan']['order'], packets=[s['packet'] for s in articles],
                                         closing=dict(chosen=int(articles[-1]['id']))))
    write(root / 'checks.json', checks)
    write(root / 'issue.json', issue)
    stats = layout.render(root / 'issue.json', root / 'edition.pdf')
    proof = chiefproof.inspect(issue, stats)
    write(root / 'proof.json', proof)
    return issue, stats, proof


def produce(src, root, newsroom, desk, *, editor, variant, routine='gpt-6-luna', writer='gpt-6.2-sol',
            chooser='models/gemini-3.8-flash', image_model='gpt-image-2', rounds=2, workers=3,
            visual=True, plan_only=False):
    base, root, newsroom = [Path(p).resolve() for p in (src['base'], root, newsroom)]
    if any(p.is_relative_to(q) or q.is_relative_to(p)
           for p, q in [(base, root), (base, newsroom), (root, newsroom)]):
        raise ValueError('use separate base, edition and shared reporter folders')
    if not re.fullmatch(r'C[1-9][0-9]? · [A-Za-z][A-Za-z0-9-]{0,11}', variant):
        raise ValueError('expected a print label such as C1 · Sol')
    if not editor or not 1 <= workers <= 6 or rounds not in (1, 2, 3):
        raise ValueError('expected editor, 1–6 workers and 1–3 rounds')
    if visual and not shutil.which('pdftoppm'):
        raise ValueError('install pdftoppm for visual review or use --no-visual')
    config = dict(editor=editor, variant=variant, routine=routine, writer=writer, chooser=chooser,
                  image_model=image_model, rounds=rounds, visual=visual)
    frozen = fingerprint([src[k] for k in ('issue', 'supplements', 'selection', 'screening')])
    _freeze(root, dict(src['snap'], chief=config, base_issue=frozen))
    job = chiefplan.plan_job(src['options'], editor, src['cutoff'])
    plan = chiefplan.select(src['options'], desk.ask(root, job, 'plan'))
    write(root / 'plan.json', plan)
    if plan_only:
        return dict(status='planned', plan=plan)
    # Art and copy have independent inputs once the order has been locked.
    with ThreadPoolExecutor(max_workers=2) as pool:
        drawing = pool.submit(illustrate, src, plan, root, desk, editor, image_model, workers) if image_model else None
        articles, audit = edit(src, plan, root, newsroom, desk, editor, routine=routine, writer=writer,
                               chooser=chooser, rounds=rounds, workers=workers)
        artwork = drawing.result() if drawing else []
    issue, stats, proof = render(src, root, articles, audit, variant, artwork)
    if visual:
        visual_job = chiefproof.job(issue, stats, editor, root / 'edition.pdf')
        answer = desk.ask(root, visual_job, 'proof')
        proof['visual'] = dict(verdict=answer['verdict'], notes=chiefplan.excerpt(answer['notes'], 800))
        write(root / 'proof.json', proof)
    checks = read(root / 'checks.json')
    cards = list(src['cards'].values())
    report = dict(status='verified', editor=editor, has_editorial_input=True, planned=len(plan['order']),
                  candidates=len(cards), included=[s['id'] for s in articles],
                  need_review=bool(proof['issues'] or proof.get('visual', {}).get('verdict') == 'review'),
                  quality=pipeline.quality(articles, checks, cards, src['cutoff']),
                  checks=dict(actions=dict(Counter(c['action'] for c in checks.values())),
                              remaining=dict(Counter(f['label'] for c in checks.values() for f in c['final']))),
                  layout=stats, proof=proof, artwork=len(artwork))
    write(root / 'report.json', report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--newsroom', type=Path, help='shared caches for new reporting and history only')
    parser.add_argument('--editor', default=os.getenv('PRESS_EDITOR_IN_CHIEF'), required=not os.getenv('PRESS_EDITOR_IN_CHIEF'))
    parser.add_argument('--variant', required=True, help='print label, for example "C1 · Sol"')
    parser.add_argument('--routine', default='gpt-6-luna')
    parser.add_argument('--writer', default='gpt-6.2-sol')
    parser.add_argument('--chooser', default='models/gemini-3.8-flash')
    parser.add_argument('--image-model', default='gpt-image-2')
    parser.add_argument('--no-art', action='store_true')
    parser.add_argument('--no-visual', action='store_true')
    parser.add_argument('--plan-only', action='store_true')
    parser.add_argument('--max-calls', type=int, default=22)
    parser.add_argument('--rounds', type=int, default=2)
    parser.add_argument('--workers', type=int, default=3)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--live', action='store_true', help='allow new paid calls including images and visual review')
    modes.add_argument('--replay', action='store_true', help='use only saved replies (default)')
    args = parser.parse_args()
    rows = [json.loads(x) for x in args.input.read_text(encoding='utf-8').splitlines() if x.strip()]
    src = source(args.base, rows)
    desk = Desk(gateway.call if args.live else None, illustrator=gateway.illustrate if args.live else None,
                calls=args.max_calls)
    try:
        result = produce(src, args.output, args.newsroom or args.output.parent / 'newsroom', desk,
                         editor=args.editor, variant=args.variant, routine=args.routine, writer=args.writer,
                         chooser=args.chooser, image_model='' if args.no_art else args.image_model,
                         rounds=args.rounds, workers=args.workers, visual=not args.no_visual, plan_only=args.plan_only)
        print(json.dumps(dict(status=result['status'], need_review=result.get('need_review'),
                              new_requests=desk.used, output=str(args.output)), ensure_ascii=False))
    finally:
        if desk.events:
            write(args.output / 'calls' / (str(time.time_ns()) + '.json'), desk.events)


if __name__ == '__main__':
    main()
