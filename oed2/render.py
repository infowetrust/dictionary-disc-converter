"""Render a single early OED2 CD SGML record as a native Apple dictionary entry.

The caller supplies the source ordinal. There is no corpus state. See
CHARACTERS-NOTICE.txt for the two historical character mapping sources.
"""
from __future__ import annotations

from collections import Counter
from html import escape
import json
from pathlib import Path, PurePosixPath
import re
import unicodedata
from urllib.parse import quote

D = "http://www.apple.com/DTDs/DictionaryService-1.0.rng"
X = "http://www.w3.org/1999/xhtml"
SYMBOLS = json.loads(Path(__file__).with_name("characters.json").read_text(encoding="utf-8"))
TAG = re.compile(r"<(/?)([a-z][a-z0-9]*)([^<>]*)>", re.I)
ATTR = re.compile(r"""(\w+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s/>]+))""")
ENTITY = re.compile(r"&([a-zA-Z0-9#_-]+)\.")
GREEK = str.maketrans(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz",
    "ΑΒΞΔΕΦΓΗΙϚΚΛΜΝΟΠΘΡΣΤΥVΩΧΨΖαβξδεφγηιςκλμνοπθρστυvωχψζ",
)
# The legacy font places IPA glyphs in ASCII slots. TNRPHON's outline for
# 9 is the open-mid rounded vowel œ; { is the close-mid vowel ø.
IPA = str.maketrans({
    '"': 'ˈ', '%': 'ˌ', '&': 'æ', '3': 'ɜ', '6': 'ɐ', '9': 'œ', ':': 'ː', ';': 'ː',
    '@': 'ə', 'A': 'ɑ', 'B': 'β', 'C': 'ç', 'D': 'ð', 'E': 'ɛ', 'F': 'ʎ',
    'G': 'ɣ', 'H': 'ɥ', 'I': 'ɪ', 'J': 'ɲ', 'K': 'ʁ', 'L': 'ɬ', 'M': 'ɯ', 'N': 'ŋ',
    'O': 'ɔ', 'P': 'ɸ', 'Q': 'ɒ', 'R': 'ɹ', 'S': 'ʃ', 'T': 'θ', 'U': 'ʊ',
    'V': 'ʌ', 'X': 'χ', 'Y': 'ʏ', 'Z': 'ʒ', '?': 'ʔ', '{': 'ø', '~': '\u0303',
})
SUPERSCRIPT = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
SUPER_DIGITS = '⁰¹²³⁴⁵⁶⁷⁸⁹'
BASE_DIGITS = str.maketrans(SUPER_DIGITS, '0123456789')
POS_PART = re.compile(r'(?:[A-Za-z]+\. *)+(?:[' + SUPER_DIGITS + r']+)?$')
INDEX_STRESS = str.maketrans("", "", "ˈˌ")
# Dictionary.app drops whitespace-only XML text nodes between inline elements.
# Move an existing word space into the next text run, where WebKit retains it.
# Match only our own emitted XHTML, after all SGML text has been escaped.
INLINE_WORD_SPACE = re.compile(r'(?<=>) ((?:<(?:a|b|i|span|sup|sub)(?=[ >])[^<>]*>)+)(?=[^<\s])')
SENSES = set("s0 s1 s2 s3 s4 s5 s6 s7a s7n sgk sn".split())
STATUS = {"obs": "†", "ali": "‖", "err": "¶", "spu": "¶"}
WRAP = {
    "hg": ('span', 'headword-group'), "hw": ('b', 'headword'),
    "ps": ('i', 'part-of-speech'), "hm": ('sup', 'homograph'),
    "a": ('span', 'quote-author small-caps'), "w": ('i', 'quote-work'),
    "ba": ('span', 'quote-author small-caps'), "qd": ('b', 'quote-date'),
    "qt": ('span', 'quote-text'), "lc": ('span', 'quote-location'),
    "q": ('div', 'quotation'), "qp": ('div', 'quotation-group'),
    "pqp": ('div', 'quotation-subgroup'), "qla": ('i', 'usage-label'),
    "bl": ('b', 'lemma'), "sub": ('span', 'subentry'), "vf": ('b', 'variant'),
    "vfl": ('span', 'variant-list'), "vd": ('span', 'variant-date'),
    "il": ('i', ''), "xi": ('i', ''), "cf": ('i', ''), "i": ('i', ''),
    "tt": ('i', ''), "s": ('i', ''), "r": ('span', 'roman'),
    "b": ('b', ''), "la": ('i', 'usage-label'), "fq": ('sup', 'frequency'),
    "in": ('sub', ''), "su": ('sup', ''), "sc": ('span', 'small-caps'),
    "ss": ('span', 'sans-serif'), "ssb": ('b', 'sans-serif'),
    "ssi": ('i', 'sans-serif'), "cb": ('div', 'indented'),
    "db": ('div', 'definition-block'), "p": ('div', 'paragraph'),
    "gr": ('i', 'grammar'),
    "pr": ('span', 'pronunciation'), "ph": ('span', 'phonetics'),
    "gk": ('span', 'greek'), "etym": ('span', 'etymology'), "et": ('span', 'etymology'),
    "ed": ('span', 'editorial'), "ov": ('span', 'overline'), "co": ('sup', ''),
    "cu": ('sub', ''), "bo": ('sup', ''), "bu": ('sub', ''), "dn": ('sub', ''),
    "nu": ('sup', ''), "fr": ('span', 'fraction'), "frac": ('span', 'fraction'),
    "xhd": ('div', 'table-heading'), "verse": ('div', 'verse'), "l": ('div', 'table-row'), "col": ('div', 'table-column'), "table": ('div', 'table'),
    "qig": ('span', 'quotation-label'), "qsn": ('b', 'quotation-label'),
    "xid": ('b', 'quotation-identifier'), "xs": ('span', 'reference-sense'),
    "nobr": ('span', 'no-break'),
}
TRANSPARENT = set("bch bib chem dat form pi pt rx xd xr e ve".split())
DELIMITERS = {"pr": ("(", ")"), "etym": ("[", "]"), "et": ("[", "]"), "ed": ("[", "]")}


