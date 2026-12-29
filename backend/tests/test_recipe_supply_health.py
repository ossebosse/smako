import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ops" / "recipe_supply_health.py"


def _module():
    spec = importlib.util.spec_from_file_location("recipe_supply_health", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _active(tmp_path, cities):
    for number, city in enumerate(cities):
        (tmp_path / f"city-{number}.json").write_text(json.dumps({"city": city}), encoding="utf-8")
    return list(tmp_path.glob("city-*.json"))


def test_lund_and_malmo_come_first_and_the_others_take_turns(tmp_path):
    module, paths = _module(), _active(tmp_path, ["Umeå", "Lund", "Borås", "Malmö", "Gävle", "Solna", "Nacka", "Falun", "Kalmar"])
    order = [module.city_of(path) for path in module.in_order(paths, 0)]
    assert order[:2] == ["Lund", "Malmö"] and sorted(order) == sorted(map(module.city_of, paths))
    seen = {module.city_of(path) for day in range(3) for path in module.in_order(paths, day)[2:5]}
    assert seen == {"Umeå", "Borås", "Gävle", "Solna", "Nacka", "Falun", "Kalmar"}
    assert [module.city_of(path) for path in module.in_order(paths, 5, ["solna"])] == ["Solna"]


def test_the_check_stops_starting_municipalities_at_the_limit_and_names_the_rest(tmp_path, monkeypatch, capsys):
    module = _module()
    _active(tmp_path, ["Lund", "Malmö", "Umeå"])
    clock = iter(range(0, 10_000, 600))
    monkeypatch.setattr("app.services.recipe_library.current_recipes", tuple)
    monkeypatch.setattr(module, "ACTIVE", tmp_path)
    monkeypatch.setattr(module.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(module, "check", lambda path, recipes: {"city": module.city_of(path)})
    monkeypatch.setattr(module.sys, "argv", ["-", "--json"])
    module.main()
    report = json.loads(capsys.readouterr().out)
    assert [row["city"] for row in report["universes"]] == ["Lund", "Malmö"] and report["not_checked"] == ["Umeå"]
