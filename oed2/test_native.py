from pathlib import Path
import tempfile
import unittest

from .native import safe_image_reference, stage_images


class GlyphResources(unittest.TestCase):
    def test_nested_portable_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'assets'
            (source / 'marks').mkdir(parents=True)
            image = source / 'marks/example.svg'
            image.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
            work = root / 'build'
            self.assertEqual(stage_images(source, work), {'glyphs/marks/example.svg'})
            self.assertEqual(image.read_bytes(), (work / 'glyphs/marks/example.svg').read_bytes())

    def test_reference_cannot_escape_the_bundle(self):
        for ref in ('/glyphs/x.svg', 'https://example.org/glyphs/x.png', 'glyphs/../x.svg',
                    'glyphs/%2e%2e/x.svg', 'glyphs/x.png?q=1', 'glyphs/marks//x.svg',
                    'glyphs/x.pdf', 'glyphs/x.svg#fragment'):
            with self.subTest(ref=ref):
                self.assertFalse(safe_image_reference(ref))

    def test_asset_tree_cannot_link_to_an_external_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'assets'
            source.mkdir()
            (source / 'external.svg').symlink_to(root / 'somewhere-else.svg')
            with self.assertRaisesRegex(ValueError, 'symlink'):
                stage_images(source, root / 'build')
