"""Tables in one read-only file, where each value is read when somebody asks for it.

A municipality's price list has 60 000-150 000 rows and took about 2 GB in memory with
everything worked out for it, whether anybody used it or not. Forty of them do not fit
(owner goal 2026-12-27). Here the values stay in the file, and the process keeps the
ones it used last.

Three kinds of table: ``Rows`` (by position, 0, 1, 2 ...), ``Keyed`` (a read-only mapping in
the order it was written) and single values. A ``Keyed`` table finds a key through sorted
hashes in the file, so not even the keys are in memory. The file is mapped, so the
processes forked from the app share its pages instead of copying them.

The values are pickled one by one. What many of them have in common (field names, shop
names, dates, classes) is written once and shared by everything read back. The files are
the app's own: written atomically, bound to their source and code version like the
snapshots (price_universe_snapshot), with a checksum per value.
"""
from __future__ import annotations

import enum
import hashlib
import io
import json
import mmap
import os
import pickle
import struct
import zlib
from array import array
from bisect import bisect_left
from collections.abc import Iterable, Iterator, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from time import monotonic
from types import FunctionType

from app.models.compact import _FrozenSupplied as _Pooled
from app.services.price_universe_snapshot import _Pickler, code_fingerprint

FORMAT = "smako-disk-tables-v1"
_MAGIC = b"SMAKO-TABLES\n"
_FOOTER = struct.Struct("<QQI")  # Where the directory is, its length and its checksum.
_LENGTH, _CHECKSUM = struct.Struct("<I"), struct.Struct("<I")
# Text and times that occur this often are written once; rarer ones stay with their value.
_COMMON_FROM = 16
_COUNTED = (str, date, datetime)
_LARGE_VALUE = 4096


class DamagedTables(RuntimeError):
    """A value is not what was written; the file must be made again."""


def _hash(key) -> int:
    return int.from_bytes(hashlib.blake2b(repr(key).encode(), digest_size=8).digest(), "little")


class _SharingPickler(_Pickler):
    """Writes one value at a time; what many values have in common gets a number."""

    def __init__(self):
        self._buffer = io.BytesIO()
        super().__init__(self._buffer, pickle.HIGHEST_PROTOCOL)
        self.shared: list = []
        self._numbers: dict = {}
        self._seen: dict[str, int] = {}

    def persistent_id(self, obj):
        kind = type(obj)
        # Classes, functions and enum members are few. The pooled field names are a kind of
        # frozenset of their own; plain sets are values like others.
        few = kind is type or isinstance(obj, (type, enum.Enum, FunctionType, _Pooled))
        if not few and kind not in _COUNTED:
            return None
        key = (kind, obj)
        number = self._numbers.get(key)
        if number is None:
            if not few:
                times = self._seen.get(key, 0) + 1
                if times < _COMMON_FROM:
                    self._seen[key] = times
                    return None
                self._seen.pop(key, None)
            number = self._numbers[key] = len(self.shared)
            self.shared.append(obj)
        return number

    def value(self, obj) -> bytes:
        self._buffer.seek(0)
        self._buffer.truncate()
        self.clear_memo()
        self._values.clear()  # The snapshot's own sharing, which keeps every value it has seen.
        self.dump(obj)
        payload = self._buffer.getvalue()
        if len(payload) > _LARGE_VALUE:
            # Python's pickler keeps the room a large value needed and wipes all of it before
            # every value after it: 550 µs instead of 1 µs for each small one (2026-12-28).
            _Pickler.__init__(self, self._buffer, pickle.HIGHEST_PROTOCOL)
        return payload


