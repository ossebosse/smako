"""Private request contracts. Never persisted in a shared PriceUniverse."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .recipe import Recipe

MealType = Literal["dinner", "breakfast", "snack"]
Protein = Literal["vegetarian", "chicken", "fish", "meat"]
Staple = Literal["salt", "svartpeppar", "rapsolja", "olivolja", "strösocker", "vetemjöl", "oregano", "timjan",
                 "spiskummin", "paprikapulver", "rökt paprikapulver", "kanel", "chiliflakes", "gurkmeja"]


class PrivateModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class TasteProfile(PrivateModel):
    likes: list[str] = Field(default_factory=list, max_length=30)
    dislikes: list[str] = Field(default_factory=list, max_length=30)
    exclusions: list[str] = Field(default_factory=list, max_length=30)
    allergies: list[str] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def clean(self):
        for name in ("likes", "dislikes", "exclusions", "allergies"):
            values = list(
                dict.fromkeys(" ".join(v.casefold().split()) for v in getattr(self, name))
            )
            if any(not v or len(v) > 100 for v in values):
                raise ValueError("Varje val måste vara 1–100 tecken.")
            setattr(self, name, values)
        if set(self.likes) & (set(self.exclusions) | set(self.allergies)):
            raise ValueError("Samma vara är både önskad och uttryckligen förbjuden.")
        return self


class PortionLimits(PrivateModel):
    min_weight_g: float | None = Field(default=None, ge=0, le=3000)
    max_weight_g: float | None = Field(default=None, ge=0, le=3000)
    min_protein_g: float | None = Field(default=None, ge=0, le=300)
    max_protein_g: float | None = Field(default=None, ge=0, le=300)
    min_carbs_g: float | None = Field(default=None, ge=0, le=500)
    max_carbs_g: float | None = Field(default=None, ge=0, le=500)
    min_fat_g: float | None = Field(default=None, ge=0, le=300)
    max_fat_g: float | None = Field(default=None, ge=0, le=300)
    max_kcal: float | None = Field(default=None, ge=0, le=4000)

    @model_validator(mode="after")
    def ranges(self):
        for nutrient in ("weight_g", "protein_g", "carbs_g", "fat_g"):
            lower, upper = getattr(self, f"min_{nutrient}"), getattr(self, f"max_{nutrient}")
            if lower is not None and upper is not None and lower > upper:
                raise ValueError(f"Minst {nutrient} får inte överstiga maxgränsen.")
        return self

    @property
    def active(self):
        return any(v is not None for v in self.model_dump().values())


class MealRecipeChoices(PrivateModel):
    """Optional authored content filters, scoped to one meal type."""
    dinner_level: Literal["simple", "crafted", "mixed"] | None = None
    min_ingredients: int | None = Field(default=None, ge=1, le=40)
    max_ingredients: int | None = Field(default=None, ge=1, le=40)
    max_active_minutes: int | None = Field(default=None, ge=1, le=180)
    max_total_minutes: int | None = Field(default=None, ge=1, le=2880)
    max_waiting_minutes: int | None = Field(default=None, ge=0, le=1440)

    @model_validator(mode="after")
    def coherent(self):
        if (self.min_ingredients is not None and self.max_ingredients is not None
                and self.min_ingredients > self.max_ingredients):
            raise ValueError("Minsta ingrediensantal får inte överstiga det största.")
        return self


class MealSettings(PrivateModel):
    meal_type: MealType = "dinner"
    count: int = Field(default=5, ge=0, le=7)
    servings: int = Field(default=4, ge=1, le=8)
    diet: Literal["mixed", "meat", "pescetarian", "vegetarian", "vegan"] = "mixed"
    profile: TasteProfile = Field(default_factory=TasteProfile)
    distribution: dict[Protein, int] = Field(default_factory=dict)
    limits: PortionLimits = Field(default_factory=PortionLimits)
    organic_animals: bool = False
    recipe_choices: MealRecipeChoices | None = Field(default=None, exclude_if=lambda v: v is None)
    max_same_base_meals: int | None = Field(default=None, ge=1, le=7,
                                          exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def counts(self):
        if self.meal_type != "dinner" and self.recipe_choices and self.recipe_choices.dinner_level:
            raise ValueError("Middagsnivå används bara för middagar.")
        if any(v < 0 for v in self.distribution.values()):
            raise ValueError("Antalet rätter kan inte vara negativt.")
        if sum(self.distribution.values()) > self.count:
            raise ValueError("Du har fördelat fler rätter än du har måltider.")
        if self.diet == "meat" and any(
            self.distribution.get(k, 0) for k in ("fish", "vegetarian")
        ):
            raise ValueError("Med valet kött kan rätterna inte fördelas på fisk eller vegetariskt.")
        if self.diet == "pescetarian" and any(
            self.distribution.get(k, 0) for k in ("meat", "chicken")
        ):
            raise ValueError("Pescetarisk kost kan inte innehålla kyckling eller kött.")
        if self.diet in {"vegetarian", "vegan"} and any(
            self.distribution.get(k, 0) for k in ("meat", "fish", "chicken")
        ):
            raise ValueError(
                "Vegetarisk/vegansk kost kan inte innehålla kyckling, fisk eller kött."
            )
        if (
            self.diet in {"vegetarian", "vegan"}
            and "vegetarian" in self.distribution
            and self.distribution["vegetarian"] != self.count
        ):
            raise ValueError("Med det kostvalet måste alla måltider vara vegetariska.")
        return self


class GenericRef(PrivateModel):
    """The generic item an exact, either/or or campaign row falls under."""

    query: str = Field(min_length=1, max_length=120)
    properties: list[str] = Field(default_factory=list, max_length=15)


class ExtraNeed(PrivateModel):
    id: str = Field(default_factory=lambda: uuid4().hex, min_length=1, max_length=64)
    kind: Literal["generic", "exact", "campaign", "one_of"] = "generic"
    query: str = Field(min_length=1, max_length=120)
    quantity: float = Field(gt=0, le=100000)
    unit: Literal["g", "ml", "st"]
    product_key: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    alternatives: list[str] = Field(default_factory=list, max_length=8, exclude_if=lambda v: not v)
    alternative_names: list[str] = Field(default_factory=list, max_length=8, exclude_if=lambda v: not v)
    purchase_units: bool = Field(default=False, exclude_if=lambda value: not value)
    properties: list[str] = Field(default_factory=list, max_length=15)
    confirmed: bool = False
    use_pantry: bool = False
    food: bool = True
    # Optional for rows saved before the link existed; new rows get it on save.
    generic: GenericRef | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def identity(self):
        import re
        if self.purchase_units and (self.kind not in {"exact", "one_of"} or self.unit != "st"
                or self.quantity != int(self.quantity) or self.use_pantry):
            raise ValueError("Köpförpackningar kräver exakt varuval, hela antal och inget skafferi; innehållets mängd är okänd.")
        if self.kind == "one_of":
            if self.product_key or len(set(self.alternatives)) != len(self.alternatives) or len(self.alternatives) < 2:
                raise ValueError("Antingen eller kräver 2–8 olika exakta produkter.")
            if any(not re.fullmatch(r"[a-f0-9]{32}", key) for key in self.alternatives):
                raise ValueError("Ogiltig produktidentitet i antingen eller.")
        elif self.alternatives:
            raise ValueError("Produktalternativ kräver antingen eller.")
        if self.alternative_names and (len(self.alternative_names) != len(self.alternatives)
                                      or any(not name.strip() or len(name) > 200 for name in self.alternative_names)):
            raise ValueError("Produktalternativens visningsnamn måste följa valda identiteter.")
        if self.kind in {"exact", "campaign"} and not self.product_key:
            raise ValueError("Exakt vara kräver identifierad produkt från sökningen.")
        if self.kind == "campaign" and (self.unit != "st" or self.quantity != int(self.quantity) or self.use_pantry):
            raise ValueError("Villkorat kampanjval kräver hela antal och får inte använda skafferi.")
        if self.kind == "generic" and self.product_key:
            raise ValueError("En generisk vara kan inte ha en låst produktidentitet.")
        if self.kind == "generic" and self.generic is not None:
            raise ValueError("En generisk vara är sin egen generiska vara.")
        if self.generic and any(not p.strip() or len(p) > 100 for p in self.generic.properties):
            raise ValueError("Ogiltig egenskap för den generiska varan.")
        if any(not p.strip() or len(p) > 100 for p in self.properties):
            raise ValueError("Ogiltig produktegenskap.")
        if not self.confirmed:
            raise ValueError("Bekräfta varan och dess tolkade egenskaper före beräkning.")
        return self


class ProductGenericQuery(PrivateModel):
    query: str = Field(min_length=1, max_length=120)
    postal_code: str = Field(min_length=5, max_length=6)
    product_keys: list[str] = Field(min_length=1, max_length=8)
    generic: GenericRef | None = None

    @model_validator(mode="after")
    def keys(self):
        import re
        if any(not re.fullmatch(r"[a-f0-9]{32}", key) for key in self.product_keys):
            raise ValueError("Ogiltig produktidentitet.")
        return self


class ShoppingWrite(PrivateModel):
    revision: int = Field(ge=0)
    items: list[ExtraNeed] = Field(max_length=60)

    @model_validator(mode="after")
    def unique_rows(self):
        if len({row.id for row in self.items}) != len(self.items):
            raise ValueError("Inköpslistans rad-ID måste vara unika.")
        return self


class PreparedOrigin(PrivateModel):
    method: Literal["hen_egg_separation_estimate_v1", "mint_leaf_trimming_estimate_v1"]
    product_key: str = Field(pattern=r"^[a-f0-9]{32}$")
    operation_id: str = Field(pattern=r"^[a-zA-Z0-9-]{8,64}$")


class EggSeparation(PrivateModel):
    method: Literal["hen_egg_separation_estimate_v1"]
    inputs: dict[str, float] = Field(min_length=1, max_length=50)
    yolk_g: float = Field(ge=0, le=100000)
    white_g: float = Field(ge=0, le=100000)

    @model_validator(mode="after")
    def conservation(self):
        import math

        if any(not math.isfinite(q) or q <= 0 for q in self.inputs.values()):
            raise ValueError("Ange vikten på äggen utan skal.")
        if self.yolk_g + self.white_g <= 0 or self.yolk_g + self.white_g > sum(self.inputs.values()) + 1e-7:
            raise ValueError("Gula och vita får tillsammans inte väga mer än äggen.")
        return self


class MintLeafTrimming(PrivateModel):
    method: Literal["mint_leaf_trimming_estimate_v1"]
    inputs: dict[str, float] = Field(min_length=1, max_length=50)
    leaf_g: float = Field(gt=0, le=100000)

    @model_validator(mode="after")
    def conservation(self):
        import math

        if any(not math.isfinite(q) or q <= 0 for q in self.inputs.values()):
            raise ValueError("Ange positiva uppmätta mängder ätbar råmynta före bladplockning.")
        if self.leaf_g > sum(self.inputs.values()) + 1e-7:
            raise ValueError("Bladen kan inte väga mer än myntan före plockning.")
        return self


type IngredientPreparation = Annotated[EggSeparation | MintLeafTrimming, Field(discriminator='method')]


class PantryItem(PrivateModel):
    id: str = Field(default_factory=lambda: uuid4().hex, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    quantity: float = Field(ge=0, le=100000)
    unit: Literal["g", "ml", "st"]
    product_key: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    unusable: bool = False
    food: bool = True
    nutrition_reference: str | None = Field(default=None, max_length=60)
    prepared_origin: PreparedOrigin | None = Field(default=None, exclude_if=lambda v: v is None)
    form: Literal["raw_edible", "dry", "as_sold", "cooked_drained", "preserved_drained"] | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def reference_identity(self):
        if self.prepared_origin:
            names = ({'äggula', 'äggvita'} if self.prepared_origin.method == 'hen_egg_separation_estimate_v1'
                     else {'myntablad'})
            if (self.product_key or self.nutrition_reference or self.unit != 'g'
                    or self.name not in names or self.form != 'raw_edible'):
                raise ValueError("Beredda utfall har egen rå gramidentitet och separat ursprungsprodukt.")
        if self.nutrition_reference:
            from app.services.nutrition_reference import validate_pantry_reference

            validate_pantry_reference(self.name, self.unit, self.nutrition_reference)
            if self.product_key:
                raise ValueError("En exakt skafferiprodukt använder sitt produktunderlag.")
        return self


class MealSlot(PrivateModel):
    id: str = Field(min_length=1, max_length=64)
    day: int = Field(ge=1, le=7)
    meal_type: MealType
    recipe: Recipe | None = None
    # Recipes the owner removed from this meal, newest last: the design base
    # ID for Smako recipes, otherwise the recipe ID. "Suggest a recipe" for
    # this meal skips them. Omitted while empty, so older plans are unchanged.
    removed_recipes: list[str] = Field(default_factory=list, max_length=20, exclude_if=lambda v: not v)


class StorePick(PrivateModel):
    """A campaign item tapped in one shop on the map (app/services/store_picks.py)."""
    slot_id: str = Field(min_length=1, max_length=64)
    store_id: str = Field(min_length=1, max_length=200)
    store_name: str = Field(min_length=1, max_length=160)
    product_key: str = Field(pattern=r"^[a-f0-9]{32}$")
    name: str = Field(min_length=1, max_length=240)
    ingredient: str | None = Field(default=None, max_length=120)


class PersonalPlanning(PrivateModel):
    use_pantry: bool = Field(default=True, exclude_if=lambda v: v)
    profile: TasteProfile = Field(default_factory=TasteProfile)
    meals: list[MealSettings] = Field(default_factory=list, max_length=3)
    extras: list[ExtraNeed] = Field(default_factory=list, max_length=60)
    slots: list[MealSlot] | None = Field(default=None, max_length=21)
    pantry_revision: int = Field(default=0, ge=0)
    organic_percent: float = Field(default=0, ge=0, le=100)
    organic_animals: bool = False
    allow_nutrition_estimates: bool = False
    surplus_mode: Literal["minimize", "allow_larger"] = "minimize"
    product_locks: dict[str, str] = Field(default_factory=dict, max_length=80)
    # Owner decision 2026-11-15: staples the person has at home are not bought
    # (app/services/staples.py). Omitted while empty, so older requests are unchanged.
    staples_at_home: list[Staple] = Field(default_factory=list, max_length=14, exclude_if=lambda v: not v)
    # Owner decision 2026-11-21 (app/services/plan_variation.py): a seed for a
    # small random preference among dinners (weeks cost at most about 10 % more)
    # and the dinners of the member's most recent plans, newest first, which a
    # new week and "Byt rätt" avoid. Set by the server when a plan is created and
    # kept with the plan, so changes to it stay consistent. Omitted while unset.
    variation_seed: int | None = Field(default=None, ge=0, lt=2**32, exclude_if=lambda v: v is None)
    avoid_recipes: list[str] = Field(default_factory=list, max_length=210, exclude_if=lambda v: not v)
    # Owner decision 2026-11-22 (member_rewards.py): dishes the member liked are
    # preferred and dishes the member disliked are never proposed. Set by the
    # server from the member's ratings when a plan is created; omitted while empty.
    liked_recipes: list[str] = Field(default_factory=list, max_length=1000, exclude_if=lambda v: not v)
    disliked_recipes: list[str] = Field(default_factory=list, max_length=1000, exclude_if=lambda v: not v)
    # Owner decision 2026-11-27 (recipe_popularity.py): only dishes with at least
    # this general popularity (1–5) are proposed; 1 means every dish. Unset means
    # the admin default (planning_rules). Omitted while unset.
    popularity_floor: int | None = Field(default=None, ge=1, le=5, exclude_if=lambda v: v is None)
    # Owner decision 2026-12-15: what was tapped in a shop on the map is bought in
    # that shop. Omitted while empty, so older requests are unchanged.
    store_picks: list[StorePick] = Field(default_factory=list, max_length=21, exclude_if=lambda v: not v)

    @model_validator(mode="after")
    def unique(self):
        if len({m.meal_type for m in self.meals}) != len(self.meals):
            raise ValueError("Varje måltidstyp får bara ha en inställning.")
        if len({e.id for e in self.extras}) != len(self.extras):
            raise ValueError("Extravarornas rad-ID måste vara unika.")
        if self.slots is not None:
            if len({s.id for s in self.slots}) != len(self.slots):
                raise ValueError("Två måltider har samma ID.")
            for meal in self.meals:
                if sum(s.meal_type == meal.meal_type for s in self.slots) != meal.count:
                    raise ValueError("Måltiderna stämmer inte med antalet du har valt.")
            if any(s.meal_type not in {m.meal_type for m in self.meals} for s in self.slots):
                raise ValueError("En måltid saknar inställningar.")
        return self


class PersonalResult(PrivateModel):
    version: str = "personal-v2-3"
    slots: list[MealSlot]
    pantry_revision: int
    allocations: list[dict] = Field(default_factory=list)
    future_surplus: list[dict] = Field(default_factory=list)
    needs: list[dict] = Field(default_factory=list)
    checks: dict = Field(default_factory=dict)
    cache_identity: str
    purchase_confirmed: bool = False
    consumption_confirmed: bool = False
    larger_purchase_cost: float = 0
    empty_slots: int = 0
    remaining_demands: list[dict] = Field(default_factory=list)
    consumed_demands: list[dict] = Field(default_factory=list)
    available_surplus: list[dict] = Field(default_factory=list)
    preparations: list[dict] = Field(default_factory=list, exclude_if=lambda v: not v)
    at_home: list[dict] = Field(default_factory=list, exclude_if=lambda v: not v)


class PantryWrite(PrivateModel):
    revision: int = Field(ge=0)
    items: list[PantryItem] = Field(max_length=200)
    profile: TasteProfile | None = None


class VariationSettings(PrivateModel):
    """A member's choices for how much new plans vary (owner decision 2026-11-21)."""
    avoid_recent_plans: int = Field(default=2, ge=0, le=10)
    random_variation: bool = True


