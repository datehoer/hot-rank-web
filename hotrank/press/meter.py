"""New API receipt ledger. Record outbound work before sending, even on failure."""
from contextlib import contextmanager
from pathlib import Path
import json
import socket
import threading
import time
from urllib.request import build_opener, ProxyHandler, Request

from . import gateway
from .records import read, write


def receipts(ids):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(18)
        client.connect('/run/hotday-receipts.sock')
        client.sendall((json.dumps(ids) + '\n').encode())
        with client.makefile('rb') as stream:
            return json.loads(stream.readline(160000))


# Rates are USD per million tokens. Reject a missing expression, including a gateway
# falling back to its expensive default multiplier for an unpriced model.
TARIFF = {
    'gpt-6-luna': 'len < 272000 ? tier("standard", p * 0.1 + c * 0.5 + cr * 0.01 + cc * 0.125) : tier("context_272000", p * 0.2 + c * 0.75 + cr * 0.02 + cc * 0.25)',
    'gpt-6.2-sol': 'len <= 272000 ? tier("standard", p * 2 + c * 10 + cr * 0.1 + cc * 2.5 + cc12h * 5) : tier("long_context", p * 4 + c * 15 + cr * 0.2 + cc * 5 + cc12h * 10)',
    'models/gemini-3.8-flash': 'now() < date("2027-01-01T00:00:00Z") ? tier("introductory", p * 0.75 + c * 3.75 + cr * 0.075) : tier("standard", p * 1.5 + c * 7.5 + cr * 0.15)',
    'kimi-k3.1-pro': 'tier("ollama_list", p * 2 + c * 10 + cr * 0.2)',
    'models/gemini-nano-banana-2.1': 'tier("standard", p * 1.5 + c * 7.5 + img_o * 30)',
}


def check_prices():
    opener = build_opener(ProxyHandler({}), gateway._NoRedirect())
    def get(path):
        with opener.open('http://127.0.0.1:13541/api/' + path, timeout=8) as response:
            return json.load(response)
    if get('status')['data']['quota_per_unit'] != 500000:
        raise ValueError('billing unit changed')
    data = get('pricing')
    if data['group_ratio'].get('kisger') != 1:
        raise ValueError('billing group changed')
    prices = {m['model_name']: m for m in data['data'] if 'kisger' in m['enable_groups']}
    for model, expression in TARIFF.items():
        rate = prices[model]
        if rate.get('billing_mode') != 'tiered_expr' or rate.get('billing_expr') != expression:
            raise ValueError('review new price before spending on ' + model)
    image = prices['gpt-image-2']
    if any(image.get(k) != v for k, v in dict(model_ratio=2.5, completion_ratio=6,
                                               image_ratio=1.6, quota_type=0).items()) or image.get('billing_mode'):
        raise ValueError('image price changed')


def reservation(payload):
    model = payload['model']
    if model in ('gpt-image-2', 'models/gemini-nano-banana-2.1'):
        return 200_000
    if model not in TARIFF:
        raise RuntimeError('unpriced model refused before sending: ' + model)
    def size(obj):
        if isinstance(obj, dict):
            return sum(size(k)+size(v)+6 for k,v in obj.items())
        if isinstance(obj, list):
            return sum(size(v)+2 for v in obj)
        if isinstance(obj, str) and obj.startswith('data:image/jpeg;base64,'):
            return 8192  # bounded 575px proof
        return len(str(obj).encode('utf-8')) + 3
    units = size(payload) + 2048
    output = payload.get('max_output_tokens') or payload['max_tokens']
    if model == 'gpt-6-luna':
        return units // 4 + output + 5000
    if model == 'models/gemini-3.8-flash':
        # Reserve against the higher post-promotion rate even across the cutoff.
        return 2*units + 8*output + 15000
    return (4*units + 15*output if units+output >= 272000 else 2*units + 10*output) + 20000


class Meter:
    def __init__(self, folder, stage, fetch=receipts, *, limit=3_000_000):
        self.limit = limit
        self.path = Path(folder) / 'requests.json'
        self.events = read(self.path) if self.path.exists() else []
        self.stage = stage
        self.fetch = fetch
        self.lock = threading.RLock()

    def sync(self):
        with self.lock:
            pending = [x for x in self.events if x.get('request_id') and 'micros' not in x]
            if not pending:
                return
            bills = {}
            for row in self.fetch([e['request_id'] for e in pending]):
                if row['type'] == 2:
                    bills.setdefault(row['request_id'], []).append(row)
            for x in pending:
                matches = bills.get(x['request_id'])
                if matches:
                    # Local New API returns 500,000 quota units per US dollar.
                    x.update(micros=sum(int(r['quota']) for r in matches)*2,
                             input_tokens=sum(r['prompt_tokens'] for r in matches),
                             output_tokens=sum(r['completion_tokens'] for r in matches))
                elif 'seconds' in x and 400 <= x.get('http', 0) < 500:
                    # Confirmed unbilled 4xx rejection: release the reservation.
                    x.update(micros=0, input_tokens=0, output_tokens=0)
            write(self.path, self.events)

    def totals(self):
        return dict(requests=len(self.events), pending=sum('micros' not in e for e in self.events),
                    usd=sum(e.get('micros', 0) for e in self.events)/1_000_000)

    @contextmanager
    def request(self, payload):
        model = payload['model']
        reserve = reservation(payload)
        with self.lock:
            outstanding = sum(e.get('micros', e['reserve']) for e in self.events)
            if outstanding + reserve > self.limit or len(self.events) >= 160:
                self.sync()
                outstanding = sum(e.get('micros', e['reserve']) for e in self.events)
                if outstanding + reserve > self.limit or len(self.events) >= 160:
                    raise RuntimeError('issue spending guard stopped further requests')
            entry = dict(model=model, stage=self.stage, start=time.time(), reserve=reserve)
            self.events.append(entry)
            write(self.path, self.events)
        result = {}
        try:
            yield result
        finally:
            with self.lock:
                entry.update(result, seconds=round(time.time()-entry['start'], 3))
                write(self.path, self.events)
                try:
                    count = sum('micros' not in x and 'seconds' in x for x in self.events)
                    if count >= 3 or not any('seconds' not in x for x in self.events):
                        self.sync()
                except (OSError, ValueError, KeyError):
                    # Leave the full reservation in place while the log is unavailable.
                    pass
                print(self.stage, model, self.totals(), flush=True)
