"""Read the matching local CD's rare-character resources without running its installer.

The reader compares entity names to strings in its NE data segment and returns a
two-byte value. In the rare-character bank, its first byte is an index into the
same segment's (slot, face) array. Read those associations from the supplied
file. The resulting outlines are private build products belonging to that media.
"""
from collections import defaultdict
import hashlib
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

from .decode import DAT_SIZE, FormatError, _iso_dat, _read


SETUP_SIZE = 991265
SETUP_SHA256 = '4a07bd7a095ab6de80389df93cbd9208b6a89139f95355749833c54c7d9c39b6'
# The compiled reader's length, name-pointer, result-slot and result-bank fields.
_COMPARISON = re.compile(
    rb'\x6a(.)\xb8(..)\x8c\xda\x52\x50\xff\x76\x08\xff\x76\x06\x9a.{4}'
    rb'\x83\xc4\x0a\x3d\x00\x00\x74\x03\xe9..\xc4\x5e\x0a\x26\xc6\x07(.)'
    rb'\xc4\x5e\x0e\x26\xc6\x07(.)', re.DOTALL)


def _installer(source):
    if source.is_dir() or (source.is_file() and source.stat().st_size == DAT_SIZE):
        directory = source if source.is_dir() else source.parent
        candidates = [item for item in directory.iterdir()
                      if item.name.upper() in {'SETUP.EXE', 'SETUP.EXE;1'} and item.is_file()]
        if len(candidates) != 1:
            return None
        source = candidates[0]
    with source.open('rb') as file:
        size = source.stat().st_size
        if size == SETUP_SIZE:
            data = file.read()
        elif size > SETUP_SIZE:
            try:
                position, count = _iso_dat(file, size, b'SETUP.EXE')
            except FormatError:
                return None
            if count != SETUP_SIZE:
                return None
            data = _read(file, position, count)
        else:
            return None
    return data if hashlib.sha256(data).hexdigest() == SETUP_SHA256 else None


def installer_digest(source_path):
    """Return the supported installer SHA-256, or None if unavailable."""
    try:
        found = _installer(Path(source_path))
    except OSError:
        return None
    return SETUP_SHA256 if found is not None else None


def _members(data, start):
    """Wise embeds adjacent raw DEFLATE streams, each followed by its little-endian CRC."""
    position = start
    while position < len(data):
        stream = zlib.decompressobj(-15)
        member = stream.decompress(data[position:])
        end = len(data) - len(stream.unused_data)
        if not stream.eof or end + 4 > len(data):
            raise ValueError('Truncated installer resource')
        if zlib.crc32(member) != struct.unpack_from('<I', data, end)[0]:
            raise ValueError('Installer resource checksum mismatch')
        yield member
        position = end + 4


def _entity_slots(reader, base):
    variants = defaultdict(set)
    names_by_slot = defaultdict(set)
    for match in _COMPARISON.finditer(reader):
        length, address, slot, bank = match.groups()
        start = base + int.from_bytes(address, 'little')
        name = reader[start:start + length[0] + 1]
        if re.fullmatch(rb'[a-zA-Z0-9]+\.\0', name):
            label = name[:-2].decode('ascii')
            pair = bank[0], slot[0]
            variants[label].add(pair)
            names_by_slot[pair].add(label)
    result = {}
    for name, values in variants.items():
        if len(values) == 1:
            bank, slot = next(iter(values))
        else:
            # This release duplicated two comparisons with the same index in
            # two banks. The F0 values are also specifically assigned to other
            # names (one is Cyrillic a); the unique 90 values match the printed
            # symbols. More general ambiguity does not qualify.
            indexes = {slot for _, slot in values}
            if len(indexes) != 1:
                continue
            slot = next(iter(indexes))
            if (values != {(0xf0, slot), (0x90, slot)}
                    or len(names_by_slot[0xf0, slot]) < 2
                    or names_by_slot[0x90, slot] != {name}):
                continue
            bank = 0x90
        if bank not in (0xf0, 0x90):
            continue
        index = slot + (256 if bank == 0x90 else 0)
        glyph, face = struct.unpack_from('BB', reader, base + 16 + 2 * index)
        if bank == 0xf0 and 1 <= face <= 4 and glyph:
            result[name] = (5 + face, glyph)
        elif bank == 0x90 and face in (3, 4) and glyph:
            # These second-bank faces are PI7 and PI8. Its first two faces
            # are standard Symbol and Hebrew, with different encodings.
            result[name] = (4 + face, glyph)
    return result


