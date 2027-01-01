"""Persistent due-time policy used by the existing refresh runner.

No network, collection or activation here. Campaigns retain their original
source dates. Explicit mon_thu deployments collect twice weekly; legacy
deployments retain their 35 h timer. Both still warn at 36/48 h.
Qualified base prices remain usable until replaced.

Owner decision 2026-12-21: with PRICE_BASE_COLLECTION_DAYS=Mon the full
catalogues (base prices) are collected only the night to Monday; campaign
sources keep both nights and store offers their daily morning check.
"""
import os
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

STOCKHOLM = ZoneInfo('Europe/Stockholm')


def twice_weekly(environment=None) -> bool:
    env = os.environ if environment is None else environment
    value = env.get('PRICE_COLLECTION_CADENCE', 'legacy').strip()
    if value not in {'legacy', 'mon_thu'}:
        raise ValueError('PRICE_COLLECTION_CADENCE must be legacy or mon_thu')
    return value == 'mon_thu'


COLLECTION_WEEKDAYS = frozenset({0, 3})
# Owner decision 2026-12-22: a shop whose collection failed is tried again as
# soon as possible, at any time of day: after 15, 30, 60, 120 and 240 minutes.
# After that it is tried once a night, so a shop that always fails does not
# rebuild the price list all day.
QUICK_RETRIES = 5


def failure_retry_at(now: datetime, failures: int, *, blocked: bool = False) -> datetime:
    """When a failed collection is tried again; never quickly when the source refused us."""
    if failures <= QUICK_RETRIES and not blocked:
        return now + timedelta(minutes=15 * 2 ** (max(1, failures) - 1))
    local = now.astimezone(STOCKHOLM)
    nights = [datetime.combine(local.date() + timedelta(days=n), time(3, 17), STOCKHOLM).astimezone(UTC)
              for n in (0, 1)]
    return next(night for night in nights if night > now)
_DAY_NAMES = {'mon': 0, 'thu': 3}


def base_collection_weekdays(environment=None) -> frozenset[int]:
    """Nights on which full catalogues (base prices) are collected: Mon,Thu or Mon."""
    env = os.environ if environment is None else environment
    raw = env.get('PRICE_BASE_COLLECTION_DAYS', 'Mon,Thu')
    names = [part.strip().casefold() for part in raw.split(',') if part.strip()]
    days = frozenset(_DAY_NAMES.get(name, -1) for name in names)
    if not days or -1 in days or 0 not in days:
        raise ValueError('PRICE_BASE_COLLECTION_DAYS must be Mon or Mon,Thu')
    return days


def collection_slots(now: datetime, weekdays: frozenset[int] = COLLECTION_WEEKDAYS,
                     ) -> tuple[datetime, datetime]:
    """Previous and next collection night 03:17 (Mon/Thu), in Swedish civil time."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('aware clock required')
    local = now.astimezone(STOCKHOLM)
    slots = [datetime.combine(local.date() + timedelta(days=offset), time(3, 17), STOCKHOLM)
             .astimezone(UTC) for offset in range(-8, 9)
             if (local.date() + timedelta(days=offset)).weekday() in weekdays]
    return max(s for s in slots if s <= now), min(s for s in slots if s > now)


def scheduled_fetch_due(observed_at: datetime | None, *, now: datetime,
                        weekdays: frozenset[int] = COLLECTION_WEEKDAYS) -> datetime:
    """Collection nights; bounded retries share their three-hour window.

    Local expiry/publication work may still run between these windows. Missing
    sources never authorize an extra daytime collection or a renewed timestamp.
    """
    previous, following = collection_slots(now, weekdays)
    if (observed_at is None or observed_at < previous) and now < previous + _window():
        return now
    return following


DAILY_OFFER_TIME = time(5, 17)


def _window() -> timedelta:
    """How long after its time a collection may still begin. The collection queue works through
    many municipalities with one worker per chain, and sets a whole day (collection_queue.py)."""
    hours = int(os.getenv('COLLECTION_WINDOW_HOURS', '3'))
    if not 3 <= hours <= 24:
        raise ValueError('COLLECTION_WINDOW_HOURS must be between 3 and 24')
    return timedelta(hours=hours)


def daily_offer_slots(now: datetime) -> tuple[datetime, datetime]:
    """Previous and next daily 05:17 Swedish time for store-bound one-day offers."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('aware clock required')
    local = now.astimezone(STOCKHOLM)
    slots = [datetime.combine(local.date() + timedelta(days=offset), DAILY_OFFER_TIME, STOCKHOLM)
             .astimezone(UTC) for offset in (-1, 0, 1)]
    return max(s for s in slots if s <= now), min(s for s in slots if s > now)


def daily_offer_times(rows, *, now):
    """Hemkop club days last one day: offers-only rows refresh every morning.

    Same bounded three-hour retry window as the twice-weekly collection; base
    catalogs and store inventories keep their own schedule. A failed row is
    tried again after its backoff also outside the window (owner decision
    2026-12-22), up to QUICK_RETRIES times.
    """
    previous, following = daily_offer_slots(now)
    for row in rows:
        stamp = row.get('last_success_at') or row.get('last_success')
        if not stamp and not row.get('failed_attempts'):
            stamp = row.get('last_attempt_at') or row.get('last_attempt')
        observed = datetime.fromisoformat(stamp) if stamp else None
        due = now if (observed is None or observed < previous) and now < previous + _window() else following
        if row.get('failed_attempts') and row.get('next_fetch_at'):
            retry = datetime.fromisoformat(row['next_fetch_at'])
            if row['failed_attempts'] <= QUICK_RETRIES and retry < following:
                due = max(now, retry)
            elif previous <= retry < previous + _window():
                due = max(due, retry)
        row['next_fetch_at'] = due.isoformat()
        row['reason'] = 'daily_offer_collection'


