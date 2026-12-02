"""Largest prepared price list the app loads.

Owner decision 2026-12-01: 500 MB, double the earlier 250 MB (Malmö's list
reached ~243 MB).  The app image carries its own grocery copy, whose default is
still 250 MB, so the app passes the limit explicitly.
"""

PRICE_LIST_MAX_BYTES = 500_000_000


def artifact_store(root):
    from grocery_data.app.services.prepared_universe_activation import (
        PreparedUniverseArtifactStore,
    )

    return PreparedUniverseArtifactStore(root, max_artifact_bytes=PRICE_LIST_MAX_BYTES)