class TablesWriter:
    """Writes the tables of one file; ``finish`` gives it its real name."""

    def __init__(self, path: Path, *, source_sha256: str):
        self.path, self._source = path, source_sha256
        path.parent.mkdir(parents=True, exist_ok=True)
        self._temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        self._out = self._temporary.open("wb")
        self._out.write(_MAGIC)
        self._pickler, self._tables = _SharingPickler(), {}

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        self._out.close()
        self._temporary.unlink(missing_ok=True)

    def _put(self, payload: bytes) -> None:
        self._out.write(_CHECKSUM.pack(zlib.crc32(payload)))
        self._out.write(payload)

    def _numbers(self, values: array) -> tuple[int, int]:
        self._out.write(b"\0" * (-self._out.tell() % 8))
        at = self._out.tell()
        values.tofile(self._out)
        return at, len(values)

    def _add(self, name, table):
        if name in self._tables:
            raise ValueError(f"the table {name} is there already")
        self._tables[name] = table

    def value(self, name: str, value) -> None:
        at = self._out.tell()
        self._put(self._pickler.value(value))
        self._add(name, {"kind": "value", "at": at, "end": self._out.tell()})

    def rows(self, name: str, values: Iterable) -> None:
        places = array("Q", [self._out.tell()])
        for value in values:
            self._put(self._pickler.value(value))
            places.append(self._out.tell())
        self._add(name, {"kind": "rows", "places": self._numbers(places)})

    def keyed(self, name: str, items: Iterable[tuple]) -> None:
        places, found = array("Q", [self._out.tell()]), []
        for number, (key, value) in enumerate(items):
            head = pickle.dumps(key, pickle.HIGHEST_PROTOCOL)
            self._put(_LENGTH.pack(len(head)) + head + self._pickler.value(value))
            places.append(self._out.tell())
            found.append((_hash(key), number))
        found.sort()
        self._add(name, {"kind": "keyed", "places": self._numbers(places),
                         "hashes": self._numbers(array("Q", (h for h, _ in found))),
                         "order": self._numbers(array("I", (n for _, n in found)))})

    def numbers(self, name: str, kind: str, values: Iterable[int]) -> None:
        """Whole numbers of one size (``array`` type code), read in place."""
        self._add(name, {"kind": "numbers", "type": kind, "places": self._numbers(array(kind, values))})

    def finish(self) -> int:
        shared = self._out.tell()
        # The shared values themselves are written plainly.
        self._put(pickle.dumps(self._pickler.shared, pickle.HIGHEST_PROTOCOL))
        directory = json.dumps({"format": FORMAT, "source_sha256": self._source, "code": code_fingerprint(),
                                "shared": [shared, self._out.tell()], "tables": self._tables}).encode()
        at = self._out.tell()
        self._out.write(directory)
        self._out.write(_FOOTER.pack(at, len(directory), zlib.crc32(directory)))
        size = self._out.tell()
        self._out.flush()
        os.fsync(self._out.fileno())
        self._out.close()
        os.replace(self._temporary, self.path)
        return size


class _SharedUnpickler(pickle.Unpickler):
    def __init__(self, payload, shared):
        super().__init__(io.BytesIO(payload))
        self._shared = shared

    def persistent_load(self, number):
        return self._shared[number]


class Tables:
    """An open file. ``open_tables`` checks that it is the wanted one."""

    def __init__(self, data: mmap.mmap, directory: dict):
        self._data, self._view = data, memoryview(data)
        self._tables = directory["tables"]
        self._shared = pickle.loads(self._payload(*directory["shared"]))  # the app's own file
        self._values: dict = {}
        self._recents: list[_Recent] = []
        self.last_read = monotonic()

    def let_go(self) -> int:
        """Forget what has been read; it is read again when somebody asks. How many values that was."""
        held = len(self._values) + sum(map(len, self._recents))
        self._values = {}
        for recent in self._recents:
            recent.clear()
        return held

    def recent(self, kept: int) -> _Recent:
        self._recents.append(_Recent(kept))
        return self._recents[-1]

    def __contains__(self, name) -> bool:
        return name in self._tables

    def _payload(self, at: int, end: int) -> memoryview:
        payload = self._view[at + _CHECKSUM.size:end]
        if zlib.crc32(payload) != _CHECKSUM.unpack_from(self._data, at)[0]:
            raise DamagedTables(f"value at {at}")
        return payload

    def load(self, at: int, end: int, skip_key: bool = False):
        self.last_read = monotonic()
        payload = self._payload(at, end)
        if skip_key:
            payload = payload[_LENGTH.size + _LENGTH.unpack_from(payload)[0]:]
        return _SharedUnpickler(payload, self._shared).load()

    def key(self, at: int, end: int):
        payload = self._payload(at, end)
        length = _LENGTH.unpack_from(payload)[0]
        return pickle.loads(payload[_LENGTH.size:_LENGTH.size + length])

    def array(self, place, kind: str) -> memoryview:
        at, count = place
        return self._view[at:at + count * array(kind).itemsize].cast(kind)

    def value(self, name: str):
        """A single value, kept once it is read."""
        values = self._values
        if name not in values:
            table = self._tables[name]
            values.setdefault(name, self.load(table["at"], table["end"]))
        return values[name]

    def fresh(self, name: str):
        """A single value of one's own, to change as one likes."""
        table = self._tables[name]
        return self.load(table["at"], table["end"])

    def rows(self, name: str, *, kept: int, kind: type[Rows] | None = None) -> Rows:
        return (kind or Rows)(self, self._tables[name], kept)

    def keyed(self, name: str, *, kept: int = 2_000, kind: type[Keyed] | None = None) -> Keyed:
        return (kind or Keyed)(self, self._tables[name], kept)

    def numbers(self, name: str) -> memoryview:
        table = self._tables[name]
        return self.array(table["places"], table["type"])


