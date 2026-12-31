"""Lidl's list of every shop in the country: read once a morning, used by every municipality."""
import asyncio
import copy
import json
from datetime import UTC, datetime, timedelta

import pytest

from grocery_data.app.connectors.lidl import municipality_inventory as shops
from grocery_data.app.domain import RawFetch
from grocery_data.app.services import lidl_municipal_job as job

NOW = datetime(2026, 12, 31, 7, tzinfo=UTC)
URLS = [f"https://www.lidl.se/s/sv-SE/butiker/stad/gata-{n}/" for n in range(3)]


def page(url, at, payload=b"{}", kind="store_detail"):
    return RawFetch(chain="lidl", kind=kind, method="GET", url=url, http_status=200, payload=payload,
                    connector_version="test", fetched_at=at).model_dump(mode="json")


def read_list(at):
    sitemap = "<urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>" + "".join(
        f"<url><loc>{url}</loc></url>" for url in URLS) + "</urlset>"
    return {"sitemap": page(shops.SITEMAP, at, sitemap.encode(), "national_store_sitemap"),
            "details": [{"url": url, "status": "success", "raw": page(url, at)} for url in URLS]}


def saved(root, registry, code="0114"):
    path = root / code / "attempts" / "20261231T065000-f3f75b1ed6e3" / "inventory" / "national" / "registry.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(registry), encoding="utf-8")
    return path


def test_the_next_municipality_uses_the_list_just_read(tmp_path):
    registry = read_list(NOW - timedelta(minutes=10))
    saved(tmp_path, registry)
    # As it was read, with the times it was read.
    assert shops.recent_registry(tmp_path, now=NOW) == registry


def changed(change):
    registry = copy.deepcopy(read_list(NOW - timedelta(minutes=10)))
    change(registry)
    return registry


@pytest.mark.parametrize("registry", [
    read_list(NOW - timedelta(hours=5)), read_list(NOW + timedelta(minutes=1)),
    changed(lambda r: r["details"][1].update(status="failed", reason="LidlHttpError")),
    changed(lambda r: r["details"][2].update(status="not_attempted")),
    changed(lambda r: r["details"].pop()), changed(lambda r: r.pop("sitemap")),
    changed(lambda r: r["sitemap"].update(http_status=500)),
], ids=["old", "from later", "a page failed", "stopped", "a shop missing", "no sitemap", "sitemap failed"])
def test_anything_else_is_read_anew(tmp_path, registry):
    saved(tmp_path, registry)
    assert shops.recent_registry(tmp_path, now=NOW) is None


def test_yesterdays_list_is_not_used_after_midnight(tmp_path):
    midnight = datetime(2026, 12, 30, 23, tzinfo=UTC)  # 00.00 in Sweden
    saved(tmp_path, read_list(midnight - timedelta(minutes=5)))
    assert shops.recent_registry(tmp_path, now=midnight + timedelta(minutes=5)) is None


def test_a_damaged_list_does_not_hide_a_whole_one(tmp_path):
    registry = read_list(NOW - timedelta(minutes=10))
    saved(tmp_path, registry)
    saved(tmp_path, {}, code="0115").write_text("half", encoding="utf-8")
    assert shops.recent_registry(tmp_path, now=NOW) == registry
    assert shops.recent_registry(tmp_path / "missing", now=NOW) is None


def test_the_job_passes_the_list_on(tmp_path, monkeypatch):
    registry, asked = read_list(NOW - timedelta(minutes=10)), []

    async def discover(area, output, *, registry=None):
        asked.append((area.municipality_code, registry))
        raise OSError("enough for this test")

    monkeypatch.setattr(shops, "discover", discover)
    env = {"LIDL_MUNICIPAL_ENABLED": "true", "LIDL_MUNICIPAL_ROOT": str(tmp_path), "LIDL_MUNICIPALITY_CODE": "0115"}
    assert job.configuration(env)[1]["enabled"]
    asyncio.run(job.run_source_job(environment=env, now=NOW))
    saved(tmp_path, registry)
    asyncio.run(job.run_source_job(environment=env, now=NOW + timedelta(minutes=16)))
    assert asked == [("0115", None), ("0115", registry)]
