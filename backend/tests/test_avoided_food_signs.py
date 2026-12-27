"""Ät inte: signs in a product name are not foods, and never hide one."""
import pytest
from app.services.personal_policy import _contains


@pytest.mark.parametrize(("name", "fish"), [
    ("Tomat & basilika", False), ("Vitlök / persilja", False), ("Ost - lagrad 28 %", False), ("/", False), ("ø", False), ("µ - ø", False),
    ("Lax & dill", True), ("Potatis / torsk", True), ("Pasta - tonfisk", True)])
def test_a_lone_sign_neither_stops_the_check_nor_hides_the_fish(name, fish):
    """2026-12-27: the store map answered with an error for a person who does not eat fish."""
    assert _contains("fisk", [name]) is fish
