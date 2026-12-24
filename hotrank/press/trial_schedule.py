"""Shared Beijing publication windows for the finite HotDay trial and its mailer."""
from datetime import date, timedelta
from zoneinfo import ZoneInfo

BJ = ZoneInfo("Asia/Shanghai")
START = date(2026, 12, 19)
END = START + timedelta(days=7)


def scheduled(now):
    local = now.astimezone(BJ)
    if not START <= local.date() < END:
        return None
    # A reboot may catch up within the following three hours, never bill stale jobs.
    for i, hour in enumerate((7, 19)):
        if hour <= local.hour < hour + 3:
            return f'{10 + (local.date()-START).days*2 + i:03d}', ('morning', 'evening')[i]
    return None
