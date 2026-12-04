# Dictionary Disc Converter

Build a searchable, offline macOS Dictionary entry source from your own early CD-ROM of the *Oxford English Dictionary, Second Edition*. This independent project is unaffiliated with Oxford University Press and Apple. It distributes converter code only. The input media and generated dictionary are for your local workflow.

## Set up another Mac

1. Install Python 3.11 or later. On an Apple Silicon Mac, use a native arm64 Python if available. The converter uses Python's standard library.
2. Install the Xcode Command Line Tools with `xcode-select --install`. Check `xcrun --find clang` and `xcrun --find swift` once installation finishes.
3. Sign in to Apple Developer Downloads and find **Additional Tools for Xcode**. Open the downloaded disk image and copy **Utilities → Dictionary Development Kit** to a folder on your Mac. The tested kit has a universal arm64/x86_64 `add_body_record` binary dated August 2023. Confirm your copy contains `bin/build_dict.sh` and `bin/add_body_record`. [Apple developer downloads](https://developer.apple.com/download/all/)
4. Clone or extract this repository and open Terminal in the resulting directory. Point the converter to your kit and run the disc-free tests.

```sh
export OED_DDK="/Applications/Utilities/Dictionary Development Kit"
test -x "$OED_DDK/bin/build_dict.sh"
python3 -m unittest discover -s oed2 -t .
```

The native integration test skips when the kit is missing. The full build has been verified on Apple Silicon with macOS 15.7.3. Other macOS versions and Intel Macs are untested.

## Build and install

Use the early CD whose `OED2.DAT` is **635,400,192 bytes** and has SHA-1 `626fab18cc9a25feafcf4080901c834e3ca05af7`. To check a loose DAT file, run `shasum -a 1 "/path/to/OED2.DAT"`. The converter verifies the DAT inside an ISO or mounted CD automatically. Later CD editions use different formats.

```sh
python3 -m oed2 "/path/to/your-disc.iso" --install
```

You can pass the mounted CD directory or the DAT file in place of the ISO. Prefer the ISO or mounted CD for rare glyphs. The converter reads the matching installer as data for glyph outlines. If you supply a loose DAT, keep its original `SETUP.EXE` alongside it for the same coverage. Glyphs without a Unicode mapping or recoverable outline appear as source codes.

Allow several GB of free disk space and plan for tens of minutes on a first build. Work stays under `~/Library/Caches/org.oed-desktop.oed2/early-cd` by default. Run the same command after an interruption to reuse completed stages. Use `--work-dir` to select a private directory outside the checkout. Omit `--install` to build and verify only.

Quit and reopen **Dictionary**, select **OED2**, then search for **map**, **house**, and **line**. Builds verify search selection for these words. The main *map* noun should contain 18 sense sections, including subdivisions, and 102 historical quotations. If the source tab is hidden, enable it in **Dictionary → Settings**.

## Reading style

The print-inspired layout uses Times New Roman, bold headwords and sense labels, regular-weight historical forms, and slightly smaller indented quotations with small-cap authors and italic titles. The forms and etymology run at 78% of the definition size, including the editorial notes inside the etymology brackets. The converter preserves word spacing between citation fields. Blue underlined words mark explicit cross-references from the source. Dictionary.app's text-size controls scale the page. [Stylesheet](oed2/reader.css)

## Sharing the code

Keep the disc image, DAT and installer, decoded records, generated XML, compiled dictionary, generated glyphs, and full-entry screenshots or logs in private storage. Use invented text when filing bugs or adding tests. The copyright and license for this code are in [LICENSE](LICENSE), with third-party mapping credits in [CHARACTERS-NOTICE.txt](oed2/CHARACTERS-NOTICE.txt).

Before sharing a Git checkout, run `python3 tools/check_public.py` after staging the changes. It checks staged files and all reachable Git history against a source-file allowlist and rejects binary or oversized blobs. Review source and fixture changes for copied dictionary text too. The file check cannot identify prose pasted into otherwise valid source code.
