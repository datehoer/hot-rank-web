"""Freeze the current collector window once, without scheduling new crawls."""
import asyncio
import json
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from . import internal
from .records import read, write

BJ = ZoneInfo("Asia/Shanghai")


def freeze(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    report, src = folder / 'sources.report.json', folder / 'sources.jsonl'
    if not report.exists():
        start = time.time()
        args = SimpleNamespace(output=src, since=datetime.now(internal.LOCAL).date() - timedelta(days=7),
                               snapshot_id=None, mode='cached', limit=25, source=[], feed=[], boards_only=False,
                               feeds_only=False, max_age_seconds=900, scope='window', include_datasets=True)
        meta = asyncio.run(internal.collect(args))
        if not meta['written']:
            raise ValueError('no articles in collector snapshot')
        meta.update(started=start, elapsed=time.time()-start)
        write(report, meta)
    meta = read(report)
    rows = [json.loads(line) for line in src.read_text().splitlines() if line.strip()]
    if len(rows) != meta['written']:
        raise ValueError('incomplete snapshot')
    cutoff = datetime.fromisoformat(meta['cutoff']).astimezone(BJ)
    print('snapshot', cutoff, len(rows), len({r['source'] for r in rows}),
          dict(Counter(r['article_kind'] for r in rows)), flush=True)
    return rows, cutoff


if __name__ == '__main__':
    import sys
    freeze(sys.argv[1])
