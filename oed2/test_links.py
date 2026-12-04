from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .links import repair_links
from .pipeline import ROOT
from .render import render_entry


def xml(*records):
    entries = [render_entry(e.encode(), i)[0] for i, e in enumerate(records, 1)]
    return (ROOT + '\n'.join(entries) + '\n</d:dictionary>').encode()


class TestLinkRepair(unittest.TestCase):
    def test_only_confirmed_bare_headwords_replace_unresolved_qualified_links(self):
        data = xml(
            '<e><hg><hw>Azword</hw></hg><sub><bl>sublemma</bl></sub></e>',
            '<e><hg><hw>kept</hw>, <ps>n.</ps></hg></e>',
            '<e><hg><hw>az-</hw></hg></e>',
            '<e><hg><hw>referrer</hw></hg><s4>'
            '<xr><x>azword</x> <ps>v.<hm>2</hm></ps></xr>'
            '<xr><x>kept</x> <ps>n.</ps></xr><xr><x>azword</x></xr>'
            '<xr><x>sublemma</x> <ps>n.</ps></xr>'
            '<xr><x>az-</x> <ps>n.</ps></xr>'
            '<xr><x>azword, made up</x></xr></s4></e>',
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'dictionary.xml'
            path.write_bytes(data)
            report = repair_links(path)
            self.assertEqual(path.read_bytes(), data.replace(b'azword%2C%20v.%C2%B2:', b'azword:'))
            self.assertEqual((report['total'], report['exact'], report['repaired'], report['unresolved']), (6, 2, 1, 3))
            self.assertEqual(report['unresolved_reasons'], {
                'no_primary_headword': 1, 'not_bare': 1, 'no_matching_printed_pos': 1,
            })
            self.assertEqual(repair_links(path)['repaired'], 0)

    def test_accent_distinctions_and_printed_qualifiers(self):
        data = xml(
            '<e><hg><hw>caf&eacu;</hw></hg></e>',
            '<e><hg><hw>refer</hw></hg><xr><x>cafe</x> <ps>n.</ps></xr>'
            '<xr><x>caf&eacu;</x> <ps>v.</ps></xr></e>',
        ).replace(b'caf%C3%A9%2C%20v.', b'caf%C3%A9%2C%20n.')
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'sample.xml'
            path.write_bytes(data)
            report = repair_links(path)
            self.assertEqual(report['repaired'], 0)
            self.assertEqual(report['unresolved'], 2)
            self.assertEqual(path.read_bytes(), data)

    def test_failure_leaves_original_file_and_removes_partial_output(self):
        data = xml('<e><hg><hw>azword</hw></hg></e>',
                   '<e><hg><hw>refer</hw></hg><xr><x>azword</x> <ps>n.</ps></xr>'
                   '<xr><x>malformed</x></xr></e>').replace(b'd:malformed:', b'd:%FF:')
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'source.xml'
            path.write_bytes(data)
            with self.assertRaises(UnicodeDecodeError):
                repair_links(path)
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_only_exact_colliding_affix_routes_to_printed_record(self):
        data = xml(
            '<e><hg><hw>end</hw></hg></e>',
            '<e><hg><hw>-end</hw>, <ps>suffix</ps></hg><s4>Form.</s4></e>',
            '<e><hg><hw>pre-</hw></hg></e>',
            '<e><hg><hw>other</hw></hg><sub><bl>nom</bl></sub></e>',
            '<e><hg><hw>nom-</hw></hg></e>',
            '<e><hg><hw>query</hw></hg><s4><xr><x>-end</x></xr>'
            '<xr><x>end</x></xr><xr><x>pre-</x></xr><xr><x>nom-</x></xr>'
            '<xr><x>-end</x> <ps>suffix</ps></xr></s4></e>',
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'source.xml'
            path.write_bytes(data)
            expected = data.replace(b':d:-end:org.', b':r:oed2-2:org.')
            self.assertNotEqual(data, expected)
            for _ in range(2):
                report = repair_links(path)
                self.assertEqual(path.read_bytes(), expected)
                self.assertEqual((report['total'], report['exact'], report['affix_id_links']), (5, 5, 1))

    def test_duplicated_affix_prefers_substantive_and_leaves_all_variants_ambiguous(self):
        data = xml(
            '<e><hg><hw>az</hw></hg></e>',
            '<ve><hg><hw>az-</hw></hg></ve>',
            '<e><hg><hw>az-</hw></hg><s4>Form.</s4></e>',
            '<e><hg><hw>az-</hw></hg><s4>Form.<q>Evidence.</q></s4></e>',
            '<e><hg><hw>bz</hw></hg></e>',
            '<ve><hg><hw>bz-</hw></hg></ve>',
            '<ve><hg><hw>bz-</hw></hg></ve>',
            '<e><hg><hw>query</hw></hg><xr><x>az-</x></xr><xr><x>bz-</x></xr></e>',
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'source.xml'
            path.write_bytes(data)
            report = repair_links(path)
            self.assertEqual(path.read_bytes(), data.replace(b':d:az-:org.', b':r:oed2-4:org.'))
            self.assertEqual((report['total'], report['exact'], report['affix_id_links']), (2, 2, 1))
