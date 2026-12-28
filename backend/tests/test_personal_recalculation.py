"""A recalculation can allow estimated nutrition, and never rewrites the saved plan."""

from types import SimpleNamespace

import pytest
from app.models.personal import PersonalMutation
from pydantic import ValidationError


def test_estimate_change_only_applies_to_explicit_recalculation():
    for action in ("recalculate", "extras"):
        value = PersonalMutation(revision=1, pantry_revision=0, action=action,
                                 allow_nutrition_estimates=True)
        assert value.allow_nutrition_estimates is True
    for action in ("purchase", "consume", "release", "restore_revision"):
        with pytest.raises(ValidationError):
            PersonalMutation(revision=1, pantry_revision=0, action=action,
                             allow_nutrition_estimates=True)
    assert "allow_nutrition_estimates" not in PersonalMutation(
        revision=1, pantry_revision=0, action="purchase").model_dump()


@pytest.mark.asyncio
@pytest.mark.usefixtures("verified_smako_member")
async def test_recalculation_passes_estimates_without_rewriting_saved_history(tmp_path, monkeypatch):
    from app.api import personal as api
    from app.config import Settings

    from backend.tests.test_personal_booked_revisions import OWNER, setup_plan

    prepared, plans, private, saved, stock = setup_plan(tmp_path)
    original = saved.model_dump_json()
    monkeypatch.setattr(api, "context", lambda *_: (Settings(), plans, OWNER))
    monkeypatch.setattr(api, "GLOBAL_PREPARED_PRICE_UNIVERSES",
                        SimpleNamespace(get_for_request=lambda *_: prepared))
    captured = []

    class CapturedRequest(Exception):
        pass

    async def capture(plan_request, *_args, **_kwargs):
        captured.append(plan_request)
        raise CapturedRequest

    monkeypatch.setattr(api, "_run_personal_work", capture)
    with pytest.raises(CapturedRequest):
        await api._change_plan(saved.plan_id, PersonalMutation(
            revision=saved.revision, pantry_revision=stock["revision"], action="recalculate",
            purchase_planning_mode="estimated", allow_nutrition_estimates=True), None, None)
    assert captured[0].personal.allow_nutrition_estimates is True
    assert captured[0].purchase_planning_mode == "estimated"
    assert plans.get_owned(saved.plan_id, owner_actor_hash=OWNER).model_dump_json() == original
    assert private.read(OWNER) == stock
