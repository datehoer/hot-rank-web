"""Check the deployed environment without crawling, calling a model or sending email."""
import os
from pathlib import Path
import shutil

from deploy.press.check_fonts import check_bfrange_restore, check_cmap_coverage
from hotrank.press import meter, trial_mail
from hotrank.press.trial_schedule import FIRST, END, scheduled
from datetime import datetime, timedelta

home = Path.home()
assert home == Path('/var/lib/hotday-press')
assert os.access(home, os.W_OK) and (home/'archive').is_dir()
assert all(os.environ.get(k) for k in ('PRESS_API_KEY', 'HOTDAY_WRITE_TOKEN', 'HOTDAY_API_URL'))
assert os.environ['PRESS_BASE_URL'] == 'http://127.0.0.1:13541/v1'
assert os.environ['HOTDAY_API_URL'] == 'http://127.0.0.1:7547'
assert all(shutil.which(t) for t in ('node','pdftoppm',os.environ['PRESS_CHROMIUM']))
trial_mail.check(trial_mail.config())
assert Path(trial_mail.__file__).with_name('hotday-avatar.png').is_file()
meter.check_prices()
assert meter.receipts(['trial-connectivity-check']) == []
first = FIRST
assert [scheduled(first+timedelta(hours=12*i))[0] for i in range(14)] == [f'{i:03d}' for i in range(24,38)]
assert END == first+timedelta(days=7) and scheduled(END) is None
assert scheduled(first-timedelta(seconds=1)) is None
check_cmap_coverage()
check_bfrange_restore()
print('HotDay preflight passed: 14 slots, pricing, receipts, print tools, fonts and mail config')
