"""Owner decision 2026-11-25: estimated weight is always allowed; it is no longer a choice."""

from types import SimpleNamespace

from app.api.plan import _production_consumer_request
from app.models import PlanRequest


def test_a_public_request_for_exact_amounts_is_planned_with_estimated_weight():
    settings = SimpleNamespace(app_env="development")
    assert _production_consumer_request(PlanRequest(purchase_planning_mode="exact"), settings).purchase_planning_mode == "estimated"
    assert _production_consumer_request(PlanRequest(), settings).purchase_planning_mode == "estimated"
