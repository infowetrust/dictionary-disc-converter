"""Synthetic resource and media fixtures only."""
import hashlib
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

from . import glyphs
from .test_decode import iso9660


def compressed(data):
    zipper = zlib.compressobj(wbits=-15)
    return zipper.compress(data) + zipper.flush() + struct.pack('<I', zlib.crc32(data))


def comparison(address, length, index, bank):
    return (bytes((0x6a, length, 0xb8)) + struct.pack('<H', address)
            + bytes.fromhex('8c da 52 50 ff 76 08 ff 76 06 9a 00 00 00 00 '
                            '83 c4 0a 3d 00 00 74 03 e9 00 00 c4 5e 0a 26 c6 07')
            + bytes([index]) + bytes.fromhex('c4 5e 0e 26 c6 07') + bytes([bank]))


class GlyphTests(unittest.TestCase):
    def test_variable_length_name_comparisons_and_ambiguity(self):
        reader = bytearray(450)
        reader[100:106] = b'star.\0'
        reader[130:135] = b'box.\0'
        reader[160:165] = b'bad.\0'
        reader[16+2*8:18+2*8] = bytes((99, 2))
        reader.extend(comparison(100, 5, 8, 0xf0))
        reader.extend(comparison(130, 4, 8, 0xf0) + comparison(130, 4, 5, 0x90))
        reader.extend(comparison(160, 3, 8, 0xf0))
        self.assertEqual(glyphs._entity_slots(bytes(reader), 0), {'star': (7, 99)})

    def test_second_bank_has_distinct_faces_and_checked_duplicate_resolution(self):
        reader = bytearray(1200)
        reader[800:805] = b'one.\0'
        reader[820:825] = b'two.\0'
        reader[16+2*7:18+2*7] = bytes((98, 2))
        reader[16+2*263:18+2*263] = bytes((100, 4))
        reader.extend(comparison(800, 4, 7, 0xf0) + comparison(800, 4, 7, 0x90))
        reader.extend(comparison(820, 4, 7, 0xf0))
        self.assertEqual(glyphs._entity_slots(bytes(reader), 0),
                         {'one': (8, 100), 'two': (7, 98)})

    def test_resources_require_correct_crc_and_stream_end(self):
        archive = b'header' + compressed(b'letters') + compressed(b'numbers')
        self.assertEqual(list(glyphs._members(archive, 6)), [b'letters', b'numbers'])
        for data in (archive[:-1], archive[:-1] + bytes([archive[-1] ^ 1])):
            with self.assertRaises(ValueError):
                list(glyphs._members(data, 6))

    def test_matching_local_installer_on_each_media_type(self):
        setup = b'synthetic setup'
        digest = hashlib.sha256(setup).hexdigest()
        with TemporaryDirectory() as temp, patch.multiple(
                glyphs, DAT_SIZE=9, SETUP_SIZE=len(setup), SETUP_SHA256=digest):
            root = Path(temp)
            installer = root/'sEtUp.ExE'
            installer.write_bytes(setup)
            dat = root/'oEd2.dAt'
            dat.write_bytes(b'disc data')
            image = root/'sample.iso'
            image.write_bytes(self._setup_iso(setup))
            for source in (root, installer, dat, image):
                with self.subTest(source=source):
                    self.assertEqual(glyphs._installer(source), setup)
            installer.write_bytes(bytes(len(setup)))
            self.assertIsNone(glyphs._installer(root))
            installer.unlink()
            self.assertEqual(glyphs.prepare_assets(dat, root/'unused', ['mystery']), {})
            self.assertFalse((root/'unused').exists())

    @staticmethod
    def _setup_iso(data):
        from .test_decode import record
        image = iso9660(data)
        offset = 23*2048
        entry = record(b'SeTuP.ExE;1', 27, len(data), 0)
        image[offset:offset+len(entry)] = entry
        return image


if __name__ == '__main__':
    unittest.main()
