"""Stream the early OED2 CD's compressed SGML from a verified local DAT or ISO.

The block layout is described by Tristan's Plan 9 decoder at
https://9p.io/sources/contrib/tristan/oed/README . No installer is needed.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import struct
from typing import BinaryIO, Iterator


DAT_SIZE = 635_400_192
DAT_SHA1 = '626fab18cc9a25feafcf4080901c834e3ca05af7'
# Independently decoded using the published Plan 9 bit-by-bit prefix ranges.
TEXT_SHA256 = '4795d7a91c8e9096514c5d15df0aa5150c5b3007efe1d9494c34bd65dd1df817'
BLOCK_SIZE = 32_768
SECTOR = 2_048
SYMBOL_END = re.compile(rb'[\x80-\xff]')
MAX_DECODED_BLOCK = 16 * 1024 * 1024


class FormatError(ValueError):
    """The media does not match the supported edition, or a structure is damaged."""


def _read(file: BinaryIO, offset: int, size: int) -> bytes:
    file.seek(offset)
    data = file.read(size)
    if len(data) != size:
        raise FormatError(f'Truncated source at byte {offset} (expected {size}, read {len(data)})')
    return data


def _both(data: bytes, offset: int, size: int) -> int:
    """ISO 9660 records integers twice, in opposite byte orders."""
    a = int.from_bytes(data[offset:offset+size], 'little')
    b = int.from_bytes(data[offset+size:offset+2*size], 'big')
    if a != b:
        raise FormatError('Inconsistent ISO 9660 integer')
    return a


def _extent(record: bytes, limit: int) -> tuple[int, int]:
    if len(record) < 34 or record[0] != len(record) or 33 + record[32] > len(record):
        raise FormatError('Malformed ISO 9660 directory record')
    if record[1] or record[26] or record[27] or record[25] & 128:
        raise FormatError('Interleaved, extended-attribute or multi-extent files are unsupported')
    offset = _both(record, 2, 4) * SECTOR
    length = _both(record, 10, 4)
    if offset + length > limit:
        raise FormatError('ISO extent extends beyond the volume')
    return offset, length


def _iso_dat(file: BinaryIO, size: int, name: bytes = b'OED2.DAT') -> tuple[int, int]:
    for offset in range(16 * SECTOR, size - SECTOR + 1, SECTOR):
        descriptor = _read(file, offset, SECTOR)
        if descriptor[1:7] != b'CD001\x01' or descriptor[0] == 255:
            break
        if descriptor[0] == 1:
            break
    else:
        raise FormatError('No ISO 9660 primary volume descriptor')
    if descriptor[:7] != b'\x01CD001\x01':
        raise FormatError('Expected the supported OED2.DAT or an ISO 9660 image containing it')
    if _both(descriptor, 128, 2) != SECTOR:
        raise FormatError('Unsupported ISO 9660 logical sector size')
    limit = _both(descriptor, 80, 4) * SECTOR
    if limit > size:
        raise FormatError('Truncated ISO 9660 volume')
    directory = descriptor[156:156+descriptor[156]]
    root, length = _extent(directory, limit)
    if not directory[25] & 2:
        raise FormatError('Invalid ISO 9660 root directory')
    found = None
    for off in range(0, length, SECTOR):
        sector = _read(file, root+off, min(SECTOR, length-off))
        pos = 0
        while pos < len(sector) and sector[pos]:
            record = sector[pos:pos+sector[pos]]
            if len(record) < 34 or len(record) != record[0] or 33+record[32] > len(record):
                raise FormatError('Truncated ISO 9660 directory record')
            if record[33:33+record[32]].upper() in (name + b';1', name):
                if found is not None or record[25] & 2:
                    raise FormatError(f'Ambiguous {name.decode()} in the ISO root directory')
                found = _extent(record, limit)
            pos += len(record)
    if found is None:
        raise FormatError(f'The ISO root directory has no {name.decode()}')
    return found


def decode_block(block: bytes) -> bytes:
    """Decode one complete block, dropping search-position markers and terminal padding."""
    if len(block) != BLOCK_SIZE:
        raise FormatError(f'Expected a {BLOCK_SIZE}-byte compressed block')
    _, positions, dictionary_size, count = struct.unpack_from('>4I', block)
    table = 16 + dictionary_size
    payload = table + 0x180
    if not count or count > dictionary_size or payload >= BLOCK_SIZE:
        raise FormatError('Invalid symbol dictionary bounds')
    dictionary = block[16:table]
    symbols = []
    begin = 0
    for end in SYMBOL_END.finditer(dictionary):
        last = end.start()
        symbols.append(dictionary[begin:last] + bytes((dictionary[last] & 127,)))
        begin = end.end()
    if len(symbols) != count or symbols[0] != b'\n':
        raise FormatError('Invalid symbol dictionary')
    # The Plan 9 reader extends the final symbol through a literal suffix
    # before any NUL alignment bytes. Preserve its bytes if present.
    symbols[-1] += dictionary[begin:].split(b'\0', 1)[0]
    width, = struct.unpack_from('>I', block, table)
    if not 1 <= width <= 31:
        raise FormatError('Invalid prefix-code width')
    counts = struct.unpack_from(f'>{width}I', block, table+4)
    if sum(counts) != count or counts[0] != 0:
        raise FormatError('Invalid prefix-code counts')

    # Each entry in this lookup consumes a variable number of bits. The
    # fallback keeps even an unusually deep prefix tree bounded in memory.
    front = min(width, 16)
    lookup = [None] * (1 << front)
    deep = []
    first = index = 0
    for bits, length in enumerate(counts, 1):
        if first + length > (1 << bits):
            raise FormatError('Oversubscribed prefix codes')
        if bits <= front:
            copies = 1 << (front-bits)
            offset = first * copies
            for k in range(index, index+length):
                lookup[offset:offset+copies] = [(bits, symbols[k] if k else b'')] * copies
                offset += copies
        elif length:
            deep.append((width-bits, first, first+length, index, bits))
        first = (first + length) << 1
        index += length
    if first != 1 << (width+1):
        raise FormatError('Incomplete prefix codes')

    # Read several bytes at a time and keep input bits in a small register.
    # The extra zero bytes support lookahead only, never consumed input.
    data = block[payload:]
    padded = data + b'\0' * (8 - len(data) % 4)
    words = iter(struct.iter_unpack('>I', padded))
    remaining = len(data) * 8
    available = register = markers = zeros = 0
    mask = (1 << front) - 1
    result = bytearray()
    while remaining:
        if available < width:
            register = ((register & ((1 << available)-1)) << 32) | next(words)[0]
            available += 32
        entry = lookup[(register >> (available-front)) & mask]
        if entry is None:
            value = (register >> (available-width)) & ((1 << width)-1)
            for shift, low, high, idx, bits in deep:
                code = value >> shift
                if low <= code < high:
                    entry = bits, symbols[idx + code - low]
                    break
        if entry is None:
            raise FormatError('Unknown prefix code')
        bits, symbol = entry
        if bits > remaining:
            break
        available -= bits
        remaining -= bits
        if symbol:
            if len(result) + len(symbol) > MAX_DECODED_BLOCK:
                raise FormatError('Unreasonable expanded block size')
            result.extend(symbol)
            markers += zeros
            zeros = 0
        else:
            zeros += 1
            if zeros == 6:
                if markers != positions:
                    raise FormatError(f'Expected {positions} logical positions, found {markers}')
                return bytes(result)
    # A full 32 KiB block can end before six padding codes fit. Its count of
    # completed logical positions still agrees with the header. Any residual
    # bits must be zero (the beginning of another padding code).
    tail = (register >> (available - remaining)) & ((1 << remaining) - 1)
    if markers == positions and tail == 0:
        return bytes(result)
    raise FormatError('Compressed block ended without its padding marker')


@dataclass(frozen=True)
class Media:
    file: BinaryIO
    offset: int
    text_offset: int
    block_count: int

    def blocks(self, start: int = 0, stop: int | None = None) -> Iterator[bytes]:
        """Yield SGML bytes verbatim. A word, element or entry may span two blocks."""
        if stop is None:
            stop = self.block_count
        if not 0 <= start <= stop <= self.block_count:
            raise ValueError('Invalid compressed block range')
        for number in range(start, stop):
            position = self.offset + self.text_offset + number * BLOCK_SIZE
            try:
                data = decode_block(_read(self.file, position, BLOCK_SIZE))
            except FormatError as error:
                raise FormatError(f'Block {number}: {error}') from error
            yield data


@contextmanager
def open_source(path: Path | str) -> Iterator[Media]:
    """Open a DAT, an ISO, or a mounted CD directory. Verify before yielding text."""
    path = Path(path)
    if path.is_dir():
        matches = [child for child in path.iterdir()
                   if child.name.casefold() in ('oed2.dat', 'oed2.dat;1') and child.is_file()]
        if len(matches) != 1:
            raise FormatError('The mounted directory must contain exactly one OED2.DAT')
        path = matches[0]
    with path.open('rb') as file:
        file.seek(0, 2)
        file_size = file.tell()
        if file_size == DAT_SIZE or path.name.casefold() in ('oed2.dat', 'oed2.dat;1'):
            offset, size = 0, file_size
        else:
            offset, size = _iso_dat(file, file_size)
        if size != DAT_SIZE:
            raise FormatError(f'Unsupported OED2.DAT size: {size}, expected {DAT_SIZE}')
        digest = hashlib.sha1()
        file.seek(offset)
        left = size
        while left:
            data = file.read(min(4*1024*1024, left))
            if not data:
                raise FormatError('Truncated OED2.DAT during verification')
            digest.update(data)
            left -= len(data)
        if digest.hexdigest() != DAT_SHA1:
            raise FormatError('OED2.DAT checksum differs from the supported early CD edition')
        header = _read(file, offset, 68)
        start = struct.unpack_from('>I', header, 0)[0] + BLOCK_SIZE
        end = struct.unpack_from('>I', header, 64)[0]
        if not BLOCK_SIZE <= start < end <= size or (end-start) % BLOCK_SIZE:
            raise FormatError('Invalid compressed text boundaries in OED2.DAT')
        yield Media(file, offset, start, (end-start)//BLOCK_SIZE)


def iter_blocks(path: Path | str) -> Iterator[bytes]:
    with open_source(path) as source:
        yield from source.blocks()
