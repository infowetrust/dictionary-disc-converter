"""Stream CD records, render in bounded batches and check the result against the source."""
from __future__ import annotations

import collections
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import mmap
from pathlib import Path
import re
import xml.etree.ElementTree as ET

D = "http://www.apple.com/DTDs/DictionaryService-1.0.rng"
X = "http://www.w3.org/1999/xhtml"
ROOT = f'<?xml version="1.0" encoding="UTF-8"?>\n<d:dictionary xmlns:d="{D}" xmlns="{X}">\n'
OPEN = re.compile(rb"<(e|ve)(?=[\s>])[^>]*>")
SPACE = re.compile(rb"\s*")
SENSE = re.compile(rb"<(s[0-7][a-z]*|sgk|sn)(?=[\s>])([^>]*)>")
QUOTE = re.compile(rb"<q(?=[\s>])[^>]*>(.*?)</q>", re.S)
HEADGROUP = re.compile(rb"<hg\b[^>]*>(.*?)</hg>", re.S)
NUMBER = re.compile(rb"\bnum=([^\s>]+)")
WORD_MAP = re.compile(rb"<hw>map</hw>", re.I)


def file_digest(path: Path) -> str:
    h = sha256()
    with path.open("rb") as src:
        while data := src.read(4 << 20):
            h.update(data)
    return h.hexdigest()


def batches(path: Path, limit=1 << 20):
    """Emit every top-level record, rejecting missing endings and unclaimed bytes."""
    with path.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        pos = ordinal = 0
        records = []
        total = 0
        while pos < len(data):
            pos = SPACE.match(data, pos).end()
            if pos == len(data):
                break
            start = OPEN.match(data, pos)
            if not start:
                raise ValueError(f"unexpected material at SGML byte {pos}")
            end_tag = b"</" + start[1] + b">"
            end = data.find(end_tag, start.end())
            if end == -1 or OPEN.search(data, start.end(), end):
                raise ValueError(f"unbalanced top-level record at SGML byte {pos}")
            end += len(end_tag)
            ordinal += 1
            records.append((ordinal, data[pos:end]))
            total += end - pos
            pos = end
            if total >= limit:
                yield records
                total = 0
                records = []
        if records:
            yield records


def map_checks(raw: bytes, xml: str) -> dict:
    """Independently compare every source sense and quotation in the requested QA word."""
    entry = ET.fromstring(xml)
    groups = collections.defaultdict(list)
    for el in entry.iter():
        for cls in el.get("class", "").split():
            groups[cls].append(el)
    source_senses = list(SENSE.finditer(raw))
    source_quotes = list(QUOTE.finditer(raw))
    if len(source_senses) != len(groups["sense"]) or len(source_quotes) != len(groups["quotation"]):
        raise ValueError(f"map: source/rendered sense or quotation count differs in {entry.get('id')}")
    for src, dst in zip(source_senses, groups["sense"]):
        if src[1].decode() not in dst.get("class", "").split():
            raise ValueError(f"map: sense hierarchy differs in {entry.get('id')}")
        number = NUMBER.search(src[2])
        if number:
            expected = number[1].decode()
            label = next((el for el in dst if "sense-label" in el.get("class", "").split()), None)
            if label is None or "".join(label.itertext()).strip(".() ") != expected:
                raise ValueError(f"map: sense label {expected!r} lost in {entry.get('id')}")
    # Check date tokens and the sequence of words in each corresponding quotation.
    # Separate tests cover typography and entity translation.
    for src, dst in zip(source_quotes, groups["quotation"]):
        body = src[1]
        plain = " ".join("".join(dst.itertext()).split())
        dates = re.findall(rb"<qd>(.*?)</qd>", body, re.S)
        for dat in dates:
            for year in re.findall(rb"\d{3,4}", re.sub(rb"<[^>]*>", b"", dat)):
                if year.decode() not in plain:
                    raise ValueError(f"map: quotation date lost in {entry.get('id')}")
        quoted = re.search(rb"<qt>(.*?)</qt>", body, re.S)
        if quoted:
            stripped = re.sub(rb"<[^>]*>|&[\w-]+[.;]", b" ", quoted[1])
            anchors = re.findall(rb"[A-Za-z]{4,}", stripped)
            words = re.sub(r"\s+", "", plain).casefold()
            offset = 0
            for anchor in anchors:
                found = words.find(anchor.decode().lower(), offset)
                if found == -1:
                    raise ValueError(f"map: quotation text differs in {entry.get('id')}")
                offset = found + len(anchor)
    return {
        "id": entry.get("id"),
        "title": entry.get(f"{{{D}}}title"),
        "senses": len(source_senses),
        "main_senses": sum(s[1] == b"s4" for s in source_senses),
        "quotations": len(source_quotes),
        "numbered_senses": [m[1].decode() for s in source_senses if (m := NUMBER.search(s[2]))],
        "kind": "variant" if raw.startswith(b"<ve") else "entry",
    }


