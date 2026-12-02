from datetime import timedelta

from grocery_data.app.services.freshness import (
    FreshnessPolicy,
    price_max_age,
    price_max_age_hours,
    price_warning_age_hours,
)


def test_default_stays_48_hours(monkeypatch):
    monkeypatch.delenv("MAX_PRICE_AGE_HOURS", raising=False)
    monkeypatch.delenv("PRICE_AGE_WARNING_HOURS", raising=False)
    assert price_max_age() == timedelta(hours=48)
    assert FreshnessPolicy().stale_age_hours == 48 and FreshnessPolicy().warning_age_hours == 36


def test_one_setting_raises_the_limit_for_every_chain(monkeypatch):
    monkeypatch.setenv("MAX_PRICE_AGE_HOURS", "336")
    monkeypatch.setenv("PRICE_AGE_WARNING_HOURS", "240")
    assert price_max_age() == timedelta(days=14)
    assert FreshnessPolicy().stale_age_hours == 336 and FreshnessPolicy().warning_age_hours == 240


def test_bad_values_fall_back_safely(monkeypatch):
    monkeypatch.setenv("MAX_PRICE_AGE_HOURS", "nonsense")
    assert price_max_age_hours() == 48
    monkeypatch.setenv("MAX_PRICE_AGE_HOURS", "336")
    monkeypatch.setenv("PRICE_AGE_WARNING_HOURS", "400")
    assert price_warning_age_hours() == 252


def test_no_practical_limit_keeps_only_the_warning(monkeypatch):
    # Owner decision 2026-12-01: no hard price-age limit, only the warning.
    # Production sets MAX_PRICE_AGE_HOURS=87600 (10 years).
    from app.services.production_primat_refresh import _catalog_row_age_hours

    from grocery_data.app.config import GroceryDataSettings

    monkeypatch.setenv("MAX_PRICE_AGE_HOURS", "87600")
    monkeypatch.setenv("PRICE_AGE_WARNING_HOURS", "240")
    assert price_max_age() == timedelta(days=3650)
    assert FreshnessPolicy().stale_age_hours == 87600 and FreshnessPolicy().warning_age_hours == 240
    assert GroceryDataSettings.from_env().max_price_age_hours == 87600
    assert _catalog_row_age_hours(price_max_age_hours()) > 24 * 3000


def test_price_list_size_limit_is_500_mb():
    # Owner decision 2026-12-01: Malmö's list reached ~243 MB of 250 MB.
    from grocery_data.app.services.prepared_universe_activation import (
        PreparedUniverseArtifactStore,
    )

    assert PreparedUniverseArtifactStore.__init__.__kwdefaults__["max_artifact_bytes"] == 500_000_000


def test_the_app_loads_price_lists_up_to_500_mb(tmp_path):
    from app.services.price_list_limits import PRICE_LIST_MAX_BYTES, artifact_store

    assert artifact_store(tmp_path).max_artifact_bytes == PRICE_LIST_MAX_BYTES == 500_000_000