def _data_segment(reader):
    ne, = struct.unpack_from('<I', reader, 0x3c)
    if reader[ne:ne+2] != b'NE':
        raise ValueError('Expected a Windows NE resource')
    auto, = struct.unpack_from('<H', reader, ne+0xe)
    segments, = struct.unpack_from('<H', reader, ne+0x22)
    shift, = struct.unpack_from('<H', reader, ne+0x32)
    sector, = struct.unpack_from('<H', reader, ne + segments + (auto-1)*8)
    return sector << shift


def _pi_face(font):
    """Read Windows family-name records from an sfnt. Ignore all other faces."""
    if font[:4] != b'\0\1\0\0':
        return None
    tables, = struct.unpack_from('>H', font, 4)
    for i in range(tables):
        tag, _, offset, _ = struct.unpack_from('>4s3I', font, 12 + 16*i)
        if tag != b'name':
            continue
        _, count, strings = struct.unpack_from('>3H', font, offset)
        for j in range(count):
            platform, _, _, name, size, relative = struct.unpack_from('>6H', font, offset+6+12*j)
            if platform == 3 and name == 1:
                begin = offset + strings + relative
                value = font[begin:begin+size].decode('utf-16-be')
                match = re.fullmatch(r'Pi([6-9])OUP MT', value)
                if match:
                    return int(match.group(1))
    return None


def prepare_assets(source_path, private_dest, requested_entity_names):
    """Return bare entity name -> 'glyphs/FILENAME.svg' and write files flat in private_dest.

    The source may be an ISO, a mounted directory, a DAT with its matching
    installer alongside, or the matching installer itself. A missing installer,
    unrecognized edition, or unavailable Swift toolchain yields an empty map.
    """
    names = set(requested_entity_names)
    if not names or not shutil.which('swift'):
        return {}
    try:
        data = _installer(Path(source_path))
    except OSError:
        return {}
    if data is None:
        return {}
    faces, slots = {}, {}
    for member in _members(data, 0x3e2e):
        if member[:2] == b'MZ' and len(member) == 473392:
            slots = _entity_slots(member, _data_segment(member))
        face = _pi_face(member)
        if face is not None:
            faces[face] = member
    selected = {name: slots[name] for name in sorted(names)
                if name in slots and slots[name][0] in faces}
    if not selected:
        return {}
    dest = Path(private_dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as temp:
        root = Path(temp)
        for face in {face for face, _ in selected.values()}:
            (root / f'pi{face}.ttf').write_bytes(faces[face])
        pairs = sorted(set(selected.values()))
        args = [f'{face}:{slot}' for face, slot in pairs]
        helper = Path(__file__).with_name('glyph_outline.swift')
        swift = [shutil.which('swift')]
        # A translated Python can start a translated Swift interpreter, forcing
        # an expensive rebuild of macOS's system-module cache on Apple Silicon.
        if sys.platform == 'darwin' and subprocess.run(
                ['/usr/sbin/sysctl', '-n', 'hw.optional.arm64'], capture_output=True
        ).stdout.strip() == b'1':
            swift = ['/usr/bin/arch', '-arm64', *swift]
        subprocess.run([*swift, str(helper), str(root), *args], check=True,
                       stdout=subprocess.DEVNULL)
        outputs = {}
        for pair in pairs:
            filename = 'pi%d-%d.svg' % pair
            asset = root / filename
            if asset.is_file():
                asset.replace(dest / filename)
                outputs[pair] = 'glyphs/' + filename
    return {name: outputs[pair] for name, pair in selected.items() if pair in outputs}
