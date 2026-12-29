"""Private systemd socket. Return only billing figures for this publisher's request IDs."""
import json
import os
import re
import sys
from pathlib import Path

import pymysql


def main():
    raw = sys.stdin.buffer.readline(16000)
    ids = json.loads(raw)
    if not isinstance(ids, list) or not 1 <= len(ids) <= 160 or not all(
        isinstance(i, str) and re.fullmatch(r'[a-zA-Z0-9_-]{12,80}', i) for i in ids
    ):
        raise ValueError('invalid request ids')
    cfg = json.loads((Path(os.environ['CREDENTIALS_DIRECTORY'])/'billing').read_text())
    token_id = cfg.pop('press_token')
    with pymysql.connect(**cfg, connect_timeout=4, read_timeout=6,
                         cursorclass=pymysql.cursors.DictCursor) as db, db.cursor() as cursor:
        cursor.execute('START TRANSACTION READ ONLY')
        cursor.execute('''SELECT request_id, type, quota, prompt_tokens, completion_tokens
                          FROM logs WHERE token_id=%s AND type=2 AND request_id IN %s''', (token_id,ids))
        print(json.dumps(cursor.fetchall()))


if __name__ == '__main__':
    main()
