from email.parser import BytesParser
from email.policy import SMTP
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pypdf import PdfWriter

from hotrank.press import trial_mail
from hotrank.press.records import write
from hotrank.press.mail_preview import browser_preview, preview_message


class MailPreview(unittest.TestCase):
    def setUp(self):
        self.digest = dict(number='009', slot='morning', date='2026-12-18')
        self.metrics = dict(self.digest, articles=1, pages=2, cutoff='2026-12-18T09:01:46+08:00',
                            elapsed_s=120, usd=0.15, pending=0, warnings=[])
        self.digest['items'] = [dict(title='A < B', section='数字生活', sentence='<script>test</script>',
                                     sources=[dict(name='A & B', url='https://example.org/a?a=1&b=2'),
                                              dict(name='C', url='https://example.org/b')])]

    def build(self):
        return preview_message(self.digest, self.metrics, b'%PDFtest', b'\xff\xd8test', b'\x89PNGtest',
                               'news@example.org', 'receiver@example.net')

    def test_no_illustration_keeps_first_page_out_of_email_body(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            folder = home/'issues'/self.metrics['number']
            self.metrics['run'] = 'base'
            write(folder/'base/briefing/digest.json', self.digest)
            pdf = PdfWriter()
            pdf.add_blank_page(width=600, height=800)
            path = folder/'HotDay-009.pdf'
            pdf.write(path)
            cfg = dict(user='news@example.org', recipient='receiver@example.net')
            msg = trial_mail.message(home, self.metrics, cfg)
            html = msg.get_body(('html',)).get_content()
            self.assertIn('A &lt; B</a>', html)
            self.assertNotIn('class="stack', html)
            self.assertEqual([p.get_content_type() for p in msg.walk()
                              if p.get_content_maintype() == 'image'], ['image/png'])
            self.assertEqual([p.get_content() for p in msg.iter_attachments()], [path.read_bytes()])

    def test_message_roundtrip(self):
        msg = BytesParser(policy=SMTP).parsebytes(self.build().as_bytes(policy=SMTP))
        self.assertEqual([p.get_content_type() for p in msg.walk()], [
            'multipart/mixed', 'multipart/alternative', 'text/plain', 'multipart/related',
            'text/html', 'image/jpeg', 'image/png', 'application/pdf'])
        self.assertEqual([p.get_content() for p in msg.iter_attachments()], [b'%PDFtest'])
        html = msg.get_body(('html',)).get_content()
        self.assertIn('A &lt; B', html)
        self.assertNotIn('<script>', html)
        self.assertIn('href="https://example.org/a?a=1&amp;b=2"', html)
        self.assertIn('href="https://example.org/b"', html)
        for src in self.digest['items'][0]['sources']:
            self.assertIn(src['url'], msg.get_body(('plain',)).get_content())
        for p in msg.walk():
            if p.get_content_maintype() == 'image':
                self.assertIn('cid:' + p['Content-ID'][1:-1], html)
        proof = browser_preview(msg)
        self.assertNotIn('cid:', proof)
        self.assertEqual(proof.count('src="data:image/'), 2)

    def test_refuse_invalid_sources_and_mismatched_issue(self):
        for invalid in ['javascript:alert(1)', 'file:///tmp/a', 'https://name@host/path']:
            self.digest['items'][0]['sources'][1]['url'] = invalid
            with self.assertRaisesRegex(ValueError, 'URL'):
                self.build()
        self.digest['items'][0]['sources'] = []
        with self.assertRaisesRegex(ValueError, 'source'):
            self.build()
        self.digest['number'] = '010'
        with self.assertRaisesRegex(ValueError, 'digest'):
            self.build()

    def test_feature_flows_to_available_width(self):
        title = '欧盟要给 TikTok 刷不完的视频设限'
        self.digest['items'][0]['title'] = title
        html = self.build().get_body(('html',)).get_content()
        self.assertIn(title + '</a>', html)
        self.assertNotIn('text-wrap:balance', html)
        self.assertNotIn('white-space:nowrap', html)
        self.assertNotIn('max-width:36em', html)
