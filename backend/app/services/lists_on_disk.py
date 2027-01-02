"""The site answers from price lists that lie on disk (price_list_on_disk).

A new list is written by a process of its own: it reads the published file, finds the
product facts and works out what the dishes cost in every shop, which takes some minutes
and a few GB. Meanwhile the app answers from the list it has. Then it opens the new file,
which takes some milliseconds and a few MB, so the app never holds a whole list.

A file belongs to one published list, one set of sources for product facts and one code
version. A release writes the files of the new version before the old app stops
(scripts/beta_release_workers/prepared_lists.py). Without a file the whole list is read
into memory as before, and ``schedule`` replaces it with a file later. The municipalities that
the collection queue serves are too many for that: a list of theirs waits for its file
(``PreparedPriceUniverseManager.waiting``), and until then nobody is offered the municipality.

The files lie in ``lists`` under ``SMAKO_PREPARED_SNAPSHOT_ROOT``; without that folder, or
with ``SMAKO_LISTS_ON_DISK=0``, nothing is written and lists stay in memory.
"""
from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.services import campaign_recipes, price_list_on_disk, price_universe_snapshot

logger = logging.getLogger("uvicorn.error")
FOLDER = "lists"
# One list at a time: its process holds the whole list with everything worked out for it. Measured on the
# server 2026-12-29 with a list as large as all of Stockholm's (448 000 rows): 3.8 GB and 14 minutes.
NEEDED_BYTES = 9 << 29
WAIT_SECONDS, WAITS = 30, 20
# A release writes several beside each other: with fifty lists of 2-3 minutes each it would otherwise take hours.
AT_ONCE = 4
AGAIN_SECONDS = 600
WRITE_SECONDS = 2_400
UNUSED_SECONDS = 600
# Another version's files may be the ones a release has just written, or takes back.
OTHER_VERSIONS_SECONDS = 3 * 24 * 3600
_one_at_a_time = threading.Lock()


class NoMemory(RuntimeError):
    """The server has no room to work out a list now; the old one stays in use."""


def folder() -> Path | None:
    root = price_universe_snapshot.snapshot_root()
    return None if root is None or os.environ.get("SMAKO_LISTS_ON_DISK", "1") == "0" else root / FOLDER


def _place(artifact: Path) -> tuple[Path, str] | None:
    """(the list's file, what it is made from); None when lists stay in memory."""
    from app.services.personal_source_facts import _source_fingerprint
    from app.services.price_universe_runtime import PreparedPriceUniverseManager

    where, published = folder(), PreparedPriceUniverseManager._snapshot_for(artifact.resolve())
    if where is None or published is None:
        return None
    source = hashlib.sha256(f"{published[1]}:{_source_fingerprint()!r}".encode()).hexdigest()
    return where / f"{source[:40]}-{price_universe_snapshot.code_fingerprint()[:24]}.tables", source


def open_saved(artifact: Path):
    """The list of a published file, read from disk when it is needed; None without its file."""
    place = _place(artifact)
    return None if place is None else price_list_on_disk.open_list(place[0], source_sha256=place[1])


def write(artifact: Path) -> int:
    """Work a published list out and write its file. In a process of its own (``make``)."""
    from app.config import get_settings
    from app.services import campaign_recipes, linked_needs
    from app.services.personal_source_facts import cached_retained_facts
    from app.services.planner_memory import building_what_stays
    from app.services.price_universe_runtime import PreparedPriceUniverseManager

    place = _place(artifact)
    if place is None:
        raise RuntimeError("no folder for lists on disk")
    took, started = {}, time.monotonic()

    def done(what):
        nonlocal started
        took[what], started = round(time.monotonic() - started, 1), time.monotonic()

    with building_what_stays():
        whole = PreparedPriceUniverseManager().load_file_and_activate(artifact, whole=True)
        done("list")
        facts = cached_retained_facts(whole)
        done("facts")
        links = campaign_recipes.build(whole, get_settings(), pause=0)
        done("dishes")
        linked = linked_needs.build(whole, get_settings())
        done("linked recipes")
        size = price_list_on_disk.write(place[0], whole, facts=facts, links=links, source_sha256=place[1],
                                        linked=linked)
        done("file")
    logger.info("list_on_disk_written scope=%s products=%s size_mb=%s seconds=%s", whole.universe.key.scope_id,
                len(whole.universe.products), size >> 20, took)
    return size


