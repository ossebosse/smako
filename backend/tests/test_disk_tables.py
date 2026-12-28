"""Tables in one file, read a value at a time."""
from __future__ import annotations

import pickle
import sys
import threading
from datetime import date
from enum import Enum

import pytest
from app.services.disk_tables import DamagedTables, TablesWriter, _SharingPickler, open_tables


class Kind(Enum):
    ONE = 1


def written(path, **tables):
    with TablesWriter(path, source_sha256="s") as out:
        for name, (kind, *values) in tables.items():
            getattr(out, kind)(name, *values)
        out.finish()
    return open_tables(path, source_sha256="s")


def test_everything_comes_back_in_the_order_it_was_written(tmp_path):
    pairs = [(("ica", n), {"name": f"vara {n}", "day": date(2026, 12, 28), "kind": Kind.ONE}) for n in range(300)]
    tables = written(tmp_path / "t", rows=("rows", [v for _, v in pairs]), keyed=("keyed", pairs),
                     numbers=("numbers", "H", range(300)), one=("value", {"a": [1]}), empty=("keyed", []))
    rows, keyed = tables.rows("rows", kept=10), tables.keyed("keyed", kept=10)
    assert list(rows) == [v for _, v in pairs] and rows[-1] == pairs[-1][1] and rows[2:4] == tuple(v for _, v in pairs[2:4])
    assert list(keyed.items()) == pairs and list(keyed) == [k for k, _ in pairs] and list(keyed.values()) == list(rows)
    assert all(keyed[k] == v and k in keyed for k, v in pairs) and len(keyed) == 300
    assert keyed.get(("ica", 300)) is None and ("ica", 300) not in keyed and not tables.keyed("empty")
    assert list(tables.numbers("numbers")) == list(range(300)) and "one" in tables and "two" not in tables
    with pytest.raises(KeyError):
        keyed["finns inte"]
    with pytest.raises(IndexError):
        rows[300]


def test_common_text_is_written_and_kept_once(tmp_path):
    name = "ett ganska långt namn på en butik i Stockholm"
    tables = written(tmp_path / "t", rows=("rows", [{"shop": "".join(name), "n": n} for n in range(2_000)]))
    assert (tmp_path / "t").stat().st_size < 2_000 * len(name)
    rows = tables.rows("rows", kept=10)
    assert rows[1_000]["shop"] is rows[1_900]["shop"]


def test_a_large_value_does_not_slow_down_the_small_ones_after_it():
    """The pickler wipes all its room before every value, so it must not keep a large value's room."""
    small, large = {"a": [1, "två"]}, [(n, f"vara {n}") for n in range(50_000)]
    fresh, used = _SharingPickler(), _SharingPickler()
    before = fresh.value(small), sys.getsizeof(fresh)
    assert pickle.loads(used.value(large)) == large
    assert (used.value(small), sys.getsizeof(used)) == before


def test_the_values_used_last_stay_and_the_others_leave(tmp_path):
    rows = written(tmp_path / "t", rows=("rows", [[n] for n in range(100)])).rows("rows", kept=10)
    first = rows[0]
    assert rows[0] is first
    for n in range(1, 100):
        assert rows[0] is first and rows[n] == [n]  # Used all the time.
    assert len(rows._recent) <= 10
    for n in range(1, 100):
        rows[n]
    assert rows[0] is not first and rows[0] == [0]


def test_a_value_of_ones_own_can_be_changed(tmp_path):
    tables = written(tmp_path / "t", one=("value", {"a": [1]}))
    tables.fresh("one")["a"].append(2)
    assert tables.value("one") == {"a": [1]} and tables.value("one") is tables.value("one")


def test_a_damaged_value_is_never_given_out(tmp_path):
    path = tmp_path / "t"
    written(path, rows=("rows", [f"värde nummer {n}" for n in range(5)]))
    data = bytearray(path.read_bytes())
    data[data.index(b"nummer 3")] ^= 1
    path.with_name("damaged").write_bytes(data)
    rows = open_tables(path.with_name("damaged"), source_sha256="s").rows("rows", kept=10)
    assert rows[2] == "värde nummer 2"
    with pytest.raises(DamagedTables):
        rows[3]
    for broken in (b"", data[:-3], b"something else entirely, and long enough to look at" * 3):
        path.with_name("damaged-too").write_bytes(broken)
        assert open_tables(path.with_name("damaged-too"), source_sha256="s") is None


def test_threads_read_the_same_values(tmp_path):
    keyed = written(tmp_path / "t", keyed=("keyed", [(n, [n]) for n in range(500)])).keyed("keyed", kept=50)
    wrong = []

    def read(start):
        for n in range(4_000):
            key = (start + n * 7) % 500
            if keyed[key] != [key]:
                wrong.append(key)

    threads = [threading.Thread(target=read, args=(n * 31,)) for n in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not wrong
