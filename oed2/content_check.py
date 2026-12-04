"""Compare every compiled article to the Apple XML that supplied it."""
import argparse
from itertools import zip_longest
import json
from pathlib import Path
import sys
from time import monotonic
import xml.etree.ElementTree as ET

from .corpus_check import compiled_entries, END
from .native import D, digest, entries


def verify_content(source, bundle, progress=False):
    body = bundle / 'Contents/Resources/Body.data'
    started = monotonic()
    records = elements = attributes = characters = indexes = 0
    for article, compiled in zip_longest(entries(source), compiled_entries(body)):
        if article is None or compiled is None:
            raise ValueError(f'source and compiled record totals differ after {records} entries')
        number, data = compiled
        record_id = article.get('id')
        if record_id != f'oed2-{number}':
            raise ValueError(f'compiled record {number} found where the XML specifies {record_id}')
        # The DDK consumes these empty directives into KeyText.index. Whitespace
        # outside the article belongs to the XML document, not its entry body.
        for index in article.findall(D + 'index'):
            if len(index) or (index.text or '').strip() or (index.tail or '').strip():
                raise ValueError(f'non-index content in a search directive in {record_id}')
            article.remove(index)
            indexes += 1
        article.tail = None
        native = ET.fromstring(data + END)
        for position, (wanted, actual) in enumerate(zip_longest(article.iter(), native.iter())):
            if wanted is None or actual is None:
                raise ValueError(f'element count differs in {record_id}')
            # Preorder and child counts uniquely determine nesting. ElementTree
            # resolves namespaces and XML escapes but preserves character data,
            # including literal nonbreaking spaces and text between inline tags.
            if wanted.tag != actual.tag or len(wanted) != len(actual):
                raise ValueError(f'element structure differs in {record_id} at element {position}')
            if wanted.attrib != actual.attrib:
                raise ValueError(f'attributes differ in {record_id} at element {position}')
            if wanted.text != actual.text or wanted.tail != actual.tail:
                raise ValueError(f'character data differs in {record_id} at element {position}')
            elements += 1
            attributes += len(wanted.attrib)
            characters += len(wanted.text or '') + len(wanted.tail or '')
        records += 1
        if progress and records % 50_000 == 0:
            print(f'Compared {records:,} complete articles', file=sys.stderr, flush=True)
    if not records:
        raise ValueError('no source or compiled records')
    return dict(records=records, elements=elements, attributes=attributes,
                text_codepoints=characters, source_index_directives=indexes,
                xml_sha256=digest(source), body_sha256=digest(body),
                elapsed_seconds=round(monotonic() - started, 2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('xml', type=Path)
    parser.add_argument('bundle', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify_content(args.xml, args.bundle, progress=True), indent=2))