# Each worker can reference private glyph images built from that user's CD.
# Unicode equivalents always take priority. The no-assets configuration is
# deterministic and preserves every undecoded token visibly.
_GLYPHS = {}
_RICH = re.compile(r'&(22n|dubh|mc|q)\.')


GLYPH_DESCRIPTIONS = {
    "4d": "historical quire signature", "Car": "C with a curved arrow above",
    "Ubox": "boxed capital U", "bcop1": "first historical copper symbol",
    "bcop2": "second historical copper symbol", "benchm": "Ordnance Survey bench mark",
    "burman": "Burmese punctuation mark", "congr": "approximately equal",
    "cursived": "cursive d", "duplong1": "duplex longa, form 1",
    "duplong2": "duplex longa, form 2", "fac": "historical factorial sign",
    "huncU": "half-uncial U", "longmord": "long mordent", "mbwvow": "retracted vowel sign",
    "mord": "mordent", "mostra": "musical custos", "nono": "historical abbreviation no",
    "nowy": "line with a central circular projection", "oldsemibr1": "first mensuration sign",
    "oldsemibr2": "second mensuration sign", "ormg": "Orm's letter g", "pharyng": "pharyngeal sound sign",
    "ragr": "blackletter ragged r", "repetn": "musical repetition sign",
    "sigmatau": "sigma-tau ligature", "sqquav": "semiquaver", "swast": "swastika",
    "tie": "musical tie", "tittle": "three-dot abbreviation mark",
    "uncU": "uncial U", "versicle1": "versicle sign",
}


def glyph_description(key):
    if key in GLYPH_DESCRIPTIONS:
        return GLYPH_DESCRIPTIONS[key]
    historical = re.fullmatch(r'(eg|elat|sem|para)([A-Za-z]*?)([0-9]*)', key)
    if historical:
        family, name, form = historical.groups()
        label = {'eg': 'Early Greek ', 'elat': 'Early Latin ', 'sem': 'Early Semitic ',
                 'para': 'Paragraph sign'}[family] + name
        return label + (f', form {form}' if form else '')
    return f'Source symbol {key}'


