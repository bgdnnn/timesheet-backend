import unittest
from urllib.parse import quote
from app.utils.files import file_response


class FileHeaderTests(unittest.TestCase):
    def test_unicode_and_control_characters(self):
        for name in ['report.pdf', '合同.pdf', 'training😀.pdf', 'Tirnauca, Bogdan.pdf', 'bad\r\nInjected: x.pdf']:
            with self.subTest(name=name):
                response = file_response(b'%PDF-test', name, 'application/pdf', 'inline')
                header = response.headers['content-disposition']
                header.encode('ascii')
                self.assertIn("filename*=utf-8''"+quote(name,safe=''), header)
                self.assertNotIn('\r', header)
                self.assertNotIn('\n', header)
