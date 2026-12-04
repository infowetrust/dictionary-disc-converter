import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from oed2.corpus_check import verify_corpus


class NativeBodyAudit(unittest.TestCase):
    def test_record_level_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sgml = root / 'source'
            sgml.write_bytes(b'<e><s4><q>sample</q></s4></e><ve>variant</ve>')
            body = root / 'Contents/Resources/Body.data'
            body.parent.mkdir(parents=True)

            def write(records):
                contents = bytearray(96)
                for entry in records:
                    encoded = zlib.compress(entry)
                    contents.extend(struct.pack('<III', len(encoded)+8, len(encoded)+4, len(entry)))
                    contents.extend(encoded)
                contents.extend(bytes(4))
                body.write_bytes(contents)

            first = b'<d:entry id="oed2-1"><div class="sense s4"><div class="quotation">sample</div></div></d:entry>'
            second = b'<d:entry id="oed2-2">variant</d:entry>'
            write([first, second])
            self.assertEqual(verify_corpus(sgml, root), {'records':2, 'senses':1, 'quotations':1})
            for wrong in ([first], [second, first], [first.replace(b'quotation', b'absent'), second]):
                with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                    write(wrong)
                    verify_corpus(sgml, root)
