"""Reconcile provider outcomes and late model receipts. Never send or generate an issue."""
from datetime import datetime, timedelta
import fcntl
from pathlib import Path

from .meter import Meter
from .records import read, write
from .trial import summarize, stamp
from .trial_schedule import BJ, NUMBERS


def reconcile(home, events):
    now = datetime.now(BJ)
    for path in sorted((home/'issues').glob('[0-9][0-9][0-9]/metrics.json')):
        m = read(path)
        number = m['number']
        if int(number) not in NUMBERS:
            continue
        if m.get('pending'):
            meter = Meter(path.parent, 'reconcile')
            try:
                meter.sync()
                m.update(meter.totals())
            except (OSError, ValueError, KeyError):
                print(number, 'billing still pending', flush=True)
        if m.get('delivery') in ('accepted','unconfirmed','deferred','sent'):
            matches = [e for e in events if e['number'] == number and
                       (m.get('provider_id') == e['id'] or
                        (not m.get('provider_id') and m['delivery']=='unconfirmed'
                         and datetime.fromisoformat(e['at']) >= datetime.fromisoformat(m['mail_started_at']) - timedelta(seconds=5)))]
            if len(matches) == 1:
                e = matches[0]
                at = datetime.fromisoformat(e['at']).astimezone(BJ)
                m.update(provider_status=e['status'],provider_id=e['id'],provider_at=at.isoformat())
                if e['status'] in ('delivered','deliveryFailed','spamRejection','deferred','suppressed'):
                    m['delivery'] = e['status']
                if e['status'] == 'delivered':
                    m.update(delivered_at=at.isoformat(),start_to_delivery_s=round(at.timestamp()-m['started'],2))
            m['delivery_checked_at'] = stamp()
        if m.get('status') != 'ready' and m.get('delivery') == 'waiting':
            if now.timestamp() > m['started'] + 3*3600:
                m['delivery'] = 'not_sent'
        write(path, m)
    summarize(home)


def main():
    home = Path.home()
    with (home/'issue.lock').open('a') as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        log = Path('/var/lib/hotday-mail-log/events.json')
        reconcile(home, read(log) if log.exists() else [])


if __name__ == '__main__':
    main()
