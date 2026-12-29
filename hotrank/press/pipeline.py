"""A single issue uses its own directory. Only the explicitly supplied client can spend money."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import threading

from . import art, charts, closing, continuity, copydesk, editorial, gateway, layout, packets as grouping, research
from .records import checkpoint, fingerprint, read, write


review_story = copydesk.PROSE['review_story']


class Incomplete(RuntimeError):
    pass


def _ids(rows):
    return [row['id'] for row in rows]


def _indexed(cards, edit, main, backup):
    """A human editor may combine reports, promote a reserve and adjust sections."""
    lookup = {row['id']: row for row in cards}
    order = edit.get('order', _ids(main))
    also = edit.get('also', {})
    sections = edit.get('sections', {})
    if not order or not isinstance(order, list) or not isinstance(also, dict) or not isinstance(sections, dict):
        raise ValueError('invalid editorial order')
    if (set(also) | set(sections)) - set(map(str, order)):
        raise ValueError('editorial notes must refer to selected articles')
    used = set()
    packets = []
    for key in order:
        ids = [key] + also.get(str(key), [])
        if len(ids) > 4:
            raise ValueError('at most four sources per article')
        packet = []
        for i in ids:
            if type(i) is not int or i not in lookup or i in used:
                raise ValueError('unknown or duplicate editorial ID')
            used.add(i)
            packet.append(lookup[i].copy())
        if str(key) in sections:
            packet[0]['section'] = sections[str(key)]
        packets.append(packet)
    return packets, [[row] for row in backup if row['id'] not in used]


def _counts(responses):
    result = {}
    for model, n in Counter(r['model'] for r in responses).items():
        totals = {}
        for field in ['input_tokens', 'output_tokens']:
            values = [r.get(field) for r in responses if r['model'] == model]
            totals[field] = sum(values) if all(isinstance(x, int) for x in values) else None
        result[model] = dict(requests=n, **totals)
    return result


def quality(articles, checks, cards, cutoff):
    """Use the final running order, including reserves, for every denominator."""
    lookup = {str(row['id']): row for row in cards}
    initial, final = Counter(), Counter()
    publishers, sections, topics = Counter(), Counter(), Counter()
    published_rows = 0
    freshness = Counter()
    time_review = []
    cited = Counter()
    for story in articles:
        row = lookup[story['id']]
        publishers[row['source']] += 1
        cited.update(src['name'] for src in story['sources'])
        clock = editorial.timing(row, cutoff)
        freshness[clock['age_bucket']] += 1
        if clock['time_flags']:
            time_review.append(dict(id=story['id'], source=row['source'], **clock))
        topics[row['category']] += 1
        sections[story['section']] += 1
        first = checks[story['id']]['chart_initial']
        initial[first['status']] += 1
        final[story['chart_check']] += 1
        if 'chart' in story:
            published_rows += len(story['chart']['rows'])
    kinds = ('bar', 'table', 'line')
    return dict(articles=len(articles), topics=dict(topics), sections=dict(sections),
                candidate_publishers=dict(Counter(c['source'] for c in cards)),
                candidate_topics=dict(Counter(c['category'] for c in cards)),
                primary_publishers=dict(publishers), cited_publishers=dict(cited), age=dict(freshness),
                time_review=time_review,
                multiple_offered=sum(len(a['packet']) > 1 for a in articles),
                multiple_cited=sum(len(a['sources']) > 1 for a in articles),
                number_groups_found=sum(bool(checks[a['id']].get('number_groups')) for a in articles),
                single_source=sum(len(a['sources']) == 1 for a in articles),
                charts=dict(proposed=len(articles) - initial['none'],
                            initial_passed=sum(initial[k] for k in kinds),
                            included=sum(final[k] for k in kinds), rows=published_rows,
                            initial_status=dict(initial), final_status=dict(final)))


def _draft(folder, rows, feature, writer, brief, client, edits, cutoff, *, legacy=False, classic=False):
    key = str(rows[0]['id'])
    job = copydesk.writing(rows, feature, writer, brief, cutoff=cutoff, legacy=legacy, classic=classic)
    try:
        response = checkpoint(folder, job, client)
    except gateway.ModelError as exc:
        return None, None, str(exc)
    data = edits.get(key, response['data'])
    try:
        story = copydesk.checked_story(rows, data, classic=classic)
    except ValueError as exc:
        if key in edits:
            raise ValueError(f'invalid correction for {key}: {exc}') from exc
        return None, response, str(exc)
    story['packet'] = _ids(rows)
    return story, response, None


def _proof(folder, rows, story, *, cutoff, previous, feature, writer, brief, client, fixed, classic=False):
    """One paid revision at most. Only deterministic checks decide what is kept."""
    material = copydesk.evidence(rows, classic=classic)

    def inspect(candidate):
        if rows[0].get('_desk_v3'):
            return copydesk.findings(candidate, material, cutoff.date(), previous, desk_v3=True)
        return copydesk.findings(candidate, material, cutoff.date(), previous)

    before = inspect(story)
    audit = dict(initial=before, final=before, action='original')
    if story.get('chart_audit'):
        audit['chart_initial'] = story['chart_audit']

    def rank(findings):
        return tuple(sum(item['level'] == level for item in findings) for level in ('block', 'revise'))

    if fixed:
        audit['action'] = 'editor'
        return story, None, audit
    if not any(rank(before)):
        return story, None, audit
    job = copydesk.revision(rows, feature, writer, brief, cutoff, story, before, classic=classic)
    legacy = False
    # A saved, full-response revision remains usable by the offline audit command.
    if not (folder / 'responses' / (fingerprint(job) + '.json')).exists():
        old = copydesk.revision(rows, feature, writer, brief, cutoff, story, before, legacy=True, classic=classic)
        if (folder / 'responses' / (fingerprint(old) + '.json')).exists():
            job, legacy = old, True
    result = None
    try:
        result = checkpoint(folder, job, client)
        raw = result['data'] if legacy else copydesk.merge_revision(story, before, result['data'])
        revised = copydesk.checked_story(rows, raw, classic=classic)
        revised['packet'] = story['packet']
        for field in ('image', 'deck', 'region', 'country'):
            if field in story:
                revised[field] = story[field]
        # Keep unflagged copy and its original citations. A marked closing paragraph
        # can be removed, but a revision may not reorder or rewrite unaffected copy.
        affected = {f['position'] for f in before if f['level'] != 'note' and f['label'] != '图表时段'}
        if 0 not in affected:
            revised['title'] = story['title']
        size = len(story['paragraphs'])
        delta = len(revised['paragraphs']) - size
        if delta and not (delta == -1 and size in affected):
            raise ValueError('unexpected paragraph count after revision')
        if revised['sources'] != story['sources']:
            raise ValueError('source set changed in revision')
        for index in range(len(revised['paragraphs'])):
            if index + 1 not in affected:
                for field in ('paragraphs', 'refs'):
                    revised[field][index] = story[field][index]
        used = {material[j-1]['source'] for refs in revised['refs'] for j in refs}
        if [copydesk.source(rows[i], classic=classic) for i in sorted(used)] != story['sources']:
            raise ValueError('source set changed after restoring unaffected paragraphs')
        if (len(set(revised['paragraphs'])) != len(revised['paragraphs'])
                or len(''.join(revised['paragraphs'])) < 90):
            raise ValueError('invalid merged revision')
        # A style revision may not silently substitute a different data series.
        if 'chart' in story and revised['sources'] == story['sources']:
            for field in ('chart', 'chart_check', 'chart_audit'):
                revised[field] = story[field]
            revised.pop('chart_proposal', None)
        elif 'chart_proposal' in story and 'chart' not in revised:
            for field in ('chart_proposal', 'chart_check', 'chart_audit'):
                revised[field] = story[field]
        elif 'chart_proposal' in story and 'chart' in revised:
            old = story['chart_proposal']
            if old['unit'] != revised['chart']['unit'] or old['rows'] != revised['chart']['rows']:
                revised.pop('chart')
                revised['chart_check'] = 'changed_series'
                revised['chart_audit'] = dict(status='changed_series', rows=[])
            elif revised['chart']['title'] == old['title'] or charts.period_conflict(
                    revised['chart']['title'], old.get('note', '')):
                # Removing the caveat cannot by itself establish the reporting period.
                revised.pop('chart')
                for field in ('chart_proposal', 'chart_check', 'chart_audit'):
                    revised[field] = story[field]
        elif 'chart' not in story and 'chart_proposal' not in story:
            revised.pop('chart', None)
            revised.pop('chart_proposal', None)
            revised['chart_check'] = story['chart_check']
            revised['chart_audit'] = story['chart_audit']
        after = inspect(revised)
        audit['revision'] = after
        # Fixing style cannot buy permission to introduce or downgrade a factual issue.
        protected = {f['label'] for f in before if f['level'] == 'block'}
        unresolved = any(f['label'] in protected and f['level'] != 'note' for f in after)
        new_amount_problem = any(f['label'] in ('金额换算', '金额币种') and f['level'] != 'note'
                                 for f in after)
        if not unresolved and not new_amount_problem and rank(after) < rank(before):
            audit.update(action='revised', final=after)
            story = revised
        else:
            audit['action'] = 'kept_original'
    except (gateway.ModelError, ValueError) as exc:
        audit.update(action='kept_original', error=str(exc))
    if rank(audit['final'])[0]:
        audit['action'] = 'rejected'
        story = None
    return story, result, audit


def produce(rows, folder: Path, *, cutoff: datetime, slot: str, number: str, previous=(), recent=(),
            count=30, reserves=10, limit=120, workers=3, client=None, recommend=True,
            chooser='gpt-6-luna', writer='gpt-6.2-sol', brief='gpt-6-luna',
            edit=None, select_only=False, draft_only=False, renderer=layout.render,
            illustrator=None, image_model=None, reviewer=None, fallback=None, ranker=None,
            full_window=False, routine=None, magazine=False, finance=None):
    """Plan offline by default. A saved response is reusable only for an identical request."""
    if slot not in ('morning', 'evening') or not number.isascii() or not number.isdigit():
        raise ValueError('use a morning or evening slot and numeric issue number')
    if not 1 <= workers <= 6 or not 1 <= count <= limit <= 240 or not 0 <= reserves <= 40:
        raise ValueError('invalid number of candidates, stories, reserves or workers')
    if illustrator and (not client or not image_model or select_only):
        raise ValueError('illustration needs a writer and PRESS_IMAGE_MODEL')
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    # Event references round-trip through JSON as [URL, event ID]. Keep old URL lists unchanged.
    previous = sorted({tuple(ref) if isinstance(ref, list) else ref for ref in previous},
                      key=lambda ref: (ref, "") if isinstance(ref, str) else ref)
    manifest = folder / 'snapshot.json'
    saved = read(manifest) if manifest.exists() else None
    classic = saved is not None and 'newsroom' not in saved
    rows = list(rows)
    if magazine:
        if classic or not full_window:
            raise ValueError('magazine requires a new full-window issue')
        rows = [editorial.resolve_publication(row) for row in rows]
    if classic:
        # Historical scoring and prompts must never be re-created using today's rules.
        cards = read(folder / 'candidates.json')
        keys = ('source', 'hot_url', 'event_key', 'hot_label', 'content', 'article_published_at',
                'feed_published_at', 'article_date')
        originals = {tuple(r.get(k) for k in keys) for r in rows}
        if any(tuple(c.get(k) for k in keys) not in originals for c in cards):
            raise ValueError('snapshot source changed. Use a new output directory')
        if full_window or reviewer or fallback or routine or ranker:
            raise ValueError('new editing options require a new output directory')
    else:
        cards = editorial.prepare(rows, cutoff=cutoff, previous=previous, limit=limit)
        if magazine and cards:
            cards.extend(closing.expand(rows, cards, cutoff, previous, limit=min(20, 240-limit)))
    if not cards:
        raise Incomplete('no usable candidates')
    issue = dict(date=cutoff.date().isoformat(), slot=slot, number=number)
    if magazine:
        issue['variant'] = '主编版' if edit else '自动版'
        if saved is None or saved.get('typography') == 'compact':
            issue['typography'] = 'compact'
    freeze = dict(**issue, cutoff=cutoff.isoformat(), candidates=fingerprint(cards))
    freeze.pop('variant', None)
    if not classic:
        freeze['newsroom'] = 3 if magazine else 2
        if full_window:
            freeze['window'] = fingerprint(rows)
    if finance:
        freeze['finance'] = finance
    if ranker:
        freeze['ranker'] = ranker
    if recent or previous:
        freeze['history'] = fingerprint([previous, recent])
    # Replaying an older issue must not introduce a new paid decision or change its shortlist.
    if recent and (saved is None or saved.get('pair_review')):
        freeze['pair_review'] = True
    if saved is None or saved.get('event_packets'):
        freeze['event_packets'] = True
    if saved is not None and saved != freeze:
        raise ValueError('snapshot or issue changed. Use a new output directory')
    write(manifest, freeze)
    write(folder / 'candidates.json', cards)
    if freeze.get('event_packets'):
        write(folder / 'previous_urls.json', previous)
    if recent:
        write(folder / 'history.json', recent)
    edit = edit or {}
    if edit and edit.get('candidates') != freeze['candidates']:
        raise ValueError('editorial notes must match the candidates fingerprint in snapshot.json')
    responses, recommended, failures = [], [], {}
    audit, excluded, confirmed, reconsidered = [], set(), set(), {}
    companions, pairing = {}, []
    retired, fresh = set(), []
    eligible = cards
    rules, _ = editorial.plan(cards, [], count=count, reserves=reserves, classic=classic)
    routes = {}
    route_lock = threading.Lock()
    unavailable = {}
    reviewer = reviewer or chooser
    ranking_model = None

    def desk(job, *, rank_keys=None):
        """Remember a successful alternative so replay never attempts the failed primary."""
        def request(task):
            result = checkpoint(folder, task, client)
            if rank_keys is not None:
                value = result.get('data') if isinstance(result, dict) else None
                ids = value.get('ids') if isinstance(value, dict) else None
                if not isinstance(ids, list) or not any(type(i) is int and i in rank_keys for i in ids):
                    raise gateway.ModelError('invalid selection')
            return result

        model = job['model']
        # Review and final ranking can share a model without sharing a fallback policy.
        if not fallback or fallback == model or (rank_keys is None and model != chooser):
            return request(job)
        route = fingerprint([job, fallback])
        marker = folder / 'fallbacks' / (route + '.json')
        if marker.exists():
            note = read(marker)
        else:
            with route_lock:
                tripped = unavailable.get(model)
            primary = folder / 'responses' / (fingerprint(job) + '.json')
            if tripped and not primary.exists():
                note = dict(model=model, fallback=fallback, error=tripped)
            else:
                try:
                    return request(job)
                except gateway.ModelError as exc:
                    err = str(exc)
                    if err in ('HTTP 401', 'HTTP 402', 'HTTP 403', 'HTTP 404', 'HTTP 429'):
                        with route_lock:
                            unavailable.setdefault(model, err)
                    note = dict(model=model, fallback=fallback, error=err)
        reply = request(dict(job, model=fallback))
        if not marker.exists():
            write(marker, note)
        with route_lock:
            routes[route] = note
        return reply

    def review(batch):
        try:
            job = grouping.compare(batch, reviewer, classic=classic)
            result = desk(job)
            responses.append(result)
            payload = result.get('data')
            if not isinstance(payload, dict) or not isinstance(payload.get('comparisons'), list):
                raise gateway.ModelError('invalid companion review')
            return payload['comparisons']
        except gateway.ModelError as exc:
            failures[f"companions-{batch[0][0]['id']}"] = str(exc)
            return []

    if client and recommend:
        if recent:
            eligible = []

            def screen(offset):
                batch = cards[offset:offset + 40]
                job = continuity.screen(batch, recent, chooser, classic=classic)
                # A pilot can change the active selector after a price check. Only
                # reuse an exact prior batch, never send a request to the retired model.
                if not classic and chooser != 'models/gemini-4-carbon':
                    old_job = dict(job, model='models/gemini-4-carbon')
                    cache = folder / 'responses' / (fingerprint(old_job) + '.json')
                    if cache.is_file():
                        return batch, read(cache), None
                try:
                    return batch, desk(job), None
                except gateway.ModelError as exc:
                    return batch, None, str(exc)

            # Independent batches may finish in any order. Merge by candidate ID.
            with ThreadPoolExecutor(max_workers=min(3, workers)) as pool:
                batches = list(pool.map(screen, range(0, len(cards), 40)))
            for batch, response, error in batches:
                if response:
                    responses.append(response)
                    data = response['data']
                else:
                    failures[f"history-{batch[0]['id']}"] = error
                    data = {}
                passed, decisions = continuity.adjudicate(batch, recent, data)
                eligible.extend(passed)
                audit.extend(decisions)
            if freeze.get('pair_review'):
                pairs = continuity.pairs(cards, recent, audit)
                for offset in range(0, len(pairs), 24):
                    batch = pairs[offset:offset + 24]
                    try:
                        response = desk(continuity.pair_review(batch, reviewer))
                        responses.append(response)
                        reconsidered.update(continuity.distinct(batch, response['data']))
                    except gateway.ModelError as exc:
                        failures[f'pair-{offset + 1}'] = str(exc)
                for card, row in zip(cards, audit):
                    if card['id'] in reconsidered:
                        row['pair_review'] = reconsidered[card['id']]
                        eligible.append(dict(card, region=row['region'], country=row['country']))
                eligible.sort(key=lambda card: card['id'])
            write(folder / 'screening.json', audit)
            if not eligible:
                raise Incomplete('no candidates passed history review. See screening.json')
        # Only independently cleared, new reports may act as companions.
        fresh = [c for c in eligible if not c.get('development') and c['id'] not in reconsidered
                 and c.get('article_kind') != 'abstract']
        if freeze.get('event_packets') and not edit and len({c['source'] for c in fresh}) > 1:
            try:
                response = desk(grouping.suggest(fresh, chooser))
                responses.append(response)
                data = response.get('data')
                if not isinstance(data, dict) or not isinstance(data.get('companions'), list):
                    raise gateway.ModelError('invalid companion proposals')

                kept, companions, pairing = grouping.group(fresh, data['companions'], review)
                by_id = {c['id']: c for c in kept}
                retired = set(_ids(fresh)) - set(by_id)
                eligible = [by_id.get(c['id'], c) for c in eligible if c['id'] not in retired]
            except gateway.ModelError as exc:
                failures['companions'] = str(exc)
        keys = set(_ids(eligible))
        job = copydesk.selection(eligible, min(count + reserves, len(eligible)), ranker or chooser, recent=recent,
                                 group=bool(freeze.get('event_packets')), classic=classic)
        try:
            response = desk(job, rank_keys=keys)
            responses.append(response)
            ranking_model = response['model']
            value = response['data']
            recommended = [i for i in value['ids'] if type(i) is int and i in keys]
            if recent or freeze.get('event_packets'):
                for field, target in [('exclude', excluded), ('confirmed', confirmed)]:
                    if isinstance(value.get(field), list):
                        target.update(i for i in value[field] if type(i) is int and i in keys)
        except gateway.ModelError as exc:
            failures['selection'] = str(exc)
        excluded.update(c['id'] for c in eligible if c.get('development') and c['id'] not in confirmed)
        # A disputed match must also be explicitly chosen against the full history.
        excluded.update(set(reconsidered) - set(recommended))
        eligible = [c for c in eligible if c['id'] not in excluded]
        if not eligible:
            raise Incomplete('no eligible stories after duplicate review')
    if not classic:
        held = {r['id'] for r in eligible if editorial.unsuitable(r)}
        excluded.update(held)
        eligible = [r for r in eligible if r['id'] not in held]
        if not eligible:
            raise Incomplete('no eligible standalone stories')
    ordering = recommended
    if full_window:
        # Keep valuable older research available, behind time-sensitive recommendations.
        # A substantiated follow-up or a date-only release need not be displaced.
        older = {c['id'] for c in eligible if c['age_bucket'] == 'over_24h' and not c.get('development')}
        ordering = sorted(recommended, key=older.__contains__)
    news = [c for c in eligible if not (magazine and c.get('closing_pool'))]
    main, reserve = editorial.plan(news, ordering, count=count, reserves=reserves, classic=classic)
    closing_id, closing_ids = None, []
    if magazine and count > 1:
        options = closing.shortlist(eligible)
        if edit:
            order = edit.get('order') or _ids(main)
            closing_id = edit.get('closing')
            if closing_id is not None and (not order or order[-1] != closing_id):
                raise ValueError('closing story must be last in the editorial order')
        else:
            if options and client and recommend:
                try:
                    answer = desk(closing.job(options, chooser))
                    responses.append(answer)
                    ids = answer.get('data', {}).get('ids')
                    if isinstance(ids, list):
                        closing_ids = [i for i in ids if type(i) is int and i in _ids(options)]
                except gateway.ModelError as exc:
                    failures['closing'] = str(exc)
            elif not recommend or client is None:
                closing_ids = _ids(options)[:3]
            main, reserve, closing_id = closing.place(main, reserve, options, closing_ids, count, reserves)
    packets, extra = _indexed(eligible, edit, main, reserve)
    for packet in packets + extra:
        packet.extend(companions.get(packet[0]['id'], []))
    supplementary, lookups = [], []
    if full_window and client and recommend and not edit:
        # Rescue documents cut by the 180-card limit, never a card rejected upstream.
        bundles = [b for b in packets + extra if b[0]['id'] not in reconsidered]
        pool_ids = set(_ids(cards)) if magazine else set()
        if magazine:
            assigned = {c['id'] for packet in packets + extra for c in packet}
            available = set(_ids(fresh)) - retired - assigned
            pairs = research.propose_v3(rows, cards, bundles, cutoff, previous, allowed_ids=available)
        else:
            pairs = research.propose(rows, cards, bundles, cutoff, previous)
        if pairs and recent:
            outside = [b for _, b in pairs if b.get('article_kind') != 'dataset' and b['id'] not in pool_ids]
            passed = set(pool_ids)
            if outside:
                try:
                    reply = desk(continuity.screen(outside, recent, chooser))
                    responses.append(reply)
                    cleared, _ = continuity.adjudicate(outside, recent, reply.get('data'))
                    passed.update(c['id'] for c in cleared if not c.get('development'))
                except gateway.ModelError as exc:
                    failures['window-history'] = str(exc)
            allowed = []
            for lead, other in pairs:
                if other['id'] in passed or other.get('article_kind') == 'dataset':
                    allowed.append((lead, other))
                else:
                    lookups.append(dict(lead=lead['id'], other=other['id'], status='not_cleared'))
            pairs = allowed
        if magazine:
            attached, decisions = research.combine(bundles, pairs, review, pool_ids=pool_ids)
            supplementary = [c for c in attached if c['id'] not in pool_ids]
        else:
            supplementary, decisions = research.combine(bundles, pairs, review)
        lookups.extend(decisions)
    selection = dict(rules=_ids(rules), recommended=recommended, selected=_ids(main), reserves=_ids(reserve),
                     packets=[_ids(r) for r in packets], failures=failures.copy())
    if ranker:
        selection['ranking_model'] = ranking_model
    if magazine:
        selection['closing'] = dict(id=closing_id, recommended=closing_ids, considered=_ids(options) if count > 1 else [])
        selection['publication_basis'] = dict(Counter(r['publication_basis'] for r in rows if r.get('publication_basis')))
        for packet in packets + extra:
            packet[0] = dict(packet[0], _desk_v3=True)
            if freeze.get('typography') == 'compact':
                packet[0]['_reader_copy'] = True
            if packet[0]['id'] == closing_id:
                packet[0].update(_closing=True, section='最后一页')
    if freeze.get('event_packets'):
        selection.update(companions=pairing, reserve_packets=[_ids(r) for r in extra],
                         excluded=sorted(excluded))
    if audit:
        selection.update(history=dict(articles=len(recent), decisions=dict(Counter(r['decision'] for r in audit)),
                                      excluded_on_review=sorted(excluded), eligible=len(eligible),
                                      updates=[c['id'] for c in eligible if c.get('development')]))
        if reconsidered:
            selection['history']['reconsidered'] = sorted(reconsidered)
    if client is None:
        write(folder / 'rules.json', selection)
        return selection
    if not classic:
        write(folder / 'supplements.json', supplementary)
        selection['research'] = lookups
        selection['fallbacks'] = [routes[k] for k in sorted(routes)]
        selection['timing'] = dict(Counter(flag for c in cards for flag in c['time_flags']))
    selection['usage'] = _counts(responses)
    write(folder / 'selection.json', selection)
    if select_only:
        return selection
    edits = edit.get('replace', {})
    if set(edits) - {str(packet[0]['id']) for packet in packets}:
        raise ValueError('unknown article in corrections')
    articles, checks = [], {}
    reserve_attempts = 0

    def save(status, stats=None):
        passed = {a['id'] for a in articles}
        summary = dict(actions=dict(Counter(a['action'] for a in checks.values())),
                       remaining=dict(Counter(f['label'] for key, a in checks.items() if key in passed
                                              for f in a['final'])))
        write(folder / 'checks.json', checks)
        report = dict(status=status, checks=summary, has_editorial_input=bool(edit), candidates=len(cards), planned=len(packets),
                      included=[s['id'] for s in articles], reserves_tried=reserve_attempts,
                      regions=dict(Counter(s['region'] for s in articles)),
                      countries=dict(Counter(s['country'] for s in articles if s['country'])),
                      charts=dict(Counter(s.get('chart_check', 'none') for s in articles)),
                      quality=quality(articles, checks, cards, cutoff),
                      failures=failures, usage=_counts(responses), layout=stats)
        if not classic:
            report['supplements'] = len(supplementary)
            report['supplements_cited'] = sum(
                1 for item in articles for src in item['sources']
                if any(copydesk.source(c) == src for c in supplementary))
            report['fallbacks'] = selection['fallbacks']
            report['timing'] = selection['timing']
        write(folder / 'report.json', report)
        return report

    def authors(packet):
        if finance and packet[0].get('category') == 'business' and not packet[0].get('_closing'):
            return finance, finance
        important = (packet is packets[0] or packet[0].get('_closing') or len(packet) > 1 or packet[0].get('tables')
                     or packet[0].get('development') or packet[0].get('content_status') in
                     ('preprint', 'accepted_manuscript') or len(packet[0]['content']) > 6500)
        if routine and important:
            return writer, writer
        return routine or writer, brief

    def take(packet):
        return _draft(folder, packet, packet is packets[0], *authors(packet), client, edits, cutoff,
                      legacy=not freeze.get('event_packets'), classic=classic)

    def accept(packet, result):
        story, response, error = result
        if response:
            responses.append(response)
        key = str(packet[0]['id'])
        if error:
            failures[key] = error
            return
        story, revision, audit = _proof(folder, packet, story, cutoff=cutoff, previous=articles,
                                        feature=packet is packets[0], writer=authors(packet)[0],
                                        brief=authors(packet)[1], client=client, fixed=key in edits,
                                        classic=classic)
        checks[key] = audit
        if freeze.get('event_packets'):
            audit['number_groups'] = charts.hints(copydesk.evidence(packet, classic=classic))
            audit['offered_sources'] = len(packet)
        if revision:
            responses.append(revision)
        if story is None:
            failures[key] = 'unresolved evidence or timing conflict'
        else:
            audit['chart_final'] = copydesk.finish_chart(story, packet, classic=classic)
            story['region'], story['country'] = editorial.geography(packet[0])
            articles.append(story)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for packet, result in zip(packets, pool.map(take, packets)):
            accept(packet, result)
    if edit.get('cover') and (not articles or articles[0]['id'] != str(packets[0][0]['id'])):
        save('blocked')
        raise Incomplete('cover story unavailable. Review the illustration before replacing it')
    if edit.get('cover'):
        issue['cover'] = edit['cover']

    def add_reserve():
        nonlocal reserve_attempts
        packet = extra.pop(0)
        reserve_attempts += 1
        accept(packet, take(packet))

    while len(articles) < len(packets) and extra:
        add_reserve()
    if closing_id is not None:
        if not any(s['id'] == str(closing_id) for s in articles):
            save('blocked')
            raise Incomplete('closing story failed evidence checks')
        articles.sort(key=lambda s: s['id'] == str(closing_id))
    if not articles:
        save('blocked')
        raise Incomplete('no valid drafts. See report.json')
    for story in articles:
        image = edit.get('images', {}).get(story['id'])
        if image:
            story['image'] = image
    if illustrator:
        failures.update(art.illustrate_issue(folder, issue, articles, image_model, illustrator, workers=workers))
    while True:
        if closing_id is not None:
            articles.sort(key=lambda s: s['id'] == str(closing_id))
        issue['articles'] = articles
        proof = folder / 'draft.json'
        write(proof, issue)
        if draft_only:
            return save('draft')
        save('proofing')
        # Keep a previous good PDF intact even if a reprint falls below the page floor.
        with TemporaryDirectory(dir=folder, prefix='.proof-') as tmp:
            pdf = Path(tmp) / 'edition.pdf'
            try:
                stats = renderer(proof, pdf)
            except (OSError, ValueError, RuntimeError):
                save('layout_failed')
                raise
            if stats['body_pages'] >= 20:
                pdf.replace(folder / 'edition.pdf')
                pdf.with_name('summary.json').replace(folder / 'summary.json')
                proof.replace(folder / 'issue.json')
                return save('verified', stats)
        if not extra:
            save('short', stats)
            raise Incomplete('less than 20 body pages and no reserves left')
        before = len(articles)
        while len(articles) == before and extra:
            add_reserve()
        if len(articles) == before:
            save('short', stats)
            raise Incomplete('less than 20 body pages and no valid reserves left')