class VariationWrite(PrivateModel):
    revision: int = Field(ge=0)
    variation: VariationSettings


class ProfileWrite(PrivateModel):
    revision: int = Field(ge=0)
    profile: TasteProfile
    save_explicitly: Literal[True]


class FoodChoices(PrivateModel):
    """Mina matval: what the person eats, used by the plan, the map and recipe links."""
    diet: Literal["mixed", "meat", "pescetarian", "vegetarian", "vegan"] = "mixed"
    cooking: Literal["quick", "everyday", "more", "free"] = "free"
    exclusions: list[str] = Field(default_factory=list, max_length=30)
    allergies: list[str] = Field(default_factory=list, max_length=30)
    # Kept on the account since Alternativ D (owner request 2026-12-25). None: the page that
    # saves does not know them, and what was saved before stays.
    likes: list[str] | None = Field(default=None, max_length=30, exclude_if=lambda v: v is None)
    popularity: Literal["popular", "some", "all"] | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def clean(self):
        profile = TasteProfile(exclusions=self.exclusions, allergies=self.allergies, likes=self.likes or [])
        self.exclusions, self.allergies = profile.exclusions, profile.allergies
        if self.likes is not None:
            self.likes = profile.likes
        return self


class FoodChoicesWrite(PrivateModel):
    revision: int = Field(ge=0)
    choices: FoodChoices


