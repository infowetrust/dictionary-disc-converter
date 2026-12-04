import tempfile
import unittest
from pathlib import Path

from xml.etree import ElementTree as ET

from oed2.pipeline import batches, map_checks, render_file
from oed2.native import D


class SourceRecords(unittest.TestCase):
    def test_first_sidebar_label_and_secondary_spellings(self):
        raw = (b'<e><hg><hw>amber</hw></hg><vfl><vf>reed</vf></vfl></e>'
               b'<e><hg><hw>reed</hw>, <ps>n.<hm>1</hm></ps></hg><s4>1</s4></e>'
               b'<e><hg><hw>reed</hw>, <ps>n.<hm>2</hm></ps></hg><s4>2</s4>'
               b'<qp><q><qt>A reed.</qt></q></qp></e>'
               b'<ve><hg><hw>reed</hw></hg></ve>'
               b'<e><hg><hw>-reed</hw></hg></e>'
               b'<e><hg><hw>reed-</hw></hg></e>')
        with tempfile.TemporaryDirectory() as tmp:
            source, output = (Path(tmp) / name for name in ('sample.sgml', 'sample.xml'))
            source.write_bytes(raw)
            render_file(source, output, jobs=1)
            entries = ET.parse(output).getroot().findall(D+'entry')
        hits = [index for entry in entries for index in entry.findall(D+'index')
                if index.get(D+'value') == 'reed']
        self.assertEqual([hit.get(D+'title') for hit in hits],
                         ['reed, form of amber', 'reed (n.¹)', 'reed', 'reed (variant)'])
        self.assertEqual([hit.get(D+'priority') for hit in hits], ['2', None, None, None])
        self.assertEqual(entries[2].get(D+'title'), 'reed, n.²')
        self.assertEqual(entries[4].find(D+'index').get(D+'title'), '-reed (suffix)')
        self.assertEqual(entries[5].find(D+'index').get(D+'title'), 'reed- (prefix)')
        for entry, label in zip(entries[4:], ['-reed (suffix)', 'reed- (prefix)']):
            self.assertIn(label, [item.get(D+'value') for item in entry.findall(D+'index')])

    def split(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input"
            path.write_bytes(data)
            return [r for batch in batches(path, limit=8) for r in batch]

    def test_all_top_level_types(self):
        a = b'<e st=obs><hg><hw>sample</hw></hg></e>'
        b = b'<ve><hg><hw>sample-alias</hw></hg></ve>'
        self.assertEqual(self.split(a + b), [(1, a), (2, b)])

    def test_truncation_and_unclaimed_bytes(self):
        for src in (b'<e>unfinished', b'<e><e></e>', b'<ve>first</ve>lost'):
            with self.subTest(src=src), self.assertRaises(ValueError):
                self.split(src)

    def test_quotation_loss_and_distinct_order(self):
        raw = b'<s4 num=1><q><qd>1901</qd><qt>blue kettle</qt></q></s4>'
        xml = '<entry><div class="sense s4"><b class="sense-label">1.</b><span class="quotation">1901 blue kettle</span></div></entry>'
        self.assertEqual(map_checks(raw, xml)["quotations"], 1)
        for bad in (xml.replace("1901","1910"), xml.replace("blue kettle","kettle blue"),
                    xml.replace('class="sense s4"', 'class="absent"')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                map_checks(raw, bad)