def preferred_records(source):
    """Pick one full article per spelling for the first typed-search result."""
    from .render import headword_key, primary_spelling
    best = {}
    for batch in batches(source):
        for ordinal, raw in batch:
            heading = HEADGROUP.search(raw)
            word = primary_spelling(heading[0]) if heading else ''
            key = headword_key(word or f'OED entry {ordinal}')
            # Number of dated quotations measures the extent of the article.
            # Source order settles ties, including unnumbered variant records.
            rank = (not raw.startswith(b'<ve'), bool(SENSE.search(raw)),
                    raw.count(b'<q>'), -ordinal)
            if key not in best or rank > best[key]:
                best[key] = rank
    return {key: -rank[-1] for key, rank in best.items()}


_worker_preferred = None


def _configure_worker(glyphs, preferred):
    from .render import configure_glyphs
    global _worker_preferred
    configure_glyphs(glyphs)
    _worker_preferred = preferred


def render_batch(batch, preferred=None):
    from .render import render_entry
    out = bytearray()
    counts = collections.Counter()
    details = collections.defaultdict(collections.Counter)
    maps = []
    coverage = {}
    for ordinal, raw in batch:
        xml, stats = render_entry(raw, ordinal, _worker_preferred if preferred is None else preferred)
        out.extend(xml.encode("utf-8"))
        out.extend(b"\n")
        counts["records"] += 1
        counts["variants" if raw.startswith(b"<ve") else "main_entries"] += 1
        for name in ("senses", "quotations", "cross_references"):
            counts[name] += stats[name]
        for name in ("unknown_entities", "unknown_tags", "image_entities", "repairs"):
            details[name].update(stats.get(name, {}))
        head = stats["headwords"][0]
        if re.fullmatch(r"[a-z]{5,18}", head) and stats["quotations"]:
            coverage.setdefault(head[0], head)
        hg = HEADGROUP.search(raw)
        if hg and WORD_MAP.search(hg[1]):
            maps.append(map_checks(raw, xml))
    return out, counts, details, maps, coverage


def rendered_batches(path, jobs, glyphs, preferred):
    from .render import configure_glyphs
    if jobs == 1:
        configure_glyphs(glyphs)
        for batch in batches(path):
            yield render_batch(batch, preferred)
    else:
        pending = collections.deque()
        with ProcessPoolExecutor(max_workers=jobs, initializer=_configure_worker, initargs=(glyphs, preferred)) as pool:
            for batch in batches(path):
                pending.append(pool.submit(render_batch, batch))
                if len(pending) >= jobs * 2:
                    yield pending.popleft().result()
            while pending:
                yield pending.popleft().result()


def render_file(source, dest, jobs, glyphs=None):
    counts = collections.Counter()
    detail = collections.defaultdict(collections.Counter)
    maps = []
    coverage = {}
    preferred = preferred_records(source)
    with dest.open("wb") as output:
        output.write(ROOT.encode())
        last_report = 0
        for data, n, diagnostics, sample, keys in rendered_batches(source, jobs, glyphs or {}, preferred):
            output.write(data)
            counts.update(n)
            for name, tally in diagnostics.items():
                detail[name].update(tally)
            maps.extend(sample)
            for letter, word in keys.items():
                coverage.setdefault(letter, word)
            if counts["records"] - last_report >= 25000:
                print(f"Rendered {counts['records']:,} records", flush=True)
                last_report = counts["records"]
        output.write(b"</d:dictionary>\n")
    if not counts["records"]:
        raise ValueError("no dictionary records")
    return {"counts": dict(counts), "map": maps, "diagnostics": dict(detail),
            "lookup_sample": list(coverage.values())}
