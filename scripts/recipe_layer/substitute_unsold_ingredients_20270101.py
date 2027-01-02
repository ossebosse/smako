"""Reviewed successors with a substitute for a food no store sells (2027-01-01).

The owner accepted six substitutes: zucchini for bitter gourd, potato starch for
mung-bean starch, dry-roasted chickpea flour for sattu, sausages shaped without a
casing, chopped kale for chard and a whole smoked mackerel cleaned at home. Each
of the 20 written variants gets a new version that says what it uses; a dish whose
name mentioned the old food gets a new name. Not cooked. Earlier versions stay.

Run --prepare, read the change report, then --publish.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re

from amend_blocked_ingredients_20270101 import finish, key, replace_ingredient, rewrite, step_with
from app.services.meal_library_content import (
    ROOT,
    encoded,
    identity,
    import_pack,
    load_entries,
    manifest_entries,
    validate_pack_bytes,
)
from app.services.recipe_library import COUNT_EXEMPT, current_recipes
from app.services.scalable_recipes import is_scaled

NAME = "unsold-substitutes-20270101"
REPORT = ROOT.parents[3] / "docs/reviews" / NAME
WORK = ROOT.parents[3] / ".local" / NAME
REVIEWED = "2027-01-01"
# The same rule as recipe_authoring uses for a new recipe.
WATER = re.compile(r"(?<![\d,.])(\d+(?:[,.]\d+)?) ml (?:dricksvatten|vatten)")

ZUCCHINI = ("zucchini", "raw_edible", "g", [], "Zucchini, rå ätlig vikt")
STARCH = ("potatismjöl", "dry", "g", ["pack:intake_all_3afd0244c1bd"], "Potatismjöl, torr vikt")
CHICKPEA = ("kikärtsmjöl", "dry", "g", ["pack:intake_chickpea_flour"], "Kikärtsmjöl, torr vikt före rostning")
KALE = ("grönkål", "raw_edible", "g", ["pack:intake_all_2f43e26d5a69"],
        "Grönkål, fryst hackad, ätlig vikt vägd direkt ur förpackningen")
MACKEREL = ("hel varmrökt makrill", "as_sold", "g", ["pack:intake_all_shape_whole_smoked_mackerel"],
            "Hel varmrökt makrill, inköpsvikt med skinn och ben")


def everywhere(row, before, after):
    """Rename in every step and component; the dish must have mentioned it."""
    found = 0
    for part, field in [*((s, "text") for s in row["design"]["steps"]), *((c, "name") for c in row["design"]["components"])]:
        found += part[field].count(before)
        part[field] = part[field].replace(before, after)
    if not found:
        raise ValueError((row["design"]["base_id"], row["design"]["variant_id"], before))


def register_water(before, step):
    """A step whose text changed lists its water again, so that it follows the number of portions."""
    if step["text"] == before.get(step["id"]):
        return
    step.pop("scalable_amounts", None)
    water = list(dict.fromkeys(WATER.findall(step["text"])))
    if water:
        step["scalable_amounts"] = [[f"{amount} ml", float(amount.replace(",", "."))] for amount in water]


def equipment(row, *, add=(), remove=()):
    kept = [e for e in row["design"]["equipment"] if e not in remove]
    row["design"]["equipment"] = [*kept, *(e for e in add if e not in kept)]


def shukto(row):
    replace_ingredient(row, "bittergurka", ZUCCHINI)
    rewrite(row, "Skölj bittergurkan, ta bort hårda kärnor och skär i tunna halvmånar.",
            "Skölj zucchinin och skär den i halvmånar, knappt en centimeter tjocka.")
    rewrite(row, "Stek bittergurkan i hälften av oljan 8 minuter tills kanterna torkat och fått färg.",
            "Stek zucchinin i hälften av oljan 8 minuter tills den har fått färg.")
    rewrite(row, "den stekta bittergurkan", "den stekta zucchinin")
    finish(row, 0)


def stuffed(row):
    replace_ingredient(row, "bittergurka", ZUCCHINI)
    row["name"] = "Bharwa – fylld zucchini med linsris"
    rewrite(row, "Skölj bittergurkorna och skär ett längsgående snitt utan att dela dem. Ta bort hårda frön och väg den ätliga delen. "
                 "Gnid med hälften av saltet,",
            "Skölj zucchinin och skär ett längsgående snitt i varje utan att dela den. Gröp ur mitten med en tesked och spara det "
            "urgröpta. Gnid insidan med hälften av saltet,")
    filling = rewrite(row, "Finhacka löken och jordnötterna. Stek löken i hälften av oljan 10 minuter. Rör ner nötter, citronjuice, "
                           "resten av saltet och 60 ml vatten och koka till en torr, formbar fyllning.",
                      "Finhacka löken, jordnötterna och det urgröpta av zucchinin. Stek löken och zucchinin i hälften av oljan "
                      "10 minuter tills vätskan har kokat bort. Rör ner nötter, citronjuice och resten av saltet till en torr, "
                      "formbar fyllning.")
    filling["ingredient_keys"] = sorted({*filling["ingredient_keys"], key(ZUCCHINI)})
    braise = rewrite(row, "i bittergurkornas hålrum och bind varje gurka med steksnöre.",
                     "i zucchinins hålrum och bind varje zucchini med steksnöre.")
    rewrite(row, "Häll 150 ml vatten runt dem, täck och bräsera 25 minuter tills gurkorna är mjuka men håller formen.",
            "Häll 50 ml vatten runt dem, täck och bräsera cirka 15 minuter tills zucchinin är mjuk men håller formen.")
    braise["duration_minutes"] -= 10
    rewrite(row, "koncentrerade saft över gurkorna.", "koncentrerade saft över zucchinin.")
    everywhere(row, "Bittergurkor med lök- och jordnötsfyllning", "Fylld zucchini med lök och jordnötter")
    everywhere(row, "bittergurkor med lök- och jordnötsfyllning", "fylld zucchini med lök och jordnötter")
    finish(row, 0)


def starch_noodles(row):
    replace_ingredient(row, "mungbönsstärkelse", STARCH)
    row["name"] = "Kalla nudlar av potatismjöl med kyckling och krispiga grönsaker"
    rewrite(row, "Vispa stärkelsen och saltet med", "Vispa potatismjölet och saltet med")
    rewrite(row, "Vispa ner stärkelseslammet i en tunn stråle", "Vispa upp blandningen igen och vispa ner den i en tunn stråle")
    rewrite(row, "skär i tunna långa remsor med fuktad kniv. Dessa nudlar ska behålla sin kalla släta gelstruktur.",
            "skär i långa remsor, ungefär en centimeter breda, med fuktad kniv. Nudlar av potatismjöl är mjukare än köpta "
            "glasnudlar, så hantera dem varsamt.")
    rewrite(row, "Fördela stärkelsenudlar, kyckling", "Fördela nudlar, kyckling")
    finish(row, 0)


def roasted_filling(row):
    replace_ingredient(row, "sattu", CHICKPEA)
    row["name"] = "Litti chokha – brödbollar med rostat kikärtsmjöl och tomatmos"
    row["design"]["primary_ingredient"] = "kikärtsmjöl"
    filling = rewrite(row, "Finhacka löken. Blanda sattu med",
                      "Rosta kikärtsmjölet i en torr stekpanna på medelvärme under ständig omrörning cirka sex minuter tills det "
                      "doftar nötigt och har fått lite färg. Häll upp det i en skål och låt svalna några minuter. Finhacka löken. "
                      "Blanda det rostade kikärtsmjölet med")
    filling["duration_minutes"] += 10
    rewrite(row, "fyll med sattu och", "fyll med kikärtsblandningen och")
    everywhere(row, "Rostmjölssfyllda", "Rostmjölsfyllda")
    everywhere(row, "rostmjölssfyllda", "rostmjölsfyllda")
    equipment(row, add=["Stekpanna"])
    finish(row, 10)


def skinless(row):
    casing = "fjälster|preserved_drained"
    row["ingredients"] = [i for i in row["ingredients"] if i["canonical_name"] != "fjälster"]
    for component in row["design"]["components"]:
        component["amounts"] = [a for a in component["amounts"] if a["ingredient_key"] != casing]
    for step in row["design"]["steps"]:
        step["ingredient_keys"] = [k for k in step["ingredient_keys"] if k != casing]
    row["name"] = "Sai ua – thailändsk örtkorv utan skinn, med ris och limekål"
    chop = rewrite(row, "Använd sköljt och urvattnat naturfjälster enligt ingrediensetiketten; mängden avser avrunnen vikt. "
                        "Kontrollera att fjälstret är helt och trä det på korvhornet. ", "")
    chop["duration_minutes"] -= 3
    shape = rewrite(row, "Stoppa massan löst i fjälstret utan stora luftfickor. Fördela allt kött och hela fjälstret till en spiral "
                         "eller korvar. Knyt eller vrid ändarna och kyl 30 minuter så att formen sätter sig.",
                    "Forma massan med fuktade händer till två korvar per portion, ungefär tre centimeter tjocka. Lägg dem på ett fat "
                    "och kyl 30 minuter så att formen sätter sig.")
    shape["duration_minutes"] -= 5
    rewrite(row, "Lägg korven i pannan med 220 ml vatten och lägg på lock. Sjud försiktigt cirka tolv minuter; vänd en gång. Ta av "
                 "locket och låt vattnet avdunsta. Tillsätt oljan och bryn korven runt om tills mitten håller minst 72 °C.",
            "Värm oljan i pannan och bryn korvarna varsamt runt om, cirka åtta minuter. Häll i 50 ml vatten, lägg på lock och sjud "
            "försiktigt cirka tolv minuter; vänd en gång. Ta av locket och låt vattnet avdunsta. Mitten ska hålla minst 72 °C.")
    equipment(row, remove=["Korvhorn eller korvstoppare"])
    finish(row, -8)


def kale_rolls(row):
    replace_ingredient(row, "mangold", KALE, 450.0)
    row["name"] = "Ångade kikärtsrullar med grönkål och vita bönor"
    rewrite(row, "Skölj de hela mangoldbladen och hyvla ner kraftiga bladnerver så att bladen kan rullas. Finhacka de ansade ätliga "
                 "stjälkbitarna och spara dem. Rör kikärtsmjöl, citronjuice, spiskummin och hälften av saltet med 250 ml vatten till "
                 "bredbar tjock smet.",
            "Tina den frysta grönkålen i en sil under rinnande kallt vatten och krama ur vätskan. Ta undan ungefär hälften till "
            "bönorna. Rör kikärtsmjöl, citronjuice, spiskummin och hälften av saltet med 150 ml vatten till en tjock smet och vänd "
            "ner resten av grönkålen. Massan ska gå att forma; späd med någon sked vatten om den smular.")
    shape = rewrite(row, "Bred ett tunt lager smet på ett blad, lägg på ett till och fortsätt med tre bladlager. Vik in sidorna och "
                         "rulla tätt. Gör fler rullar och använd alla blad och all smet. Lägg med skarven nedåt på en lätt oljad "
                         "ånginsats.",
                    "Forma massan med oljade händer till rullar, ungefär fyra centimeter tjocka. Lägg dem med lite mellanrum på en "
                    "lätt oljad ånginsats.")
    shape["duration_minutes"] -= 8
    rewrite(row, "så att lagren kan skivas.", "så att rullarna kan skivas.")
    rewrite(row, "Tillsätt mangoldstjälkar, bönor, resterande salt och 80 ml vatten och sjud 8 minuter tills stjälkarna är mjuka.",
            "Tillsätt den sparade grönkålen, bönor, resterande salt och 80 ml vatten och sjud 8 minuter tills grönkålen är mjuk.")
    rewrite(row, "Lägg de randiga skivorna över", "Lägg skivorna över")
    everywhere(row, "Mangoldlager med kikärtspasta", "Kikärtsrullar med grönkål")
    everywhere(row, "mangoldlager med kikärtspasta", "kikärtsrullar med grönkål")
    finish(row, -8)


def whole_mackerel(row):
    replace_ingredient(row, "rökt makrill", MACKEREL, 90.0)
    clean = rewrite(row, "Kontrollera att makrillen är benfri och flaga den.",
                    "Väg makrillen med skinn och ben. Dra av skinnet, lossa köttet från benen och flaga det. Känn efter så att inga "
                    "små ben följer med.")
    clean["duration_minutes"] += 2
    rewrite(row, "Tillsätt ärtor och rökt makrill och", "Tillsätt ärtor, makrillkött och")
    row["design"]["unmeasured_processes"] = [{
        "step_id": step_with(row, "Väg makrillen med skinn och ben.")["id"], "ingredient_keys": [key(MACKEREL)],
        "operation": "trim_before_cooking",
        "description": "Makrillen vägs med skinn och ben. Vad som är kvar att äta är inte uppmätt; inget portionsutbyte antas."}]
    finish(row, 2)


DISHES = {
    "smako-indian-poppy-mustard-milk-green-plantain-pot": (shukto, "Bittergurka säljs inte. Receptet använder zucchini, som är mildare."),
    "smako-indian-whole-bitter-gourd-onion-nut-stuffing": (stuffed, "Bittergurka säljs inte. Receptet fyller zucchini i stället."),
    "smako-swedish-cold-starch-jelly-noodles-chicken": (starch_noodles, "Mungbönsstärkelse säljs inte. Nudlarna görs av potatismjöl."),
    "smako-indian-roasted-sattu-filled-wheat-balls": (roasted_filling, "Sattu säljs inte. Receptet rostar vanligt kikärtsmjöl i torr panna."),
    "smako-thai-coarse-herb-pork-natural-casing": (skinless, "Fjälster säljs inte med känd vikt. Korvarna formas utan skinn."),
    "smako-indian-layered-leaf-besan-rolls-steam-fry": (kale_rolls, "Mangold säljs inte. Fryst hackad grönkål blandas i kikärtssmeten."),
    "smako-swedish-breakfast-savory-oat-risotto-mackerel": (whole_mackerel, "Rensad naturell rökt makrill säljs inte. Receptet rensar en hel."),
}
GONE = {"bittergurka", "mungbönsstärkelse", "sattu", "fjälster", "mangold", "rökt makrill"}
COME = {food[0] for food in (ZUCCHINI, STARCH, CHICKPEA, KALE, MACKEREL)}
LEFTOVER = ("bittergurk", "mungb", "sattu", "fjälst", "mangold", "korvhorn", "stjälkbit", "randiga")
NOTE = (" Ny version {date}: {reason} Mängder och tider är författaruppskattningar, inte provlagat. "
        "Den tidigare versionen bevaras. Se docs/reviews/{name}.")


def amend(original):
    row = copy.deepcopy(original)
    row.pop("preparation", None)
    change, reason = DISHES[row["design"]["base_id"]]
    row["design"]["steps"] = [dict(s, depends_on=list(s["depends_on"])) for s in row["design"]["steps"]]
    texts = {s["id"]: s["text"] for s in row["design"]["steps"]}
    change(row)
    design = row["design"]
    for step in design["steps"]:
        register_water(texts, step)
    design["ingredient_count"] = len({i["canonical_name"] for i in row["ingredients"]} - set(COUNT_EXEMPT))
    row["instructions"] = [s["text"] for s in design["steps"]]
    visible = " ".join([row["name"], *row["instructions"], *(c["name"] for c in design["components"])]).casefold()
    if any(word in visible for word in LEFTOVER):
        raise ValueError((design["base_id"], design["variant_id"], [w for w in LEFTOVER if w in visible]))
    major, minor, patch = map(int, design["version"].split("."))
    design["version"] = f"{major}.{minor}.{patch + 1}"
    design["provenance"]["reviewed_at"] = REVIEWED
    design["provenance"]["notes"] += NOTE.format(date=REVIEWED, reason=reason, name=NAME)
    for name in ("pack_id", "proposal_id", "sha256"):
        design["content_source"].pop(name, None)
    return row


def check_pair(old, new):
    """Only the substituted food, its preparation, the time and the dish's name may differ."""
    def rest(recipe, skip):
        return {i.canonical_name: i for i in recipe.ingredients if i.canonical_name not in skip}

    added = {i.canonical_name for i in new.ingredients} - {i.canonical_name for i in old.ingredients}
    assert added <= COME and not GONE & {i.canonical_name for i in new.ingredients}, identity(old)
    assert rest(old, GONE) == rest(new, added), identity(old)
    a, b = old.design, new.design
    for name in ("base_id", "variant_id", "cuisines", "family", "side", "flavor_profile", "vegetarian", "fish", "meal_types",
                 "method", "dinner_level", "batch_scaling", "scaling"):
        assert getattr(a, name) == getattr(b, name), (identity(old), name)
    assert [(s.id, s.depends_on) for s in a.steps] == [(s.id, s.depends_on) for s in b.steps]
    assert b.total_minutes == b.active_minutes + b.waiting_minutes
    for step in b.steps:
        listed = {token for token, _ in step.scalable_amounts or ()}
        assert {f"{amount} ml" for amount in WATER.findall(step.text)} == listed, (identity(new), step.id)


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
            "name_before": old.name, "name_after": new.name,
            "minutes_before": [old.design.active_minutes, old.design.total_minutes],
            "minutes_after": [new.design.active_minutes, new.design.total_minutes],
            "ingredients_after": [[i.canonical_name, i.quantity, i.unit, i.form] for i in new.ingredients],
            "steps_after": list(new.instructions)})
    (WORK / "pack.json").write_bytes(source)
    review = {"schema": "smako-unsold-substitutes-review-v1", "before_manifest": manifest,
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
