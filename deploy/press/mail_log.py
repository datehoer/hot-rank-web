"""Collect only the sending subdomain's receipt IDs and status, without sharing OAuth with press."""
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
import json
import os
from pathlib import Path
import re
import subprocess
import tomllib
from urllib.request import Request, urlopen


def fetch():
    # Use the existing Wrangler installation to refresh its own short-lived session.
    path = Path.home()/'.config/.wrangler/config/default.toml'
    auth = tomllib.loads(path.read_text())
    now = datetime.now(timezone.utc)
    if datetime.fromisoformat(auth['expiration_time']) < now + timedelta(minutes=3):
        subprocess.run([os.environ['WRANGLER'], 'whoami'], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=45, check=True)
        auth = tomllib.loads(path.read_text())
    since = (now - timedelta(hours=23)).strftime('%Y-%m-%dT%H:%M:%SZ')
    until = now.strftime('%Y-%m-%dT%H:%M:%SZ')
    query = """{viewer{accounts(filter:{accountTag:"%s"}){
        emailSendingAdaptive(limit:200,filter:{sendingDomain:"email.hotday.uk",
        datetime_geq:"%s",datetime_leq:"%s"}){datetime status messageId subject}}}}""" % (
        os.environ['CF_ACCOUNT_ID'], since, until)
    req = Request('https://api.cloudflare.com/client/v4/graphql', data=json.dumps({'query':query}).encode(),
                  headers={'Authorization':'Bearer '+auth['oauth_token'],'Content-Type':'application/json',
                           'User-Agent':'HotDay-Press/1.0'})
    with urlopen(req, timeout=25) as response:
        result = json.load(response)
    if result.get('errors'):
        raise RuntimeError('unavailable email analytics')
    return result['data']['viewer']['accounts'][0]['emailSendingAdaptive']


def main():
    out = Path('/var/lib/hotday-mail-log/events.json')
    existing = json.loads(out.read_text()) if out.exists() else []
    rows = {e['id']:e for e in existing}
    for event in fetch():
        subject = str(make_header(decode_header(event['subject'] or '')))
        match = re.search(r'HotDay 全球[早晚]刊 · 第 (02[4-9]|03[0-7]) 期', subject)
        if not match or not event['messageId']:
            continue
        key = event['messageId']
        prev = rows.get(key)
        if prev and (prev['at'] > event['datetime'] or prev['status'] in ('delivered','deliveryFailed','spamRejection')):
            continue
        rows[key] = dict(id=key, number=match[1], at=event['datetime'], status=event['status'])
    temp = out.with_suffix('.tmp')
    temp.write_text(json.dumps(list(rows.values()), indent=2))
    temp.chmod(0o640)
    temp.replace(out)
    print('Cloudflare status lookup succeeded, matched',len(rows),'HotDay messages')


if __name__ == '__main__':
    main()
