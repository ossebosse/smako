"""Reviewed successors that cook what the stores only sell raw or dry (2027-01-01).

Eight dishes asked for a food no store sells in that form: peeled boiled eggs,
ready-cooked mung beans and black lentils, brewed coffee, loose orange peel and
medium round rice noodles. Each of their 21 written variants gets a new version
that buys the raw or dry food and prepares it in the recipe. Nothing else is
changed. No cooking yield is claimed: the dry amount is an authored portion and
all of it is used. Not cooked. The earlier versions stay immutable.

Run --prepare, read the change report, then --publish.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json

from app.services.meal_library_content import (
    ROOT,
    encoded,
    identity,
    import_pack,
    load_entries,
    manifest_entries,
    validate_pack_bytes,
)
from app.services.recipe_library import current_recipes
from app.services.scalable_recipes import is_scaled

NAME = "blocked-ingredients-20270101"
REPORT = ROOT.parents[3] / "docs/reviews" / NAME
WORK = ROOT.parents[3] / ".local" / NAME
REVIEWED = "2027-01-01"

EGG = ("ägg", "raw_edible", "g", ["pack:egg"], "Ägg, uppvägd rå ätlig vikt utan skal")
MUNG = ("gröna mungbönor", "dry", "g", ["pack:intake_all_shape_dry_green_mung_beans"], "Gröna mungbönor, torr vikt")
LENTIL = ("svarta linser", "dry", "g", ["pack:intake_all_shape_dry_black_lentils"], "Svarta linser (belugalinser), torr vikt")
COFFEE = ("kaffe", "dry", "g", ["pack:intake_all_shape_ground_coffee"], "Malet bryggkaffe, torr vikt")
NOODLES = ("risvermicelli", "dry", "g", ["pack:intake_all_8edc96a34921"], "Risvermicelli (tunna runda risnudlar), torr vikt")
ORANGE = ("apelsin", "raw_edible", "g", ["pack:intake_all_13f784648055"],
          "Apelsin, ätligt fruktkött utan skal; skalet används också")

BOIL_EGGS = ("Använd ägg vars sammanlagda innehåll motsvarar den angivna äggvikten; skal ingår inte i vikten. "
             "Lägg äggen i en kastrull, täck med vatten och koka upp. Koka tills de är hårdkokta, cirka tio minuter. "
             "Kyl i kallt vatten, skala och låt rinna av.")
SOAKED = " Följ förpackningen om den anger blötläggning eller längre koktid."


def key(food):
    return f"{food[0]}|{food[1]}"


def replace_ingredient(row, old, food, quantity=None):
    """Swap one ingredient row for the same food in the form that is sold."""
    name, form, unit, requirements, label = food
    item = next(i for i in row["ingredients"] if i["canonical_name"] == old)
    old_key = f"{old}|{item['form']}"
    item.update(name=name, canonical_name=name, form=form, unit=unit, product_requirements=list(requirements))
    if quantity is not None:
        item.update({k: quantity for k in ("quantity", "quantity_min", "quantity_max", "quantity_step")})
    for other in row["ingredients"]:
        if other.get("scales_with") == old_key:
            other["scales_with"] = key(food)
    for component in row["design"]["components"]:
        for amount in component["amounts"]:
            if amount["ingredient_key"] == old_key:
                amount.update(ingredient_key=key(food), name=label, unit=unit)
                if quantity is not None:
                    amount["quantity"] = quantity
    for step in row["design"]["steps"]:
        step["ingredient_keys"] = sorted({key(food) if k == old_key else k for k in step["ingredient_keys"]})
    return old_key


def step_with(row, text):
    found = [s for s in row["design"]["steps"] if text in s["text"]]
    if len(found) != 1:
        raise ValueError((row["design"]["base_id"], row["design"]["variant_id"], text, len(found)))
    return found[0]


def rewrite(row, before, after):
    step = step_with(row, before)
    step["text"] = step["text"].replace(before, after)
    return step


def insert(row, position, step_id, text, keys, depends_on, minutes):
    step = {"id": step_id, "text": text, "ingredient_keys": sorted(keys), "depends_on": list(depends_on),
            "duration_minutes": minutes, "parallel_group": None}
    row["design"]["steps"].insert(position, step)
    return step


def finish(row, active_added):
    """Recompute the elapsed time from the steps; the rest of it is waiting."""
    design, ends = row["design"], {}
    for step in design["steps"]:
        ends[step["id"]] = max((ends[k] for k in step["depends_on"]), default=0) + step["duration_minutes"]
    design["active_minutes"] += active_added
    design["total_minutes"] = design["estimated_minutes"] = max(ends.values())
    design["waiting_minutes"] = design["total_minutes"] - design["active_minutes"]
    design["content_source"]["active_minutes"] = design["active_minutes"]


def boiled_eggs(row, old, before, after):
    replace_ingredient(row, old, EGG)
    steps = row["design"]["steps"]
    step = rewrite(row, before, after)
    boil = insert(row, steps.index(step), "s0", BOIL_EGGS, [key(EGG)], step["depends_on"], 20 if old == "kokta ägg" else 16)
    step["depends_on"] = [boil["id"]]
    finish(row, boil["duration_minutes"] - 10)


def eggs_in_sauce(row):
    boiled_eggs(row, "kokta ägg", "Använd kylda genomkokta skalade ägg enligt den angivna tillagade ätliga vikten.",
                "Använd de kokta, kylda och skalade äggen.")


def egg_halves(row):
    boiled_eggs(row, "ägg", "Väg de färdigkokta, skalade och avrunna äggen enligt den tillagade mängdbasis som anges. Dela på längden",
                "Dela de kokta äggen på längden")
    row["design"]["method"] = "pot"  # The eggs are now boiled in the recipe.


def boiled_pulse(row, food, the_food, minutes, cooking):
    """Dry pulses simmer on their own while the next steps are done."""
    replace_ingredient(row, food[0], food, 320.0)
    steps = row["design"]["steps"]
    first = step_with(row, "Väg den avrunna mängden")
    first["text"] = (f"Skölj de torra {the_food} i en sil och lägg dem i en kastrull. Häll på kallt vatten, "
                     "minst tre gånger så mycket som de tar plats, och koka upp.")
    first["duration_minutes"] = 5
    simmer = insert(row, 1, "s1b", cooking, [key(food)], [first["id"]], minutes)
    added = rewrite(row, f"Lägg ner {food[0]} i grytan.", f"Lägg ner de färdigkokta {the_food} i grytan.")
    added["depends_on"] = [*added["depends_on"], simmer["id"]]
    assert steps[0] is first
    finish(row, 4)  # Rinsing and bringing to the boil, and draining, instead of weighing.


def mung(row):
    boiled_pulse(row, MUNG, "mungbönorna", 41, "Koka mungbönorna kraftigt i tio minuter. Sänk värmen och sjud under lock cirka 30 minuter till, "
                 "tills de är helt mjuka. Gör nästa steg under tiden. Häll av vattnet." + SOAKED)


def lentils(row):
    boiled_pulse(row, LENTIL, "linserna", 26, "Sjud linserna under lock cirka 25 minuter tills de är mjuka men håller ihop. "
                 "Gör nästa steg under tiden. Häll av vattnet.")


def coffee(row):
    replace_ingredient(row, "kaffe", COFFEE, 3.0)
    steps = row["design"]["steps"]
    bake = step_with(row, "Grädda cirka tio minuter")
    brew = insert(row, steps.index(bake) + 1, "s2b",
                  "Brygg starkt kaffe medan kakan är i ugnen: häll kokande vatten över det malna kaffet, cirka 40 ml per portion, "
                  "låt dra fyra minuter och sila genom kaffefilter eller finmaskig sil. Mät upp 25 ml per portion och låt svalna.",
                  [key(COFFEE)], bake["depends_on"], 12)
    dip = rewrite(row, "det färdigbryggda avsvalnade kaffet", "det avsvalnade kaffet")
    dip["depends_on"] = [*dip["depends_on"], brew["id"]]
    row["design"]["unmeasured_processes"] = [{
        "step_id": brew["id"], "ingredient_keys": [key(COFFEE)], "operation": "remove_after_infusion",
        "description": "Kaffesumpen silas bort efter bryggningen. Vad som följer med i kaffet är inte uppmätt; "
                       "ingen noll- eller fullretention antas."}]
    row["design"]["equipment"] = [*row["design"]["equipment"], "Kaffefilter eller finmaskig sil"]
    finish(row, 4)


def noodles(row):
    replace_ingredient(row, "runda risnudlar", NOODLES)
    rewrite(row, "Koka risnudlarna i 1800 ml vatten tills mjuka helt igenom och häll av.",
            "Koka de tunna risnudlarna i 1800 ml vatten tills de är mjuka helt igenom, enligt förpackningens tid, och häll av.")
    finish(row, 0)


def orange_peel(row):
    """The peel comes from an orange whose flesh is served beside it."""
    orange = next((i for i in row["ingredients"] if i["canonical_name"] == "apelsin"), None)
    peel_key = "apelsinskal|raw_edible"
    if orange is None:
        replace_ingredient(row, "apelsinskal", ORANGE, 150.0)
        serve = rewrite(row, "Servera skalen till.", "Skär apelsinens fruktkött i bitar. Servera skalen och frukten till.")
        serve["ingredient_keys"] = sorted({*serve["ingredient_keys"], key(ORANGE)})
        serve["duration_minutes"] += 1
    else:
        row["ingredients"] = [i for i in row["ingredients"] if i["canonical_name"] != "apelsinskal"]
        replace_ingredient(row, "apelsin", ORANGE, 150.0)
        orange["role"] = "primary"
        for component in row["design"]["components"]:
            component["amounts"] = [a for a in component["amounts"] if a["ingredient_key"] != peel_key]
        for step in row["design"]["steps"]:
            step["ingredient_keys"] = sorted({key(ORANGE) if k == peel_key else k for k in step["ingredient_keys"]})
        rewrite(row, "Skala apelsinen och skär fruktköttet i bitar.", "Skär apelsinens sparade fruktkött i bitar.")
    first = step_with(row, "Använd väl tvättat apelsinskal")
    first["text"] = ("Tvätta apelsinen väl, gärna en ekologisk. Skala den och skär bort större delen av den beska vita hinnan. "
                     "Använd cirka 25 g skal per portion och skär det i smala strimlor. Spara fruktköttet till serveringen.")
    first["duration_minutes"] += 1
    boil = step_with(row, "Koka strimlorna i 300 ml vatten")
    row["design"]["unmeasured_processes"] = [{
        "step_id": boil["id"], "ingredient_keys": [key(ORANGE)], "operation": "drain_after_cooking",
        "description": "Skalen kokas två gånger och vattnet hälls bort. Skalet ingår inte i apelsinens ätliga vikt och "
                       "dess näring är inte uppmätt."}]
    row["design"]["primary_ingredient"] = "apelsin"
    finish(row, 2 if orange is None else 1)


DISHES = {
    "smako-thai-double-cooked-eggs-tamarind": (eggs_in_sauce, "Kokta skalade ägg säljs inte med känd vikt. Receptet kokar hela ägg."),
    "smako-swedish-snack-filled-egg-halves": (egg_halves, "Kokta skalade ägg säljs inte med känd vikt. Receptet kokar hela ägg."),
    "smako-indian-mungbean-coconut-soup": (mung, "Kokta mungbönor säljs inte. Receptet kokar torra bönor."),
    "smako-thai-mushroom-mung-congee": (mung, "Kokta mungbönor säljs inte. Receptet kokar torra bönor."),
    "smako-indian-black-lentil-cashew-pot": (lentils, "Kokta svarta linser säljs inte. Receptet kokar torra belugalinser."),
    "smako-italian-snack-coffee-dipped-sponge-layer-cup": (coffee, "Färdigbryggt svart kaffe säljs inte. Receptet brygger malet kaffe."),
    "smako-thai-pounded-fish-coconut-noodle-sauce": (noodles, "Medeltjocka runda risnudlar säljs inte. Receptet använder tunna runda risnudlar (risvermicelli)."),
    "smako-swedish-snack-candied-orange-peel": (orange_peel, "Löst apelsinskal säljs inte. Receptet tar skalet från en apelsin och serverar fruktköttet till."),
}
NOTE = (" Ny version {date}: {reason} Mängder och tider är författaruppskattningar, inte provlagat. "
        "Den tidigare versionen bevaras. Se docs/reviews/{name}.")


def amend(original):
    from app.services.recipe_library import COUNT_EXEMPT

    row = copy.deepcopy(original)
    row.pop("preparation", None)
    change, reason = DISHES[row["design"]["base_id"]]
    row["design"]["steps"] = [dict(s, depends_on=list(s["depends_on"])) for s in row["design"]["steps"]]
    change(row)
    design = row["design"]
    if design["primary_ingredient"] == "kokta ägg":
        design["primary_ingredient"] = "ägg"
    design["ingredient_count"] = len({i["canonical_name"] for i in row["ingredients"]} - set(COUNT_EXEMPT))
    row["instructions"] = [s["text"] for s in design["steps"]]
    major, minor, patch = map(int, design["version"].split("."))
    design["version"] = f"{major}.{minor}.{patch + 1}"
    design["provenance"]["reviewed_at"] = REVIEWED
    design["provenance"]["notes"] += NOTE.format(date=REVIEWED, reason=reason, name=NAME)
    for name in ("pack_id", "proposal_id", "sha256"):
        design["content_source"].pop(name, None)
    return row


def check_pair(old, new):
    """Only the named food, its preparation and the time it takes may differ."""
    gone = {"kokta ägg", "ägg", "gröna mungbönor", "svarta linser", "kaffe", "runda risnudlar", "apelsinskal", "apelsin"}
    come = gone | {"risvermicelli"}
    def following(item):
        return item.model_copy(update={"scales_with": key(EGG)}) if item.scales_with == "kokta ägg|cooked_drained" else item

    before = {i.canonical_name: following(i) for i in old.ingredients if i.canonical_name not in gone}
    after = {i.canonical_name: i for i in new.ingredients if i.canonical_name not in come}
    sponge = old.design.base_id == "smako-italian-snack-coffee-dipped-sponge-layer-cup"
    if sponge:  # Its egg and orange rows are not the ones being changed.
        for name in ("ägg", "apelsin"):
            before[name] = next((i for i in old.ingredients if i.canonical_name == name), None)
            after[name] = next((i for i in new.ingredients if i.canonical_name == name), None)
    assert before == after, identity(old)
    assert (old.name, old.servings) == (new.name, new.servings)
    a, b = old.design, new.design
    for name in ("base_id", "variant_id", "cuisines", "family", "side", "flavor_profile", "vegetarian", "fish", "meal_types",
                 "dinner_level", "batch_scaling", "scaling"):
        assert getattr(a, name) == getattr(b, name), (identity(old), name)
    kept = {s.id for s in a.steps}
    assert kept <= {s.id for s in b.steps} and len(b.steps) - len(a.steps) <= 1
    assert b.total_minutes == b.active_minutes + b.waiting_minutes and b.total_minutes >= a.total_minutes


def written_targets():
    return [r for r in current_recipes() if r.design and r.design.base_id in DISHES and not is_scaled(r)]


def prepare():
    if (REPORT / "recipe-review.json").exists():
        raise ValueError("Already prepared")
    WORK.mkdir(parents=True, exist_ok=True)
    REPORT.mkdir(parents=True, exist_ok=True)
    manifest, originals = manifest_entries(), written_targets()
    rows = [amend(r.model_dump(mode="json")) for r in originals]
    source = encoded({"schema_version": "smako-meal-pack-v1", "pack_id": NAME, "recipes": rows})
    validated = validate_pack_bytes(source)
    if validated["rejections"]:
        raise ValueError(validated["rejections"][:5])
    records = []
    for old, new in zip(originals, validated["recipes"], strict=True):
        check_pair(old, new)
        records.append({
            "previous_id": identity(old), "previous_content_sha256": old.design.content_sha256,
            "runtime_id": identity(new), "content_sha256": new.design.content_sha256, "reason": DISHES[new.design.base_id][1],
            "minutes_before": [old.design.active_minutes, old.design.total_minutes],
            "minutes_after": [new.design.active_minutes, new.design.total_minutes],
            "ingredients_after": [[i.canonical_name, i.quantity, i.unit, i.form] for i in new.ingredients],
            "steps_after": list(new.instructions)})
    (WORK / "pack.json").write_bytes(source)
    review = {"schema": "smako-blocked-ingredients-review-v1", "before_manifest": manifest,
              "before_manifest_file_sha256": hashlib.sha256(encoded(manifest)).hexdigest(),
              "cooking_test": "not_cooked", "draft_sha256": hashlib.sha256(source).hexdigest(), "corrected": records}
    (REPORT / "recipe-review.json").write_bytes(encoded(review))
    print(json.dumps({"changed": len(records)}, ensure_ascii=False))


def publish():
    review = json.loads((REPORT / "recipe-review.json").read_bytes())
    if manifest_entries() != review.get("before_manifest"):
        raise ValueError("Manifest changed after review, or already published")
    path = WORK / "pack.json"
    if hashlib.sha256(path.read_bytes()).hexdigest() != review["draft_sha256"]:
        raise ValueError("Draft changed after review")
    receipt = import_pack(path)
    after = manifest_entries()
    review["corrected"] = [{k: v for k, v in r.items() if k != "steps_after"} for r in review["corrected"]]
    review.update(after_manifest_file_sha256=hashlib.sha256(encoded(after)).hexdigest(), import_receipt=receipt)
    del review["before_manifest"]
    (REPORT / "recipe-review.json").write_bytes(encoded(review))
    current = {identity(r) for r in current_recipes()}
    issued = {identity(r) for r in load_entries([*after["current"], *after["history"]])}
    assert all(r["runtime_id"] in current and r["previous_id"] in issued for r in review["corrected"])
    print(json.dumps({"published": len(review["corrected"])}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    prepare() if args.prepare else publish() if args.publish else parser.error("choose --prepare or --publish")