def configure_glyphs(mapping=None):
    """Set per-process {entity: {src: relative file, alt: description}} assets."""
    global _GLYPHS, _RICH
    configured = {}
    for key, value in (mapping or {}).items():
        if key in SYMBOLS:
            continue
        if not re.fullmatch(r'[A-Za-z0-9_-]+', key):
            raise ValueError(f'Invalid glyph entity name: {key!r}')
        src = value if isinstance(value, str) else value['src']
        alt = value.get('alt') if isinstance(value, dict) else None
        path = PurePosixPath(src)
        if (path.is_absolute() or '..' in path.parts or not path.parts
                or ':' in src or path.suffix.lower() not in {'.png', '.svg'}):
            raise ValueError(f'Expected a relative source-glyph path: {src!r}')
        label = alt or glyph_description(key)
        configured[key] = (f'<img class="source-glyph" src="{escape(src)}" '
                           f'alt="{escape(label)}" title="{escape(label)} (&amp;{key}.)"/>'
                           f'<span class="source-glyph-label" aria-hidden="true">[{escape(label)}]</span>')
    _GLYPHS = configured
    names = '|'.join(['22n', 'dubh', 'mc', 'q', *sorted(configured)])
    _RICH = re.compile(r'&(' + names + r')\.')


class Node:
    __slots__ = ("tag", "attrs", "children")

    def __init__(self, tag: str, attrs=None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children = []


def _parse(text, repairs):
    stack = [Node("document")]
    pos = 0
    for m in TAG.finditer(text):
        if pos < m.start():
            stack[-1].children.append(text[pos:m.start()])
        close, tag, attr = m.groups()
        tag = tag.lower()
        if close:
            if len(stack) > 1 and stack[-1].tag == tag:
                stack.pop()
            else:
                matches = [n for n in range(1, len(stack)) if stack[n].tag == tag]
                if matches:
                    for child in stack[matches[-1]+1:]:
                        repairs["implicit_end_" + child.tag] += 1
                    del stack[matches[-1]:]
                else:
                    repairs["unmatched_end_" + tag] += 1
        else:
            attrs = {k: a or b or c for k, a, b, c in ATTR.findall(attr)} if attr else None
            node = Node(tag, attrs)
            if tag == 'n':
                previous = stack[-1].children[-1] if stack[-1].children else None
                if previous is None or isinstance(previous, Node) and previous.tag in SENSES | {'qp', 'p', 'cb', 'db', 'table'}:
                    node.attrs['_block'] = True
                elif stack[-1].tag in SENSES | {'e', 've', 'sub'}:
                    end = previous if isinstance(previous, str) else _plain(previous)
                    node.attrs['_block'] = end.rstrip().endswith(('.', '!', '?'))
                node.attrs['_separate'] = previous is not None and (
                    not isinstance(previous, str) or not previous.endswith((' ', '\n', '\t'))
                )
            stack[-1].children.append(node)
            if not attr.rstrip().endswith("/"):
                stack.append(node)
        pos = m.end()
    if pos < len(text):
        stack[-1].children.append(text[pos:])
    for node in stack[1:]:
        repairs["implicit_end_" + node.tag] += 1
    roots = [n for n in stack[0].children if isinstance(n, Node) and n.tag in {"e", "ve"}]
    if len(roots) != 1:
        raise ValueError(f"expected a single OED2 record, found {len(roots)}")
    return roots[0]


def _decode(text, mode=None, unknown=None):
    if mode == 'ph':
        return unicodedata.normalize('NFC', text.replace('+~', '~').translate(IPA))
    if '&' not in text:
        return text.translate(GREEK) if mode == 'gk' else text
    parts = []
    pos = 0
    for m in ENTITY.finditer(text):
        literal = text[pos:m.start()]
        parts.append(literal.translate(GREEK) if mode == 'gk' else literal)
        key = m[1]
        symbol = SYMBOLS.get(key)
        if symbol is None:
            if unknown is not None:
                unknown[key] += 1
            symbol = m[0]
        parts.append(symbol)
        pos = m.end()
    literal = text[pos:]
    parts.append(literal.translate(GREEK) if mode == 'gk' else literal)
    return unicodedata.normalize("NFC", "".join(parts))


def _plain(node, homograph='', mode=None):
    """Read a label without styling. Index values omit number markup by default."""
    if isinstance(node, str):
        return _decode(node, mode)
    if node.tag == 'hm' and not homograph:
        return ''
    mode = node.tag if node.tag in ('ph', 'gk') else mode
    text = ''.join(_plain(c, homograph, mode) for c in node.children)
    return text.translate(SUPERSCRIPT) if node.tag == 'hm' else text


def _key(node, homograph=''):
    return ' '.join(_plain(node, homograph).translate(INDEX_STRESS).split())


def _children(node, tag):
    return [n for n in node.children if isinstance(n, Node) and n.tag == tag]


def _label(tag, value):
    if not value:
        return ''
    if tag in ('s3', 's5') and value.isdigit() and int(value) <= 50:
        return '*' * int(value)
    if tag in ('sn', 's7a', 's7n'):
        return '(' + value + ')'
    if tag == 'sgk':
        value = value.translate(GREEK)
    return value + '.'


def _title(word, pos='', number=''):
    return word + (', ' + pos if pos else '') + number


def _tag(element, cls, body):
    if cls:
        return f'<{element} class="{cls}">{body}</{element}>'
    return f'<{element}>{body}</{element}>'


def _full_alias(text):
    # Parentheses can indicate optional letters, and a leading dash can stand for
    # the repeated part of the headword. Only index spellings explicit in print.
    return (bool(text) and len(text) <= 100 and text[0].isalnum()
            and text[-1] not in ('-', '‐', '‑', '–', '—')
            and not any(c in text for c in '(),;=&*/[]…'))


def _compound_prefix(head, spelling):
    """Return the repeated part of a complete, headword-led compound."""
    if not head or not _full_alias(spelling):
        return ''
    folded = spelling.casefold().replace('’', "'")
    root = head.casefold().replace('’', "'")
    if not any(folded.startswith(root + suffix) for suffix in (' ', '-', "'s ", "'s-", "s' ", "s'-")):
        return ''
    split = max(spelling.rfind(' '), spelling.rfind('-'))
    return spelling[:split + 1]


def _quotation_corpus(root):
    """Join complete quotation texts, with hard boundaries between quotations."""
    def visit(node):
        if node.tag == 'qt':
            yield _plain(node)
        else:
            for child in node.children:
                if isinstance(child, Node):
                    yield from visit(child)

    return '\n'.join(' '.join(q.casefold().replace('’', "'").replace('*', '').split())
                     for q in visit(root))


class Renderer:
    def __init__(self):
        self.aliases = {}
        self.root = None
        self.head = ''
        self.quotation_text = None
        self.senses = self.quotations = self.cross_refs = 0
        self.entities = Counter()
        self.images = Counter()
        self.tags = Counter()
        self.repairs = Counter()

    def collect_subentries(self, node):
        # In a comma-separated group the printer may set the shared qualifier
        # only on its first term. Confirm a proposed expansion in a quotation
        # in this record. Otherwise leave the shorthand visible only in the text.
        prefix = ''
        previous = -3
        for i, child in enumerate(node.children):
            if not isinstance(child, Node) or child.tag != 'bl':
                continue
            spelling = _key(child)
            adjacent = (i == previous + 2 and isinstance(node.children[i-1], str)
                        and node.children[i-1].strip() == ',')
            previous = i
            if not adjacent:
                prefix = ''
            lead = _compound_prefix(self.head, spelling)
            tail = spelling.removeprefix('-')
            if prefix and not lead and tail.isalpha():
                if self.quotation_text is None:
                    self.quotation_text = _quotation_corpus(self.root)
                # Hyphenation can differ between the heading and the evidence.
                for joiner in dict.fromkeys((prefix[-1], ' ', '-')):
                    candidate = prefix[:-1] + joiner + tail
                    normalized = re.escape(candidate.casefold().replace('’', "'"))
                    if re.search(r'(?<![\w-])' + normalized + r"(?:s|es)?(?![\w-])", self.quotation_text):
                        self.aliases.setdefault(candidate, 'subentry')
                        break
                else:
                    # An unabridged derivative can be an independent sibling.
                    if (not spelling.startswith('-') and self.head
                            and spelling.casefold().startswith(self.head.casefold())):
                        self.aliases.setdefault(spelling, 'subentry')
                continue
            prefix = lead
            if _full_alias(spelling):
                self.aliases.setdefault(spelling, 'subentry')

    def text(self, source, mode=None):
        def ordinary(value):
            text = escape(_decode(value, mode, self.entities), quote=False)
            return text.replace('\n', '<br/>') if '&par.' in value else text

        if mode == 'ph' or '&' not in source or not _RICH.search(source):
            return ordinary(source)
        output = []
        pos = 0
        for match in _RICH.finditer(source):
            output.append(ordinary(source[pos:match.start()]))
            name = match[1]
            if name in _GLYPHS:
                self.images[name] += 1
                output.append(_GLYPHS[name])
            elif name == '22n':
                output.append('2<sup>2<sup>n</sup></sup>')
            elif name == 'dubh':
                output.append('<span class="uncertain-hyphen" title="Uncertain original line-end hyphen">‐</span>')
            else:
                output.append('<sup>' + SYMBOLS[name] + '</sup>')
            pos = match.end()
        output.append(ordinary(source[pos:]))
        return ''.join(output)

    def emit(self, node, mode=None, parent='', target=''):
        if isinstance(node, str):
            return self.text(node, mode)
        tag = node.tag
        mode = tag if tag in ('ph', 'gk') else mode
        if tag in ('e', 've'):
            self.root = node
            groups = _children(node, 'hg')
            heads = _children(groups[0], 'hw') if groups else []
            self.head = _key(heads[0]) if heads else ''
        if tag == 'sub':
            self.collect_subentries(node)
        if tag == 'xr':
            words = _children(node, 'x')
            positions = _children(node, 'ps')
            if len(words) == 1 and len(positions) == 1:
                target = _title(_key(words[0], 'sup'), _key(positions[0], 'sup'))
        body = ''.join(self.emit(child, mode, tag, target if tag == 'xr' else '') for child in node.children)
        status = STATUS.get(node.attrs.get('st'), '')
        marker = _tag('span', 'status', status) + ' ' if status else ''
        if tag in SENSES:
            self.senses += 1
            label = _label(tag, node.attrs.get('num', ''))
            if label:
                body = _tag('b', 'sense-label', escape(label)) + ' ' + body
            return _tag('div', 'sense ' + tag, marker + body)
        body = marker + body
        if tag == 'x':
            lookup = target or _key(node, 'sup')
            if lookup:
                self.cross_refs += 1
                return '<a class="cross-reference" href="x-dictionary:d:' + quote(lookup, safe='') + ':org.oed-desktop.second-edition">' + body + '</a>'
            return body
        if tag == 'vf' and parent == 'vfl':
            candidate = _key(node)
            if _full_alias(candidate):
                self.aliases[candidate] = 'variant'
        if tag == 'n':
            if node.attrs.get('_block') or any(
                isinstance(c, Node) and c.tag in SENSES | {'p', 'table', 'db'} for c in node.children
            ):
                return _tag('div', 'editorial-note note-block', body)
            separator = ' ' if node.attrs.get('_separate') else ''
            return separator + _tag('span', 'editorial-note', body)
        if tag == 'par':
            return '<br/>' + body
        if tag == 'q':
            self.quotations += 1
        if tag == 'l' and parent == 'verse':
            return _tag('div', 'verse-line', body)
        if tag == 'l' and parent == 'table' and '\t' in body:
            # A tab token separates complete cells. A stop inside a styled child
            # can't delimit balanced markup, so retain the row's tab in that case.
            if all(isinstance(c, str) or '\t' not in _plain(c) for c in node.children):
                body = ''.join(_tag('span', 'table-cell', cell) for cell in body.split('\t'))
        if tag in DELIMITERS:
            left, right = DELIMITERS[tag]
            body = left + body + right
        if tag == 'dn' and parent in ('fr', 'frac'):
            return '/' + _tag('sub', 'denominator', body)
        if tag in WRAP:
            element, cls = WRAP[tag]
            return _tag(element, cls, body)
        if tag not in TRANSPARENT:
            self.tags[tag] += 1
        return body


def headword_key(word):
    return unicodedata.normalize('NFC', word).casefold()


def primary_spelling(raw_heading):
    """Read the first headword with the same character handling as the article."""
    root = _parse('<e>' + raw_heading.decode('ascii') + '</e>', Counter())
    heads = _children(_children(root, 'hg')[0], 'hw')
    return _key(heads[0]) if heads else ''


def render_entry(raw: bytes, ordinal: int, preferred=None) -> tuple[str, dict]:
    """Render one complete e or ve element, preserving source order and stable ID."""
    renderer = Renderer()
    root = _parse(raw.decode('ascii'), renderer.repairs)
    groups = _children(root, 'hg')
    heads = [hw for group in groups for hw in _children(group, 'hw')]
    spellings = [k for n in heads if (k := _key(n))]
    # Secondary suffix fragments abbreviate the first word in a grouped head.
    # A main affix heading, or another named affix in its own group, stays indexed.
    primary_affix = bool(spellings and (spellings[0].startswith('-') or spellings[0].endswith('-')))
    headwords = list(dict.fromkeys(
        k for i, k in enumerate(spellings)
        if i == 0 or primary_affix or not (k.startswith('-') or k.endswith('-'))
    ))
    if not headwords:
        headwords = [f'OED entry {ordinal}']
        renderer.repairs['missing_headword'] += 1
    pos = _children(groups[0], 'ps') if groups else []
    pos_text = _key(pos[0], 'sup') if pos else ''
    primary = _key(heads[0], 'sup') if heads else headwords[0]
    # Some compositions contain literal homograph information on both the word
    # and its part of speech. Keep each in its original position.
    title = _title(primary or headwords[0], pos_text)
    body = INLINE_WORD_SPACE.sub(r'\1 ', renderer.emit(root))
    # A cross-reference can name the part of speech without its homograph
    # number. Keep this narrower form searchable alongside numbered titles.
    basic_title = _title(primary or headwords[0], _key(pos[0]) if pos else '')
    qualified = [title, basic_title, primary]
    if pos:
        for homonym in _children(pos[0], 'hm'):
            number = _key(homonym, 'sup')
            if number:
                qualified.extend([headwords[0] + number, headwords[0] + number.translate(BASE_DIGITS)])
        if ' and ' in pos_text or '(and ' in pos_text or ' or ' in pos_text:
            for part in re.split(r',\s*|\s*\(?(?:and|or)\s+', pos_text):
                part = part.strip().strip('()').strip()
                if POS_PART.fullmatch(part):
                    qualified.extend([_title(primary, part), _title(primary, part.rstrip(SUPER_DIGITS))])
    aliases = list(dict.fromkeys(k for k in [*qualified, *renderer.aliases] if k and k not in headwords))
    if root.tag == 've' and title == headwords[0]:
        title += ', variant'
    word = headwords[0]
    dashes = '-‐‑‒–—'
    standalone = word.strip(dashes)
    if standalone and standalone != word and preferred and headword_key(standalone) in preferred:
        # Apple's collation merges "end" and "-end", even in otherwise
        # distinct sidebar titles. Give the affix its own selectable row.
        affix_kind = 'suffix' if word[0] in dashes else 'prefix'
        qualifier = title.removeprefix(word).lstrip(', ') or affix_kind
        head_label = f'{word} ({qualifier})'
        if head_label not in aliases:
            aliases.append(head_label)
        qualified.append(head_label)
    elif preferred is None or preferred.get(headword_key(word)) == ordinal:
        head_label = word
    else:
        qualifier = title.removeprefix(word).lstrip(', ') or 'entry'
        head_label = f'{word} ({qualifier})'
    own_keys = {word, *qualified}
    indexes = []
    for key in [*headwords, *aliases]:
        priority = ''
        if key in own_keys:
            label = head_label
        else:
            kind = renderer.aliases.get(key)
            relation = {'variant': 'form of', 'subentry': 'under'}.get(kind, 'see')
            label = f'{key}, {relation} {title}'
            # Keep a historical spelling available in the sidebar. Let a real
            # headword take precedence for a system Look Up panel on that word.
            if preferred and headword_key(key) in preferred:
                priority = ' d:priority="2"'
        indexes.append(f'<d:index d:value="{escape(key)}" d:title="{escape(label)}"{priority}/>')
    xml = (f'<d:entry xmlns:d="{D}" xmlns="{X}" id="oed2-{ordinal}" '
           f'd:title="{escape(title)}">{"".join(indexes)}<div class="entry-body">{body}</div></d:entry>')
    stats = {'title': title, 'headwords': headwords, 'aliases': aliases, 'senses': renderer.senses,
             'quotations': renderer.quotations, 'cross_references': renderer.cross_refs,
             'unknown_entities': dict(renderer.entities), 'image_entities': dict(renderer.images),
             'unknown_tags': dict(renderer.tags),
             'repairs': dict(renderer.repairs)}
    return xml, stats
