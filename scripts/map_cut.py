"""Cut one area out of a Protomaps daily build, tile for tile, for the store map.

    python scripts/map_cut.py size  --build 20261228 --box 17.6,59.1,18.4,59.6 --zoom 9-15
    python scripts/map_cut.py cut   --build 20261228 --box ... --zoom ... --output backend/app/static/next/map/NAME.pmtiles
    python scripts/map_cut.py show  FILE.pmtiles

`size` reads only the build's index. The tiles are copied unchanged (PMTiles 3, OpenStreetMap data, ODbL).
"""
from __future__ import annotations

import argparse
import gzip
import math
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

HEADER = struct.Struct("<7sB" + "Q" * 11 + "BBBBBBiiiiBii")
NAMES = ("magic", "version", "root_at", "root_bytes", "metadata_at", "metadata_bytes", "leaves_at", "leaves_bytes", "tiles_at", "tiles_bytes",
         "addressed", "entries", "contents", "clustered", "index_compression", "tile_compression", "tile_type", "low", "high",
         "west", "south", "east", "north", "center_zoom", "center_x", "center_y")
GAP = 256 * 1024  # Tiles nearer each other than this are asked for together.


def tile_id(z: int, x: int, y: int) -> int:
    """The tile's place along the Hilbert curve, after every tile of the lower zooms."""
    found, side = ((1 << 2 * z) - 1) // 3, 1 << z
    s = side // 2
    while s:
        right, down = int(bool(x & s)), int(bool(y & s))
        found += s * s * ((3 * right) ^ down)
        if not down:
            if right:
                x, y = side - 1 - x, side - 1 - y
            x, y = y, x
        s //= 2
    return found


def tiles(box: tuple[float, float, float, float], low: int, high: int) -> set[int]:
    west, south, east, north = box
    found = set()
    for z in range(low, high + 1):
        side = 1 << z

        def column(lon, side=side):
            return min(side - 1, max(0, int((lon + 180) / 360 * side)))

        def row(lat, side=side):
            return min(side - 1, max(0, int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * side)))

        found |= {tile_id(z, x, y) for x in range(column(west), column(east) + 1) for y in range(row(north), row(south) + 1)}
    return found


def read_index(data: bytes) -> list[list[int]]:
    """[first tile, tiles in a row, bytes, offset]; a row of 0 tiles points at a further index."""
    data, at = gzip.decompress(data), 0

    def number():
        nonlocal at
        value = shift = 0
        while True:
            byte = data[at]
            at += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
            shift += 7

    count, rows, last = number(), [], 0
    for _ in range(count):
        last += number()
        rows.append([last, 0, 0, 0])
    for column in (1, 2):
        for row in rows:
            row[column] = number()
    for index, row in enumerate(rows):
        value = number()
        row[3] = value - 1 if value else rows[index - 1][3] + rows[index - 1][2]
    return rows


def write_index(rows: list[list[int]]) -> bytes:
    out = bytearray()

    def number(value):
        while value > 127:
            out.append(value & 127 | 128)
            value >>= 7
        out.append(value)

    number(len(rows))
    last = 0
    for row in rows:
        number(row[0] - last)
        last = row[0]
    for column in (1, 2):
        for row in rows:
            number(row[column])
    for index, row in enumerate(rows):
        follows = index and row[3] == rows[index - 1][3] + rows[index - 1][2]
        number(0 if follows else row[3] + 1)
    return gzip.compress(bytes(out), mtime=0)


class Build:
    def __init__(self, source: str) -> None:
        self.source = source
        self.head = dict(zip(NAMES, HEADER.unpack(self.read(0, HEADER.size)), strict=True))
        if (self.head["magic"], self.head["version"], self.head["index_compression"]) != (b"PMTiles", 3, 2):
            raise ValueError("not a PMTiles 3 file with a gzip index")

    def read(self, start: int, size: int) -> bytes:
        if not self.source.startswith("https://"):
            with open(self.source, "rb") as file:
                file.seek(start)
                data = file.read(size)
        else:
            request = Request(self.source, headers={"Range": f"bytes={start}-{start + size - 1}", "User-Agent": "map-cut/1"})
            with urlopen(request, timeout=60) as answer:  # noqa: S310 - https only, checked above
                if answer.status != 206:
                    raise ValueError("the server does not give parts of the file")
                data = answer.read()
        if len(data) != size:
            raise ValueError("a part of the file is missing")
        return data

    def find(self, wanted: set[int]) -> dict[int, tuple[int, int]]:
        """Where the wanted tiles are: tile -> (offset, bytes)."""
        order, found = sorted(wanted), {}

        def search(rows, order):
            further, at = [], 0
            for index, (first, count, size, offset) in enumerate(rows):
                end = first + count if count else rows[index + 1][0] if index + 1 < len(rows) else math.inf
                while at < len(order) and order[at] < first:
                    at += 1
                mine = at
                while at < len(order) and order[at] < end:
                    at += 1
                if count:
                    found.update((tile, (offset, size)) for tile in order[mine:at])
                elif at > mine:
                    further.append((offset, size, order[mine:at]))
            with ThreadPoolExecutor(4) as pool:
                for data, part in pool.map(lambda row: (self.read(self.head["leaves_at"] + row[0], row[1]), row[2]), further):
                    search(read_index(data), part)

        search(read_index(self.read(self.head["root_at"], self.head["root_bytes"])), order)
        return found


