"""Explicit persisted build/relay scope; never changes saved user selections."""
import json
import os
from pathlib import Path

from grocery_data.app.domain.municipality import municipality_name


def relay_municipality(workspace, requested=None):
    from grocery_data.app.services.durable_files import atomic_write_bytes

    path = Path(workspace) / "source-scope.json"
    if path.exists():
        data = json.loads(path.read_bytes())
        if set(data) != {"schema", "municipality_code"} or data["schema"] != "willys-municipal-relay-v1":
            raise ValueError("invalid persistent relay scope")
        code = data["municipality_code"]
        municipality_name(code)
        if requested is not None and requested != code:
            raise ValueError("use separate relay workspace per municipality")
        return code
    if requested is not None:
        municipality_name(requested)
        atomic_write_bytes(path, json.dumps({"schema": "willys-municipal-relay-v1", "municipality_code": requested}).encode())
    return requested


def matches_relay_scope(manifest, code):
    area = manifest.source_scope.geographic_area
    return (area.mode == "municipality" and area.municipality_code == code) if code else area.mode == "locality"


def load_build_scopes():
    from grocery_data.app.services.municipal_rollout import refresh_scopes

    registered = {s["postal_code"]: s["municipality_code"] for s in refresh_scopes()
                  if "willys" in s["sources"]}
    path = os.getenv("WILLYS_MUNICIPAL_CONFIG", "").strip()
    if not path:
        return registered
    data = json.loads(Path(path).read_bytes())
    if set(data) != {"schema", "build_scopes"} or data["schema"] != "willys-municipal-build-v1":
        raise ValueError("unsupported Willys municipal configuration")
    scopes = data["build_scopes"]
    if not isinstance(scopes, dict) or not scopes:
        raise ValueError("municipal build scopes missing")
    for postal, code in scopes.items():
        if not isinstance(postal, str) or len(postal) != 5 or not postal.isdigit():
            raise ValueError("invalid build postal scope")
        municipality_name(code)
    for postal, code in registered.items():
        if postal in scopes and scopes[postal] != code:
            raise ValueError("Willys legacy configuration conflicts with municipal registry")
        scopes[postal] = code
    return scopes


def require_import_scope(manifest):
    area = manifest.source_scope.geographic_area
    if area.mode == "municipality" and area.municipality_code not in load_build_scopes().values():
        raise ValueError("municipal source not enabled in persistent build configuration")


def _delivered_later(code):
    """The owner's computer delivers Willys' catalogue to the queue, a municipality at a time over days. Until then
    a municipality collected by the queue has a list without it (owner decision 2026-12-29); leaflets are there."""
    from grocery_data.app.services.municipal_rollout import refresh_scopes

    return any(s["municipality_code"] == code and s.get("collected_by") == "queue" for s in refresh_scopes())


def approved_snapshot_stores(database, postal):
    """Only active independently validated municipal source artifacts may widen a build."""
    code = load_build_scopes().get(postal)
    if code is None:
        return None
    import sqlite3

    from grocery_data.app.domain import GeographicArea, SourceStore
    from grocery_data.app.services.area_membership import approved_municipal_stores

    area = GeographicArea(city=municipality_name(code), mode="municipality", municipality_code=code)
    with sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True) as db:
        rows = db.execute("SELECT metrics FROM catalog_snapshots WHERE chain='willys' AND is_active=1 AND scope_key=?", (area.city.casefold(),)).fetchall()
    if not rows and _delivered_later(code):
        return {}
    if len(rows) != 1:
        raise ValueError("one approved municipal Willys source snapshot required")
    metrics = json.loads(rows[0][0])
    inventory = metrics.get("willys_municipal_inventory")
    if not inventory or inventory["area"] != area.model_dump(mode="json"):
        raise ValueError("active source lacks matching municipal evidence")
    selected = approved_municipal_stores(inventory)
    return {key: SourceStore.model_validate(value) for key, value in selected.items()
            if value.online_shopping is True}
