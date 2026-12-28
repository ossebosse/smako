"""A published list saved one shop at a time, and read back for the shops somebody chose.

The files are binary snapshots (price_universe_snapshot: written atomically, checked
against their digest and bound to one code version) of the pieces in price_list_part.
The frame is written last: a folder with a frame has every shop of its list. A folder
belongs to one published list, one set of product facts and one code version, and is
never changed once its frame is there.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import threading
from collections import OrderedDict
from collections.abc import Iterable
from pathlib import Path

from app.services import price_universe_snapshot as snapshot
from app.services.price_list_part import ListFrame, frame_of, join, pieces_of, shops_needed
from app.services.price_universe_runtime import PreparedPriceUniverse

FOLDER = "shops"
# Read back into memory: about 8 kB a row with everything worked out for it.
KEPT_ROWS = 150_000
# Divided together when a list is saved; fewer take less memory, more take less time.
_AT_A_TIME = 8


def folder_for(root: Path, scope_id: str, source_sha256: str, facts_version: str) -> Path:
    facts = hashlib.sha256(str(facts_version).encode()).hexdigest()
    return (root / FOLDER / re.sub(r"[^\w-]+", "-", scope_id)
            / f"{source_sha256[:32]}-{facts[:16]}-{snapshot.code_fingerprint()[:24]}")


def _file(folder: Path, store_id: str) -> Path:
    return folder / f"{hashlib.sha256(store_id.encode()).hexdigest()[:32]}.pickle"


def save(root: Path, prepared: PreparedPriceUniverse, *, facts, links, source_sha256: str) -> Path:
    """Write the list's shops and return their folder. Nothing is written when it is there already."""
    folder = folder_for(root, prepared.universe.key.scope_id, source_sha256, facts.version)
    frame_file = folder / "frame.pickle"
    if frame_file.is_file():
        return folder
    shops = sorted(store.store_id for store in prepared.stores)
    for start in range(0, len(shops), _AT_A_TIME):
        for store_id, piece in pieces_of(prepared, shops[start:start + _AT_A_TIME], facts=facts, links=links).items():
            snapshot.write(piece, _file(folder, store_id), source_sha256=f"{source_sha256}/{store_id}")
    snapshot.write(frame_of(prepared, facts=facts, links=links), frame_file, source_sha256=source_sha256)
    return folder


def remove_siblings(folder: Path) -> None:
    """Drop the area's lists that ``folder`` replaced."""
    for path in folder.parent.iterdir():
        if path.is_dir() and path != folder:
            shutil.rmtree(path, ignore_errors=True)


class SavedListDamaged(RuntimeError):
    """A file is missing or not the one that was written; the list must be saved again."""


class SavedList:
    """The parts of one saved list. The most recently used shops stay in memory."""

    def __init__(self, folder: Path, source_sha256: str, *, kept_rows: int = KEPT_ROWS):
        self.folder, self._source, self._kept_rows = folder, source_sha256, kept_rows
        self.frame: ListFrame = self._read(folder / "frame.pickle", source_sha256)
        self._pieces: OrderedDict = OrderedDict()
        self._parts: OrderedDict = OrderedDict()
        self._lock = threading.Lock()
        self.joined = 0  # How many parts have been put together.

    def _read(self, path, source):
        found = snapshot.read(path, source_sha256=source)
        if found is None:
            raise SavedListDamaged(path.name)
        return found

    def _piece(self, store_id):
        if store_id not in self._pieces:
            self._pieces[store_id] = self._read(_file(self.folder, store_id), f"{self._source}/{store_id}")
        self._pieces.move_to_end(store_id)
        return self._pieces[store_id]

    def part(self, store_ids: Iterable[str]) -> PreparedPriceUniverse:
        """The list for these shops, joined once for everybody who chose the same ones."""
        shops, barcodes, lenders = shops_needed(self.frame, store_ids)
        key = (shops, barcodes)
        with self._lock:
            if key not in self._parts:
                self._parts[key] = join(self.frame, [self._piece(shop) for shop in sorted(shops | lenders)],
                                        shops, barcodes)
                self.joined += 1
            self._parts.move_to_end(key)
            # A part shares its rows with the pieces, so both are counted and the oldest go first.
            for kept, rows in ((self._parts, lambda part: len(part.universe.products)),
                               (self._pieces, lambda piece: len(piece.products))):
                while len(kept) > 1 and sum(map(rows, kept.values())) > self._kept_rows:
                    _, left = kept.popitem(last=False)
                    if kept is self._parts:
                        # They point at each other, and a plan process keeps its shops out of the
                        # garbage collection (chosen_shops), so nothing else would free them.
                        left.product_search_index.prepared = None
            return self._parts[key]
