"""Build, verify and install a private macOS Dictionary Services bundle from DDK XML."""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'native'
IDENTIFIER = 'org.oed-desktop.second-edition'
TITLE = 'Oxford English Dictionary, Second Edition'
BUNDLE = 'OED2.dictionary'
MANIFEST = Path('Contents/Resources/OED2-build.json')
RESOURCES = Path('Contents/Resources')
D = '{http://www.apple.com/DTDs/DictionaryService-1.0.rng}'
X = '{http://www.w3.org/1999/xhtml}'

# CoreServices exports the dictionary-selection functions on macOS. Apple's public
# text lookup returns the first matching homograph. The companion records.m tests
# every matching record in that same bundle, including senses and quotations.
SELECTION = r'''
#import <Foundation/Foundation.h>
#import <CoreServices/CoreServices.h>
extern CFSetRef DCSCopyAvailableDictionaries(void);
extern CFArrayRef DCSCopyActiveDictionaries(CFDictionaryRef);
extern CFURLRef DCSDictionaryGetURL(DCSDictionaryRef);
extern CFStringRef DCSDictionaryGetName(DCSDictionaryRef);
int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 2 && argc != 3) return 2;
        NSString *path = [@(argv[1]) stringByResolvingSymlinksInPath];
        NSArray *active = CFBridgingRelease(DCSCopyActiveDictionaries(NULL));
        NSSet *available = CFBridgingRelease(DCSCopyAvailableDictionaries());
        NSMutableArray *items = [NSMutableArray array];
        DCSDictionaryRef target = NULL;
        for (id item in available) {
            DCSDictionaryRef dict = (__bridge DCSDictionaryRef)item;
            NSURL *url = (__bridge NSURL *)DCSDictionaryGetURL(dict);
            NSString *resolved = url.URLByResolvingSymlinksInPath.path;
            NSUInteger rank = [active indexOfObject:item];
            BOOL match = [resolved isEqualToString:path];
            if (match) target = dict;
            [items addObject:@{@"name": (__bridge NSString *)DCSDictionaryGetName(dict) ?: @"",
                @"path":url.path ?: @"", @"selected":@(match),
                @"active_position":rank == NSNotFound ? [NSNull null] : @(rank + 1)}];
        }
        NSMutableDictionary *out = [@{@"dictionaries":items} mutableCopy];
        if (argc == 3) {
            if (!target) { fprintf(stderr,"Dictionary Services could not find the requested bundle.\n"); return 3; }
            NSString *word = @(argv[2]); CFRange range = CFRangeMake(0,word.length);
            out[@"selected_text"] = CFBridgingRelease(DCSCopyTextDefinition(target, (__bridge CFStringRef)word, range)) ?: @"";
            out[@"system_default_text"] = CFBridgingRelease(DCSCopyTextDefinition(NULL, (__bridge CFStringRef)word, range)) ?: @"";
        }
        NSData *json = [NSJSONSerialization dataWithJSONObject:out options:0 error:nil];
        if (!json) return 2;
        fwrite(json.bytes, 1, json.length, stdout);
    }
    return 0;
}
'''


def digest(path):
    with Path(path).open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def entries(path):
    parser = ET.iterparse(path, events=('start', 'end'))
    _, root = next(parser)
    if root.tag != D + 'dictionary':
        raise ValueError('expected Apple Dictionary XML')
    for event, entry in parser:
        if event == 'end' and entry.tag == D + 'entry':
            yield entry
            root.remove(entry)


def bundle_info(bundle):
    props = plistlib.loads((bundle / 'Contents/Info.plist').read_bytes())
    if props.get('CFBundleIdentifier') != IDENTIFIER:
        raise ValueError(f'not a managed OED2 bundle: {bundle}')
    metadata = json.loads((bundle / MANIFEST).read_text())
    if metadata.get('identifier') != IDENTIFIER or not metadata.get('source_sha256'):
        raise ValueError(f'invalid OED2 build record in {bundle}')
    resources = resource_hashes(bundle)
    if metadata.get('resources') != resources:
        raise ValueError(f'OED2 resources differ from their build record: {bundle}')
    for ref in metadata.get('image_references', []):
        if not safe_image_reference(ref) or str(RESOURCES / ref) not in resources:
            raise ValueError(f'missing or unsafe image reference in {bundle}: {ref!r}')
    return metadata


