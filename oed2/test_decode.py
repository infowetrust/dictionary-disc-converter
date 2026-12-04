"""Synthetic media fixtures only. Run with python3 -m unittest oed2.test_decode."""
import hashlib
from io import BytesIO
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from oed2 import decode


def block(symbols, counts, ids, offset=0):
    words = []
    first = 0
    for width, count in enumerate(counts, 1):
        words.extend(format(first+i, f'0{width}b') for i in range(count))
        first = (first+count) << 1
    dictionary = b''.join(s[:-1] + bytes([s[-1] | 128]) for s in symbols)
    encoded = ''.join(words[i] for i in ids)
    encoded += '0' * (-len(encoded) % 8)
    data = bytes(int(encoded[i:i+8], 2) for i in range(0, len(encoded), 8))
    header = struct.pack('>4I', offset, ids.count(0), len(dictionary), len(symbols))
    table = struct.pack(f'>{len(counts)+1}I', len(counts), *counts).ljust(384, b'\0')
    return (header + dictionary + table + data).ljust(decode.BLOCK_SIZE, b'\0')


def fixture():
    symbols = [b'\n', b'<e>', b'Q', b'xy', b'z', b'</e>']
    counts = [0, 2, 4]
    a = block(symbols, counts, [0, 1, 0, 3])
    b = block(symbols, counts, [0, 4, 0, 2, 0, 5], offset=2)
    header = bytearray(decode.BLOCK_SIZE)
    struct.pack_into('>I', header, 64, 3 * decode.BLOCK_SIZE)
    return bytes(header) + a + b


def both(value, size):
    return value.to_bytes(size, 'little') + value.to_bytes(size, 'big')


def record(name, extent, size, flags):
    rec = bytearray(33 + len(name) + int(len(name) % 2 == 0))
    rec[0] = len(rec)
    rec[2:10] = both(extent, 4)
    rec[10:18] = both(size, 4)
    rec[25] = flags
    rec[28:32] = both(1, 2)
    rec[32] = len(name)
    rec[33:33+len(name)] = name
    return rec


def iso9660(dat):
    sector = decode.SECTOR
    payload = 27
    root = 22
    sectors = payload + (len(dat)+sector-1)//sector
    image = bytearray(sectors * sector)
    # Boot descriptor precedes the primary descriptor; directory and DAT both
    # live at nonstandard extents. An earlier directory sector ends in padding.
    image[16*sector:16*sector+7] = b'\0CD001\x01'
    pvd = bytearray(sector)
    pvd[:7] = b'\x01CD001\x01'
    pvd[80:88] = both(sectors, 4)
    pvd[128:132] = both(sector, 2)
    dot = record(b'\0', root, 2*sector, 2)
    pvd[156:156+len(dot)] = dot
    image[17*sector:18*sector] = pvd
    image[18*sector:18*sector+7] = b'\xffCD001\x01'
    image[root*sector:root*sector+len(dot)] = dot
    entry = record(b'OED2.DAT;1', payload, len(dat), 0)
    image[(root+1)*sector:(root+1)*sector+len(entry)] = entry
    image[payload*sector:payload*sector+len(dat)] = dat
    return image


class DecoderTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.dat = fixture()
        self.digest = hashlib.sha1(self.dat).hexdigest()
        supported = patch.multiple(decode, DAT_SIZE=len(self.dat), DAT_SHA1=self.digest)
        supported.start()
        self.addCleanup(supported.stop)

    def test_dat_iso_and_mount_support_exact_joins(self):
        mount = self.root/'mount'
        mount.mkdir()
        dat = mount/'OeD2.DaT'
        dat.write_bytes(self.dat)
        image = self.root/'relocated.iso'
        image.write_bytes(iso9660(self.dat))
        for source in (dat, mount, image):
            with self.subTest(source=source):
                self.assertEqual(b''.join(decode.iter_blocks(source)), b'<e>xyzQ</e>')
                with decode.open_source(source) as media:
                    self.assertEqual(media.block_count, 2)
                    self.assertEqual(list(media.blocks(1, 2)), [b'zQ</e>'])
                    self.assertEqual(list(media.blocks(1, 1)), [])
                    with self.assertRaises(ValueError):
                        list(media.blocks(-1))

    def test_verification_precedes_first_output(self):
        bad = self.root/'bad.dat'
        bad.write_bytes(self.dat[:-1]+b'?')
        with self.assertRaisesRegex(decode.FormatError, 'checksum'):
            next(decode.iter_blocks(bad))
        bad.write_bytes(self.dat[:-1])
        with self.assertRaises(decode.FormatError):
            next(decode.iter_blocks(bad))
        bad.write_bytes(iso9660(self.dat)[:-1])
        with self.assertRaisesRegex(decode.FormatError, 'Truncated ISO'):
            next(decode.iter_blocks(bad))

    def test_invalid_directory_record_and_extent(self):
        for field, value in [(0, 16), (1, 1), (2, 255), (14, 255), (25, 128), (32, 250)]:
            image = iso9660(self.dat)
            start = 23 * decode.SECTOR
            image[start + field] = value
            with self.subTest(field=field), self.assertRaises(decode.FormatError):
                decode._iso_dat(BytesIO(image), len(image))
        with self.assertRaises(decode.FormatError):
            decode._iso_dat(BytesIO(b''), 0)

    def test_truncated_or_malformed_block(self):
        valid = self.dat[decode.BLOCK_SIZE:2*decode.BLOCK_SIZE]
        with self.assertRaisesRegex(decode.FormatError, 'compressed block'):
            decode.decode_block(valid[:-1])
        for offset, value in [(4, 99), (8, 1000000), (12, 0), (16, 0),
                              (16+struct.unpack_from('>I', valid, 8)[0], 0)]:
            data = bytearray(valid)
            struct.pack_into('>I', data, offset, value)
            with self.subTest(offset=offset), self.assertRaises(decode.FormatError):
                decode.decode_block(data)
        # A valid codeword fills the entire payload; there is no end marker.
        offset = 16 + struct.unpack_from('>I', valid, 8)[0] + 384
        no_end = valid[:offset] + b'\xff' * (len(valid)-offset)
        with self.assertRaisesRegex(decode.FormatError, 'without its padding'):
            decode.decode_block(no_end)

    def test_full_block_with_only_a_few_padding_bits(self):
        original = self.dat[decode.BLOCK_SIZE:2*decode.BLOCK_SIZE]
        position = 16 + struct.unpack_from('>I', original, 8)[0] + 384
        data = bytearray(original[:position])
        # 00 marks a position, 01 stands for <e>. Fill to the final byte
        # with complete 01 codes and only two 00 padding codes at its end.
        struct.pack_into('>I', data, 4, 1)
        n = decode.BLOCK_SIZE - position
        data.extend(b'\x15' + b'\x55' * (n-2) + b'\x50')
        self.assertEqual(decode.decode_block(data), b'<e>' * (4*n-3))

    def test_final_symbol_literal_suffix(self):
        original = self.dat[-decode.BLOCK_SIZE:]
        table_size = struct.unpack_from('>I', original, 8)[0]
        table = 16 + table_size
        data = bytearray(original[:table] + b'!\0' + original[table:-2])
        struct.pack_into('>I', data, 8, table_size + 2)
        self.assertEqual(decode.decode_block(data), b'zQ</e>!')

    def test_deep_canonical_code(self):
        counts = [0, 3] + [1]*14 + [2]
        symbols = [b'\n'] + [str(i).encode() for i in range(1, sum(counts))]
        longest = len(symbols)-1
        self.assertEqual(decode.decode_block(block(symbols, counts, [0, longest])),
                         symbols[longest])


if __name__ == '__main__':
    unittest.main()
