"""Record the three library changes of 2026-11-25/26 that had no transition receipt.

``flex-dinners-20261125`` issued a new version of 1 992 dinners. Only the
reviewed ranges were added: names, amounts, steps and times are those of the
previous version (``verify_pair``). ``protein-dinners-20261125`` and
``varied-proteins-20261126`` only added new dinners. The receipts bind the
exact issued bytes, so coverage can follow the 2 200 original import IDs.

    python scripts/recipe_layer/record_flex_transitions_20261215.py          # verify
    python scripts/recipe_layer/record_flex_transitions_20261215.py --write  # from git history
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path[:0] = [str(ROOT), str(ROOT / "backend"), str(Path(__file__).parent)]

from app.services.meal_library_content import encoded, identity, load_entries

REVIEWS = ROOT / "docs/reviews"
FLEX = REVIEWS / "flex-dinners-20261125/library-transition.json"
PROTEIN = REVIEWS / "protein-dinners-20261125/library-transition.json"
VARIED = REVIEWS / "varied-proteins-20261126/library-transition.json"
# The manifest before and after each change, as committed.
EDGES = ((FLEX, "7275ad4", "6a22c07"), (PROTEIN, "6a22c07", "868cb9b"), (VARIED, "868cb9b", "72815ca"))
RANGE_FIELDS = ("quantity_min", "quantity_max", "quantity_step", "scales_with")


def written_content(recipe):
    """Everything a cook or the planner reads, without the scaling ranges and version receipts."""
    data = recipe.model_dump()
    for ingredient in data["ingredients"]:
        for field in RANGE_FIELDS:
            ingredient.pop(field, None)
    for field in ("version", "content_sha256", "content_source", "scaling"):
        data["design"].pop(field, None)
    if data.get("preparation"):
        data["preparation"].pop("parent_sha256", None)
    return data


def verify_pair(old, new):
    assert (old.design.base_id, old.design.variant_id) == (new.design.base_id, new.design.variant_id)
    assert (tuple(map(int, new.design.version.split("."))) > tuple(map(int, old.design.version.split("."))))
    assert new.design.scaling == "reviewed_ranges" and old.design.scaling is None
    assert written_content(old) == written_content(new), identity(new)


def active_recipes(manifest):
    active = {}
    for recipe in load_entries(manifest["current"]):
        if identity(recipe) in manifest.get("revocations", {}):
            continue
        key = (recipe.design.base_id, recipe.design.variant_id)
        version = tuple(map(int, recipe.design.version.split(".")))
        if key not in active or version > tuple(map(int, active[key].design.version.split("."))):
            active[key] = recipe
    return active


def checked_transition(review):
    """The complete edge: exact manifests, and each added version replaces exactly one active recipe."""
    before, after = review["before_manifest"], review["after_manifest"]
    assert after == {**before, "current": before["current"] + review["added_entries"]}
    for name, manifest in (("before", before), ("after", after)):
        assert hashlib.sha256(encoded(manifest)).hexdigest() == review[name + "_manifest_file_sha256"]
    active = active_recipes(before)
    added = {identity(r): r for r in load_entries(review["added_entries"])}
    rows = {r["runtime_id"]: r for r in review["corrected"]}
    assert len(rows) == len(review["corrected"]) and rows.keys() == added.keys()
    for key, recipe in added.items():
        old, row = active[recipe.design.base_id, recipe.design.variant_id], rows[key]
        assert row["previous_id"] == identity(old)
        assert row["previous_content_sha256"] == old.design.content_sha256
        assert row["content_sha256"] == recipe.design.content_sha256
        verify_pair(old, recipe)
    return review


def _manifest(revision):
    return json.loads(subprocess.check_output(
        ["git", "show", revision + ":backend/app/data/recipes/library-manifest.json"], cwd=ROOT))


def build(path, before_revision, after_revision):
    before, after = _manifest(before_revision), _manifest(after_revision)
    entries = after["current"][len(before["current"]):]
    active = active_recipes(before)
    corrected, added = [], []
    for recipe in load_entries(entries):
        row = {"runtime_id": identity(recipe), "content_sha256": recipe.design.content_sha256}
        old = active.get((recipe.design.base_id, recipe.design.variant_id))
        if old is None:
            added.append(row)
        else:
            corrected.append({"previous_id": identity(old), "previous_content_sha256": old.design.content_sha256, **row})
    assert not (corrected and added)
    return {"schema": "smako-flex-library-transition-v1" if path == FLEX else "smako-additive-library-transition-v1",
            "created": "2026-12-15",
            "purpose": "Receipt recorded afterwards for a change already released; no recipe is changed.",
            "source_revisions": [before_revision, after_revision],
            "before_manifest": before, "after_manifest": after,
            "before_manifest_file_sha256": hashlib.sha256(encoded(before)).hexdigest(),
            "after_manifest_file_sha256": hashlib.sha256(encoded(after)).hexdigest(),
            "added_entries": entries, "added": added, "corrected": corrected}


def main(write):
    from coverage_reference import checked_additive_transition
    for path, before, after in EDGES:
        if write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(build(path, before, after), ensure_ascii=False, indent=1) + "\n",
                            encoding="utf-8", newline="\n")
        review = json.loads(path.read_bytes())
        (checked_transition if path == FLEX else checked_additive_transition)(review)
        print(path.relative_to(ROOT).as_posix(), len(review["corrected"]), "successors,", len(review["added"]), "new")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    main(parser.parse_args().write)
