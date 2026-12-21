"""Owner decision 2026-12-21: base prices only the night to Monday."""

from datetime import UTC, datetime

import pytest

from grocery_data.app.services.campaign_refresh_policy import (
    STOCKHOLM,
    base_collection_weekdays,
    base_fetch_due,
    campaign_schedule,
)

MON = {"PRICE_COLLECTION_CADENCE": "mon_thu", "PRICE_BASE_COLLECTION_DAYS": "Mon"}
MON_THU = {"PRICE_COLLECTION_CADENCE": "mon_thu", "PRICE_BASE_COLLECTION_DAYS": "Mon,Thu"}


def local(*args):
    return datetime(*args, tzinfo=STOCKHOLM).astimezone(UTC)


def test_monday_only_skips_thursday_night():
    monday = local(2026, 12, 21, 4, 0)  # collected during Monday's window
    thursday = local(2026, 12, 24, 3, 30)
    assert base_fetch_due(monday, now=thursday, environment=MON) == local(2026, 12, 28, 3, 17)
    assert base_fetch_due(monday, now=thursday, environment=MON_THU) == thursday


def test_monday_window_still_collects_and_retries_within_three_hours():
    sunday = local(2026, 12, 14, 4, 0)
    now = local(2026, 12, 21, 5, 0)
    assert base_fetch_due(sunday, now=now, environment=MON) == now
    late = local(2026, 12, 21, 7, 0)
    assert base_fetch_due(sunday, now=late, environment=MON) == local(2026, 12, 28, 3, 17)


def test_default_keeps_both_nights_and_values_are_checked():
    assert base_collection_weekdays({}) == frozenset({0, 3})
    assert base_collection_weekdays({"PRICE_BASE_COLLECTION_DAYS": "mon"}) == frozenset({0})
    for bad in ["Thu", "", "Mon,Fri", "daily"]:
        with pytest.raises(ValueError):
            base_collection_weekdays({"PRICE_BASE_COLLECTION_DAYS": bad})


def test_campaigns_keep_thursday(monkeypatch):
    monkeypatch.setenv("PRICE_COLLECTION_CADENCE", "mon_thu")
    monkeypatch.setenv("PRICE_BASE_COLLECTION_DAYS", "Mon")
    now = local(2026, 12, 21, 12, 0)
    windows = [{"valid_from": "2026-12-21", "valid_to": "2026-12-27"}]
    schedule = campaign_schedule(windows, now=now)
    assert schedule["next_fetch_at"] == local(2026, 12, 24, 3, 17).isoformat()