def resource_hashes(bundle):
    hashes = {}
    for path in sorted(bundle.rglob('*')):
        if path.is_symlink():
            raise ValueError(f'symlink inside dictionary bundle: {path}')
        if path.is_file() and path != bundle / MANIFEST:
            hashes[str(path.relative_to(bundle))] = digest(path)
    return hashes


def safe_image_reference(ref):
    # Bundle references are URLs as well as filesystem paths. Use the same
    # portable relative spelling in the XML, manifest and DCS resource directory.
    parts = ref.split('/')
    return (len(parts) >= 2 and parts[0] == 'glyphs'
            and all(part not in ('.', '..') and re.fullmatch(r'[A-Za-z0-9_.-]+', part)
                    for part in parts[1:])
            and Path(ref).suffix.lower() in ('.png', '.svg'))


def stage_images(source, work):
    if not source:
        return set()
    if source.is_symlink() or not source.is_dir():
        raise ValueError(f'expected a directory of glyph assets: {source}')
    files = set()
    for item in sorted(source.rglob('*')):
        if item.is_symlink():
            raise ValueError(f'symlink in glyph asset directory: {item}')
        if item.is_dir():
            continue
        ref = 'glyphs/' + item.relative_to(source).as_posix()
        if not safe_image_reference(ref) or not item.is_file():
            raise ValueError(f'expected an SVG or PNG with a portable relative name: {item}')
        dest = work / ref
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(item, dest)
        files.add(ref)
    return files


def publish(staged, destination):
    """Swap whole directory trees atomically; staging is on the destination volume."""
    if destination.is_symlink():
        raise ValueError(f'refusing to replace a symbolic link: {destination}')
    if not destination.exists():
        staged.rename(destination)
        return
    bundle_info(destination)
    swap = ctypes.CDLL(None, use_errno=True).renamex_np
    swap.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    if swap(os.fsencode(staged), os.fsencode(destination), 2) != 0:  # RENAME_SWAP (Darwin)
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), str(destination))


@contextlib.contextmanager
def staging(destination):
    if destination.suffix != '.dictionary':
        raise ValueError('destination must end in .dictionary')
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Serialize a simultaneous first install, without blocking builds of unrelated
    # dictionaries in the same parent. The lock file stays in user temporary storage.
    lock_dir = Path(tempfile.gettempdir()) / f'oed2-native-locks-{os.getuid()}'
    lock_dir.mkdir(mode=0o700, exist_ok=True)
    key = hashlib.sha256(os.fsencode(destination.resolve())).hexdigest()
    with (lock_dir / key).open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with tempfile.TemporaryDirectory(dir=destination.parent, prefix='.oed2-') as tmp:
            yield Path(tmp)


def compile_bundle(source, work, css, kit, source_hash, images):
    # DDK make_body.pl adds an xmlns:d declaration on each record. The input
    # renderer also needs one for independent per-entry checks. Canonicalize
    # namespaces at this boundary and serialize numeric character references as
    # literal UTF-8. Apple's index parser only decodes the five XML named entities.
    ET.register_namespace('d', D[1:-1])
    ET.register_namespace('', X[1:-1])
    declaration = (' xmlns:d="' + D[1:-1] + '"').encode()
    formatted = work / 'Dictionary.xml'
    count = 0
    main_map = None
    map_rank = None
    references = set()
    with formatted.open('wb') as dest:
        dest.write(f'<d:dictionary xmlns:d="{D[1:-1]}" xmlns="{X[1:-1]}">\n'.encode())
        for entry in entries(source):
            entry.tail = None
            references.update(item.attrib['src'] for item in entry.iterfind('.//*[@src]'))
            if any(index.get(D+'value') == 'map' for index in entry.findall(D+'index')):
                rank = map_evidence(entry)
                if map_rank is None or rank > map_rank:
                    map_rank = rank
                    main_map = dict(id=entry.attrib['id'], senses=rank[2], quotations=rank[1],
                                    text_sha256=hashlib.sha256(compact(''.join(entry.itertext())).encode()).hexdigest())
            packet = ET.tostring(entry, encoding='utf-8')
            if declaration not in packet.split(b'>', 1)[0]:
                raise ValueError('dictionary namespace missing from serialized entry')
            dest.write(packet.replace(declaration, b'', 1) + b'\n')
            count += 1
        dest.write(b'</d:dictionary>\n')
    if not count:
        raise ValueError('empty source dictionary')
    if missing := references - images:
        raise ValueError(f'unbundled or unsafe source image reference: {min(missing)!r}')
    info = work / 'Info.plist'
    info.write_bytes(plistlib.dumps(dict(CFBundleDevelopmentRegion='English',
        CFBundleIdentifier=IDENTIFIER, CFBundleName='OED2', CFBundleDisplayName=TITLE,
        CFBundleShortVersionString='2.' + str(int(source_hash[:10],16)),
        DCSDictionaryUseSystemAppearance=True)))
    compiler = Path(kit or os.environ.get('OED_DDK', '/Applications/Utilities/Dictionary Development Kit')) / 'bin/build_dict.sh'
    if not compiler.is_file():
        raise ValueError('Apple Dictionary Development Kit must be supplied with --kit or OED_DDK')
    # Per-record compression supports long homographs and avoids repeatedly
    # recompressing a shared block for every insertion. Use the eight-byte body
    # addresses in the DDK's block-compressed format for unusually large input.
    mode = '1' if formatted.stat().st_size < (1 << 31) else '2'
    env = dict(os.environ, DICT_DEV_KIT_OBJ_DIR='objects', preserve_unused_ref_id_in_reference_index='1')
    subprocess.run([compiler.resolve(), '-v', '10.11', '-c', mode, '-s', '0', 'OED2',
                    formatted, css, info], cwd=work, env=env, check=True)
    product = work / 'objects' / BUNDLE
    for name in ('Body.data','EntryID.index','KeyText.index','KeyText.data'):
        if not (product / 'Contents/Resources' / name).stat().st_size:
            raise ValueError(f'empty compiled component: {name}')
    if images:
        (work / 'glyphs').rename(product / RESOURCES / 'glyphs')
    return product, count, mode, main_map, sorted(references)


