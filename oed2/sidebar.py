"""Read the titles and row selections for typed searches through native Dictionary Services."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from .native import BUNDLE, compile_helper


def verify_sidebar(bundle, words, *, expected_first=None, expected_public=None, rows=8):
    bundle = Path(bundle).resolve(strict=True)
    words = list(dict.fromkeys(words))
    if not words or rows < 1:
        raise ValueError('supply at least one query and one sidebar row to inspect')
    expected_first = expected_first or {}
    expected_public = expected_public or {}
    if (set(expected_first) | set(expected_public)) - set(words):
        raise ValueError('sidebar expectations reference an unrequested query')
    with tempfile.TemporaryDirectory(prefix='oed2-sidebar-') as tmp:
        work = Path(tmp)
        library = work / 'Library/Dictionaries'
        library.mkdir(parents=True)
        (library / BUNDLE).symlink_to(bundle, target_is_directory=True)
        helper = work / 'sidebar'
        compile_helper(Path(__file__).with_suffix('.m'), helper)
        out = subprocess.check_output([helper, bundle, str(rows), *words],
                                     env=dict(os.environ, CFFIXED_USER_HOME=tmp))
    report = json.loads(out)
    for word, result in report.items():
        # Keep production reports compact and free of the actual definitions.
        public = result.pop('public_text')
        result['public_text_sha256'] = hashlib.sha256(public.encode()).hexdigest()
        result['public_text_characters'] = len(public)
        selected = result['selected_rows']
        if word in expected_first and (not selected or selected[0]['ids'][:1] != [expected_first[word]]):
            raise ValueError(f'first sidebar result for {word!r}: expected {expected_first[word]}, got {selected[:1]}')
        if word in expected_public and expected_public[word] not in result['public_matching_ids']:
            raise ValueError(f'public lookup for {word!r}: expected {expected_public[word]}, '
                             f'got {result["public_matching_ids"]}')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('words', nargs='+')
    parser.add_argument('--rows', type=int, default=8)
    args = parser.parse_args()
    print(json.dumps(verify_sidebar(args.bundle, args.words, rows=args.rows), ensure_ascii=False, indent=2))
