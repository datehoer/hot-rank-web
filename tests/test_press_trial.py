import csv
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from hotrank.press import gateway, meter, trial, trial_mail, trial_status
from hotrank.press.records import write
from hotrank.press.trial_source import BJ


class Trial(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_finite_beijing_calendar(self):
        start = datetime(2026, 12, 28, 11, tzinfo=timezone.utc)
        self.assertIsNone(trial.scheduled(datetime(2026, 12, 25, 19, tzinfo=BJ)))
        self.assertIsNone(trial.scheduled(start-timedelta(minutes=1)))
        for n in range(14):
            when = start + timedelta(hours=12*n)
            expected = (f'{24+n:03d}', ('evening','morning')[n%2])
            self.assertEqual(trial.scheduled(when), expected)
            self.assertEqual(trial.scheduled(when+timedelta(minutes=52)), expected)
            self.assertEqual(trial.scheduled(when+timedelta(hours=3, seconds=-1)), expected)
            self.assertIsNone(trial.scheduled(when+timedelta(hours=3)))
        self.assertEqual(trial.scheduled(datetime(2027, 1, 1, 7, tzinfo=BJ)), ('031', 'morning'))
        self.assertEqual(trial.scheduled(datetime(2027, 1, 4, 7, tzinfo=BJ)), ('037', 'morning'))
        self.assertIsNone(trial.scheduled(start+timedelta(days=7)))
        self.assertIsNone(trial.scheduled(datetime(2027,12,19,7,tzinfo=BJ)))

    def test_undisclosed_gemini_tariff_fails_before_network(self):
        for model in ('models/gemini-4-carbon','models/gemini-4-hydrogen','other'):
            with self.assertRaises(RuntimeError):
                meter.reservation(dict(model=model, max_tokens=100, messages=[]))

    def test_reserve_concurrent_and_unbilled_work_on_restart(self):
        model = {'model':'gpt-image-2'}
        with self.assertRaisesRegex(RuntimeError,'guard'):
            m = meter.Meter(self.root,'art',lambda ids:[],limit=350000)
            with m.request(model):
                with m.request(model):
                    self.fail('overspent on parallel work')
        self.assertEqual(m.totals()['pending'],1)
        m = meter.Meter(self.root,'art',lambda ids:[],limit=350000)
        with self.assertRaisesRegex(RuntimeError,'guard'):
            with m.request(model):
                self.fail('unconfirmed spend vanished')

    def test_unbilled_429_releases_reservation_for_next_request(self):
        from io import BytesIO
        from urllib.error import HTTPError

        payload = dict(model='gpt-6.2-sol', max_output_tokens=3500)
        cap = meter.reservation(payload)
        m = meter.Meter(self.root, 'newsroom', lambda ids: [], limit=cap)
        error = HTTPError('https://example.org', 429, 'rejected',
                          {'X-Oneapi-Request-Id': 'test-request-429'}, BytesIO())
        with (patch.object(gateway, 'meter', m),
              patch.object(gateway, '_credentials', return_value=('https://example.org', 'dummy')),
              patch.object(gateway, 'build_opener') as opener):
            opener.return_value.open.side_effect = error
            with self.assertRaisesRegex(gateway.ModelError, 'HTTP 429'):
                gateway._post('/responses', payload)
        self.assertEqual(m.events[0]['request_id'], 'test-request-429')
        self.assertEqual(m.totals(), dict(usd=0, requests=1, pending=0))
        after_restart = meter.Meter(self.root, 'newsroom', lambda ids: [], limit=cap)
        with after_restart.request(payload):
            self.assertEqual(len(after_restart.events), 2)

    def test_receipt_wins_over_rejection_and_unknown_failures_remain_pending(self):
        bill = dict(request_id='billed', type=2, quota=500, prompt_tokens=100, completion_tokens=10)
        m = meter.Meter(self.root, 'newsroom', lambda ids: [bill] if 'billed' in ids else [])
        for event in (dict(request_id='billed', http=429), dict(http=429),
                      dict(request_id='unknown', http=502)):
            with m.request(dict(model='gpt-6-luna', max_output_tokens=100)) as current:
                current.update(event)
        self.assertEqual(m.totals(), dict(usd=0.001, requests=3, pending=2))

    def test_debit_matched_once_by_request_id(self):
        r = dict(request_id='x',type=2,quota=4999,prompt_tokens=120,completion_tokens=8)
        m = meter.Meter(self.root,'art',lambda ids:[r,dict(r,request_id='z'),dict(r,type=5)])
        with m.request({'model':'gpt-image-2'}) as e:
            e['request_id']='x'
        m.sync()
        self.assertEqual(m.totals(),dict(usd=0.009998,requests=1,pending=0))

    def test_failed_request_keeps_receipt(self):
        m = meter.Meter(self.root,'proof',lambda ids:[])
        with self.assertRaises(gateway.ModelError):
            with m.request(dict(model='gpt-6.2-sol',max_output_tokens=90)) as event:
                event['request_id']='test'
                raise gateway.ModelError('cut short')
        self.assertEqual(m.events[0]['request_id'],'test')
        self.assertIn('seconds',m.events[0])

    def mail(self,number):
        cfg = dict(endpoint='https://' + trial_mail.RELAY, user=trial_mail.SENDER, key='a'*64, recipient='a@example.org')
        write(self.root/'mail',cfg)
        folder=self.root/'issues'/number
        when=datetime(2026,12,28,19,tzinfo=BJ)+timedelta(hours=(int(number)-24)*12)
        edition=dict(number=number, slot='morning' if when.hour==7 else 'evening', date=when.date().isoformat())
        write(folder/'final/briefing/digest.json',dict(**edition,items=[
            dict(title='标题',section='科技',sentence='正文。',sources=[{'name':'媒体','url':'https://example.org/'}])]))
        (folder/f'HotDay-{number}.pdf').write_bytes(b'%PDF-1.7')
        metrics=dict(**edition,status='ready',delivery='waiting',started=when.timestamp(),
                     run='final',pages=28,articles=1,cutoff=when.isoformat(),
                     elapsed_s=600,pending=0,usd=1.2,warnings=[])
        write(folder/'metrics.json',metrics)
        self.enterContext(patch.object(trial_mail, 'cover_image', return_value=b'\xff\xd8test'))
        self.enterContext(patch.dict(os.environ,CREDENTIALS_DIRECTORY=str(self.root)))
        self.enterContext(patch.object(trial_mail,'check'))
        return cfg,metrics

    def test_weekly_summary_and_single_attachment(self):
        cfg, metrics = self.mail('037')
        write(self.root/'issues/023/metrics.json', dict(metrics, number='023', usd=9.99))
        msg=trial_mail.message(self.root,metrics,cfg)
        for fmt in ('html','plain'):
            body = msg.get_body((fmt,)).get_content()
            self.assertIn('一周试运行小结', body)
            self.assertIn('$1.200000', body)
            self.assertNotIn('$9.990000', body)
            self.assertIn('本期，投递结果另记', body)
        self.assertIn('全球早刊', str(msg['Subject']))
        self.assertNotIn('HTML 试读', str(msg['Subject']))
        self.assertEqual([a.get_filename() for a in msg.iter_attachments()],['HotDay-037-2027-01-04.pdf'])

    def test_mail_rejects_wrong_number_slot_or_cutoff_before_submit(self):
        cfg, metrics = self.mail('024')
        msg = trial_mail.message(self.root, metrics, cfg)
        self.assertIn('全球晚刊', str(msg['Subject']))
        self.assertNotIn('一周试运行小结', msg.get_body(('plain',)).get_content())
        with patch.object(trial_mail, 'relay') as send:
            for change in (dict(number='023'), dict(number='025'), dict(slot='morning'),
                           dict(cutoff='2026-12-28T22:00:00+08:00'), dict(status='failed')):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    trial_mail.deliver(self.root, dict(metrics, **change))
            send.assert_not_called()

    def test_no_retry_of_ambiguous_mail(self):
        cfg,m=self.mail('024')
        with patch.object(trial_mail, 'relay',side_effect=TimeoutError()) as send:
            with self.assertRaises(TimeoutError):
                trial_mail.deliver(self.root,m)
            with self.assertRaises(RuntimeError):
                trial_mail.deliver(self.root,m)
            self.assertEqual(send.call_count,1)
            self.assertEqual(m['delivery'],'unconfirmed')

    def test_no_duplicate_after_success_and_delivery_receipt(self):
        cfg,m=self.mail('024')
        with patch.object(trial_mail, 'relay',return_value={'id':'cf-id'}) as send:
            trial_mail.deliver(self.root,m)
            trial_mail.deliver(self.root,m)
            self.assertEqual(send.call_count,1)
            self.assertEqual(send.call_args.args[1:3],('POST','/send/024'))
            self.assertEqual(m['delivery'],'accepted')
            self.assertGreater(m['mail_bytes'],0)
            self.assertEqual(m['mail_usd'],0)
            trial_status.reconcile(self.root,[dict(number='024',id='wrong',status='delivered',at='2026-12-28T19:14:05+08:00')])
            self.assertEqual(json.loads((self.root/'issues/024/metrics.json').read_text())['delivery'],'accepted')
            trial_status.reconcile(self.root,[dict(number='024',id='cf-id',status='delivered',at='2026-12-28T19:14:05+08:00')])
            week=json.loads((self.root/'week.json').read_text())
            self.assertEqual(len(week['issues']),14)
            self.assertEqual(week['model_usd'],1.2)
            self.assertEqual(week['issues'][0]['start_to_delivery_s'],845)
            self.assertEqual(week['delivery']['delivered'],1)
            self.assertIn('cf-id',(self.root/'trial.csv').read_text())
            m.update(number='009')
            with self.assertRaises(ValueError):
                trial_mail.deliver(self.root,m)

    def test_delivery_rejected_before_submit_can_retry(self):
        cfg,m=self.mail('024')
        with patch.object(trial_mail,'check',side_effect=OSError()), patch.object(trial_mail,'relay') as send:
            with self.assertRaises(OSError):
                trial_mail.deliver(self.root,m)
            send.assert_not_called()
            self.assertEqual(m['delivery'],'failed')
            self.assertFalse((self.root/'issues/024/outbox.lock').exists())

    def test_trial_summary_excludes_preview_and_keeps_failed_delivery(self):
        cfg,m=self.mail('024')
        write(self.root/'issues/009/metrics.json',dict(m,number='009',usd=6.57))
        previous = dict(m, number='023', date='2026-12-25', usd=1.85,
                        delivery='accepted', provider_id='old', cutoff='2026-12-25T19:00:00+08:00')
        path = self.root/'issues/023/metrics.json'
        write(path, previous)
        for state in ('deferred','deliveryFailed'):
            write(self.root/'issues/024/metrics.json',dict(m,delivery='accepted',provider_id='known'))
            trial_status.reconcile(self.root,[
                dict(number='023',id='old',status='delivered',at='2026-12-25T19:14:05+08:00'),
                dict(number='024',id='known',status=state,at='2026-12-28T19:14:05+08:00')])
            self.assertEqual(json.loads(path.read_text()), previous)
            week=json.loads((self.root/'week.json').read_text())
            self.assertEqual(week['model_usd'],1.2)
            self.assertEqual(week['delivery'][state],1)
            self.assertEqual([row['number'] for row in week['issues']], [f'{n:03d}' for n in range(24,38)])
        with (self.root/'trial.csv').open(encoding='utf-8-sig', newline='') as stream:
            rows = {r['number']:r for r in csv.DictReader(stream)}
        self.assertEqual(rows['023']['scheduled_at'], '2026-12-25T19:00:00+08:00')
        self.assertEqual(rows['024']['scheduled_at'], '2026-12-28T19:00:00+08:00')
        self.assertEqual(rows['037']['scheduled_at'], '2027-01-04T07:00:00+08:00')

    def test_noto_readback_maps_radicals_only_for_noto_sc(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
        from hotrank.press.layout.verify import _restore_text
        writer = PdfWriter()
        page = writer.add_blank_page(width=100,height=100)
        fonts = DictionaryObject()
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'):fonts})
        for name in ('/Subset+NotoSerifCJKsc-Regular', '/Other'):
            cmap = DecodedStreamObject()
            cmap.set_data(b'<01> <2F3E>\n<02> <2EDC>\n<03> <2215>\n')
            descriptor = DictionaryObject({NameObject('/FontName'):NameObject(name)})
            fonts[NameObject(name)]=DictionaryObject({
                NameObject('/FontDescriptor'):descriptor,NameObject('/ToUnicode'):cmap})
        _restore_text(writer, {'title':'户/飞'})
        self.assertEqual(fonts['/Subset+NotoSerifCJKsc-Regular']['/ToUnicode'].get_data(),
                         b'<01> <6237>\n<02> <98DE>\n<03> <002F>\n')
        self.assertIn(b'<03> <2215>',fonts['/Other']['/ToUnicode'].get_data())

    def test_preflight_refuses_changed_gateway_tariff(self):
        data = {'group_ratio':{'kisger':1},'data':[
            dict(model_name=k,enable_groups=['kisger'],billing_expr=v,billing_mode='tiered_expr')
            for k,v in meter.TARIFF.items()]+[dict(model_name='gpt-image-2',enable_groups=['kisger'],
            model_ratio=2.5,completion_ratio=6,image_ratio=1.6,quota_type=0)]}
        def get(url,timeout):
            import io
            return io.BytesIO(json.dumps(data if url.endswith('pricing') else
                                        {'data':{'quota_per_unit':500000}}).encode())
        with patch.object(meter,'build_opener') as op:
            op.return_value.open.side_effect=get
            meter.check_prices()
            data['data'][0].pop('billing_expr')
            with self.assertRaises(ValueError):
                meter.check_prices()
