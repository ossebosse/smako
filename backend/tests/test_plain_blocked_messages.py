"""Messages for choices Smako cannot check yet say what happened and what to do (docs/UI-LANGUAGE.md)."""
from app.config import Settings
from app.models import PlanRequest
from app.models.personal import MealSettings, PersonalPlanning, TasteProfile
from app.services.personal_planner import PersonalPlanner
from app.services.personal_policy import PolicyConflict, is_nonfood

from backend.tests.test_personal_planning_v2 import NOW, prepared, state


def planner(profile=None):
    request = PlanRequest(recipes=1, servings=2, personal=PersonalPlanning(profile=profile or TasteProfile(), meals=[MealSettings(count=1, servings=2)]))
    return PersonalPlanner(request, Settings(), prepared(), state(), facts={}, now=NOW)


def test_missing_declarations_name_what_to_remove_without_internal_terms():
    p = planner(TasteProfile(allergies=["gluten"], exclusions=["koriander"]))
    text = p._data_blocked_text(PolicyConflict("Nötfärs: fullständig spårbar ingrediens-/allergeninformation saknas.", stage="policy_taste", code="DATA_BLOCKED"), p.spec.meals[0])
    assert text.startswith("Vi har inte innehållsförteckningen för tillräckligt många varor för att säkert undvika gluten, koriander.")
    assert "Allergier eller Ät inte" in text
    for internal in ("spårbar", "proteinmål", "Orsaken visas", "hård uteslutning"):
        assert internal not in text


def test_weight_and_nutrition_blocks_point_at_their_own_choice():
    p = planner()
    weight = p._data_blocked_text(PolicyConflict("Färsbiffar: vi vet inte vad en färdig portion väger, så receptet kan inte kontrolleras mot en viktgräns.", stage="preparation", code="DATA_BLOCKED"), p.spec.meals[0])
    assert "färdig portion väger" in weight and "Ta bort gränsen för portionsvikt" in weight
    nutrition = p._data_blocked_text(PolicyConflict("Mjölk: näring saknas.", stage="nutrition", code="DATA_BLOCKED"), p.spec.meals[0])
    assert "Näringsvärden" in nutrition and "proteinmål" not in nutrition


def test_household_and_pet_items_are_not_food():
    for name in ("Batterier AA 4-pack", "Tändstickor Solstickan", "Våtservetter", "Bindor Normal", "Deodorant Roll-on",
                 "Rakblad 4-pack", "Finish Disktabletter", "First Price Paté Nöt Kattmat Våt", "Vov Hundmat", "Kattsand 10 l"):
        assert is_nonfood(name), name
    for name in ("Mjölk", "Tonfisk i vatten", "Kycklingfilé"):
        assert not is_nonfood(name), name


def test_no_buyable_product_points_at_stores_not_nutrition():
    p = planner()
    text = p._data_blocked_text(PolicyConflict(
        "Vi hittar ingen vara att köpa för nötfärs. Kontrollera mängden, egenskaperna eller exakt produkt.",
        code="DATA_BLOCKED"), p.spec.meals[0])
    assert text == ("Vi hittar inte varor till recepten i de valda butikerna (till exempel nötfärs). "
                    "Välj fler butiker.")
    assert "näring" not in text.casefold()


def test_a_basket_that_needs_more_stores_says_so():
    """2026-11-30: Hemköp Karhögstorg alone failed on the store cap."""
    p = planner()
    conflict = PolicyConflict("No complete basket can be built with the selected stores.", stage="store_cap")
    text = p._data_blocked_text(conflict, p.spec.meals[0])
    assert "butiker" in text and "näringsuppgifter" not in text


def test_a_store_cap_names_the_closest_store_and_what_it_lacks():
    """Beta 2026-12-11: one ICA store alone got "No complete basket can be built with the selected stores."."""
    from types import SimpleNamespace

    p = planner()
    a = SimpleNamespace(store_id="context:ica:a", name="ICA Nära Lund")
    b = SimpleNamespace(store_id="context:hemkop:b", name="Hemköp Lund")
    p.view, p.store_ids = SimpleNamespace(stores=[a, b]), {a.store_id, b.store_id}
    line = lambda *ids: tuple(SimpleNamespace(store_id=i) for i in ids)
    text = p._store_cap_text({"lasagneplattor [9]": line(b.store_id), "smör [4]": line(a.store_id),
                              "parmesan [10]": line(b.store_id), "mjölk [8]": line(a.store_id, b.store_id)})
    assert "No complete basket" not in text
    # Hemköp lacks one line, ICA two: the closest store is named.
    assert text.startswith("Ingen av de valda butikerna har allt du behöver. I Hemköp Lund saknas smör.")
    assert text.endswith("Välj fler butiker eller tillåt fler butiker per inköp.")
