"""Read the recipes "Från andra sidor" ahead of time (docs/STORE-MAP.md).

    python -X utf8 scripts/read_external_recipes.py --output FILE [--limit N] [--sites Arla ...] [--addresses FILE]

Reads the addresses in external-recipe-links.json with the reader that a person's
own link gets, and keeps what ``facts_from_page`` returns: name, portions, time and
ingredient lines. Only the sites in READ_AHEAD, one page at a time per site with a
pause, and only what the site's robots.txt allows. Run it again to go on where it
stopped and to read what is older than --refresh-days. A site that answers with an
error many times in a row is left alone for that run. This is live collection: run
the whole list only when the owner has said so. A new site is read with
--addresses, a file with one address per line, before build_external_recipe_links.py
--add puts its recipes in the list.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

USER_AGENT = "Smako/1.0 (recipe ingredients, links to the recipe)"
GIVE_UP_AFTER = 5
SAVE_EVERY = 50


class Robots:
    """A robots.txt as RFC 9309 reads it: the longest matching rule decides, Allow before Disallow.

    Python's own parser drops a question mark at the end of a rule, so Arla's
    "Disallow: /recept/?" (the search list) would close every recipe, and it
    does not know "*" inside a rule.
    """

    def __init__(self, text, agent="smako"):
        groups, names, open_ = {}, [], False
        for line in text.splitlines():
            key, _, value = (part.strip() for part in line.split("#", 1)[0].partition(":"))
            key = key.casefold()
            if key == "user-agent":
                names = [*names, value.casefold()] if open_ else [value.casefold()]
                open_ = True
                for name in names:
                    groups.setdefault(name, [])
            elif key in {"allow", "disallow"}:
                open_ = False
                for name in names if value else ():
                    groups[name].append((len(value), key == "allow", self._pattern(value)))
        self.rules = groups.get(agent, groups.get("*", []))

    @staticmethod
    def _pattern(rule):
        end = rule.endswith("$")
        return re.compile(".*".join(re.escape(part) for part in rule.removesuffix("$").split("*")) + ("$" if end else ""))

    def allows(self, url):
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if "?" in url else "")
        return max((row[:2] for row in self.rules if row[2].match(path)), default=(0, True))[1]


def robots(host):
    import httpx

    answer = httpx.get(f"https://{host}/robots.txt", headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True)
    if answer.status_code == 404:
        return Robots("")
    answer.raise_for_status()  # Rules that cannot be read are not taken as a yes.
    return Robots(answer.text)


class File:
    def __init__(self, path):
        from app.services.external_recipe_facts import read

        self.path, self.lock, self.new = path, Lock(), 0
        self.recipes = read(path) if path.exists() else {}

    def put(self, url, facts):
        with self.lock:
            if facts is None:
                self.recipes.pop(url, None)
            else:
                self.recipes[url] = facts
            self.new += 1
            if self.new % SAVE_EVERY == 0:
                self._write()

    def save(self):
        with self.lock:
            self._write()

    def _write(self):
        from app.services.external_recipe_facts import SCHEMA

        from grocery_data.app.services.durable_files import atomic_write_bytes

        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(self.path, json.dumps({"schema": SCHEMA, "recipes": dict(sorted(self.recipes.items()))},
                                                 ensure_ascii=False, separators=(",", ":")).encode())


def read_site(site, addresses, file, *, pause, fetch=None, rules=None, today=None):
    from app.services import recipe_link_import as link

    fetch = fetch or (lambda url: link.fetch_page(url, user_agent=USER_AGENT))
    rules = rules or robots(urlsplit(addresses[0]).hostname)
    day, count, failed = (today or datetime.now(UTC).date()).isoformat(), Counter(), 0
    for url in addresses:
        if not rules.allows(url):
            count["robots"] += 1
            continue
        try:
            final, page = fetch(url)
        except link.LinkImportError as exc:
            count["not read"] += 1
            if "finns inte längre" in str(exc):
                file.put(url, None)
            else:
                failed += 1
        else:
            failed = 0
            try:
                file.put(url, {**link.facts_from_page(page, final), "read_on": day})
                count["read"] += 1
            except link.LinkImportError:  # The page has no ingredient list.
                file.put(url, None)
                count["no ingredients"] += 1
        if failed >= GIVE_UP_AFTER:
            count["stopped"] = 1
            break
        time.sleep(pause)
    return site, count


def main():
    from app.services.external_recipe_facts import READ_AHEAD

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sites", nargs="*", choices=sorted(READ_AHEAD), default=sorted(READ_AHEAD))
    parser.add_argument("--limit", type=int, help="at most this many pages per site")
    parser.add_argument("--pause", type=float, default=1.0, help="seconds between two pages of a site")
    parser.add_argument("--refresh-days", type=int, default=180)
    parser.add_argument("--addresses", type=Path, help="read these addresses, one per line, instead of the list")
    args = parser.parse_args()
    if args.pause < 0.5:
        parser.error("--pause must be at least 0.5")
    if args.addresses:
        from app.models.recipe import linked_recipe_site

        listed = [(linked_recipe_site(urlsplit(url).hostname), None, url)
                  for url in args.addresses.read_text(encoding="utf-8").split()]
    else:
        listed = json.loads((ROOT / "backend/app/data/store_map/external-recipe-links.json").read_text(encoding="utf-8"))["recipes"]
    file = File(args.output)
    old = (datetime.now(UTC).date() - timedelta(days=args.refresh_days)).isoformat()
    wanted = {site: [url for s, _, url in listed if s == site and file.recipes.get(url, {"read_on": ""})["read_on"] <= old][:args.limit]
              for site in args.sites}
    try:
        with ThreadPoolExecutor(len(wanted) or 1) as pool:
            work = [pool.submit(read_site, site, urls, file, pause=args.pause) for site, urls in wanted.items() if urls]
            for done in work:
                print(*done.result())
    finally:
        file.save()
    print(len(file.recipes), "recipes ->", args.output)


if __name__ == "__main__":
    main()