def _in_a_process(artifact: Path) -> bool:
    root = Path(__file__).resolve().parents[3]
    code = (f"import sys; sys.path[:0] = [{str(root / 'backend')!r}, {str(root)!r}]\n"
            "from app.services.lists_on_disk import main; main(sys.argv[1])")
    try:
        done = subprocess.run([sys.executable, "-c", code, str(artifact)], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, timeout=WRITE_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("list_on_disk_failed error_type=%s", type(exc).__name__)
        return False
    if done.returncode:
        logger.warning("list_on_disk_failed exit_code=%s", done.returncode)
    return done.returncode == 0


def main(artifact: str) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(message)s")
    if hasattr(os, "nice"):
        os.nice(19)
        # Should memory run out anyway, this process goes and not the site.
        try:
            Path("/proc/self/oom_score_adj").write_text("900")
        except OSError:
            pass
    write(Path(artifact))


def make(artifact: Path) -> bool:
    """See to it that a published list has its file. Slow; for a background thread.

    False: it could not be written, and the list has to be read into memory.
    """
    from app.services import planner_processes

    place = _place(artifact)
    if place is None:
        return False
    with _one_at_a_time:
        if open_saved(artifact) is not None:
            return True
        waits = 0
        while not planner_processes.memory_for(NEEDED_BYTES):
            waits += 1
            if waits > WAITS:
                raise NoMemory("no memory to work out a price list")
            if waits == 1:
                logger.warning("list_on_disk_waits reason=memory")
            time.sleep(WAIT_SECONDS)
        return _in_a_process(artifact) and open_saved(artifact) is not None


def needed(artifact: Path) -> int:
    """The memory one list takes. Measured 2026-12-29: 1.0 GB for 21 000 products (40 MB), 1.3 GB for 48 000 (107 MB)."""
    with artifact.open("rb") as file:
        packed = file.read(2) == b"\x1f\x8b"
    return min(NEEDED_BYTES, (15 << 26) + artifact.stat().st_size * (9 if packed else 1) * 5)


def make_all(artifacts) -> bool:
    """The files of many lists, as many at a time as there is memory for and the largest first. For a release."""
    from app.services import planner_processes

    turn, in_work = threading.Condition(), [0]
    room = planner_processes._available_bytes() or NEEDED_BYTES

    def one(row) -> bool:
        size, artifact = row
        if open_saved(artifact) is not None:
            return True
        with turn:
            turn.wait_for(lambda: not in_work[0] or in_work[0] + size <= room)
            in_work[0] += size
        try:
            return _in_a_process(artifact) and open_saved(artifact) is not None
        finally:
            with turn:
                in_work[0] -= size
                turn.notify_all()

    with ThreadPoolExecutor(AT_ONCE) as pool:
        return all(list(pool.map(one, sorted(((needed(path), path) for path in artifacts), reverse=True))))


def tidy(in_use) -> None:
    """Remove files of lists that have been replaced. ``in_use``: the published files the site answers from."""
    where = folder()
    if where is None or not where.is_dir():
        return
    keep = {place[0] for artifact in in_use if (place := _place(artifact))}
    version = f"-{price_universe_snapshot.code_fingerprint()[:24]}.tables"
    for path in where.iterdir():
        try:
            if path not in keep and (path.name.endswith(version)
                                     or time.time() - path.stat().st_mtime > OTHER_VERSIONS_SECONDS):
                path.unlink()
        except OSError:  # Gone already, or Windows still has it open.
            continue


def replace_in_memory(manager) -> int:
    """Lists that were read into memory at the start get their files and leave the memory."""
    replaced = 0
    for scope, artifact in dict(manager.artifacts).items():
        held = manager.get_active(scope)
        if held is None or held.ahead is not None:
            continue
        try:
            if make(artifact) and (read := open_saved(artifact)) is not None and manager.get_active(scope) is held:
                manager.activate(read)
                replaced += 1
        except NoMemory:
            logger.warning("list_on_disk_waits scope=%s reason=memory", scope)
        del held
    for scope, artifact in dict(manager.waiting).items():
        try:
            if manager.get_active(scope) is None:
                with artifact.open("rb") as file:  # The start did not take the time to check it.
                    if hashlib.file_digest(file, "sha256").hexdigest() != artifact.stem:
                        raise ValueError("a published list is not itself")
                if not make(artifact) or (read := open_saved(artifact)) is None:
                    continue
                if manager.get_active(scope) is None:  # A newer one may have come meanwhile.
                    manager.activate(read)
                    manager.artifacts[scope] = artifact
                    replaced += 1
            manager.waiting.pop(scope, None)
        except NoMemory:
            logger.warning("list_on_disk_waits scope=%s reason=memory", scope)
        except (OSError, ValueError) as exc:  # Replaced or damaged; the next refresh brings another.
            logger.warning("list_on_disk_failed scope=%s error_type=%s", scope, type(exc).__name__)
            manager.waiting.pop(scope, None)
    tidy(manager.artifacts.values())
    return replaced


def let_unused_go(manager, *, after=UNUSED_SECONDS) -> int:
    """Lists nobody has asked about for a while keep only a few MB each. How many let go."""
    count = 0
    for held in manager.active_universes():
        if held.ahead is not None and time.monotonic() - held.ahead.last_read >= after and held.ahead.let_go():
            held.forget_answers()
            campaign_recipes.forget(held)
            count += 1
    return count


def schedule(manager) -> None:
    from app.services.planner_memory import give_back

    def replace():
        try:
            replace_in_memory(manager)
        except Exception:  # The lists stay in memory and answer as before.
            logger.exception("lists_on_disk_not_replaced")

    def work():
        replace()
        tried = time.monotonic()
        while True:
            time.sleep(60)
            if manager.waiting and time.monotonic() - tried >= AGAIN_SECONDS:
                replace()
                tried = time.monotonic()
            if let_unused_go(manager):
                give_back()

    if folder() is not None:
        threading.Thread(target=work, name="smako-lists-on-disk", daemon=True).start()


def published(settings) -> list[Path]:
    """The published file of every area the app answers for."""
    from app.services.municipal_runtime import configured_areas
    from app.services.price_list_limits import artifact_store

    store = artifact_store(settings.price_universe_cache_root)
    cities = dict.fromkeys([settings.price_universe_city, *(area["city"] for area in configured_areas(settings))])
    return [found for city in cities if (found := store.resolve_active_artifact(city)) is not None]


def write_before_release(settings) -> bool:
    """The new version's files, before the old app stops. False: lists stay in memory."""
    return folder() is not None and make_all(published(settings))
