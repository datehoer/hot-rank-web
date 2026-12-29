"""One finite series of morning and evening editions, in Beijing time."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

BJ = ZoneInfo("Asia/Shanghai")
FIRST = datetime(2026, 12, 28, 19, tzinfo=BJ)
NUMBERS = range(24, 38)
STEP = timedelta(hours=12)
END = FIRST + len(NUMBERS) * STEP
LAST = FIRST + (len(NUMBERS) - 1) * STEP


def slots():
    for index, number in enumerate(NUMBERS):
        when = FIRST + index * STEP
        yield f'{number:03d}', when, ('morning' if when.hour == 7 else 'evening')


def scheduled(now):
    local = now.astimezone(BJ)
    for number, when, slot in slots():
        if when <= local < when + timedelta(hours=3):
            return number, slot
    return None