def build(args):
    source = args.source.resolve(strict=True)
    output = args.output.absolute()
    source_hash = digest(source)
    css = args.css.resolve(strict=True)
    with staging(output) as work:
        images = stage_images(args.assets, work)
        product, count, compression, main_map, refs = compile_bundle(source, work, css, args.kit, source_hash, images)
        if digest(source) != source_hash:
            raise ValueError('the source changed during compilation')
        record = dict(identifier=IDENTIFIER, source_sha256=source_hash,
                      css_sha256=digest(css), entries=count, compression=compression,
                      map_record=main_map, image_references=refs, resources=resource_hashes(product))
        (product / MANIFEST).write_text(json.dumps(record, indent=2) + '\n')
        publish(product, output)
    print(f'Built {output}')


def normal(text):
    return ' '.join((text or '').split())


def fingerprint(entry):
    """Keep the structure, attributes and exact non-layout text of the full record."""
    pieces = []
    def walk(node):
        tag = node.tag.removeprefix(X)
        if tag == D + 'index':
            return
        pieces.append((tag, sorted(node.attrib.items()), normal(node.text)))
        for child in node:
            walk(child)
            if (tail := normal(child.tail)):
                pieces.append(tail)
        pieces.append('/')
    walk(entry)
    # Per-node normalization alone cannot distinguish a live space before an
    # inline tag from no space at all. Compare the joined visible text as well.
    pieces.append(normal(''.join(entry.itertext())))
    return hashlib.sha256(json.dumps(pieces, ensure_ascii=False).encode()).digest()


def compact(text):
    return ''.join(unicodedata.normalize('NFC', text).split())


def map_evidence(entry):
    senses = quotations = 0
    for item in entry.iter():
        if 'sense' in item.get('class', '').split():
            senses += 1
        if item.tag.removeprefix(X) == 'blockquote' or 'quotation' in item.get('class', '').split():
            quotations += 1
    return (int(bool(senses and quotations)), quotations, senses)


def compile_helper(source, target):
    subprocess.run(['xcrun', 'clang', '-fobjc-arc', '-framework', 'Foundation', '-framework',
                    'CoreServices', source, '-o', target], check=True)


def selection(work, bundle, word=None, env=None):
    tool = work / 'selection'
    if not tool.exists():
        src = work / 'selection.m'
        src.write_text(SELECTION)
        compile_helper(src, tool)
    cmd = [tool, bundle]
    if word is not None:
        cmd.append(word)
    return json.loads(subprocess.check_output(cmd, env=env))


def selected_row(selected):
    return next((row for row in selected['dictionaries'] if row['selected']), None)


