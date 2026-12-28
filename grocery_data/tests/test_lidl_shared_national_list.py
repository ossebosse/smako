"""Lidl has one offer list for the whole country: fetched once, used by every municipality."""
import hashlib
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from grocery_data.app.connectors.base import ConnectorFetchError
from grocery_data.app.connectors.lidl.client import LidlAccessChallenge, LidlHttpError
from grocery_data.app.connectors.lidl.models import LidlSchemaError
from grocery_data.app.domain import RawBatch, RawFetch
from grocery_data.app.domain.raw import CatalogCompletion
from grocery_data.collection_queue_cli import judge
from grocery_data.scripts import collect_lidl_municipality as lidl

NOW = datetime(2026, 12, 28, 15, tzinfo=UTC)
PDF = b"the leaflet"


def fetched(at, **values):
    return RawFetch(**{"chain": "lidl", "kind": "offer_page", "method": "GET", "url": "https://www.lidl.se/q/api/search",
                       "http_status": 200, "payload": b"{}", "connector_version": "test", "fetched_at": at, **values})


def saved(root, code="0184", *, at=NOW - timedelta(minutes=10), complete=True, end="2027-01-03", leaflet_at=None):
    """The files one municipality's fetch leaves behind."""
    folder = root / code / "attempts" / "20261228T145605-f89064bf7298" / "collection" / "source"
    folder.mkdir(parents=True)
    pdf_url = "https://assets.leaflets.schwarz/leaflets/pdfs/a.pdf"
    leaflet = {"id": "week", "isActive": True, "countryCode": "SE", "status": "current", "pdfUrl": pdf_url,
               "subcategory": "Reklamblad för samtliga butiker i Sverige", "offerStartDate": "2026-12-28", "offerEndDate": end}
    lidl.write(folder / "publication.json", fetched(
        leaflet_at or at, kind="national_publication", url="https://endpoints.leaflets.schwarz/v4/flyer",
        query={"flyer_identifier": "week"}, payload=json.dumps({"flyer": leaflet}).encode()).model_dump(mode="json"))
    (folder / "publication.pdf").write_bytes(PDF)
    lidl.write(folder / "pdf-source.json", {"url": pdf_url, "sha256": hashlib.sha256(PDF).hexdigest()})
    lidl.write(folder / "catalog.json", RawBatch(chain="lidl", documents=(fetched(at),), catalog_completion=CatalogCompletion(
        complete=complete, limited=not complete)).model_dump(mode="json"))
    return folder


def test_the_next_municipality_uses_the_list_just_fetched(tmp_path):
    saved(tmp_path)
    bundle = lidl.recent_bundle(tmp_path, now=NOW)
    assert bundle["mode"] == "shared_national_list" and bundle["network_requests"] == 0 and bundle["pdf"] == PDF
    # The prices keep the time they were read from Lidl, not the time they were used again.
    assert bundle["catalog"].documents[0].fetched_at == NOW - timedelta(minutes=10)


@pytest.mark.parametrize("change", [
    {"at": NOW - timedelta(hours=5)}, {"at": NOW + timedelta(minutes=1)}, {"complete": False}, {"end": "2026-12-27"},
    {"leaflet_at": NOW - timedelta(hours=5)}], ids=["old", "from later", "not whole", "leaflet over", "old leaflet"])
def test_anything_else_is_fetched_anew(tmp_path, change):
    saved(tmp_path, **change)
    assert lidl.recent_bundle(tmp_path, now=NOW) is None


def test_yesterdays_list_is_not_used_after_midnight(tmp_path):
    midnight = datetime(2026, 12, 28, 23, 0, tzinfo=UTC)  # 00.00 in Sweden
    saved(tmp_path, at=midnight - timedelta(minutes=5))
    assert lidl.recent_bundle(tmp_path, now=midnight + timedelta(minutes=5)) is None


@pytest.mark.parametrize("name", ["publication.pdf", "catalog.json", "publication.json"])
def test_a_damaged_copy_is_fetched_anew(tmp_path, name):
    (saved(tmp_path) / name).write_bytes(b"half")
    assert lidl.recent_bundle(tmp_path, now=NOW) is None


def test_nothing_saved_yet(tmp_path):
    assert lidl.recent_bundle(tmp_path / "missing", now=NOW) is None


def fetch_error():
    return ConnectorFetchError("Lidl fetch failed", partial_batch=RawBatch(chain="lidl", documents=()))


class Client:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    async def fetch_catalog(self, _regional):
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise fetch_error() from answer
        return answer


async def test_a_list_that_changed_while_it_was_read_is_read_once_more():
    client = Client(LidlSchemaError("numFound changed"), "whole list")
    assert await lidl._whole_list(client, None) == "whole list" and client.calls == 2
    client = Client(LidlSchemaError("numFound changed"), LidlSchemaError("numFound changed"), "never asked for")
    with pytest.raises(ConnectorFetchError):
        await lidl._whole_list(client, None)
    assert client.calls == 2


async def test_a_refusal_is_never_asked_again():
    client = Client(LidlHttpError("403", fetched(NOW)), "never asked for")
    with pytest.raises(ConnectorFetchError):
        await lidl._whole_list(client, None)
    assert client.calls == 1


@pytest.mark.parametrize(("cause", "status", "said"), [
    (LidlSchemaError("Lidl numFound changed during traversal"), "failed",
     "LidlSchemaError: Lidl numFound changed during traversal"),
    # A real refusal used to be hidden behind the general error, so the queue went on asking.
    (LidlAccessChallenge("challenged", fetched(NOW)), "blocked", "LidlAccessChallenge: challenged")])
async def test_the_job_shares_the_list_and_says_why_a_fetch_failed(tmp_path, monkeypatch, cause, status, said):
    from grocery_data.app.services import lidl_municipal_job as job

    saved(tmp_path)
    row = {"store_id": "a", "selected": True, "due": True, "source_signature": "s"}
    selection = {"stores": [row], "due_store_ids": ["a"]}
    asked = []

    async def collect(_inventory, _chosen, _output, *, bundle=None):
        asked.append(bundle["mode"])
        raise fetch_error() from cause

    monkeypatch.setattr(job, "configuration", lambda *_: (tmp_path, {"enabled": True, "municipality_code": "0160", "city": "Täby"}))
    monkeypatch.setattr(job, "read", lambda *_: {"inventory": {}, "selection": selection})
    monkeypatch.setattr(job, "write", lambda *_: None)
    monkeypatch.setattr(job, "source_plan", lambda **_: {"due_store_ids": ["a"], "inventory_due": False})
    monkeypatch.setattr(job, "update_selection", lambda *_, **__: selection)
    monkeypatch.setattr(job, "_approved", lambda *_: {"a": SimpleNamespace()})
    monkeypatch.setattr(lidl, "collect", collect)
    monkeypatch.setenv("MUNICIPAL_REFRESH_SCOPE", "0160")
    result = await job.run_source_job(now=NOW)
    assert asked == ["shared_national_list"]
    judged = judge(result)
    assert judged["status"] == status and judged["facts"]["shop_errors"] == [said]
