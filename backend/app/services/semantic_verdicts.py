"""Remember judgements of every product against many ingredients in little memory.

A price build judges each distinct food against about a hundred ingredients.
One dictionary per ingredient repeated every food's identity and nearly always
the same "no": about 1 GB for Stockholm (measured 2026-12-27). Here a food and
a judgement are each kept once; an ingredient holds only their numbers.
"""
from __future__ import annotations

from array import array

from app.services.product_semantics import SemanticMatchResult


class SemanticVerdicts:
    def __init__(self) -> None:
        self._foods: dict[tuple[object, ...], int] = {}
        self._results: list[SemanticMatchResult | None] = [None]  # 0: not judged
        self._numbers: dict[str, int] = {}

    def for_ingredient(self) -> IngredientVerdicts:
        return IngredientVerdicts(self)


class IngredientVerdicts:
    """The part of a dictionary that ``ProductMatcher.match`` uses."""

    def __init__(self, shared: SemanticVerdicts) -> None:
        self._shared = shared
        self._judged = array("I")

    def get(self, food: tuple[object, ...]) -> SemanticMatchResult | None:
        number = self._shared._foods.get(food)
        if number is None or number >= len(self._judged):
            return None
        return self._shared._results[self._judged[number]]

    def __setitem__(self, food: tuple[object, ...], result: SemanticMatchResult) -> None:
        shared = self._shared
        number = shared._foods.setdefault(food, len(shared._foods))
        same = shared._numbers.setdefault(result.model_dump_json(), len(shared._results))
        if same == len(shared._results):
            shared._results.append(result)
        if number >= len(self._judged):
            self._judged.extend(bytes(number + 1 - len(self._judged)))
        self._judged[number] = same