def audit(source, bundle, words, verbose=False):
    bundle = bundle.resolve(strict=True)
    manifest = bundle_info(bundle)
    if digest(source) != manifest['source_sha256']:
        raise ValueError('source XML does not match the compiled bundle')
    requested = set(words or [])
    with tempfile.TemporaryDirectory(prefix='oed2-verify-') as tmp:
        work = Path(tmp)
        lib = work / 'Library/Dictionaries'
        lib.mkdir(parents=True)
        (lib / bundle.name).symlink_to(bundle, target_is_directory=True)
        env = dict(os.environ, CFFIXED_USER_HOME=tmp)
        # A full run checks hundreds of thousands of keys. Keep only record digests
        # in SQLite, and compare lookup responses a single word at a time.
        with contextlib.closing(sqlite3.connect(work / 'source.sqlite3')) as db:
            db.execute('create table entries (id text primary key, hash blob) without rowid')
            db.execute('create table keys (word text, id text, primary key (word,id)) without rowid')
            main_map = None
            main_rank = None
            references = set()
            for entry in entries(source):
                references.update(item.attrib['src'] for item in entry.iterfind('.//*[@src]'))
                ident = entry.attrib['id']
                keys = {idx.attrib[D+'value'] for idx in entry.findall(D+'index')}
                if not keys:
                    raise ValueError(f'entry {ident} has no search keys')
                if requested and not keys.intersection(requested):
                    continue
                if 'map' in keys:
                    rank = map_evidence(entry)
                    if main_rank is None or rank > main_rank:
                        main_map, main_rank = ident, rank
                db.execute('insert into entries values (?,?)', (ident, fingerprint(entry)))
                db.executemany('insert into keys values (?,?)', ((key,ident) for key in keys
                               if not requested or key in requested))
            if references != set(manifest.get('image_references', [])):
                raise ValueError('source image references differ from the bundle manifest')
            db.commit()
            missing = [k for k in sorted(requested) if not db.execute(
                'select 1 from keys where word=? limit 1', (k,)).fetchone()]
            if missing:
                raise ValueError(f'requested lookup keys are absent from source: {missing}')
            total_keys = 0
            helper = work / 'records'
            compile_helper(TOOLS / 'records.m', helper)
            with subprocess.Popen([helper, bundle], text=True, encoding='utf-8', stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, env=env) as proc:
                try:
                    for word, in db.execute('select distinct word from keys order by word'):
                        proc.stdin.write(json.dumps(word) + '\n')
                        proc.stdin.flush()
                        line = proc.stdout.readline()
                        if not line:
                            raise RuntimeError(f'Dictionary Services stopped while reading {word!r}')
                        expected = dict(db.execute('select e.id,e.hash from entries e join keys k '
                                                   'on e.id=k.id where k.word=?', (word,)))
                        original = set(expected)
                        bodies = []
                        for record in json.loads(line):
                            entry = ET.fromstring(record).find('.//' + D + 'entry')
                            if entry is None:
                                raise ValueError(f'invalid native markup for {word!r}')
                            ident = entry.attrib['id']
                            if ident in expected:
                                if fingerprint(entry) != expected.pop(ident):
                                    raise ValueError(f'changed text or markup: key {word!r}, id {ident!r}')
                                if word == 'map' or verbose:
                                    bodies.append((''.join(entry.itertext()), ident))
                        if expected:
                            raise ValueError(f'native lookup {word!r} missed {sorted(expected)}')
                        if word == 'map':
                            result = selection(work, bundle, word, env)
                            public = compact(result['selected_text'])
                            main_text = next(body for body, ident in bodies if ident == main_map)
                            if not public or public != compact(main_text):
                                raise ValueError('ordinary Dictionary Services map lookup did not return '
                                                 f'the full main entry {main_map} with its senses and quotations')
                            print(f'Native map lookup verified {len(original)} complete source records, '
                                  f'with {len(result["selected_text"]):,} characters in the plain-text result.')
                        if verbose:
                            for body, ident in bodies:
                                print(f'{word} [{ident}] {normal(body)[:220]}')
                        total_keys += 1
                        if total_keys % 25000 == 0:
                            print(f'Verified {total_keys:,} native keys', flush=True)
                finally:
                    proc.stdin.close()
                if proc.wait():
                    raise RuntimeError('native Dictionary Services lookup failed')
            total_entries, = db.execute('select count(*) from entries').fetchone()
            if not total_keys:
                raise ValueError('no native keys were verified')
            print(f'Verified {total_keys:,} keys and {total_entries:,} source entries through Dictionary Services.')


