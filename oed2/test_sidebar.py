import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from .native import BUNDLE
from .sidebar import verify_sidebar


KIT = Path(os.environ.get('OED_DDK', '/Applications/Utilities/Dictionary Development Kit'))


@unittest.skipUnless(sys.platform == 'darwin' and (KIT / 'bin/build_dict.sh').is_file(),
                     'requires the macOS Dictionary Development Kit')
class SidebarIntegration(unittest.TestCase):
    def test_typed_results_group_select_and_lookup(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'entries.xml'
            source.write_text('''<d:dictionary xmlns:d="http://www.apple.com/DTDs/DictionaryService-1.0.rng"
                 xmlns="http://www.w3.org/1999/xhtml">
<d:entry id="parent" d:title="An unrelated entry">
    <d:index d:value="map" d:title="map, under an unrelated entry" d:priority="2"/>
    <div>Unrelated parent with a coincidentally indexed spelling.</div></d:entry>
<d:entry id="first" d:title="map, noun">
    <d:index d:value="map" d:title="map"/>
    <div>The <i>full</i> principal article.</div></d:entry>
<d:entry id="verb" d:title="map, verb">
    <d:index d:value="map" d:title="map (v.)"/>
    <div>Another sense.</div></d:entry>
<d:entry id="compound" d:title="map board">
    <d:index d:value="map board" d:title="map board"/>
    <div>The compound word.</div></d:entry>
<d:entry id="form1" d:title="same, n.">
    <d:index d:value="same" d:title="same"/>
    <div>A separate entry.</div></d:entry>
<d:entry id="form2" d:title="same, v.">
    <d:index d:value="same" d:title="same"/>
    <div>Another separate entry.</div></d:entry>
</d:dictionary>''')
            bundle = root / BUNDLE
            subprocess.run([sys.executable, Path(__file__).with_name('native.py'), 'build',
                            source, bundle, '--kit', KIT], check=True, capture_output=True)
            report = verify_sidebar(bundle, ['map', 'same', 'absent'],
                                    expected_first={'map': 'first'}, expected_public={'map': 'first'})
            self.assertEqual(report['map']['titles'],
                             ['map', 'map (v.)', 'map board', 'map, under an unrelated entry'])
            self.assertEqual([r['ids'] for r in report['map']['selected_rows']],
                             [['first'], ['verb'], ['compound'], ['parent']])
            self.assertEqual(report['same']['selected_rows'], [{'title': 'same', 'ids': ['form1','form2']}])
            self.assertEqual(report['absent']['titles'], [])
