"""Independent trial watchdog. Never submit or replay a newsletter."""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo

BJ = ZoneInfo("Asia/Shanghai")
# Start with the first slot after installation. Historical issues stay untouched.
FIRST = datetime(2026, 12, 28, 19, tzinfo=BJ)
STAGES = {
    'snapshot': '采集或启动检查', 'newsroom': '撰稿与排版', 'chief': '主编审核',
    'recut': '精编与插图', 'briefing': '简报生成', 'archive': '成品归档',
}
BOUNCES = {'deliveryFailed': '收件服务器退信', 'spamRejection': '邮件被拦截',
           'suppressed': '服务商暂停投递'}


def problem(row, age, running):
    delivery = row.get('delivery')
    status = row.get('status')
    if delivery == 'delivered':
        return None
    if delivery in BOUNCES:
        return 'rejected', BOUNCES[delivery], '邮件未能送达。请核对投递记录后再决定是否补发。'
    if delivery in ('unconfirmed', 'accepted', 'sent', 'deferred'):
        if age >= timedelta(minutes=90):
            return 'unknown', '尚未确认送达', '尚未收到最终回执，邮件可能已到达。为避免重复，不会自动补发。'
        return None
    if running and age < timedelta(minutes=90):
        return None
    if delivery == 'failed':
        return 'submit', '邮件提交失败', '本期已制作完成，但提交邮件时出错。'
    if status == 'failed':
        step = (row.get('stages') or [{}])[-1]
        stage = STAGES.get(step.get('name'), '制作')
        if step.get('reason') == 'pdf_verification':
            stage = 'PDF 文字校验'
        return 'production', '制作失败', f'出错环节为{stage}。本期未发出，原始记录已保留。'
    if status in ('scheduled', 'missed') and age >= timedelta(minutes=15):
        return 'startup', '未能按时启动', '未找到本期制作记录，请检查定时任务和启动检查结果。'
    if age >= timedelta(minutes=90):
        return 'timeout', '出刊超时', '制作或邮件提交超过 90 分钟仍未完成，请检查本期运行记录。'
    return None


def check(rows, now, service_state, state, send):
    by_number = {row['number']: row for row in rows}
    for i in range(24, 38):
        number = f'{i:03d}'
        when = FIRST + timedelta(hours=12 * (i - 24))
        age = now - when
        if age < timedelta(0):
            break
        row = by_number.get(number, {'status': 'scheduled'})
        running = age < timedelta(hours=12) and service_state in ('active', 'activating', 'deactivating')
        incident = problem(row, age, running)
        if not incident:
            continue
        kind, title, detail = incident
        marker = state / f'{number}-{kind}.sent'
        if marker.exists():
            continue
        edition = '早刊' if when.hour == 7 else '晚刊'
        subject = f'第 {number} 期全球{edition} · {title}'
        body = (f'HotDay 第 {number} 期全球{edition}原定于北京时间 {when:%m 月 %d 日 %H:%M} 开始制作。'
                f'\n\n{detail}\n\n检查时间为北京时间 {now:%m 月 %d 日 %H:%M}。')
        # systemd serializes this oneshot. Retry on the next tick if SMTP fails.
        send(subject, body)
        marker.write_text(now.isoformat() + '\n')


def main():
    from_ops = Path('/opt/hotday-backup')
    sys.path.insert(0, str(from_ops))
    from notify import notify
    week = Path(os.environ['CREDENTIALS_DIRECTORY']) / 'week'
    state = Path(os.environ['STATE_DIRECTORY'])
    service = subprocess.check_output(
        ['systemctl', 'show', 'hotday-press.service', '-p', 'ActiveState', '--value'],
        text=True, timeout=10).strip()
    check(json.loads(week.read_text())['issues'], datetime.now(BJ), service, state, notify)


if __name__ == '__main__':
    main()