def open_tables(path: Path, *, source_sha256: str) -> Tables | None:
    """The file's tables, or None when it is absent, damaged or not this one."""
    try:
        with path.open("rb") as source:
            data = mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ)
    except (OSError, ValueError):  # An empty file cannot be mapped.
        return None
    if len(data) < len(_MAGIC) + _FOOTER.size or data[:len(_MAGIC)] != _MAGIC:
        return None
    at, length, checksum = _FOOTER.unpack_from(data, len(data) - _FOOTER.size)
    directory = data[at:at + length]
    if at + length + _FOOTER.size != len(data) or zlib.crc32(directory) != checksum:
        return None
    directory = json.loads(directory)
    if (directory["format"] != FORMAT or directory["source_sha256"] != source_sha256
            or directory["code"] != code_fingerprint()):
        return None
    try:
        return Tables(data, directory)
    except DamagedTables:
        return None


class _Recent:
    """The values used last, about ``kept`` of them. Safe between threads without a lock.

    Two halves: when the new half is full it becomes the old one, and what was not used
    since then is let go. The first value read for a key is the one everybody gets.
    """

    def __init__(self, kept: int):
        self._half = max(1, kept // 2)
        self._new: dict = {}
        self._old: dict = {}

    def get(self, key, default=None):
        found = self._new.get(key, default)
        if found is default and (found := self._old.get(key, default)) is not default:
            return self.keep(key, found)
        return found

    def keep(self, key, value):
        new = self._new
        if len(new) >= self._half:
            self._old, self._new = new, {}
            new = self._new
        return new.setdefault(key, value)

    def clear(self) -> None:
        self._new, self._old = {}, {}

    def __len__(self) -> int:
        return len(self._new) + len(self._old)


_NOTHING = object()


class Rows(Sequence):
    """Values by position."""

    def __init__(self, tables: Tables, table: dict, kept: int):
        self._tables, self._places = tables, tables.array(table["places"], "Q")
        self._length = len(self._places) - 1
        self._recent = tables.recent(kept)

    def __len__(self) -> int:
        return self._length

    def __getitem__(self, position):
        if isinstance(position, slice):
            return tuple(self[n] for n in range(*position.indices(self._length)))
        found = self._recent.get(position, _NOTHING)
        if found is not _NOTHING:
            return found
        if position < 0:
            position += self._length
        if not 0 <= position < self._length:
            raise IndexError(position)
        return self._recent.keep(position, self._tables.load(self._places[position], self._places[position + 1]))

    def __iter__(self) -> Iterator:
        """Every value in turn. Goes past the kept ones, or one round would push them all out."""
        places = self._places
        for n in range(self._length):
            found = self._recent.get(n, _NOTHING)
            yield self._tables.load(places[n], places[n + 1]) if found is _NOTHING else found


class Keyed(Mapping):
    """A mapping that is not in memory. Iterates in the order it was written."""

    def __init__(self, tables: Tables, table: dict, kept: int):
        self._tables = tables
        self._places = tables.array(table["places"], "Q")
        self._hashes = tables.array(table["hashes"], "Q")
        self._order = tables.array(table["order"], "I")
        self._recent = tables.recent(kept)

    def _number(self, key) -> int | None:
        wanted = _hash(key)
        at = bisect_left(self._hashes, wanted)
        while at < len(self._hashes) and self._hashes[at] == wanted:
            number = self._order[at]
            if self._tables.key(self._places[number], self._places[number + 1]) == key:
                return number
            at += 1
        return None

    def get(self, key, default=None):
        found = self._recent.get(key, _NOTHING)
        if found is not _NOTHING:
            return found
        number = self._number(key)
        if number is None:
            return default
        return self._recent.keep(key, self._tables.load(self._places[number], self._places[number + 1], True))

    def __getitem__(self, key):
        found = self.get(key, _NOTHING)
        if found is _NOTHING:
            raise KeyError(key)
        return found

    def __contains__(self, key) -> bool:
        return self._recent.get(key, _NOTHING) is not _NOTHING or self._number(key) is not None

    def __len__(self) -> int:
        return len(self._order)

    def __bool__(self) -> bool:
        return len(self._order) > 0

    def __iter__(self) -> Iterator:
        for n in range(len(self._order)):
            yield self._tables.key(self._places[n], self._places[n + 1])

    def items(self) -> Iterator[tuple]:
        """Every pair in turn; the values are not kept."""
        for n in range(len(self._order)):
            at, end = self._places[n], self._places[n + 1]
            yield self._tables.key(at, end), self._tables.load(at, end, True)

    def values(self) -> Iterator:
        for n in range(len(self._order)):
            yield self._tables.load(self._places[n], self._places[n + 1], True)
