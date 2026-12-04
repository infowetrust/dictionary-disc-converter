"""Generate and cache private glyph outlines from the supplied disc."""
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import tempfile

from .pipeline import file_digest


def prepare(work: Path, source: Path, text: Path):
    from .glyphs import installer_digest, prepare_assets
    from .render import SYMBOLS

    root = work / "media-assets"
    root.mkdir(exist_ok=True)
    known = {key.encode("ascii") for key in SYMBOLS}
    installer = installer_digest(source)
    if installer:
        with text.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            tokens = {m[1] for m in re.finditer(rb"&([A-Za-z0-9#_-]+)\.", data)}
        requested = sorted(key.decode("ascii") for key in tokens - known)
    else:
        requested = []
    package = Path(__file__).parent
    request = {
        "installer": installer, "names": requested,
        "extractor": [file_digest(package / f) for f in ("glyphs.py", "glyph_outline.swift")],
    }
    manifest = root / (hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest() + ".json")
    material = json.loads(manifest.read_text()) if manifest.is_file() else {}
    dest = root / material.get("key", "missing")
    cached = (material.get("mapping") and dest.is_dir() and
              all((dest / n).is_file() and file_digest(dest / n) == h for n,h in material["files"].items()))
    if not cached:
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            staged = Path(tmp) / "glyphs"
            staged.mkdir()
            mapping = prepare_assets(source, staged, requested)
            material = {
                "mapping": mapping,
                "files": {p.relative_to(staged).as_posix(): file_digest(p)
                          for p in sorted(staged.rglob("*")) if p.is_file()},
            }
            key = hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()
            material["key"] = key
            dest = root / key
            dest.mkdir(exist_ok=True)
            for p in staged.iterdir():
                os.replace(p, dest / p.name)
            new_manifest = Path(tmp) / "manifest.json"
            new_manifest.write_text(json.dumps(material, sort_keys=True))
            os.replace(new_manifest, manifest)
    # Relative glyph URLs in the working Apple XML resolve outside the repository.
    link = work / "glyphs"
    if not link.is_symlink() or link.readlink() != dest.relative_to(work):
        new = work / ".glyphs-new"
        new.unlink(missing_ok=True)
        new.symlink_to(dest.relative_to(work), target_is_directory=True)
        os.replace(new, link)
    return material["mapping"], dest, material["key"]
