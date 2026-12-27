from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from grocery_data.app.services.freshness import FreshnessPolicy, FreshnessState, assess_freshness
from grocery_data.app.services.json_document_reader import JsonDocumentReader

# A municipality's full ICA ranges are about 2 kB a row: 90 MB for Malmö and
# near 1 GB for Stockholm. The file is read a product at a time, so the bound
# protects the disk, not the memory.
MAX_CLOSED_CACHE_BYTES = 2_000_000_000

_FORBIDDEN_KEYS = frozenset(
    {
        "api_key",
        "authorization",
        "cookie",
        "cookies",
        "headers",
        "password",
        "raw_body",
        "raw_response",
        "request_headers",
        "response_headers",
        "session",
        "session_data",
        "set_cookie",
        "token",
    }
)
_FORBIDDEN_KEY_MARKERS = (
    "api_key",
    "authorization",
    "cookie",
    "csrf",
    "page_view_id",
    "password",
    "secret",
    "session",
    "token",
    "tracking_id",
)


class ClosedProviderCacheStatus(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str
    file: str
    bytes: int = Field(ge=1)
    captured_at: datetime
    age_hours: float = Field(ge=0)
    freshness: FreshnessState
    usable: bool
    postal_code: str
    stores: int = Field(ge=1)
    products: int = Field(ge=1)
    snapshot_ids: tuple[str, ...] = ()
    credentials_included: bool = False
    raw_transport_included: bool = False
    provider_requests: int = 0


class ClosedProviderCacheDocument(BaseModel):
    """Credential-free parsed cache envelope used by local refresh services.

    The products pass by one at a time while the file is read (``on_product``).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str
    postal_code: str = Field(pattern=r"^\d{5}$")
    captured_at: datetime
    stores: tuple[dict[str, Any], ...] = Field(min_length=1)
    product_count: int = Field(ge=1)
    product_snapshot_ids: tuple[str, ...] = ()

    @field_validator("captured_at")
    @classmethod
    def require_aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("frozen provider cache timestamp must be timezone-aware")
        return value.astimezone(UTC)


def _normalized_key(value: object) -> str:
    return str(value).casefold().strip().replace("-", "_").replace(" ", "_")


def _assert_closed(value: Any) -> None:
    if isinstance(value, dict):
        for key, nested in value.items():
            normalized = _normalized_key(key)
            if normalized in _FORBIDDEN_KEYS or any(
                marker in normalized for marker in _FORBIDDEN_KEY_MARKERS
            ):
                raise ValueError("frozen provider cache contains forbidden transport material")
            _assert_closed(nested)
    elif isinstance(value, list):
        for nested in value:
            _assert_closed(nested)


def _snapshot_ids(row: object) -> set[str]:
    provenance = row.get("source_provenance") if isinstance(row, dict) else None
    value = provenance.get("source_snapshot_id") if isinstance(provenance, dict) else None
    return {str(value).strip()} - {""} if value else set()


def _entries(path: Path) -> Iterator[tuple[str, Any]]:
    """The file's top-level fields in turn, with ``products`` a row at a time."""

    try:
        with path.open("r", encoding="utf-8") as source:
            reader = JsonDocumentReader(source)
            if reader.peek() != "{":
                reader.value()
                reader.finish()
                raise TypeError("frozen provider cache root must be an object")
            reader.take("{")
            while reader.peek() != "}":
                key = reader.value()
                if not isinstance(key, str):
                    raise ValueError("Invalid JSON: object key must be a string")  # noqa: TRY004
                reader.take(":")
                if key == "products" and reader.peek() == "[":
                    reader.take("[")
                    while reader.peek() != "]":
                        yield key, reader.value()
                        if reader.peek() == "]":
                            break
                        reader.take(",")
                        if reader.peek() == "]":
                            raise ValueError("Invalid JSON: trailing comma")
                    reader.take("]")
                else:
                    # A product list that is no list never passes as rows.
                    yield ("products is not a list" if key == "products" else key), reader.value()
                if reader.peek() == "}":
                    break
                reader.take(",")
                if reader.peek() == "}":
                    raise ValueError("Invalid JSON: trailing comma")
            reader.take("}")
            reader.finish()
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError("frozen provider cache must be readable UTF-8 JSON") from exc


def load_closed_provider_cache(
    path: Path,
    *,
    max_bytes: int = MAX_CLOSED_CACHE_BYTES,
    on_product: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[ClosedProviderCacheDocument, int, Path]:
    """Read one bounded closed cache without constructing a provider client.

    ``on_product`` sees each checked row. The file may still prove invalid
    after it: use what it collected only once this function has returned.
    """

    if max_bytes <= 0:
        raise ValueError("max_bytes must be greater than zero")
    resolved = path.resolve(strict=True)
    if not resolved.is_file():
        raise ValueError("frozen provider cache must be a regular file")
    size = resolved.stat().st_size
    if size <= 0 or size > max_bytes:
        raise ValueError("frozen provider cache has an invalid bounded size")
    payload: dict[str, Any] = {}
    count = 0
    snapshot_ids: set[str] = set()
    for key, value in _entries(resolved):
        _assert_closed({key: value})
        if key != "products":
            if key in payload or key in {"product_count", "product_snapshot_ids"}:
                raise ValueError("frozen provider cache envelope is not closed")
            payload[key] = value
            continue
        if not isinstance(value, dict):
            raise ValueError("frozen provider cache envelope is not closed")  # noqa: TRY004
        count += 1
        snapshot_ids |= _snapshot_ids(value)
        if on_product is not None:
            on_product(value)
    try:
        document = ClosedProviderCacheDocument.model_validate(
            {**payload, "product_count": count,
             "product_snapshot_ids": tuple(sorted(snapshot_ids))})
    except ValueError as exc:
        raise ValueError("frozen provider cache envelope is not closed") from exc
    if document.schema_version != "lund-frozen-external-v1":
        raise ValueError("unsupported frozen provider cache schema")
    return document, size, resolved


def inspect_closed_provider_cache(
    path: Path,
    *,
    policy: FreshnessPolicy,
    now: datetime | None = None,
    max_bytes: int = MAX_CLOSED_CACHE_BYTES,
) -> ClosedProviderCacheStatus:
    """Validate the closed frozen-cache envelope without provider construction."""

    document, size, resolved = load_closed_provider_cache(path, max_bytes=max_bytes)
    snapshot_ids = tuple(sorted(
        set(document.product_snapshot_ids).union(*map(_snapshot_ids, document.stores))))
    captured_at = document.captured_at
    freshness = assess_freshness(captured_at, now=now, policy=policy)
    return ClosedProviderCacheStatus(
        schema_version=document.schema_version,
        file=resolved.name,
        bytes=size,
        captured_at=captured_at.astimezone(UTC),
        age_hours=freshness.age_hours or 0,
        freshness=freshness.state,
        usable=freshness.retained_observation_usable,
        postal_code=document.postal_code,
        stores=len(document.stores),
        products=document.product_count,
        snapshot_ids=snapshot_ids,
    )


__all__ = [
    "MAX_CLOSED_CACHE_BYTES",
    "ClosedProviderCacheDocument",
    "ClosedProviderCacheStatus",
    "inspect_closed_provider_cache",
    "load_closed_provider_cache",
]
