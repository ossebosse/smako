"""The daily morning check of store offers fetches the stores the plan names."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from grocery_data.app.services.campaign_refresh_policy import STOCKHOLM


def local(*args):
    return datetime(*args, tzinfo=STOCKHOLM).astimezone(UTC)


@pytest.mark.parametrize("name,collector", [
    ("lidl_municipal_job", "collect_lidl_municipality"), ("citygross_municipal_job", "collect_citygross_municipality"),
    ("willys_flyer_job", "collect_willys_flyers"), ("coop_offer_job", "collect_coop_physical_offers")])
async def test_the_morning_check_fetches_what_it_planned(name, collector, monkeypatch, tmp_path):
    """2026-12-22: the plan said due, but the job read the stored Monday/Thursday time and fetched nothing."""
    from importlib import import_module

    module = import_module("grocery_data.app.services." + name)
    asked = []

    async def collect(_inventory, chosen, *_args, **_kwargs):
        asked.append(set(chosen))
        raise RuntimeError("the fetch itself is not part of this test")

    row = {"store_id": "a", "selected": True, "due": False, "source_signature": "s", "concept": "Coop"}
    state = {"inventory": {"stores": []}, "selection": {"stores": [row], "due_store_ids": []}}
    store = SimpleNamespace(source_fields={"concept": "Coop"})
    monkeypatch.setattr(module, "configuration", lambda *_: (tmp_path, {
        "enabled": True, "xtra_enabled": True, "municipality_code": "1281", "city": "Lund"}))
    monkeypatch.setattr(module, "read", lambda *_: json.loads(json.dumps(state)))
    monkeypatch.setattr(module, "write", lambda *_: None)
    monkeypatch.setattr(module, "source_plan", lambda **_: {"due_store_ids": ["a", "gone"], "inventory_due": False})
    monkeypatch.setattr(module, "update_selection", lambda *_, **__: json.loads(json.dumps(state["selection"])))
    monkeypatch.setattr(module, "approved_municipal_stores" if name == "coop_offer_job" else "_approved",
                        lambda *_, **__: {"a": store})
    monkeypatch.setattr(import_module("grocery_data.scripts." + collector), "collect", collect)
    monkeypatch.setenv("MUNICIPAL_REFRESH_SCOPE", "1281")
    job = module.run_offer_job if name == "coop_offer_job" else module.run_source_job
    await job(now=local(2026, 12, 22, 5, 20))
    assert asked == [{"a"}]
