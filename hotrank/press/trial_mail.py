"""Finite Cloudflare outbox. Never replay a potentially accepted submission."""
from datetime import datetime
from email.policy import SMTP
import hashlib
import io
import json
import os
from pathlib import Path
import time
from urllib.request import build_opener, HTTPRedirectHandler, Request

from pypdf import PdfReader

from .mail_preview import preview_message
from .records import read, write
from .trial_schedule import BJ, NUMBERS, scheduled

SENDER = 'newsletter@email.hotday.uk'
RELAY = 'hotday-press-week-20261219.datehoer.workers.dev'
STATUS = {'delivered':'收件服务器已接收', 'deliveryFailed':'退信', 'spamRejection':'拦截',
          'deferred':'延迟', 'accepted':'已提交', 'sent':'已排队', 'unconfirmed':'待确认',
          'waiting':'未提交', 'failed':'提交前失败', 'suppressed':'暂停投递'}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def config():
    cfg = read(Path(os.environ['CREDENTIALS_DIRECTORY'])/'mail')
    if (cfg['user'] != SENDER or cfg['endpoint'] != 'https://' + RELAY or
            len(cfg['key']) != 64 or not cfg['recipient'] or
            any(c in cfg['recipient'] for c in '\n\r,; ')):
        raise ValueError('invalid trial mail configuration')
    return cfg


def relay(cfg, method, path, raw=None):
    req = Request(cfg['endpoint'] + path, data=raw, method=method, headers={
        'Authorization':'Bearer ' + cfg['key'], 'Content-Type':'message/rfc822',
        'User-Agent':'HotDay-Press/1.0'})
    with build_opener(NoRedirect).open(req, timeout=105 if raw else 15) as r:
        return json.loads(r.read(4096))


def check(cfg):
    result = relay(cfg, 'GET', '/health')
    if not (result['ready'] and result['from'] == cfg['user'] and result['to'] == cfg['recipient']):
        raise ValueError('unexpected Cloudflare binding')


def weekly(home):
    rows = {p.parent.name: read(p) for p in (home/'issues').glob('[0-9][0-9][0-9]/metrics.json')
            if int(p.parent.name) in NUMBERS}
    ready = [x for x in rows.values() if x['status'] == 'ready']
    mean = sum(x['elapsed_s'] for x in ready)/max(1, len(ready))/60
    total = sum(x['usd'] for x in rows.values())
    pending = sum(x['pending'] for x in rows.values())
    lines = ['一周试运行小结', f'计划 14 期，已制作 {len(ready)} 期，平均耗时 {mean:.1f} 分钟。',
             f'已核模型费用共 ${total:.6f}，待核 {pending} 笔。仅统计本轮。']
    for n in NUMBERS:
        number = f'{n:03d}'
        if number not in rows:
            lines.append(f'{number}　无制作记录')
            continue
        x = rows[number]
        status = STATUS.get(x['delivery'], '待核实') if x['status']=='ready' else '制作未完成'
        if n == NUMBERS[-1]:
            status = '本期，投递结果另记'
        lines.append(f"{number}　{x['elapsed_s']/60:.1f} 分钟　${x['usd']:.6f}　{status}")
    return lines


def cover_image(pdf):
    """Return just the illustration. The email already has its own masthead and headline."""
    page = PdfReader(io.BytesIO(pdf)).pages[0]
    for ref in page['/Resources'].get('/XObject', {}).values():
        obj = ref.get_object()
        if obj.get('/Subtype') == '/Image' and obj.get('/Filter') == '/DCTDecode' and obj['/Width'] >= 320:
            data = obj.get_data()
            if data.startswith(b'\xff\xd8'):
                return data
    return None


def message(home, metrics, cfg):
    number = metrics['number']
    folder = home/'issues'/number
    digest = read(folder/metrics['run']/'briefing/digest.json')
    pdf = (folder/f'HotDay-{number}.pdf').read_bytes()
    if not pdf.startswith(b'%PDF') or len(pdf) > 18_000_000:
        raise ValueError('invalid or oversized PDF')
    avatar = Path(__file__).with_name('hotday-avatar.png').read_bytes()
    cover = cover_image(pdf)
    return preview_message(digest, metrics, pdf, cover, avatar, cfg['user'], cfg['recipient'],
                           summary=weekly(home) if number == f'{NUMBERS[-1]:03d}' else ())


def deliver(home, metrics):
    n = metrics['number']
    if not (n in {f'{i:03d}' for i in NUMBERS} and metrics['status'] == 'ready'
            and scheduled(datetime.fromisoformat(metrics['cutoff'])) == (n, metrics['slot'])):
        raise ValueError('only verified scheduled trial editions may be mailed')
    folder = home/'issues'/n
    if metrics.get('delivery') in ('accepted','delivered','deferred','deliveryFailed','spamRejection','suppressed'):
        return
    marker = folder/'outbox.lock'
    if marker.exists() or metrics.get('delivery') == 'unconfirmed':
        raise RuntimeError('ambiguous mail submission, do not resend')
    started = time.monotonic()
    metrics.update(provider='Cloudflare',mail_usd=0,mail_started_at=datetime.now(BJ).isoformat(timespec='seconds'))
    try:
        cfg = config()
        msg = message(home, metrics, cfg)
        raw = msg.as_bytes(policy=SMTP)
        if len(raw) > 25*1024*1024:
            raise ValueError('MIME message exceeds Cloudflare limit')
        metrics.update(message_id=str(msg['Message-ID']),mail_bytes=len(raw),
                       mail_sha256=hashlib.sha256(raw).hexdigest(),sender=cfg['user'])
        (folder/f'HotDay-{n}.eml').write_bytes(raw)
        check(cfg)
        with marker.open('x') as f:
            f.write(str(msg['Message-ID']))
            f.flush()
            os.fsync(f.fileno())
        metrics['delivery'] = 'unconfirmed'
        write(folder/'metrics.json', metrics)
        result = relay(cfg, 'POST', '/send/' + n, raw)
        if not result.get('id'):
            raise RuntimeError('no provider receipt')
        metrics.update(delivery='accepted', accepted_at=datetime.now(BJ).isoformat(timespec='seconds'),
                       provider_id=result['id'])
        metrics.pop('mail_error', None)
    except Exception as exc:
        metrics['mail_error'] = type(exc).__name__
        if not marker.exists():
            metrics['delivery'] = 'failed'
        raise
    finally:
        metrics['mail_seconds'] = round(time.monotonic()-started, 2)
        metrics['total_seconds'] = round(time.time()-metrics['started'], 2)
        write(folder/'metrics.json', metrics)
