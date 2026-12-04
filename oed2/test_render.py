"""Synthetic SGML fixtures. No dictionary entries are needed to run these tests."""
import unittest
from urllib.parse import unquote
import xml.etree.ElementTree as ET

from .render import D, X, configure_glyphs, render_entry


def render(raw, n=19):
    xml, stats = render_entry(raw.encode("ascii"), n)
    return ET.fromstring(xml), stats


def elements(root, cls):
    return [e for e in root.iter() if cls in e.get("class", "").split()]


class RenderTests(unittest.TestCase):
    def test_native_inline_spacing(self):
        raw = ('<e><hg><hw>az</hw> <pr><ph>az</ph></pr></hg>'
               '<q><qd>1900</qd> <a>Writer</a> <w><i>Title</i></w> '
               '<lc>12</lc> <qt>A <i>word</i>.</qt></q></e>')
        root, _ = render(raw)
        # Model the native reader discarding isolated whitespace text nodes.
        for element in root.iter():
            if element.tail and element.tail.isspace():
                element.tail = ''
        self.assertEqual(''.join(elements(root, 'headword-group')[0].itertext()), 'az (az)')
        self.assertEqual(''.join(elements(root, 'quotation')[0].itertext()),
                         '1900 Writer Title 12 A word.')

    def test_numbered_definition_and_historical_evidence(self):
        source = ('<e st=obs><hg><hw>&sm.foobar</hw>, <ps>v.<hm>2</hm></ps></hg> '
                  '<s4 num=3>Demonstrate. <s6 num=b>Repeat.</s6></s4>'
                  '<qp><pqp><q><qd>1700</qd> <a>Example</a> <w>A title</w> '
                  '<qt>Noon <ed>annotated</ed>.</qt></q></pqp>'
                  '<q><qd>1950</qd> <qt>Evening.</qt></q></qp></e>')
        root, info = render(source)
        self.assertEqual(root.get('id'), 'oed2-19')
        self.assertEqual(info['title'], 'foobar, v.²')
        self.assertEqual(info['headwords'], ['foobar'])
        self.assertIn('foobar, v.', info['aliases'])
        self.assertEqual([x.text for x in elements(root, 'sense-label')], ['3.', 'b.'])
        self.assertEqual(len(elements(root, 'sense')), info['senses'])
        self.assertEqual(info['quotations'], 2)
        self.assertEqual([x.text for x in elements(root, 'quote-date')], ['1700', '1950'])
        self.assertIn('Noon [annotated].', ''.join(root.itertext()))

    def test_symbol_channels_and_unknowns(self):
        raw = ('<e><hg><hw>g&aacu.l</hw> <pr><ph>"m&RF9</ph></pr></hg>'
               '<etym><gk>a&gafrown.b</gk> &amp. &unknown.</etym>'
               '<s4><unexpected>keep</unexpected></s4></e>')
        root, info = render(raw)
        self.assertEqual(info['headwords'], ['gál'])
        self.assertIn('(ˈmæɹʎœ)', ''.join(root.itertext()))
        self.assertIn('[αᾶβ & &unknown.]', ''.join(root.itertext()))
        self.assertIn('keep', ''.join(root.itertext()))
        self.assertEqual(info['unknown_tags'], {'unexpected': 1})
        self.assertEqual(info['unknown_entities'], {'unknown': 1})

    def test_multiple_headwords_variants_and_scoped_crosslinks(self):
        raw = ('<ve><hg><hw>azfoo</hw>, <hw>azfou</hw></hg> '
               '<xr><x>new foo</x> <ps>n.<hm>1</hm></ps></xr>'
               '<vfl><vf>azzfoo</vf>, <vf>-fu</vf></vfl>'
               '<sub><bl>azfoo bar</bl></sub></ve>')
        root, info = render(raw)
        keys = [e.get('{'+D+'}value') for e in root.findall('{'+D+'}index')]
        self.assertEqual(keys, ['azfoo', 'azfou', 'azzfoo', 'azfoo bar'])
        self.assertEqual(info['title'], 'azfoo, variant')
        self.assertEqual(info['cross_references'], 1)
        anchor = root.find('.//{'+X+'}a')
        self.assertEqual(unquote(anchor.get('href')), 'x-dictionary:d:new foo, n.¹:org.oed-desktop.second-edition')

    def test_table_fraction_and_implicit_sense_labels(self):
        raw = ('<e><hg><hw>azfas</hw></hg><s3 num=2>Groups</s3>'
               '<sgk num=g>Letter</sgk><s7a num=a>Subdivision</s7a>'
               '<table><l>1.&tab.<i>two</i>&tab.<fr><nu>3</nu><dn>4</dn></fr></l></table>'
               '<par></par><s4>Done.</s4></e>')
        root, _ = render(raw)
        self.assertEqual([x.text for x in elements(root, 'sense-label')], ['**', 'γ.', '(a)'])
        self.assertEqual([''.join(x.itertext()) for x in elements(root, 'table-cell')], ['1.', 'two', '3/4'])
        self.assertEqual(len(root.findall('.//{'+X+'}br')), 1)

    def test_exact_affix_and_constituent_pos_lookups(self):
        _, affix = render('<e><hg><hw>az-</hw>, <ps>prefix<hm>1</hm></ps></hg></e>')
        self.assertTrue({'az-¹', 'az-1'}.issubset(affix['aliases']))
        root, combined = render('<e><hg><hw>azfing</hw>, <hw>-ing</hw>, '
                                '<ps>a. &and. n.<hm>2</hm></ps></hg></e>')
        self.assertEqual(combined['headwords'], ['azfing'])
        self.assertTrue({'azfing, a.', 'azfing, n.²', 'azfing, n.'}.issubset(combined['aliases']))
        self.assertIn('-ing', [hw.text for hw in elements(root, 'headword')])

    def test_private_glyphs_preserve_meaning_and_searchable_plain_text(self):
        configure_glyphs({'egchi': 'glyphs/early-chi.svg', 'sm': 'glyphs/unused.png'})
        self.addCleanup(configure_glyphs)
        root, info = render('<e><hg><hw>azb</hw></hg><s4>&egchi. &sm. &other.</s4></e>')
        glyph = elements(root, 'source-glyph')[0]
        self.assertEqual(glyph.get('src'), 'glyphs/early-chi.svg')
        self.assertIn('Early Greek chi', glyph.get('alt'))
        self.assertIn('[Early Greek chi]', ''.join(root.itertext()))
        self.assertEqual(info['image_entities'], {'egchi': 1})
        self.assertEqual(info['unknown_entities'], {'other': 1})

    def test_private_glyph_paths_stay_local(self):
        self.addCleanup(configure_glyphs)
        for value in ('https://invalid.test/x.svg', '../local.png', '/local.png'):
            with self.subTest(path=value), self.assertRaises(ValueError):
                configure_glyphs({'unknown': value})

    def test_attached_notes_and_date_qualifiers(self):
        raw = ('<e><hg><hw>azb</hw></hg><s4>First.<n>Free-standing.</n></s4>'
               '<s4>See also<n>an inline note</n>.</s4>'
               '<qp><q><qd>&q.1800</qd> <a>M&mc.Sample</a> <lc>&page.3</lc></q></qp></e>')
        root, _ = render(raw)
        self.assertEqual([n.tag for n in elements(root, 'editorial-note')],
                         ['{'+X+'}div', '{'+X+'}span'])
        self.assertIn('See also an inline note.', ''.join(root.itertext()))
        self.assertEqual([e.text for e in root.iter('{'+X+'}sup')], ['?', 'c'])
        self.assertEqual(elements(root, 'quote-location')[0].text, ' ⁋3')

    def test_unbalanced_inline_content_has_an_audit_trail(self):
        root, info = render('<e><hg><hw>azb</hw></hg><s4><i>preserve</s4></e>')
        self.assertEqual(info['repairs'], {'implicit_end_i': 1})
        self.assertIn('preserve', ''.join(root.itertext()))


if __name__ == '__main__':
    unittest.main()