def cut(build: Build, box, low: int, high: int, output: Path) -> int:
    found = build.find(tiles(box, low, high))
    pieces: list[list[int]] = []
    for offset, size in sorted(set(found.values())):
        if pieces and offset - pieces[-1][1] <= GAP:
            pieces[-1][1] = max(pieces[-1][1], offset + size)
        else:
            pieces.append([offset, offset + size])
    with ThreadPoolExecutor(4) as pool:
        data = list(pool.map(lambda piece: build.read(build.head["tiles_at"] + piece[0], piece[1] - piece[0]), pieces))
    rows, body, placed = [], bytearray(), {}
    for tile, (offset, size) in sorted(found.items()):
        if (offset, size) not in placed:
            piece = next(i for i, (start, end) in enumerate(pieces) if start <= offset < end)
            placed[offset, size] = len(body)
            body += data[piece][offset - pieces[piece][0]:offset - pieces[piece][0] + size]
        if rows and rows[-1][0] + rows[-1][1] == tile and rows[-1][2:] == [size, placed[offset, size]]:
            rows[-1][1] += 1
        else:
            rows.append([tile, 1, size, placed[offset, size]])
    index, metadata = write_index(rows), build.read(build.head["metadata_at"], build.head["metadata_bytes"])
    if HEADER.size + len(index) > 16_384:
        raise ValueError("too many tiles for one index; take a smaller box or fewer zooms")
    west, south, east, north = (round(value * 1e7) for value in box)
    metadata_at = HEADER.size + len(index)
    head = {**build.head, "root_at": HEADER.size, "root_bytes": len(index), "metadata_at": metadata_at, "metadata_bytes": len(metadata),
            "leaves_at": metadata_at + len(metadata), "leaves_bytes": 0, "tiles_at": metadata_at + len(metadata), "tiles_bytes": len(body),
            "addressed": len(found), "entries": len(rows), "contents": len(placed), "clustered": 1, "low": low, "high": high,
            "west": west, "south": south, "east": east, "north": north, "center_zoom": low, "center_x": (west + east) // 2, "center_y": (south + north) // 2}
    output.write_bytes(HEADER.pack(*(head[name] for name in NAMES)) + index + metadata + bytes(body))
    return output.stat().st_size


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("size", "cut", "show"))
    parser.add_argument("file", nargs="?")
    parser.add_argument("--build", help="date of the daily build, YYYYMMDD")
    parser.add_argument("--box", type=lambda text: tuple(float(part) for part in text.split(",")), help="west,south,east,north")
    parser.add_argument("--zoom", type=lambda text: tuple(int(part) for part in text.split("-")), help="lowest-highest")
    parser.add_argument("--output", type=Path)
    options = parser.parse_args(arguments)
    source = options.file or f"https://build.protomaps.com/{options.build}.pmtiles"
    build = Build(source)
    if options.action == "show":
        print({name: value for name, value in build.head.items() if name != "magic"})
        return 0
    low, high = options.zoom
    if options.action == "size":
        found = build.find(tiles(options.box, low, high))
        for z in range(low, high + 1):
            mine = {found[t] for t in tiles(options.box, z, z) if t in found}
            print(f"zoom {z}: {len(mine)} tiles, {sum(size for _, size in mine) / 1e6:.2f} MB")
        print(f"all: {sum(size for _, size in set(found.values())) / 1e6:.2f} MB")
        return 0
    print(f"{cut(build, options.box, low, high, options.output) / 1e6:.2f} MB in {options.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
