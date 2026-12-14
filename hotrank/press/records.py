"""Atomic, per-request checkpoints for a single publisher process."""
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def fingerprint(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(raw).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write(path, data):
    path = Path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as temp:
        try:
            json.dump(data, temp, ensure_ascii=False, indent=2)
            temp.write('\n')
        except Exception:
            Path(temp.name).unlink(missing_ok=True)
            raise
    Path(temp.name).replace(path)


def checkpoint(folder, job, client):
    path = folder / 'responses' / (fingerprint(job) + '.json')
    if not path.exists():
        result = client(**job)
        write(path, result)
    return read(path)
