"""Check staged files and every reachable Git snapshot before sharing."""
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_FILES = frozenset("""
.gitignore LICENSE README.md native/records.m tools/check_public.py
oed2/CHARACTERS-NOTICE.txt oed2/__init__.py oed2/__main__.py oed2/assets.py
oed2/characters.json oed2/content_check.py oed2/corpus_check.py oed2/decode.py
oed2/glyph_outline.swift oed2/glyphs.py oed2/links.py oed2/native.py
oed2/pipeline.py oed2/reader.css oed2/render.py oed2/sidebar.m oed2/sidebar.py
oed2/test_content_check.py oed2/test_corpus_check.py oed2/test_decode.py
oed2/test_glyphs.py oed2/test_links.py oed2/test_native.py oed2/test_pipeline.py
oed2/test_render.py oed2/test_sidebar.py oed2/test_subentries.py
""".split())
MAX_SOURCE_SIZE = 64 * 1024
GENERATED_ARTICLE = re.compile(rb'^\s*<d:entry\b[^>]*\bid="oed2-[0-9]+"', re.MULTILINE)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def check_snapshot(entries, seen, index=False):
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        stat, name = entry.split(b"\t", 1)
        mode, second, third = stat.decode().split()
        kind, oid = (third, second) if index else (second, third)
        path = name.decode("utf-8", errors="backslashreplace")
        if path not in PUBLIC_FILES or mode not in {"100644", "100755"}:
            raise ValueError(f"unexpected file or file type: {path}")
        if kind not in {"0", "blob"}:
            raise ValueError(f"unmerged or unsupported Git entry: {path}")
        if oid in seen:
            continue
        if int(git("cat-file", "-s", oid)) > MAX_SOURCE_SIZE:
            raise ValueError(f"oversized source blob: {path}")
        content = git("cat-file", "blob", oid)
        content.decode("utf-8")
        if b"\0" in content or GENERATED_ARTICLE.search(content):
            raise ValueError(f"binary data or generated article in {path}")
        seen.add(oid)


def main():
    seen = set()
    try:
        check_snapshot(git("ls-files", "--stage", "-z"), seen, index=True)
        revisions = git("rev-list", "--all").decode().splitlines()
        # Release refs may point to commits or annotated tags of commits.
        # Refuse a standalone blob/tree ref, which rev-list would skip.
        for ref in git("for-each-ref", "--format=%(refname)").decode().splitlines():
            git("rev-parse", "--verify", ref + "^{commit}")
        for revision in revisions:
            check_snapshot(git("ls-tree", "-r", "-z", revision), seen)
    except (ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Public checkout check failed: {error}")
    print(f"Checked the index, {len(revisions)} commits and {len(seen)} source blobs.")


if __name__ == "__main__":
    main()
