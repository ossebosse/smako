"""The map's own files are cut tile for tile, so that a place is never drawn with another place's streets."""
from __future__ import annotations

import importlib.util
import re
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


def test_the_map_of_sweden_reaches_every_part_of_the_country():
    """Luleå had shops before there was any map north of 60 degrees (2026-12-29)."""
    page = (STOCKHOLM.parents[1] / "map.js").read_text(encoding="utf-8")
    files = set(re.findall(r'"([a-z-]+-\d{8}\.pmtiles)"', page))
    assert files == {path.name for path in STOCKHOLM.parent.glob("*.pmtiles")}
    readme = (STOCKHOLM.parent / "README.md").read_text(encoding="utf-8")
    assert all(f"`{name}`" in readme for name in files)
    sweden = map_cut.Build(str(STOCKHOLM.parent / next(name for name in files if name.startswith("sverige"))))
    for lon, lat in ((13.0, 55.6), (22.15, 65.58), (20.23, 67.86), (18.3, 57.63), (14.64, 63.18), (11.17, 58.94)):
        wanted = map_cut.tiles((lon, lat, lon, lat), 0, 8)
        assert len(wanted) == 9 and set(sweden.find(wanted)) == wanted


def test_a_file_of_another_kind_or_cut_short_is_refused(tmp_path):
    other = tmp_path / "other.pmtiles"
    other.write_bytes(bytes(200))
    with pytest.raises(ValueError, match="PMTiles"):
        map_cut.Build(str(other))
    other.write_bytes(STOCKHOLM.read_bytes()[:50])
    with pytest.raises(ValueError, match="missing"):
        map_cut.Build(str(other))