def activate(bundle):
    # Preserve existing source order using an append, just as enabling the checkbox
    # does. Never guess a fresh machine's implicit search order from bundle names.
    with tempfile.TemporaryDirectory() as temp:
        state = selection(Path(temp), bundle)
    row = selected_row(state)
    if not row:
        raise ValueError('Dictionary Services has not yet discovered the installed bundle')
    if row['active_position'] is not None:
        return
    prefs = subprocess.run(['defaults', 'export', 'com.apple.DictionaryServices', '-'], capture_output=True)
    data = plistlib.loads(prefs.stdout) if prefs.returncode == 0 and prefs.stdout else {}
    active = data.get('DCSActiveDictionaries')
    if active is not None and not isinstance(active, list):
        raise ValueError('unexpected Dictionary Services preference format')
    if active is None:
        live = sorted((d for d in state['dictionaries'] if d['active_position'] is not None),
                      key=lambda d: d['active_position'])
        values = [d['path'] for d in live] + [row['path']]
        subprocess.run(['defaults', 'write', 'com.apple.DictionaryServices',
                        'DCSActiveDictionaries', '-array', *values], check=True)
    elif all(Path(str(value)).resolve() != bundle.resolve() for value in active):
        subprocess.run(['defaults', 'write', 'com.apple.DictionaryServices',
                        'DCSActiveDictionaries', '-array-add', row['path']], check=True)
    with tempfile.TemporaryDirectory() as temp:
        row = selected_row(selection(Path(temp), bundle))
    if not row or row['active_position'] is None:
        raise ValueError('reopen Dictionary and enable OED2 in Dictionary → Settings to refresh this system')


def install(args):
    src = args.bundle.resolve(strict=True)
    desired = bundle_info(src)
    if desired['source_sha256'] != digest(args.source):
        raise ValueError('source XML does not match the bundle to install')
    destination = args.library.expanduser().absolute() / BUNDLE
    if args.activate and destination.parent.resolve() != (Path.home()/'Library/Dictionaries').resolve():
        raise ValueError('--activate applies only to the current user’s Dictionary library')
    with staging(destination) as work:
        if destination.is_symlink():
            raise ValueError(f'refusing to replace a symbolic link: {destination}')
        if not destination.exists() or bundle_info(destination) != desired:
            product = work / BUNDLE
            shutil.copytree(src, product)
            if bundle_info(product) != desired:
                raise ValueError('installed copy differs from the built bundle')
            publish(product, destination)
    if args.activate:
        activate(destination)
        if expected := desired.get('map_record'):
            with tempfile.TemporaryDirectory() as temp:
                state = selection(Path(temp), destination, 'map')
            actual = hashlib.sha256(compact(state['selected_text']).encode()).hexdigest()
            if actual != expected['text_sha256']:
                raise ValueError('installed dictionary returned different map text from its source')
            print(f"Installed dictionary lookup returned {expected['id']} in full "
                  f"({expected['senses']} sense elements, {expected['quotations']} quotations).")
    print(f'Installed {destination}')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(required=True, dest='command')
    b = sub.add_parser('build')
    b.add_argument('source', type=Path)
    b.add_argument('output', type=Path)
    b.add_argument('--css', type=Path, default=Path(__file__).with_name('reader.css'))
    b.add_argument('--kit', type=Path)
    b.add_argument('--assets', type=Path, help='SVG/PNG directory for bundle-relative glyphs/ URLs')
    v = sub.add_parser('verify')
    v.add_argument('source', type=Path)
    v.add_argument('bundle', type=Path)
    v.add_argument('--word', action='append', help='check only this exact indexed spelling (repeatable)')
    v.add_argument('--show-text', action='store_true', help='print private excerpts during verification')
    i = sub.add_parser('install')
    i.add_argument('source', type=Path)
    i.add_argument('bundle', type=Path)
    i.add_argument('--library', type=Path, default=Path.home()/'Library/Dictionaries')
    i.add_argument('--activate', action='store_true', help='append to active dictionaries after installing')
    s = sub.add_parser('status')
    s.add_argument('bundle', type=Path, nargs='?', default=Path.home()/'Library/Dictionaries'/BUNDLE)
    s.add_argument('--word', help='show selected and global plain-text lookup results')
    args = ap.parse_args()
    if args.command == 'build':
        build(args)
    elif args.command == 'install':
        install(args)
    elif args.command == 'verify':
        audit(args.source, args.bundle, args.word, args.show_text)
    else:
        with tempfile.TemporaryDirectory() as temp:
            result = selection(Path(temp), args.bundle.resolve(), args.word)
        print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
