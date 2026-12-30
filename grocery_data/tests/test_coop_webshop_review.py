"""Owner decisions 2026-12-30: which webshop each Coop shop has is looked up before a municipality goes live."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from grocery_data import collection_queue_cli, municipal_cli
from grocery_data.app.domain import coop_syd_base as table
from grocery_data.app.services import collection_queue as cq
from grocery_data.app.services import coop_webshop_review as review
from grocery_data.app.services import queue_handover as qh
from grocery_data.tests import test_queue_handover as handover
from grocery_data.tests.test_coop_municipality import inventory

root = handover.root  # The queue's place and the live site's.
LUND = {"2696": "Stora Coop Lund"}


def point(name, address, shop, number="1"):
    return {"name": number, "displayName": name, "storeId": shop, "address": {"line1": address, "postalCode": "12345"}}


class Coop:
    """Coop's pickup search: town or shop name -> the pickup points it lists."""

    def __init__(self, answers, pages=1, empty=()):
        self.answers, self.pages, self.empty, self.asked, self.searched = answers, pages, empty, [], []

    async def fetch_search(self, webshop, query):
        self.searched.append((webshop, query))
        payload = {"results": {"count": 0 if webshop in self.empty else 240}}
        return SimpleNamespace(documents=[SimpleNamespace(json_payload=lambda: payload)])

    async def fetch_point_of_services(self, search):
        self.asked.append(search)
        payload = {"stores": self.answers.get(search, []), "pagination": {"totalPages": self.pages}}
        return SimpleNamespace(documents=[SimpleNamespace(json_payload=lambda: payload)])


def shop(name, address, ledger, city="Orten"):
    return {"store_name": name, "store_address": address, "store_postal_code": "12345", "city": city, "ledger_account_number": ledger}


def test_own_webshop_then_the_areas_for_a_stora_coop_and_none_for_a_small_shop_without_its_own():
    shops = {"1": shop("Stora Coop Egen", "Storgatan 1", "100"), "2": shop("Coop Liten", "Torget 2", "200"),
             "3": shop("Stora Coop Delad", "Vägen 3", "300"), "4": shop("Coop Utan", "Gränden 4", "400"),
             "5": shop("Stora Coop Bygg", "Backen 5", "500"), "6": shop("Coop Forum Dold", "Ringen 6", "600")}
    coop = Coop({"Orten": [point("Stora Coop Egen", "Storgatan 1", "100"), point("Stora Coop Delad", "VÄGEN 3", "100", "2"),
                           point("Coop Liten", "Torget 2", "200", "3"), point("Coop Utan", "Gränden 4", "100", "4"),
                           # The same name at another address is another place.
                           point("Stora Coop Bygg", "Någon annanstans 9", "100", "5")],
                 "Coop Forum Dold": [point("Coop Forum Dold", "Ringen 6", "600", "6")]})
    result = asyncio.run(review.review({"9999": shops}, client=coop))
    assert {row["store_id"]: row["pickup_store_id"] for row in result["shops"]} == {"1": "100", "2": "200", "3": "100", "6": "600"}
    assert result["without"] == {"9999": {"4": "area: 100", "5": "none"}}
    assert [row["store_name"] for row in result["look_at"]] == ["Stora Coop Bygg"]
    # The town once, then only the large shops the town did not explain.
    assert coop.asked == ["Orten", "Coop Forum Dold", "Stora Coop Bygg"]
    # One question to each webshop, however many shops it serves.
    assert coop.searched == [("100", "mjölk"), ("200", "mjölk"), ("600", "mjölk")] and result["requests"] == 6


def test_a_pickup_point_whose_webshop_is_empty_is_not_a_webshop():
    """Coop Gamlestaden 2026-12-30: listed for pickup, 749 categories and not one product."""
    shops = {"1": shop("Stora Coop Tom", "Storgatan 1", "100"), "2": shop("Coop Tom", "Torget 2", "200"),
             "3": shop("Coop Full", "Vägen 3", "300")}
    coop = Coop({"Orten": [point("Stora Coop Tom", "Storgatan 1", "100"), point("Coop Tom", "Torget 2", "200"),
                           point("Coop Full", "Vägen 3", "300")]}, empty={"100", "200"})
    result = asyncio.run(review.review({"9999": shops}, client=coop))
    assert [row["store_id"] for row in result["shops"]] == ["3"]
    assert result["without"] == {"9999": {"1": "empty: 100", "2": "empty: 200"}}
    assert result["milk_hits"] == {"100": 0, "200": 0, "300": 240}
    # A Stora Coop always has prices from somewhere, so a person looks at that one.
    assert [row["store_name"] for row in result["look_at"]] == ["Stora Coop Tom"]
    assert table.read_table()["without"]["1480"]["449"] == "empty: 126406" and "126406" not in table.webshops("1480")


def test_an_answer_on_several_pages_is_never_read_as_the_whole_answer():
    with pytest.raises(ValueError, match="more pickup points"):
        asyncio.run(review.ask(["Orten"], client=Coop({}, pages=2)))


