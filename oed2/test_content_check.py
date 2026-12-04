from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from .content_check import verify_content


class ArticleContentAudit(unittest.TestCase):
    def test_checks_exact_text_attributes_and_nesting(self):
        ns = b'xmlns:d="http://www.apple.com/DTDs/DictionaryService-1.0.rng" xmlns="http://www.w3.org/1999/xhtml"'
        directive = b'<d:index d:value="sample"/>'
        content = b'<div><b>Some</b> extra&#160;text.<a href="local">Link</a></div>'
        opening = b'<d:entry ' + ns + b' id="oed2-1" d:title="sample">'
        closing = b'</d:entry>'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xml = root / 'sample.xml'
            xml.write_bytes(b'<d:dictionary ' + ns + b'>' + opening + directive +
                            content + closing + b'\n</d:dictionary>')
            body = root / 'Contents/Resources/Body.data'
            body.parent.mkdir(parents=True)

            def pack(entry):
                data = opening + entry + closing
                packed = zlib.compress(data)
                body.write_bytes(bytes(96) + struct.pack('<III', len(packed) + 8,
                                 len(packed) + 4, len(data)) + packed + bytes(4))

            pack(content.replace(b'&#160;', '\xa0'.encode()))
            result = verify_content(xml, root)
            self.assertEqual(result['records'], 1)
            self.assertEqual(result['elements'], 4)
            for changed in (content.replace(b'extra', b'Extra'), content.replace(b'&#160;', b' '),
                            content.replace(b' extra', b'extra'), content.replace(b'local', b'other'),
                            content.replace(b'<b>', b'<span>').replace(b'</b>', b'</span>'),
                            b'<div><b>Some extra&#160;text.<a href="local">Link</a></b></div>'):
                with self.subTest(changed=changed), self.assertRaises(ValueError):
                    pack(changed)
                    verify_content(xml, root)
