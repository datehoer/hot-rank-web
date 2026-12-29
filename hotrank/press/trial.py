"""Finite HotDay server trial. One lock, snapshot, charge ledger and outbox per issue."""
import argparse
from collections import Counter
from contextlib import contextmanager
import csv
from datetime import datetime, timedelta
import fcntl
import io
import os
from pathlib import Path
import shutil
import time

from . import briefing, chief, gateway, recut
from .meter import Meter, check_prices
from .records import read, write
from .trial_source import BJ, freeze
from .trial_base import draft

from .trial_schedule import NUMBERS, scheduled, slots
PILOT_DEBIT = 4_857_902


def stamp():
    return datetime.now(BJ).isoformat(timespec='seconds')


def summarize(home):
    entries = []
    for p in sorted((home/'issues').glob('[0-9][0-9][0-9]/metrics.json')):
        entries.append(read(p))
    # The trial ledger includes all slots, even when preflight failed before make().
    actual = {x['number']:x for x in entries}
    now = datetime.now(BJ)
    # Keep original scheduled times for the archived first trial in the CSV.
    for i in range(14):
        row = actual.get(f'{10+i:03d}')
        if row is not None:
            row['scheduled_at'] = (datetime(2026, 12, 19, 7, tzinfo=BJ) + timedelta(hours=12*i)).isoformat()
    for n, when, slot in slots():
        missed = now >= when + timedelta(hours=3)
        row = actual.setdefault(n,dict(number=n,date=when.date().isoformat(),slot=slot,
            status='missed' if missed else 'scheduled', delivery='not_sent' if missed else 'waiting'))
        row['scheduled_at'] = when.isoformat()
    entries = [actual[n] for n in sorted(actual)]
    stream = io.StringIO()
    cols = ['number','date','slot','status','delivery','elapsed_s','active_s','usd','pending',
            'requests','articles','pages','images','sources','rows','need_review','version',
            'scheduled_at','started','cutoff','updated','provider','sender','mail_usd','mail_bytes',
            'mail_started_at','mail_seconds','total_seconds','accepted_at','message_id','provider_id',
            'provider_status','provider_at','delivery_checked_at','delivered_at','start_to_delivery_s','mail_error']
    writer = csv.DictWriter(stream, fieldnames=cols, extrasaction='ignore')
    writer.writeheader()
    writer.writerows(entries)
    tmp = home/'trial.csv.tmp'
    tmp.write_text(stream.getvalue(), encoding='utf-8-sig')
    tmp.replace(home/'trial.csv')
    trial_rows = [x for x in entries if int(x['number']) in NUMBERS]
    ready = [x for x in trial_rows if x['status']=='ready']
    write(home/'week.json',dict(updated=stamp(), planned=len(NUMBERS), ready=len(ready),
        delivery=dict(Counter(x['delivery'] for x in trial_rows)),
        model_usd=round(sum(x.get('usd',0) for x in trial_rows),6),
        pending=sum(x.get('pending',0) for x in trial_rows),
        mail_usd=sum(x.get('mail_usd',0) for x in trial_rows),
        mean_production_s=round(sum(x['elapsed_s'] for x in ready)/len(ready),2) if ready else None,
        issues=trial_rows))
    return entries


def checked(run):
    return ((run/'report.json').is_file() and read(run/'report.json').get('status') == 'verified'
            and (run/'issue.json').is_file() and (run/'edition.pdf').is_file())


def excerpt(run):
    issue = read(run/'issue.json')
    items = [dict(id=a['id'], title=a['title'], section=a['section'], paragraph=1,
                  sentence=a['paragraphs'][0], sources=a['sources']) for a in issue['articles']]
    if not all(briefing._public(s['url']) for a in items for s in a['sources']):
        raise ValueError('non-public URL')
    digest = dict(number=issue['number'], slot=issue['slot'], date=issue['date'], items=items)
    write(run/'briefing/digest.json', digest)
    (run/'briefing/index.md').write_text(briefing._markdown(digest).replace('简报','导语摘录',1))


