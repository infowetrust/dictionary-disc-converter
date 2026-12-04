"""Resolve qualified cross-references against the completed native index.

The renderer emits each anchor opening tag and its URL on one line. Work on
those exact byte sequences so no dictionary prose or other markup is rewritten.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from functools import lru_cache
from html import unescape
import os
from pathlib import Path
import re
import stat
import tempfile
import unicodedata
from urllib.parse import quote, unquote


INDEX = re.compile(rb'<d:entry\b[^>]*\bid="(oed2-[0-9]+)"[^>]* d:title="([^"]*)"[^>]*>|<d:index d:value="([^"]+)"')
DASHES = '-‐‑‒–—'
LINK = re.compile(rb'<a class="cross-reference" href="x-dictionary:([dr]):([^":]+):org\.oed-desktop\.second-edition">')
FOLLOWING_POS = re.compile(rb'[\s,]*<i class="part-of-speech">')
HOMOGRAPH = re.compile(rb'<sup class="homograph">([0-9]+)</sup>')
TAGS = re.compile(rb'<[^<>]+>')
SUPER = str.maketrans('0123456789', '⁰¹²³⁴⁵⁶⁷⁸⁹')


def _fold(text):
    # Dictionary Services ignores letter case. Retain all accents, punctuation
    # and superior numbers when deciding whether a more specific target exists.
    return unicodedata.normalize('NFC', text).casefold()


def _bare(word):
    if not word or not word[0].isalnum() or not word[-1].isalnum():
        return False
    return all(c.isalpha() or c.isdecimal() or c in " -'’" or unicodedata.category(c).startswith('M') for c in word)


def _indexes(source):
    exact = set()
    first_heads = set()
    ids = set()
    candidates = defaultdict(list)
    first_index = False
    affix = None
    for line in source:
        for token in INDEX.finditer(line):
            if token[1] is not None:
                ident = token[1]
                title = unescape(token[2].decode())
                ids.add(ident)
                first_index = True
                continue
            key = _fold(unescape(token[3].decode()))
            exact.add(key)
            if first_index:
                # Only the first d:index is the primary headword.
                first_heads.add(key)
                first_index = False
                if key != key.strip(DASHES) and _bare(key.strip(DASHES)):
                    affix = key
                    senses = quotes = 0
        if affix is not None:
            senses += line.count(b'<div class="sense ')
            quotes += line.count(b'<div class="quotation">')
            if b'</d:entry>' in line:
                candidates[affix].append((ident, not title.endswith(', variant'), bool(senses), quotes))
                affix = None
    affix_targets = {}
    for word, records in candidates.items():
        if word.strip(DASHES) not in first_heads:
            continue
        if len(records) == 1:
            affix_targets[word] = records[0][0]
        else:
            # Select a substantive article using the renderer's quotation-count
            # and source-order preferences. Leave an all-variant group as a search.
            full = [r for r in records if r[1] and (r[2] or r[3])]
            if full:
                best = max(full, key=lambda r: (r[2], r[3], -int(r[0][5:])))
                affix_targets[word] = best[0]
    return exact, first_heads, ids, affix_targets


def _has_printed_pos(line, start, qualifier):
    end = line.find(b'</a>', start)
    if end < 0 or (opening := FOLLOWING_POS.match(line, end + 4)) is None:
        return False
    # Styling within a POS can use italics (<gr>). Scan to its balanced end.
    depth = 1
    for tag in TAGS.finditer(line, opening.end()):
        if tag[0].startswith((b'<i ', b'<i>')):
            depth += 1
        elif tag[0] == b'</i>':
            depth -= 1
            if depth == 0:
                content = line[opening.end():tag.start()]
                content = HOMOGRAPH.sub(lambda m: m[1].decode().translate(SUPER).encode(), content)
                visible = unescape(TAGS.sub(b'', content).decode('utf-8'))
                visible = ' '.join(visible.replace('ˈ', '').replace('ˌ', '').split())
                return _fold(visible) == _fold(qualifier)
    return False


def repair_links(xml_path: Path) -> dict:
    """Repair qualified lookups and protect exact affix links from native punctuation folding."""
    path = Path(xml_path)
    counts = Counter()
    reasons = Counter()
    examples = {}
    temp = None
    try:
        with path.open('rb') as source:
            original = os.fstat(source.fileno())
            exact, first_heads, ids, affix_targets = _indexes(source)
            affix_ids = set(affix_targets.values())
            modified = False

            @lru_cache(maxsize=16384)
            def classify(encoded):
                target = unquote(encoded.decode('ascii'), errors='strict')
                key = _fold(target)
                if key in affix_targets:
                    return 'affix', target, affix_targets[key], ''
                if key in exact:
                    return 'exact', target, '', ''
                word, separator, qualifier = target.rpartition(', ')
                if not separator or not qualifier:
                    return 'unqualified', target, '', ''
                if not _bare(word):
                    return 'not_bare', target, '', ''
                if _fold(word) not in first_heads:
                    return 'no_primary_headword', target, '', ''
                return 'candidate', target, word, qualifier

            source.seek(0)
            with tempfile.NamedTemporaryFile(mode='wb', dir=path.parent, prefix='.oed2-links-', delete=False) as output:
                temp = Path(output.name)
                os.fchmod(output.fileno(), stat.S_IMODE(original.st_mode))
                for line in source:
                    def resolve(match):
                        nonlocal modified
                        counts['total'] += 1
                        if match[1] == b'r':
                            if match[2] in ids:
                                counts['exact'] += 1
                                counts['affix_id_links'] += match[2] in affix_ids
                            else:
                                counts['unresolved'] += 1
                                reasons['unknown_record_id'] += 1
                            return match[0]
                        kind, target, word, qualifier = classify(match[2])
                        if kind == 'affix':
                            counts['exact'] += 1
                            counts['affix_id_links'] += 1
                            modified = True
                            return match[0].replace(b':d:' + match[2] + b':org.', b':r:' + word + b':org.', 1)
                        if kind == 'exact':
                            counts['exact'] += 1
                            return match[0]
                        if kind == 'candidate' and _has_printed_pos(line, match.end(), qualifier):
                            counts['repaired'] += 1
                            modified = True
                            return match[0].replace(match[2] + b':org.', quote(word, safe='').encode() + b':org.', 1)
                        if kind == 'candidate':
                            kind = 'no_matching_printed_pos'
                        counts['unresolved'] += 1
                        reasons[kind] += 1
                        sample = examples.setdefault(kind, [])
                        if len(sample) < 4 and target not in sample:
                            sample.append(target)
                        return match[0]

                    output.write(LINK.sub(resolve, line))
                if modified:
                    output.flush()
                    os.fsync(output.fileno())
            current = path.stat()
            if (original.st_dev, original.st_ino, original.st_size, original.st_mtime_ns) != (
                    current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns):
                raise ValueError('The generated dictionary XML changed during link repair')
            if modified:
                os.replace(temp, path)
                temp = None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return {k: counts[k] for k in ('total', 'exact', 'repaired', 'unresolved', 'affix_id_links')} | {
        'index_spellings': len(exact), 'primary_headwords': len(first_heads),
        'unresolved_reasons': dict(reasons), 'unresolved_examples': examples,
    }