class AddedRecipe(PrivateModel):
    recipe: Recipe
    meal_type: MealType = "dinner"
    store_pick: StorePick | None = None


class PersonalMutation(PrivateModel):
    revision: int = Field(ge=1)
    pantry_revision: int = Field(ge=0)
    action: Literal[
        "edit",
        "remove",
        "replace",
        "recalculate",
        "purchase",
        "prepare",
        "consume",
        "release",
        "product",
        "extras",
        "add_recipe",
        "add_recipes",
        "restore_revision",
    ]
    slot_id: str | None = Field(default=None, max_length=64)
    recipe_id: str | None = Field(default=None, max_length=200)
    recipe: Recipe | None = None
    extras: list[ExtraNeed] | None = Field(default=None, max_length=60)
    ingredient: str | None = Field(default=None, max_length=120)
    product_key: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    restore_revision: int | None = Field(default=None, ge=1)
    purchase_planning_mode: Literal["exact", "estimated"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    allow_nutrition_estimates: bool | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    measured_purchase_quantities: dict[str, float] = Field(default_factory=dict, max_length=200)
    preparation: IngredientPreparation | None = Field(default=None, exclude_if=lambda v: v is None)
    consume_fraction: float = Field(default=1, gt=0, le=1)
    operation_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9-]{8,64}$")
    # Owner decision 2026-11-15: preview the cheapest recipe for this slot
    # without the given like. Nothing is saved.
    preview_without_like: str | None = Field(default=None, min_length=1, max_length=40,
                                             exclude_if=lambda v: v is None)
    # Several places at once (the week without a like, step 6): place -> recipe ID.
    recipe_ids: dict[str, str] = Field(default_factory=dict, max_length=14, exclude_if=lambda v: not v)
    # With add_recipe: the campaign item the recipe was chosen for (slot_id is set by
    # the server) and which kind of meal it becomes.
    store_pick: StorePick | None = Field(default=None, exclude_if=lambda v: v is None)
    meal_type: MealType | None = Field(default=None, exclude_if=lambda v: v is None)
    # With add_recipes: several new meals, with the purchases worked out once (owner decision 2026-12-23).
    added: list[AddedRecipe] = Field(default_factory=list, max_length=21, exclude_if=lambda v: not v)
    # With recalculate: buy the same recipes in at most this many shops, or "all" chosen
    # shops (Alternativ C asks "Allt i en butik?" and can undo it).
    max_stores: int | Literal["all"] | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def partial_event_identity(self):
        import math
        if bool(self.added) != (self.action == "add_recipes"):
            raise ValueError("Välj minst ett recept att lägga till.")
        if self.meal_type is not None and self.action != "add_recipe":
            raise ValueError("En kampanjvara väljs tillsammans med ett nytt recept.")
        # A campaign item comes with a new recipe, or with the recipe that takes a meal's place.
        if self.store_pick is not None and self.action not in {"add_recipe", "edit"}:
            raise ValueError("En kampanjvara väljs tillsammans med ett nytt recept.")
        if self.max_stores is not None and (self.action != "recalculate" or (self.max_stores != "all" and not 1 <= self.max_stores <= 4)):
            raise ValueError("Antalet butiker ändras vid omräkning, högst fyra butiker eller alla valda.")
        if (self.action == "prepare") != (self.preparation is not None) or (self.action == "prepare" and not self.operation_id):
            raise ValueError("Beredning kräver uppmätta insatser/utfall och ett unikt åtgärds-ID.")
        if self.purchase_planning_mode is not None and self.action not in {"extras", "recalculate"}:
            raise ValueError("Inköpsläge kan bara ändras vid uttrycklig omräkning eller uppdatering av inköpslistan.")
        if self.recipe_ids and (self.action != "replace" or self.slot_id or self.recipe_id or self.preview_without_like):
            raise ValueError("Flera recept byts med en lista över måltider och recept.")
        if self.preview_without_like is not None and (self.action != "replace" or not self.slot_id or self.recipe_id):
            raise ValueError("Förhandsvisningen gäller bara byte av en måltid.")
        if self.allow_nutrition_estimates is not None and self.action not in {"extras", "recalculate"}:
            raise ValueError("Näringsläge kan bara ändras vid omräkning eller uppdatering av inköpslistan.")
        if any(not math.isfinite(q) or q <= 0 for q in self.measured_purchase_quantities.values()):
            raise ValueError('Uppmätta inköpsmängder måste vara positiva och ändliga.')
        if self.measured_purchase_quantities and self.action != 'purchase':
            raise ValueError('Uppmätt inköpsmängd gäller endast köpbekräftelse.')
        if self.consume_fraction != 1 and (self.action != "consume" or not self.operation_id):
            raise ValueError("Delvis förbrukning kräver ett unikt åtgärds-ID.")
        return self