def make(home, number, slot, *, pilot=False):
    folder = home/'issues'/number
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder/'metrics.json'
    metrics = read(path) if path.exists() else dict(number=number, slot=slot, started=time.time(),
        status='new', delivery='preview' if pilot else 'waiting', stages=[], warnings=[])
    if metrics['status'] == 'ready':
        return metrics
    if pilot != (number == '009'):
        raise ValueError('invalid pilot')
    meter = Meter(folder, 'snapshot')
    if pilot:
        # Only the three already-settled Carbon calls are outside the additional allowance.
        prior = [e for e in meter.events if e['model'] == 'models/gemini-4-carbon']
        if len(prior) != 3 or sum(e['micros'] for e in prior) != PILOT_DEBIT:
            raise ValueError('missing original 009 receipts')
        meter.limit += PILOT_DEBIT
    gateway.meter = meter
    base, edited, cut = folder/'base', folder/'edited', folder/'final'
    final = cut/'D2/run'

    def save():
        metrics.update(meter.totals(), updated=stamp())
        metrics['elapsed_s'] = round(time.time()-metrics['started'], 2)
        metrics['active_s'] = round(sum(x.get('seconds', 0) for x in metrics['stages']), 2)
        write(path, metrics)
        summarize(home)

    @contextmanager
    def stage(label):
        meter.stage = label
        start = time.time()
        step = dict(name=label, start=stamp())
        metrics['stages'].append(step)
        metrics['status'] = label
        save()
        print(number, label, flush=True)
        try:
            yield
        except Exception as e:
            step['error'] = type(e).__name__
            # Save only a fixed category. PDF errors can include manuscript text.
            if isinstance(e, RuntimeError) and '回读' in str(e):
                step['reason'] = 'pdf_verification'
            raise
        finally:
            step['seconds'] = round(time.time()-start, 2)
            save()

    try:
        with stage('snapshot'):
            rows, cutoff = freeze(folder)
            source = read(folder/'sources.report.json')
            metrics.update(date=cutoff.date().isoformat(), cutoff=cutoff.isoformat(), rows=len(rows),
                           sources=len({x['source'] for x in rows}), kinds=dict(Counter(r['article_kind'] for r in rows)))
            if pilot and len(metrics['stages']) == 1:
                metrics['started'] = source['started']
                metrics['stages'].append(dict(name='initial_snapshot',seconds=round(source['elapsed'],2)))
                early = [e for e in meter.events if e['model']=='models/gemini-4-carbon']
                later = [e for e in meter.events if e['model']!='models/gemini-4-carbon']
                for label, calls in [('first_attempt',early),('newsroom',later)]:
                    if calls:
                        end = max(e['start'] + e['seconds'] for e in calls)
                        metrics['stages'].append(dict(name=label, seconds=round(end-min(e['start'] for e in calls),2)))
            if not pilot and scheduled(cutoff) != (number,slot):
                raise ValueError('wrong snapshot date or slot')
            check_prices()
            # Require local access to the receipt service before any billable work.
            from .meter import receipts
            receipts(['trial-connectivity-check'])
            if any('seconds' not in e for e in meter.events):
                raise RuntimeError('interrupted order, investigate before replay')
        if not checked(base):
            with stage('newsroom'):
                draft(folder, number, slot, home/'archive')
        if not checked(base):
            raise ValueError('unverified newsroom edition')
        run = base
        editor = os.environ['PRESS_WRITER']
        try:
            if not checked(edited):
                with stage('chief'):
                    desk = chief.Desk(gateway.call, calls=25)
                    chief.produce(chief.source(base, rows), edited, folder/'newsroom', desk,
                                  editor=editor, variant='C1 · Sol', chooser=os.environ['PRESS_CHOOSER'],
                                  writer=editor, routine=editor, image_model='', visual=False)
            if not checked(edited):
                raise ValueError('unverified editor edition')
            run = edited
            if not checked(final):
                with stage('recut'):
                    desk = chief.Desk(gateway.call, illustrator=gateway.illustrate, calls=32)
                    recut.produce(recut.source(edited), cut, desk, budget=390000, count=6,
                                  image_model=os.getenv('PRESS_IMAGE_MODEL') or None,
                                  story_editor='kimi-k3.1-pro', workers=3, visual=True)
            if not checked(final):
                raise ValueError('unverified illustrated edition')
            run = final
        except (ValueError, OSError, RuntimeError, KeyError) as exc:
            if pilot:
                raise
            metrics['warnings'].append('精编未完成，采用最近通过排版与出处校验的版本。')
            print('fallback', type(exc).__name__, flush=True)
        with stage('briefing'):
            try:
                briefing.generate(run, model='gpt-6-luna', client=gateway.call,
                                  repair=True, repair_model=editor)
            except (ValueError, OSError, RuntimeError, KeyError):
                if pilot:
                    raise
                excerpt(run)
                metrics['warnings'].append('一句话简报未通过，改用原稿首段。')
        with stage('archive'):
            for delay in (0, 2, 5):
                if not meter.totals()['pending']:
                    break
                time.sleep(delay)
                try:
                    meter.sync()
                except (KeyError, OSError, ValueError):
                    pass
            report = read(run/'report.json')
            issue = read(run/'issue.json')
            if (issue['number'],issue['date'],issue['slot']) != (number,metrics['date'],slot):
                raise ValueError('wrong output issue')
            metrics.update(version=issue['variant'], articles=len(issue['articles']),
                           pages=report['layout']['total_pages'], images=report.get('artwork',0),
                           need_review=bool(report.get('need_review')), run=str(run.relative_to(folder)))
            if metrics['need_review']:
                metrics['warnings'].append('校样有编辑提示，供试读。')
            dest = home/'archive'/number
            dest.mkdir(parents=True, exist_ok=True)
            link = dest/'run'
            if not link.exists():
                link.symlink_to(run, target_is_directory=True)
            if link.resolve() != run.resolve():
                raise ValueError('conflicting archived issue')
            for source, name in [(run/'edition.pdf', 'HotDay-'+number+'.pdf'),
                                 (run/'briefing/index.md', 'HotDay-'+number+'.md')]:
                tmp = folder/(name+'.tmp')
                shutil.copyfile(source,tmp)
                tmp.replace(folder/name)
        metrics['status'] = 'ready'
        return metrics
    except Exception:
        metrics['status'] = 'failed'
        raise
    finally:
        gateway.meter = None
        save()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pilot', action='store_true')
    args = parser.parse_args()
    home = Path.home()
    target = ('009','morning') if args.pilot else scheduled(datetime.now(BJ))
    if not target:
        return
    with (home/'issue.lock').open('a') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        metrics = make(home, *target, pilot=args.pilot)
        if not args.pilot:
            from .trial_mail import deliver
            try:
                deliver(home, metrics)
            finally:
                summarize(home)


if __name__ == '__main__':
    main()
