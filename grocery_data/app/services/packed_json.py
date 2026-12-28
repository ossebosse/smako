"""A large price list is packed on disk; everybody reads it the same way.

Every shop repeats the same goods, so a packed list is a tenth of the size: Stockholm's
246 MB became 26 MB in 1.4 s (2026-12-28), and with ICA's and Willys' full ranges it stays
well under the 500 MB a published list may be. Smaller lists are written plainly as
before, so an earlier version can still read them after a rollback.
"""
from __future__ import annotations

import gzip
import zlib
from contextlib import contextmanager
from pathlib import Path

PACK_ABOVE_BYTES = 300_000_000
_GZIP = b"\x1f\x8b"


@contextmanager
def open_text(path: Path):
    """The file's JSON text, whether it is packed or not."""
    with path.open("rb") as raw:
        packed = raw.read(2) == _GZIP
    try:
        with gzip.open(path, "rt", encoding="utf-8") if packed else path.open("r", encoding="utf-8") as source:
            yield source
    except (EOFError, gzip.BadGzipFile, zlib.error) as exc:
        raise ValueError("the packed price list is damaged") from exc


def list_stores(path: Path) -> list[dict]:
    """The shops of a published list, without holding its products."""
    from grocery_data.app.services.json_document_reader import JsonDocumentReader

    with open_text(path) as source:
        reader = JsonDocumentReader(source)

        def passed_over():
            return reader.array(lambda: reader.value(lambda raw: None))

        value = reader.object({
            "universe": lambda: reader.object({"products": passed_over}),
            **{name: passed_over for name in ("canonical_candidates", "semantic_canonical_candidates",
                                              "matched_canonical_candidates")}})
        reader.finish()
    return value["stores"]


@contextmanager
def packed_into(raw):
    """Write packed bytes to an open file. The same content always gives the same bytes."""
    with gzip.GzipFile(filename="", mode="wb", compresslevel=1, fileobj=raw, mtime=0) as packed:
        yield packed
