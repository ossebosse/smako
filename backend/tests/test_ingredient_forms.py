"""A processed form is another food than the plain one (owner decision 2026-12-05).

The normalizer used to reach a plain name through any of a name's words:
"passerade tomater" and "soltorkade tomater" became fresh "tomat", "gravad lax"
raw "lax", "Kyckling Grillad" raw "kyckling" and "torsk" any white "fisk".
"""
import pytest
from app.services.ingredient_normalizer import canonicalize_ingredient_name as canonical


@pytest.mark.parametrize(("name", "expected"), [
    ("passerade tomater", "passerade tomater"),
    ("soltorkade tomater", "soltorkade tomater"),
    ("Passata Passerade Tomater", "passata passerade tomater"),
    ("gravad lax", "gravad lax"),
    ("kallrökt lax", "kallrökt lax"),
    ("Kyckling Grillad Skivad", "kyckling grillad skivad"),
    ("marinerad kyckling", "marinerad kyckling"),
    ("Rostad Lök", "rostad lök"),
    ("Picklad Rödlök", "picklad rödlök"),
    ("Sej Panerad", "sej panerad"),
    ("Black Eye Bönor Torkade", "black eye bönor torkade"),
])
def test_a_processed_form_does_not_reach_the_plain_food(name, expected):
    assert canonical(name) == expected


@pytest.mark.parametrize(("name", "expected"), [
    ("torsk", "torskfilé"), ("sej", "sej"), ("kolja", "kolja"),
    ("gröna bönor", "haricots verts"), ("hela tomater", "hela tomater"), ("tomater på burk", "hela tomater"),
])
def test_a_named_kind_keeps_its_kind(name, expected):
    assert canonical(name) == expected


@pytest.mark.parametrize(("name", "expected"), [
    # Plain names and aliases that name the form themselves are unchanged.
    ("tomater", "tomat"), ("färska tomater", "tomat"), ("krossade tomater", "krossade tomater"),
    ("kycklingfilé", "kyckling"), ("lax", "lax"), ("Torsk Filé", "fisk"), ("Sej Filé Fryst", "fisk"),
    ("linser på burk", "kokta linser"), ("torkade linser", "torra linser"), ("frysta ärtor", "ärtor"),
    ("rökt paprikapulver", "rökt paprikapulver"), ("haricots verts", "haricots verts"),
    # Smako's own form of these is dried.
    ("torkade kikärtor", "kikärtor"),
    # Library descriptions keep reaching the library name.
    ("Fisk, rå ätlig vikt", "fisk"), ("Tomat, rå ätlig vikt", "tomat"), ("Gul lök, rå", "gul lök"),
])
def test_plain_names_and_library_descriptions_are_unchanged(name, expected):
    assert canonical(name) == expected


def test_diet_checks_still_see_the_plain_food_behind_a_form_or_kind():
    from app.services.ingredient_normalizer import diet_ingredient_names

    # A diet or "Ät inte" check fails closed: grilled chicken is still chicken,
    # cod and saithe are still fish, even though neither is bought as the other.
    assert "kyckling" in diet_ingredient_names("Kyckling Grillad Skivad")
    assert "lax" in diet_ingredient_names("gravad lax")
    assert {"torskfilé", "fisk"} <= diet_ingredient_names("torsk")
    assert "fisk" in diet_ingredient_names("Sej Panerad")
    assert "tomat" in diet_ingredient_names("soltorkade tomater")
    assert diet_ingredient_names("rapsolja") == {"rapsolja"}
