"""Root-only startup step. Keep the billing DSN in volatile storage, outside the publisher."""
import json
import os
from pathlib import Path
import re
import subprocess

os.umask(0o077)
env = json.loads(subprocess.check_output(['/usr/bin/docker','inspect','new-api']))[0]['Config']['Env']
dsn = next(v.split('=',1)[1] for v in env if v.startswith('SQL_DSN='))
user, password, port, db = re.fullmatch(r'([^:]+):(.*?)@tcp\(.*?:(\d+)\)/([^?]+).*', dsn).groups()
base = Path('/run/hotday-billing')
base.mkdir(mode=0o700, exist_ok=True)
tmp = base/'billing.tmp'
tmp.write_text(json.dumps(dict(host='127.0.0.1',port=int(port),user=user,password=password,
                               database=db,press_token=31)))
tmp.replace(base/'billing')
