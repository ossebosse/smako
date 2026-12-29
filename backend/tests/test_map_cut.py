"""The map's own files are cut tile for tile, so that a place is never drawn with another place's streets."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
STOCKHOLM = ROOT / "backend/app/static/next/map/stockholm-20261228.pmtiles"
_SPEC = importlib.util.spec_from_file_location("map_cut", ROOT / "scripts/map_cut.py")
map_cut = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(map_cut)


def test_the_tiles_are_numbered_as_the_format_says():
    # From the PMTiles 3 specification.
    assert [map_cut.tile_id(*tile) for tile in ((0, 0, 0), (1, 0, 0), (1, 0, 1), (1, 1, 1), (1, 1, 0), (2, 0, 0))] == [0, 1, 2, 3, 4, 5]
    assert map_cut.tile_id(12, 3423, 1763) == 19078479
    assert map_cut.read_index(map_cut.write_index(rows := [[5, 1, 10, 0], [6, 3, 400, 10], [900, 1, 7, 0]])) == rows


def test_a_cut_holds_the_same_tiles_as_the_file_it_was_cut_from(tmp_path):
    box, whole = (18.0, 59.3, 18.1, 59.35), map_cut.Build(str(STOCKHOLM))
    size = map_cut.cut(whole, box, 10, 12, tmp_path / "small.pmtiles")
    small = map_cut.Build(str(tmp_path / "small.pmtiles"))
    wanted = map_cut.tiles(box, 10, 12)
    before, after = whole.find(wanted), small.find(wanted)
    assert set(before) == set(after) == wanted and size < STOCKHOLM.stat().st_size / 5

    def tile(build, places, number):
        return build.read(build.head["tiles_at"] + places[number][0], places[number][1])

    assert all(tile(whole, before, number) == tile(small, after, number) for number in wanted)
    assert (small.head["low"], small.head["high"], small.head["west"]) == (10, 12, 180_000_000)
    assert not small.find(map_cut.tiles(box, 13, 13))


def test_a_file_of_another_kind_or_cut_short_is_refused(tmp_path):
    other = tmp_path / "other.pmtiles"
    other.write_bytes(bytes(200))
    with pytest.raises(ValueError, match="PMTiles"):
        map_cut.Build(str(other))
    other.write_bytes(STOCKHOLM.read_bytes()[:50])
    with pytest.raises(ValueError, match="missing"):
        map_cut.Build(str(other))