def test_a_read_proposal_replaces_only_its_own_municipalities(tmp_path):
    path = tmp_path / "webshops.json"
    row = {"municipality_code": "1111", "store_id": "1", "ledger_account_number": "100", "pickup_store_id": "100", "search": "A"}
    path.write_text(json.dumps({"source": "s", "shops": [row, {**row, "municipality_code": "2222", "store_id": "2"}],
                                "without": {"1111": {"7": "none"}}}), "utf-8")
    proposal = {"captured_at": "2027-01-02", "shops": [{**row, "store_id": "3"}], "without": {"1111": {}}, "look_at": []}
    assert review.accept(proposal, path=path)["municipalities"] == ["1111"]
    saved = review.read_table(path)
    assert [(r["municipality_code"], r["store_id"], r.get("captured_at")) for r in saved["shops"]] == [
        ("1111", "3", "2027-01-02"), ("2222", "2", None)]
    assert saved["source"] == "s" and saved["without"] == {"1111": {}}
    # The owner's own decision about a shop stays until Coop names a webshop for it.
    decided = {**row, "store_id": "9", "ledger_account_number": "900", "owner_decision": "sells food too"}
    path.write_text(json.dumps({**saved, "shops": [*saved["shops"], decided]}), "utf-8")
    review.accept({**proposal, "without": {"1111": {"9": "none", "8": "none"}}}, path=path)
    saved = review.read_table(path)
    assert decided in saved["shops"] and saved["without"] == {"1111": {"8": "none"}}
    review.accept({**proposal, "shops": [{**row, "store_id": "9", "pickup_store_id": "900"}]}, path=path)
    assert [r["pickup_store_id"] for r in review.read_table(path)["shops"] if r["store_id"] == "9"] == ["900"]
    with pytest.raises(ValueError, match="not a proposal"):
        review.accept({**proposal, "without": {"2222": {}}}, path=path)


@pytest.fixture
def lund(root):
    """The queue has read Coop's store list for Lund."""
    cq.write_json(qh.queue_folder(root, "coop", "1281") / "source-state.json", {"inventory": inventory("1281", "Lund")})
    return root


def test_a_municipality_is_not_added_until_every_coop_shop_there_has_been_looked_up(lund, monkeypatch, capsys):
    monkeypatch.setattr(municipal_cli, "_capacity", lambda _args: {"status": "PASS"})
    added = []
    monkeypatch.setattr(municipal_cli, "add_municipality", lambda *args, **_kw: added.append(args[0]) or {})

    def add(code):
        result = municipal_cli.main(["add", "--municipality", code, "--postal-code", "22350", "--collected-by", "queue"])
        return result, json.loads(capsys.readouterr().out)

    known = review.read_table()
    shops = review.shops_in(review.store_list("1281"))
    assert LUND.items() <= {identity: row["store_name"] for identity, row in shops.items()}.items()
    monkeypatch.setattr(review, "read_table", lambda: {**known, "without": {}})
    code, said = add("1281")
    assert code == 2 and said["reason"] == "coop_shops_not_reviewed" and not added
    assert len(said["shops"]) == len(shops) - 1 and "Stora Coop Lund" not in said["shops"]

    # Coop's store list has not been read there: unknown is not the same as nothing to look up.
    code, said = add("1480")
    assert code == 2 and said["reason"] == "no_coop_store_list" and not added

    monkeypatch.setattr(review, "read_table", lambda: {**known, "without": {"1281": dict.fromkeys(set(shops) - set(LUND), "none")}})
    assert add("1281")[0] == 0 and added == ["1281"]


def test_the_queue_says_which_coop_shops_nobody_has_looked_up(lund, monkeypatch, capsys):
    cq.write_json(lund / "queue.json", {"schema": cq.SCHEMA, "lanes": ["coop"], "municipalities": {
        "1281": {"postal_code": "22350", "rank": 11, "enabled": True}, "0140": {"postal_code": "14930", "rank": 60, "enabled": True}}})
    known = review.read_table()
    monkeypatch.setattr(review, "read_table", lambda: {**known, "shops": [], "without": {}})
    collection_queue_cli.main(["status"])
    waiting = json.loads(capsys.readouterr().out)["coop_shops_not_reviewed"]
    assert set(waiting) == {"1281"} and "Stora Coop Lund" in waiting["1281"]  # Nykvarn's list has not been read.


def test_the_command_asks_only_where_it_has_a_store_list(lund, monkeypatch, capsys):
    coop = Coop({"Lund": [point("Stora Coop Lund", "Företagsvägen 4", "730400")]})

    async def asking(shops):
        return {"asked_about": sorted(shops), "requests": len(await review.ask(["Lund"], client=coop))}

    monkeypatch.setattr(review, "review", asking)
    assert municipal_cli.main(["coop-webshops", "--municipality", "1281"]) == 0
    assert json.loads(capsys.readouterr().out) == {"asked_about": ["1281"], "requests": 1}
    assert municipal_cli.main(["coop-webshops", "--municipality", "1281", "--municipality", "1480"]) == 2
    assert json.loads(capsys.readouterr().out)["municipalities"] == ["1480"]
    with pytest.raises(SystemExit):
        municipal_cli.main(["coop-webshops"])


def test_every_municipality_in_the_queue_has_been_looked_up():
    reviewed = set(table.read_table()["without"])
    assert {row["municipality_code"] for row in cq.chosen_municipalities()} <= reviewed
