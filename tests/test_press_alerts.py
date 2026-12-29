import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

from deploy.press.alerts import check, FIRST


class TestAlerts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.send = Mock()
        self.row = dict(number='024', status='failed', delivery='waiting',
                        stages=[dict(name='newsroom', reason='pdf_verification', error='SENSITIVE')])

    def tick(self, minutes, service='failed'):
        check([self.row], FIRST + timedelta(minutes=minutes), service, self.state, self.send)

    def test_final_failure_notifies_once_without_diagnostic_text(self):
        self.tick(7, 'activating')
        self.tick(12, 'active')
        self.send.assert_not_called()
        self.tick(17)
        self.tick(22)
        self.send.assert_called_once()
        title, body = self.send.call_args.args
        self.assertIn('024', title)
        self.assertIn('晚刊', title)
        self.assertIn('PDF 文字校验', body)
        self.assertNotIn('SENSITIVE', body)

    def test_recovered_retry_and_past_or_future_editions(self):
        self.row.update(status='ready', delivery='delivered')
        check([dict(number=n,status='failed') for n in ('009','023','025','038')] + [self.row],
              FIRST + timedelta(hours=2), 'inactive', self.state, self.send)
        self.send.assert_not_called()

    def test_last_morning_and_end_of_watch(self):
        self.assertEqual(FIRST.isoformat(), '2026-12-28T19:00:00+08:00')
        delivered = [dict(number=f'{i:03d}', delivery='delivered') for i in range(24, 37)]
        rows = delivered + [dict(self.row, number='037'), dict(self.row, number='038')]
        last = FIRST + timedelta(hours=13*12)
        check(rows, last - timedelta(minutes=1), 'inactive', self.state, self.send)
        self.send.assert_not_called()
        check(rows, last + timedelta(minutes=17), 'failed', self.state, self.send)
        check(rows, last + timedelta(hours=13), 'inactive', self.state, self.send)
        self.send.assert_called_once()
        title, body = self.send.call_args.args
        self.assertIn('037 期全球早刊', title)
        self.assertIn('01 月 04 日 07:00', body)

    def test_preflight_failure_or_missing_job(self):
        self.row.update(status='scheduled')
        self.tick(12)
        self.send.assert_not_called()
        self.tick(17)
        self.assertIn('未能按时启动', self.send.call_args.args[0])

    def test_ambiguous_delivery_and_late_rejection(self):
        self.row.update(status='ready', delivery='unconfirmed')
        self.tick(20)
        self.send.assert_not_called()
        self.tick(92)
        self.tick(97)
        self.send.assert_called_once()
        self.assertIn('尚未确认', self.send.call_args.args[0])
        self.row.update(delivery='deliveryFailed')
        self.tick(102)
        self.tick(107)
        self.assertEqual(self.send.call_count, 2)
        self.assertIn('退信', self.send.call_args.args[0])

    def test_retry_alert_when_ops_smtp_fails(self):
        self.row.update(status='ready', delivery='failed')
        self.send.side_effect = [OSError(), None]
        with self.assertRaises(OSError):
            self.tick(12)
        self.tick(17)
        self.tick(22)
        self.assertEqual(self.send.call_count, 2)
        self.assertIn('提交失败', self.send.call_args.args[0])

    def test_no_notice_while_production_is_healthy(self):
        self.row.update(status='newsroom')
        self.tick(42,'active')
        self.send.assert_not_called()
        self.tick(92,'active')
        self.assertIn('超时', self.send.call_args.args[0])
