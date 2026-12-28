"""Error contracts only. These injected failures are not public acceptance tests."""
from types import SimpleNamespace

import pytest
from app.api import plan as api
from app.config import Settings
from app.main import app
from app.services.personal_policy import PolicyConflict
from fastapi.testclient import TestClient


@pytest.mark.parametrize('route', ['/api/plan', '/api/plans'])
def test_internal_value_error_is_not_a_form_error(monkeypatch, route):
    monkeypatch.setattr(api, 'get_settings', lambda: Settings(price_provider='mock'))

    async def fail(*args):
        raise ValueError('private configuration detail')

    monkeypatch.setattr(api, '_run_admitted_plan', fail)
    response = TestClient(app).post(route, json={'recipes': 3, 'servings': 2, 'max_stores': 3})
    assert response.status_code == 500
    assert response.headers['x-error-code'] == 'planner_internal_error'
    assert response.headers['x-request-id']
    assert 'private configuration' not in response.text


def test_policy_data_block_keeps_its_distinct_code(monkeypatch):
    monkeypatch.setattr(api, 'get_settings', lambda: Settings(price_provider='mock'))

    async def fail(*args):
        raise PolicyConflict('Källunderlag saknas', code='DATA_BLOCKED')

    monkeypatch.setattr(api, '_run_admitted_plan', fail)
    response = TestClient(app).post('/api/plans', json={'recipes': 3, 'servings': 2, 'max_stores': 3})
    assert response.status_code == 422
    assert response.json()['code'] == 'DATA_BLOCKED'


def test_consumer_store_limit_points_to_the_actual_form_field():
    from app.models import PlanRequest
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as caught:
        api._consumer_request(PlanRequest(max_stores=4))
    assert caught.value.status_code == 422
    assert caught.value.detail[0]['loc'] == ['body', 'max_stores']


@pytest.mark.parametrize('route', ['/api/plan', '/api/plans'])
@pytest.mark.parametrize('state,expected_status,code', [
    ('unsupported_postal', 422, 'form_validation_error'),
    ('absent', 503, 'price_universe_unavailable'),
    ('stale', 503, 'price_universe_unusable'),
    ('missing_required', 503, 'price_universe_unusable'),
])
def test_offline_preflight_distinguishes_area_from_data_failure(
    monkeypatch, route, state, expected_status, code,
):
    settings = Settings(price_provider='auto', price_universe_required=True,
                        price_universe_required_context_ids=('required',))
    prepared = SimpleNamespace(
        universe=SimpleNamespace(key=SimpleNamespace(postal_codes=('22350',))),
        status=lambda **_: SimpleNamespace(status='stale' if state == 'stale' else 'fresh'),
        _context_partition=lambda **_: (set() if state == 'missing_required' else {'required'}, (), {}),
    )
    monkeypatch.setattr(api, 'get_settings', lambda: settings)
    monkeypatch.setattr(api, 'GLOBAL_PREPARED_PRICE_UNIVERSES', SimpleNamespace(
        get_for_request=lambda *_: None if state in {'absent', 'unsupported_postal'} else prepared,
        get_active=lambda *_: None if state == 'absent' else prepared,
    ))

    async def must_not_run(*_):
        pytest.fail('Preflight rejection must not start planning or live collection')

    monkeypatch.setattr(api, '_run_admitted_plan', must_not_run)
    response = TestClient(app).post(route, json={
        'postal_code': '22222' if state == 'unsupported_postal' else '22350',
        'recipes': 3, 'servings': 2, 'max_stores': 3,
    })
    assert response.status_code == expected_status
    assert response.headers['x-error-code'] == code
    assert response.headers['x-request-id']
    if state == 'unsupported_postal':
        assert response.json()['detail'][0]['loc'] == ['body', 'postal_code']
        assert '22350' in response.json()['detail'][0]['msg']


@pytest.mark.asyncio
async def test_optional_unlimited_comparison_cannot_enumerate_33_context_power_set():
    from app.models.basket import OptimizedBasket
    from app.services.meal_plan_optimizer import MealPlanService

    service = MealPlanService(Settings(price_provider='mock'))
    calls = []

    def optimize(*args, max_stores):
        calls.append(max_stores)
        assert max_stores is not None, 'Would allocate 2**33-1 optional store combinations'
        return OptimizedBasket(total=0, stores=[], max_stores=max_stores)

    service.basket_optimizer.optimize = optimize
    plan = SimpleNamespace(ingredients=[], candidates_by_name={})
    scenarios = await service._build_scenarios(plan, [object()] * 33)
    assert calls == [1, 2, 3]
    assert scenarios[-1].basket is None
    assert scenarios[-1].error