def scheduled_source_times(rows, *, state, now, environment=None):
    """Project persisted offer timers into the explicitly selected cadence.

    Under mon_thu, store offers of every chain are checked each morning
    (one-day club and price-party offers); store inventory keeps the
    twice-weekly collection night.
    """
    if not twice_weekly(environment):
        return None
    daily_offer_times(rows, now=now)
    checked = (state.get('inventory_status') or {}).get('checked_at') or state.get('inventory_checked_at')
    return scheduled_fetch_due(datetime.fromisoformat(checked) if checked else None, now=now)


NEW_WEEK_SHOWN = time(6)


def read_again_for_the_new_week(observed_at: datetime, ends: list[str]) -> datetime | None:
    """When a whole range that was read too early in the night is read again, else None.

    Hemköp changes its campaigns some time in the night to Monday. On 2026-12-28 Lund's two shops
    were read 03:17-03:43 and got last week's 339 campaigns, all over the day before; Malmö's were
    read from 04:11 and got the new ones. Lund then had no ordinary campaigns all week.

    ``ends`` is the last day of every campaign that has one. A range read after six in the morning
    is never read again for this: then what the shop shows is what there is.
    """
    read = observed_at.astimezone(STOCKHOLM)
    over = sum(date.fromisoformat(end[:10]) < read.date() for end in ends)
    if over * 10 <= len(ends) or read.time() >= NEW_WEEK_SHOWN:
        return None
    return observed_at + timedelta(hours=1)


def campaign_schedule(windows: list[dict], *, now: datetime, failed_attempts: int = 0) -> dict:
    if now.tzinfo is None:
        raise ValueError('aware clock required')
    boundaries = set()
    expired_boundaries = set()
    for window in windows:
        for key, days in [('valid_from', 0), ('valid_to', 1)]:
            if window.get(key):
                boundary = datetime.combine(date.fromisoformat(window[key]) + timedelta(days=days),
                                            time.min, STOCKHOLM).astimezone(UTC)
                if boundary > now:
                    boundaries.add(boundary)
                elif key == 'valid_to':
                    expired_boundaries.add(boundary)
    transition = min(boundaries) if boundaries else None
    if failed_attempts:
        due = now + timedelta(minutes=min(360, 15 * 2 ** min(failed_attempts - 1, 5)))
        reason = 'bounded_failure_retry'
    elif not windows or any(not w.get('valid_to') for w in windows):
        due, reason = now + timedelta(hours=12), 'empty_or_unbounded_fallback'
    elif transition is not None:
        lead = transition - timedelta(hours=1)
        due = lead if lead > now else transition + timedelta(minutes=15)
        due = min(due, now + timedelta(hours=72))
        reason = 'campaign_boundary_or_72h_source_check'
    else:
        due, reason = now + timedelta(hours=12), 'expired_source_fallback'
    # Retailers may still serve last week's rows just after local midnight.
    # A surviving long-running offer must not hide that rollover behind the
    # next future boundary (or the 72-hour cap). Recheck hourly during the
    # first day; stale historical rows then use the existing 12-hour fallback.
    # Failed requests retain their separate bounded backoff.
    if expired_boundaries and not failed_attempts:
        recent = now - max(expired_boundaries) < timedelta(hours=24)
        retry = now + timedelta(hours=1 if recent else 12)
        if retry < due:
            due = retry
            reason = 'campaign_rollover_retry' if recent else 'expired_source_fallback'
    if twice_weekly():
        _, following = collection_slots(now)
        due = min(due, following) if 0 < failed_attempts <= QUICK_RETRIES else following
        reason = 'bounded_failure_retry' if failed_attempts else 'mon_thu_collection'
    return {'next_fetch_at': due.isoformat(), 'reason': reason,
            'next_transition_at': transition.isoformat() if transition else None}


def base_fetch_due(observed_at: datetime | None, *, now: datetime,
                   campaign_at: datetime | None = None, environment=None,
                   catch_up: bool = False) -> datetime:
    """``catch_up``: a source that missed its last collection night is due at once.

    The caller keeps the backoff after a failure (failure_retry_at).
    """
    if twice_weekly(environment):
        if catch_up:
            previous, _ = collection_slots(now, base_collection_weekdays(environment))
            if observed_at is None or observed_at < previous:
                return now
        return scheduled_fetch_due(observed_at, now=now,
                                   weekdays=base_collection_weekdays(environment))
    if observed_at is None:
        return now
    due = observed_at + timedelta(hours=35)
    # Coalesce with campaign work only once base data is at least 24 h old;
    # several stores never multiply requests to the same base source.
    if campaign_at and campaign_at >= observed_at + timedelta(hours=24):
        due = min(due, campaign_at)
    return max(now, due)
