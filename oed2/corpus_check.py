"""Check the installed DDK body against the complete decoded disc, record by record."""
from itertools import zip_longest
from pathlib import Path
import re
import struct
import zlib

from .pipeline import batches, SENSE

OPEN_ID = re.compile(rb'<d:entry\b[^>]*?\sid="oed2-([0-9]+)"')
SOURCE_QUOTE = re.compile(rb"<q(?=[\s>])")
SENSE_CLASS = re.compile(rb' class="sense [^"]*"')
QUOTE_CLASS = b' class="quotation"'
END = b'</d:entry>'


def compiled_entries(path):
    # Apple's DDK stores compressed XHTML in a block table starting at byte 96.
    # A zero size terminates the block list; tables used by DCS follow it.
    tail = b''
    with path.open("rb") as body:
        body.seek(96)
        while True:
            size_bytes = body.read(4)
            if len(size_bytes) != 4:
                raise ValueError("truncated native body directory")
            size, = struct.unpack("<I", size_bytes)
            if not size:
                break
            if size < 8:
                raise ValueError("invalid native block size")
            header = body.read(8)
            if len(header) != 8:
                raise ValueError("truncated native block header")
            packed, expanded = struct.unpack("<II", header)
            if packed + 4 != size:
                raise ValueError("native compressed size mismatch")
            data = zlib.decompress(body.read(size - 8))
            if len(data) != expanded:
                raise ValueError("native content size mismatch")
            pieces = (tail + data).split(END)
            tail = pieces.pop()
            for piece in pieces:
                # DDK may add framing before the XML. Only the record is XHTML.
                begin = piece.find(b"<d:entry ")
                match = OPEN_ID.match(piece, begin) if begin != -1 else None
                if not match:
                    raise ValueError("compiled entry has no OED2 record ID")
                yield int(match[1]), piece[begin:]
    if b'<d:entry' in tail:
        raise ValueError("unfinished native record")


def verify_corpus(sgml: Path, bundle: Path):
    source = (record for batch in batches(sgml) for record in batch)
    compiled = compiled_entries(bundle / "Contents/Resources/Body.data")
    count = senses = quotes = 0
    for raw, built in zip_longest(source, compiled):
        if raw is None or built is None or raw[0] != built[0]:
            raise ValueError(f"native entry sequence differs after {count} matched records")
        n_senses = sum(1 for _ in SENSE.finditer(raw[1]))
        n_quotes = sum(1 for _ in SOURCE_QUOTE.finditer(raw[1]))
        if n_senses != len(SENSE_CLASS.findall(built[1])) or n_quotes != built[1].count(QUOTE_CLASS):
            raise ValueError(f"sense or quotation count differs from the disc in entry {raw[0]}")
        count += 1
        senses += n_senses
        quotes += n_quotes
    if not count:
        raise ValueError("native dictionary is empty")
    return {"records": count, "senses": senses, "quotations": quotes}
