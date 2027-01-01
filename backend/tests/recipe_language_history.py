"""Keep older qualification receipts tied to their exact issued recipe bytes."""
import json
from functools import lru_cache

from app.services.meal_library_content import ROOT, identity, load_entries, manifest_entries
from app.services.recipe_library import current_recipes
from app.services.scalable_recipes import is_scaled

# Reviewed written recipes: 3 298 on 2026-11-21, 145 protein dinners
# (2026-11-25) and 90 varied dinners (2026-11-26). Update with each import.
WRITTEN_RECIPES = 3298 + 145 + 90
WRITTEN_DISHES = 1232 + 145 + 90


def written_recipes(generation=None):
    """Current authored recipes, without the scaled siblings made from them at load time."""
    return tuple(r for r in current_recipes(generation) if not is_scaled(r))


@lru_cache(maxsize=1)
def language_review():
    return json.loads((ROOT.parents[3] / "docs/reviews/recipe-language-20261102/library-transition.json").read_bytes())


@lru_cache(maxsize=1)
def language_successors():
    followup = json.loads((ROOT.parents[3] / "docs/reviews/recipe-language-followup-20261102/library-transition.json").read_bytes())
    # Later reviewed successors (ingredients Malmö no longer sells) keep the same chain.
    malmo = json.loads((ROOT.parents[3] / "docs/reviews/malmo-unavailable-20261107/recipe-review.json").read_bytes())
    # The dinner-name review (2026-11-20) only renames; steps and amounts stay identical.
    names = json.loads((ROOT.parents[3] / "docs/reviews/recipe-names-20261120/library-transition.json").read_bytes())
    core = json.loads((ROOT.parents[3] / "docs/reviews/recipe-names-core-20261121/library-transition.json").read_bytes())
    # The flex versions (2026-11-25) only add reviewed scaling ranges.
    flex = json.loads((ROOT.parents[3] / "docs/reviews/flex-dinners-20261125/library-transition.json").read_bytes())
    return {r["previous_id"]: r for review in (language_review(), followup, malmo, names, core, flex, blocked_review())
            for r in review["corrected"]}


@lru_cache(maxsize=1)
def blocked_review():
    """Dishes that cook what the stores only sell raw or dry, or use a substitute (2027-01-01)."""
    reviews = [json.loads((ROOT.parents[3] / f"docs/reviews/{name}/recipe-review.json").read_bytes())
               for name in ("blocked-ingredients-20270101", "unsold-substitutes-20270101")]
    return {"corrected": [row for review in reviews for row in review["corrected"]]}


def before_blocked_id(recipe_id):
    """The version just before the blocked-ingredient review (2027-01-01)."""
    return {r["runtime_id"]: r["previous_id"] for r in blocked_review()["corrected"]}.get(recipe_id, recipe_id)


@lru_cache(maxsize=1)
def _flex_previous():
    flex = json.loads((ROOT.parents[3] / "docs/reviews/flex-dinners-20261125/library-transition.json").read_bytes())
    return {r["runtime_id"]: r["previous_id"] for r in flex["corrected"]}


def before_flex_id(recipe_id):
    """The version just before the reviewed scaling ranges (2026-11-25)."""
    recipe_id = before_blocked_id(recipe_id)
    return _flex_previous().get(recipe_id, recipe_id)


def after_language_id(recipe_id):
    while recipe_id in language_successors():
        recipe_id = language_successors()[recipe_id]["runtime_id"]
    return recipe_id


@lru_cache(maxsize=1)
def _malmo_previous():
    review = json.loads((ROOT.parents[3] / "docs/reviews/malmo-unavailable-20261107/recipe-review.json").read_bytes())
    return {r["runtime_id"]: r["previous_id"] for r in review["corrected"]}


def before_name_id(recipe_id):
    """The version just before the dinner-name review (2026-11-20)."""
    recipe_id = before_flex_id(recipe_id)
    return {v: k for k, v in _renamed().items()}.get(recipe_id, recipe_id)


def before_malmo_id(recipe_id):
    """The version just before an ingredient Malmö no longer sells was replaced."""
    recipe_id = before_name_id(recipe_id)
    return _malmo_previous().get(recipe_id, recipe_id)


def before_language_id(recipe_id):
    previous = {r["runtime_id"]: r["previous_id"] for r in language_successors().values()}
    while recipe_id in previous:
        recipe_id = previous[recipe_id]
    return recipe_id


def current_language_cohort(pack_prefix):
    before = current_recipes(len(language_review()["before_manifest"]["current"]))
    keys = {(r.design.base_id, r.design.variant_id) for r in before
            if r.design.content_source and r.design.content_source.pack_id.startswith(pack_prefix)}
    return [r for r in current_recipes() if (r.design.base_id, r.design.variant_id) in keys]


@lru_cache(maxsize=1)
def _issued():
    manifest = manifest_entries()
    return {identity(r): r for r in load_entries(manifest["current"] + manifest["history"])}


@lru_cache(maxsize=1)
def _active():
    # Loading the library also builds every scaled sibling; once is enough here.
    return {identity(r): r for r in written_recipes()}


def assert_current_language_version(recipe_id, content_sha256):
    # The previous qualification still certifies exactly its original bytes.
    assert _issued()[recipe_id].design.content_sha256 == content_sha256
    active = _active()
    while recipe_id in language_successors():
        successor = language_successors()[recipe_id]
        assert successor["previous_content_sha256"] == content_sha256
        recipe_id, content_sha256 = successor["runtime_id"], successor["content_sha256"]
        assert _issued()[recipe_id].design.content_sha256 == content_sha256
    assert active[recipe_id].design.content_sha256 == content_sha256


@lru_cache(maxsize=1)
def _renamed():
    return {r["previous_id"]: r["runtime_id"] for file in ("recipe-names-20261120", "recipe-names-core-20261121")
            for r in json.loads((ROOT.parents[3] / f"docs/reviews/{file}/library-transition.json").read_bytes())["corrected"]}


def assert_same_apart_from_name(current, original):
    """A recipe untouched except by the dinner-name review (2026-11-20) and scaling ranges (2026-11-25)."""
    rid = identity(original)
    named = _renamed().get(rid, rid)
    flexed = {v: k for k, v in _flex_previous().items()}.get(named, named)
    if flexed == rid:
        assert current[rid].model_dump() == original.model_dump()
        return
    renamed = current[flexed].model_dump()
    before = original.model_dump()
    if flexed != named:
        for dump in (renamed, before):
            dump["design"].pop("scaling", None)
            for ingredient in dump["ingredients"]:
                for key in ("quantity_min", "quantity_max", "quantity_step", "scales_with"):
                    ingredient.pop(key, None)
    if named == rid:
        assert renamed["name"] == before["name"]
    for dump in (renamed, before):
        dump.pop("name")
        for key in ("version", "content_sha256", "content_source", "review", "provenance"):
            dump["design"].pop(key, None)
        if dump.get("preparation"):
            dump["preparation"].pop("parent_sha256", None)
    assert renamed == before
