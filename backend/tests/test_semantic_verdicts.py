from app.services.product_semantics import SemanticConfidence, SemanticMatchResult
from app.services.semantic_verdicts import SemanticVerdicts


def _result(compatible: bool, *evidence: str) -> SemanticMatchResult:
    return SemanticMatchResult(
        compatible=compatible, confidence=SemanticConfidence.EXACT, evidence=list(evidence))


def test_each_ingredient_gets_back_its_own_judgements_and_equal_ones_are_kept_once():
    shared = SemanticVerdicts()
    milk, pasta = shared.for_ingredient(), shared.for_ingredient()
    foods = [("mjölk", n) for n in range(300)]
    for food in foods:
        assert milk.get(food) is None
        milk[food] = _result(food[1] % 7 == 0, "samma")
    assert pasta.get(foods[0]) is None and pasta.get(foods[-1]) is None
    pasta[foods[299]] = _result(True, "annan")
    assert pasta.get(foods[298]) is None  # another food's gap is not a judgement
    assert pasta.get(foods[299]) == _result(True, "annan")
    for food in foods:
        kept = milk.get(food)
        assert kept.compatible is (food[1] % 7 == 0)
        assert not kept.compatible or kept == _result(True, "samma")
    assert len(shared._results) == 4  # unknown, no, yes, yes for another reason
