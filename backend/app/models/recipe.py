from __future__ import annotations

from typing import Annotated, Literal

from app.models.compact import CompactFrozenModel as BaseModel
from pydantic import ConfigDict, Field, StringConstraints, model_validator

RecipeUnit = Literal["g", "kg", "ml", "l", "dl", "cl", "st"]


class RecipeComponentAmount(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    ingredient_key: str
    quantity: float = Field(gt=0, le=100000)
    unit: Literal["g", "ml", "st"]
    note: str = ""
    name: str


class RecipeContentSource(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    pack_id: str
    proposal_id: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    priority: Literal[1, 2]
    timing_basis: Literal["authored_estimate_coarse_dependencies"]
    active_minutes: int = Field(ge=1, le=180)
    method_note: str
    scaling_note: str
    safety_sources: tuple[str, ...]
    storage_note: str


class RecipeComponent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    id: str
    name: str
    amounts: tuple[RecipeComponentAmount, ...] | None = Field(default=None, exclude_if=lambda v: v is None)


class RecipeStep(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    id: str
    text: str = Field(min_length=1, max_length=2000)
    ingredient_keys: tuple[str, ...]
    depends_on: tuple[str, ...] = ()
    duration_minutes: int = Field(ge=1, le=1440)
    parallel_group: str | None = None
    # Exact authored tokens, explicitly reviewed by the importer. Never scale
    # temperatures, durations or dimensions by searching arbitrary numbers.
    scalable_amounts: tuple[tuple[str, float], ...] | None = Field(default=None, exclude_if=lambda v: v is None)


class RecipeProvenance(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    authoring: Literal["model_assisted_original"] = "model_assisted_original"
    content_review: Literal["reviewed"] = "reviewed"
    machine_validation: Literal["passed"] = "passed"
    cooking_test: Literal["not_cooked"] = "not_cooked"
    reviewed_at: str
    notes: str


class RecipeUnmeasuredProcess(BaseModel):
    """Reviewed removal, not a measured retention coefficient or food yield."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    step_id: str
    ingredient_keys: tuple[str, ...] = Field(min_length=1)
    operation: Literal["drain_after_cooking", "remove_after_infusion", "deep_fry_and_drain", "strain_whey", "peel_after_cooking", "remove_bones_after_cooking", "trim_before_cooking", "drain_before_cooking"]
    description: str = Field(min_length=10, max_length=500)


class RecipeBatchScaling(BaseModel):
    """Reviewed timing basis, independent of the wording of cooking steps."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    step_id: str
    duration_minutes: int = Field(ge=1, le=1440)


class RecipeDesign(BaseModel):
    """Immutable authored identity, cooking structure and review provenance.

    A model-valid object is not itself an approved cooking method. The library
    service verifies the entire recipe against its versioned content registry.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
    base_id: str = Field(pattern=r"^smako-[a-z]+-[a-z0-9-]+$")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    variant_id: str = Field(pattern=r"^[a-z0-9-]+$")
    cuisines: tuple[Literal["greek", "italian", "mexican", "indian", "thai", "swedish"], ...]
    family: str
    primary_ingredient: str
    method: str
    side: str
    flavor_profile: tuple[str, ...]
    components: tuple[RecipeComponent, ...]
    steps: tuple[RecipeStep, ...]
    # This is elapsed time, including soaking, proving, draining and chilling.
    # Twelve-portion sequential batches can exceed the 180-minute user filter.
    # Retain the declared time; selection must compare the actual scaled value.
    estimated_minutes: int = Field(ge=1, le=2880)
    equipment: tuple[str, ...]
    vegetarian: bool
    fish: bool = False
    ingredient_count: int = Field(ge=1, le=40)
    provenance: RecipeProvenance
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_source: RecipeContentSource | None = Field(default=None, exclude_if=lambda v: v is None)
    meal_types: tuple[Literal["dinner", "breakfast", "snack"], ...] = Field(
        default=("dinner",), exclude_if=lambda v: v == ("dinner",))
    dinner_level: Literal["simple", "crafted"] = Field(
        default="crafted", exclude_if=lambda v: v == "crafted")
    active_minutes: int | None = Field(default=None, ge=1, le=2880,
                                      exclude_if=lambda v: v is None)
    # Aggregate waiting may include 24 h thawing plus passive cooking. Keep the
    # existing 48 h total ceiling; a single step is still capped at 24 h.
    waiting_minutes: int = Field(default=0, ge=0, le=2880, exclude_if=lambda v: v == 0)
    total_minutes: int | None = Field(default=None, ge=1, le=2880,
                                     exclude_if=lambda v: v is None)
    unmeasured_processes: tuple[RecipeUnmeasuredProcess, ...] | None = Field(
        default=None, min_length=1, exclude_if=lambda v: v is None)
    servings_multiple: int | None = Field(default=None, ge=1, le=12, exclude_if=lambda v: v is None)
    batch_scaling: RecipeBatchScaling | None = Field(default=None, exclude_if=lambda v: v is None)
    # Owner decision 2026-11-24 (scalable_recipes.py): a scaled sibling names the
    # reviewed variant it was scaled from and how many grid steps away it is.
    # Only ranges reviewed for scaling count; older flexible families use ranges otherwise.
    scaling: Literal["reviewed_ranges"] | None = Field(default=None, exclude_if=lambda v: v is None)
    scaled_from: str | None = Field(default=None, pattern=r"^[a-z0-9-]+$", exclude_if=lambda v: v is None)
    scale_steps: int | None = Field(default=None, ge=1, le=1000, exclude_if=lambda v: v is None)


class RecipePreparation(BaseModel):
    """Versioned recipe design, never an assertion of measured cooking yield."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    version: Literal["smako-edible-input-v1", "smako-authored-input-v2", "smako-authored-losses-v3"]
    origin: Literal["smako_recipe_design", "explicit_adaptation"]
    parent_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    family: str
    input_forms: dict[str, str]



class RecipeIngredient(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)

    name: str = Field(min_length=1, max_length=120)
    quantity: float = Field(gt=0, le=100000)
    unit: RecipeUnit
    canonical_name: str | None = None
    form: Literal["dry", "raw_edible", "as_sold", "cooked_drained", "preserved_drained"] | None = Field(default=None, exclude_if=lambda v: v is None)
    component: str | None = Field(default=None, exclude_if=lambda v: v is None)
    required: bool | None = Field(default=None, exclude_if=lambda v: v is None)
    role: Literal["primary", "side", "vegetable", "sauce", "flavour", "cooking"] | None = Field(default=None, exclude_if=lambda v: v is None)
    quantity_min: float | None = Field(default=None, gt=0, exclude_if=lambda v: v is None)
    quantity_max: float | None = Field(default=None, gt=0, exclude_if=lambda v: v is None)
    quantity_step: float | None = Field(default=None, gt=0, exclude_if=lambda v: v is None)
    product_requirements: tuple[str, ...] | None = Field(default=None, exclude_if=lambda v: v is None)
    # Owner decision 2026-11-25: a seasoning, marinade or cooking fat that goes with a
    # scalable main ingredient ("canonical|form") scales with it (scalable_recipes.py).
    scales_with: str | None = Field(default=None, min_length=3, max_length=160, exclude_if=lambda v: v is None)
    # Owner decision 2026-12-05: in a person's own recipe, the products the person
    # picked for this ingredient (one, or several as either/or). The chosen identity
    # is the match evidence; allergy, diet and the other checks still read the
    # products' own facts. Never set in Smako's shared library.
    product_keys: tuple[Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")], ...] | None = Field(
        default=None, min_length=1, max_length=8, exclude_if=lambda v: v is None)
    product_label: str | None = Field(default=None, max_length=200, exclude_if=lambda v: v is None)


# Recipe sites a person may link a recipe from (docs/recipes/LINK-IMPORT.md).
# Smako reads only the ingredient list and portions; the cooking method stays
# on the site and the plan links to it. Exact hosts, with or without "www.".
LINKED_RECIPE_SITES: dict[str, str] = {
    "ica.se": "ICA",
    "arla.se": "Arla",
    "koket.se": "Köket",
    "coop.se": "Coop",
    "tasteline.com": "Tasteline",
    "recepten.se": "Recepten.se",
    "zeta.nu": "Zeta",
    "mathem.se": "Mathem",
    "felix.se": "Felix",
    "abba.se": "Abba",
}


def linked_recipe_site(host: str | None) -> str | None:
    """The site name for an allowed recipe host, otherwise None."""

    if not isinstance(host, str):
        return None
    host = host.casefold().rstrip(".")
    return LINKED_RECIPE_SITES.get(host.removeprefix("www."))


class RecipeSource(BaseModel):
    """Where a person's linked recipe comes from; the method is read there."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    url: str = Field(min_length=12, max_length=2000, pattern=r"^https://[^\s<>\"']+$")
    site: str = Field(min_length=1, max_length=60)
    retrieved_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    # The page's own stated time (schema.org totalTime), shown on the plan card.
    # Owner decision 2026-12-05: a person's own recipe is not checked against
    # the plan's time choices.
    total_minutes: int | None = Field(default=None, ge=1, le=1440, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def validate_site(self) -> RecipeSource:
        from urllib.parse import urlsplit

        site = linked_recipe_site(urlsplit(self.url).hostname)
        if site is None or site != self.site:
            raise ValueError("Länken går inte till en receptsida som Smako kan läsa.")
        return self


class UnpricedIngredient(BaseModel):
    """A line of a linked recipe that Smako cannot buy: no amount, or no known food.

    Owner decision 2026-12-06: the recipe is added anyway; the line is on the shopping
    list with an unknown price, as the recipe wrote it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    text: str = Field(default="", max_length=300)


class Recipe(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)

    name: str = Field(min_length=1, max_length=150)
    servings: int = Field(gt=0, le=12)
    ingredients: list[RecipeIngredient] = Field(min_length=1, max_length=40)
    instructions: list[str] = Field(min_length=1, max_length=40)
    preparation: RecipePreparation | None = Field(default=None, exclude_if=lambda v: v is None)
    design: RecipeDesign | None = Field(default=None, exclude_if=lambda v: v is None)
    # A person's own recipe read from a link: the cooking method is on the site.
    source: RecipeSource | None = Field(default=None, exclude_if=lambda v: v is None)
    # Lines of a linked recipe Smako cannot buy (UnpricedIngredient).
    unpriced: tuple[UnpricedIngredient, ...] | None = Field(default=None, max_length=40,
                                                             exclude_if=lambda v: not v)

    @model_validator(mode="after")
    def validate_instructions(self) -> Recipe:
        if self.unpriced and self.source is None:
            raise ValueError("Bara ett recept från en länk kan ha ingredienser med okänt pris.")
        if any(not instruction.strip() for instruction in self.instructions):
            raise ValueError("instructions may not contain empty steps")
        if any(len(instruction) > 2000 for instruction in self.instructions):
            raise ValueError("Tillagningssteget är för långt.")
        return self


class RecipeCollection(BaseModel):
    """Top-level schema suitable for OpenAI structured output."""

    recipes: list[Recipe] = Field(min_length=1)
