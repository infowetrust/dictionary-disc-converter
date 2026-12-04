"""Convert an early OED2 CD, ISO or OED2.DAT on this Mac into a native dictionary."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

from .assets import prepare as prepare_glyphs
from .content_check import verify_content
from .corpus_check import verify_corpus
from .links import repair_links
from .pipeline import file_digest, render_file
from .sidebar import verify_sidebar

PACKAGE = Path(__file__).resolve().parent
PROJECT = PACKAGE.parent
WORK = Path.home() / "Library/Caches/org.oed-desktop.oed2/early-cd"
BUNDLE = "OED2.dictionary"
# Stable article IDs on the checksum-pinned pressing. These typed queries once
# opened articles whose printed lists contained an abbreviated compound.
SEARCH_CHECKS = {
    "house": "oed2-108565", "line": "oed2-133565", "map": "oed2-140403",
    "finance house": "oed2-84857", "delay line": "oed2-59989",
    "end": "oed2-74855", "-end (suffix)": "oed2-74860",
}


def recipe(files):
    h = sha256()
    for file in sorted(files):
        h.update(file.name.encode() + b"\0" + file.read_bytes())
    return h.hexdigest()


def load(path):
    if path.exists():
        return json.loads(path.read_text())
    return {}


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    temp.replace(path)


@contextmanager
def exclusive(work):
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = work / ".oed2-workspace"
    if not marker.exists():
        if any(work.iterdir()):
            raise ValueError(f"choose an empty working directory or an existing OED2 build: {work}")
        marker.touch()
    with (work / ".lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(f"Another conversion is using {work}") from None
        yield


def native(*args):
    subprocess.run([sys.executable, str(PACKAGE / "native.py"), *map(str, args)], check=True)


def run(args):
    from .decode import DAT_SHA1, TEXT_SHA256, open_source
    work = args.work_dir.expanduser().resolve()
    if work.is_relative_to(PROJECT):
        raise ValueError("choose a working directory outside the source repository")
    source = args.source.expanduser().resolve(strict=True)
    with exclusive(work), open_source(source) as media:
        sgml = work / "records.sgml"
        xml = work / "Dictionary.xml"
        statepath = work / "state.json"
        state = load(statepath)
        if not (state.get("media") == DAT_SHA1 and
                sgml.exists() and file_digest(sgml) == state.get("sgml_sha256") == TEXT_SHA256):
            print("Decoding the source disc…", flush=True)
            temp = work / "records.partial"
            with temp.open("wb") as f:
                for block in media.blocks():
                    f.write(block)
            if file_digest(temp) != TEXT_SHA256:
                raise ValueError("decoded text differs from the reference for this pressing")
            temp.replace(sgml)
            state = {"media": DAT_SHA1, "sgml_sha256": TEXT_SHA256}
            save(statepath, state)
        glyphs, assets_dir, asset_key = prepare_glyphs(work, source, sgml)
        print(f"Original-media glyph mappings: {len(glyphs)}", flush=True)
        render_files = [PACKAGE / f for f in ("render.py", "characters.json", "pipeline.py", "links.py")]
        render_code = recipe(render_files)
        renderer = sha256((render_code + asset_key).encode()).hexdigest()
        if not (state.get("renderer") == renderer and xml.exists() and
                file_digest(xml) == state.get("xml_sha256") and (work / "qa.json").exists()):
            print("Rendering entries and checking map against the source…", flush=True)
            temp = work / "Dictionary.partial"
            report = render_file(sgml, temp, args.jobs, glyphs)
            report["cross_reference_lookup"] = repair_links(temp)
            if recipe(render_files) != render_code:
                raise ValueError("the renderer changed during conversion; rerun to use the updated files")
            counts = report["counts"]
            if (counts["main_entries"], counts["variants"]) != (231155, 60433):
                raise ValueError(f"source entry totals differ from this pressing: {counts!r}")
            sample = [(row["senses"], row["quotations"]) for row in report["map"]]
            if sample != [(18, 102), (1, 2), (14, 31), (1, 1), (0, 0)]:
                raise ValueError(f"unexpected map homograph coverage: {sample!r}")
            temp.replace(xml)
            report["media_glyph_names"] = len(glyphs)
            save(work / "qa.json", report)
            state.update(renderer=renderer, xml_sha256=file_digest(xml))
            save(statepath, state)
        report = load(work / "qa.json")
        print(f"Rendered {report['counts']['records']:,} entries. QA report: {work / 'qa.json'}", flush=True)
        if args.xml_only:
            return
        # Keep each complete build usable while the next version is being compiled.
        css = PACKAGE / "reader.css"
        compiler_id = recipe([css, PACKAGE / "native.py"])
        build_key = sha256((state["xml_sha256"] + asset_key + compiler_id).encode()).hexdigest()
        bundle_dir = work / "builds" / build_key
        bundle_dir.mkdir(parents=True, exist_ok=True)
        bundle = bundle_dir / BUNDLE
        if not bundle.is_dir():
            extra = ["--assets", assets_dir] if glyphs else []
            native("build", xml, bundle, "--css", css, *extra)
        corpus = verify_corpus(sgml, bundle)
        print(f"Matched all {corpus['records']:,} native records, "
              f"{corpus['senses']:,} sense sections and {corpus['quotations']:,} quotation elements to the disc.",
              flush=True)
        report["compiled_corpus"] = corpus
        report["compiled_content"] = verify_content(xml, bundle, progress=True)
        report["typed_search"] = verify_sidebar(bundle, SEARCH_CHECKS, expected_first=SEARCH_CHECKS,
                                                expected_public=SEARCH_CHECKS)
        save(work / "qa.json", report)
        words = ["map", *report["lookup_sample"]]
        native("verify", xml, bundle, *(flag for word in words for flag in ("--word", word)))
        if args.install:
            native("install", xml, bundle, "--activate")
        print(f"Native dictionary: {bundle}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="local CD, ISO image, or OED2.DAT")
    parser.add_argument("--work-dir", type=Path, default=WORK, help="private, resumable build directory")
    parser.add_argument("--jobs", type=int, default=min(5, os.cpu_count() or 1))
    parser.add_argument("--install", action="store_true", help="install into your Dictionaries folder")
    parser.add_argument("--xml-only", action="store_true", help="stop after rendering and source QA")
    args = parser.parse_args()
    if args.jobs < 1 or (args.install and args.xml_only):
        parser.error("choose a positive worker count and one final build target")
    try:
        run(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"oed2: {exc}\n")


if __name__ == "__main__":
    main()
