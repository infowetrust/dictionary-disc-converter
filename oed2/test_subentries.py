"""Synthetic fixtures for grouped compounds in historical dictionary typography."""
import unittest
import xml.etree.ElementTree as ET

from .render import D, X, render_entry


def sample(sub, quotations='', head='amber'):
    raw = f'<e><hg><hw>{head}</hw></hg><s4>{sub}</s4><qp>{quotations}</qp></e>'
    xml, _ = render_entry(raw.encode(), 1)
    root = ET.fromstring(xml)
    keys = {e.get('{'+D+'}value') for e in root.findall('{'+D+'}index')}
    printed = [''.join(e.itertext()) for e in root.iter('{'+X+'}b') if e.get('class') == 'lemma']
    return keys, printed


class CompoundIndex(unittest.TestCase):
    def test_shared_head_confirmed_in_quotation(self):
        keys, printed = sample('<sub><bl>amber case</bl>, <bl>box</bl>, <bl>vase</bl></sub>',
                               '<q><qt>The *amber boxes and the amber vase.</qt></q>')
        self.assertIn('amber box', keys)
        self.assertIn('amber vase', keys)
        self.assertNotIn('box', keys)
        self.assertNotIn('vase', keys)
        self.assertEqual(printed, ['amber case', 'box', 'vase'])

    def test_no_guessed_phrase_from_a_different_quotation(self):
        keys, printed = sample('<sub><bl>amber case</bl>, <bl>chamber</bl></sub>',
                               '<q><qt>amber</qt></q><q><qt>chamber</qt></q>')
        self.assertNotIn('amber chamber', keys)
        self.assertNotIn('chamber', keys)
        self.assertIn('chamber', printed)

    def test_retain_explicit_alternatives_and_independent_definitions(self):
        keys, _ = sample('<sub><bl>amber box</bl>, <bl>amber jar</bl>, <bl>amberite</bl></sub>'
                         '<sub><bl>rubric</bl>, a marking. Hence <bl>ruby</bl>.</sub>')
        for spelling in ['amber box', 'amber jar', 'amberite', 'rubric', 'ruby']:
            self.assertIn(spelling, keys)
        self.assertNotIn('amber amberite', keys)

    def test_possessives_compound_modifier_and_source_hyphenation(self):
        keys, _ = sample("<sub><bl>amber's home</bl>, <bl>house</bl></sub>"
                         "<sub><bl>amber-glass case</bl>, <bl>box</bl></sub>",
                         "<q><qt>The amber's-house and an amber-glass box.</qt></q>")
        self.assertIn("amber's-house", keys)
        self.assertIn('amber-glass box', keys)
        self.assertNotIn('house', keys)
        self.assertNotIn('box', keys)
