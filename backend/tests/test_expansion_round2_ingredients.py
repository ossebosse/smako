"""New product support keeps food identity, unit and source boundaries."""
import copy
import json
from pathlib import Path

import pytest
from app.models.plan import DietPreference
from app.services.diet_policy import _excluded_by_diet
from app.services.intake_product_links import (
    compatible,
    project_reviewed_quantity,
    reviewed_drained_quantity,
)
from app.services.recipe_authoring import library_vocabulary, standardize
from app.services.recipe_library import current_recipes

from backend.tests.test_expansion_ingredients import source

ROOT = Path(__file__).parents[1] / 'app/data'
ROWS = json.loads((ROOT / 'ingredients/expansion-round2-20261101.json').read_bytes())['ingredients']


def test_soft_bun_binding_preserves_sesame_and_weight_without_pav_identity():
    row=next(r for r in ROWS if r['name']=='mjukt hamburgerbröd')
    assert row['form']=='as_sold' and row['unit']=='g' and len(row['reviewed_links'])==8
    assert all(p['name']=='Hamburgerbröd Ljusa 8-pack' and p['brand']=='Pågen' and p['package_quantity']==416
               for p in row['reviewed_links'])
    assert 'sesam' in row['definition'] and 'styckvikt' in row['definition']
    assert 'pavbröd|as_sold' not in library_vocabulary(current_recipes())


def test_cornflakes_binding_is_ready_to_eat_and_not_rice_or_raw_maize():
    row = next(r for r in ROWS if r['name'] == 'cornflakes')
    assert row['form'] == 'as_sold' and row['unit'] == 'g'
    assert len(row['reviewed_links']) == 8
    assert all(p['name'] == 'Cornflakes' and p['brand'] == 'Garant' and p['package_quantity'] == 500
               for p in row['reviewed_links'])
    assert 'kornmalt' in row['definition'] and 'risflingor' in row['definition']
    assert library_vocabulary(current_recipes())['cornflakes|as_sold'] == ('g', row['requirements'])


def test_dried_lime_leaf_binding_is_separate_from_fresh_leaf_quantity():
    row = next(r for r in ROWS if r['name'] == 'torkade makrutlimeblad')
    assert row['form'] == 'dry' and row['unit'] == 'g' and row['gross_inedible_mass']
    assert len(row['reviewed_links']) == 2
    assert all(p['name'] == 'Lime Blad Torkade' and p['brand'] == 'Krua'
               and p['package_quantity'] == 25 and p['retailer_product_id'] == '101255053_ST'
               for p in row['reviewed_links'])
    vocabulary = library_vocabulary(current_recipes())
    assert 'makrutlimeblad|raw_edible' not in vocabulary
    assert vocabulary['torkade makrutlimeblad|dry'] == ('g',row['requirements'])


@pytest.mark.parametrize('row', ROWS, ids=lambda row: row['name'])
def test_source_bound_whole_products_reject_changed_food_or_quantity(row, monkeypatch):
    # The reviewed-link gate alone; package-mass identities are tested separately.
    import app.services.intake_product_links as links
    monkeypatch.setattr(links, 'PACKAGE_WEIGHT_IDENTITIES', {})
    p, f = source(row)
    p = project_reviewed_quantity(p, f, allow_estimates=True, required_unit=row['unit'])
    key = row['requirements'][0].removeprefix('pack:')
    assert compatible(key, p, f)
    # Owner request 2026-11-26: the liquid Touch of Taste vegetable concentrate counts in every store.
    other_store = p.model_copy(update={'store_id': 'other'})
    assert bool(compatible(key, other_store, f)) == (row['name'] == 'grönsaksfond')
    for update in ({'name': p.name+' färdigrätt'}, {'brand': 'Other'},
                   {'package_quantity': p.package_quantity+1},
                   {'usable_quantity': p.usable_quantity+1},
                   {'usable_unit': 'ml' if row['unit']=='g' else 'g'}):
        assert not compatible(key, p.model_copy(update=update), f)


def test_grape_stems_are_not_food_and_population_yield_needs_explicit_estimates():
    row = next(r for r in ROWS if r['name'] == 'vindruvor')
    p, f = source(row)
    p = p.model_copy(update={'quantity_confidence': 'exact'})
    key = row['requirements'][0].removeprefix('pack:')
    assert not compatible(key, p, f)
    assert project_reviewed_quantity(p, f, required_unit='g') is p
    q = project_reviewed_quantity(p, f, allow_estimates=True, required_unit='g')
    assert q.usable_quantity == p.package_quantity * .96
    assert q.quantity_confidence == 'estimated' and compatible(key, q, f)
    assert q.price == p.price and q.source_provenance == p.source_provenance
    assert project_reviewed_quantity(p, f, allow_estimates=True, required_unit='ml') is p


def stompa_source():
    path = ROOT / 'recipes/incoming/authoring-1000-20261101/continuation-24/source/paket/021-registergranskning.json'
    doc = json.loads(path.read_bytes())
    row = next(r for r in doc['recipes'] if r['base_id']=='smako-swedish-stompa' and r['variant_id']=='simple')
    return {**doc, 'recipes': [copy.deepcopy(row)]}


def test_weighted_filmjolk_keeps_explicit_volume_recipes_and_review_separate():
    vocabulary = library_vocabulary(current_recipes())
    old_unit, old_requirements = vocabulary.by_unit[('filmjölk|as_sold', 'ml')]
    assert old_unit == 'ml'
    assert library_vocabulary([])['filmjölk|as_sold'] == (old_unit, old_requirements)
    gram_row = next(r for r in ROWS if r['name']=='filmjölk')
    assert vocabulary.by_unit[('filmjölk|as_sold', 'g')] == ('g', gram_row['requirements'])
    document = stompa_source()
    item = next(i for c in document['recipes'][0]['components'] for i in c['ingredients'] if i['name']=='filmjölk')
    assert item['unit']=='ml'
    original_quantity = item['quantity']
    old_pack, _ = standardize(document, vocabulary, reviewed_at='2026-11-01')
    old = next(i for i in old_pack['recipes'][0]['ingredients'] if i['name']=='filmjölk')
    assert old['product_requirements']==old_requirements and old['unit']=='ml'
    # A separately authored gram amount, not a conversion or new product fact.
    item.update(unit='g', quantity=47)
    new_pack, _ = standardize(document, vocabulary, reviewed_at='2026-11-01')
    new = next(i for i in new_pack['recipes'][0]['ingredients'] if i['name']=='filmjölk')
    assert new['product_requirements']==gram_row['requirements'] and new['unit']=='g'
    assert new['quantity']==47 and old['quantity']==original_quantity
    item['requirements'] = old_requirements
    with pytest.raises(ValueError, match='tappa granskade produktkrav'):
        standardize(document, vocabulary, reviewed_at='2026-11-01')


def test_reviewed_unit_choice_does_not_supply_a_density():
    row = next(r for r in ROWS if r['name']=='filmjölk')
    p, f = source(row)
    gram_key = row['requirements'][0].removeprefix('pack:')
    old_key = library_vocabulary([])['filmjölk|as_sold'][1][0].removeprefix('pack:')
    assert compatible(gram_key, p, f)
    assert not compatible(old_key, p, f)


def test_whole_shell_eggs_are_counted_without_claiming_raw_or_boiled_weight():
    row = next(r for r in ROWS if r['name'] == 'ägg')
    assert row['form'] == 'as_sold' and row['unit'] == 'st'
    p, f = source(row)
    key = row['requirements'][0].removeprefix('pack:')
    assert compatible(key, p, f)
    assert not compatible(key, p.model_copy(update={'usable_unit': 'g'}), f)
    assert all(link['quantity']['basis'] == 'as_sold'
               and link['quantity']['unit'] == 'st'
               and link['quantity']['usable_quantity'] == link['package_quantity']
               and not link['quantity'].get('edible_fraction')
               for link in row['reviewed_links'])
    vocabulary = library_vocabulary(current_recipes())
    assert vocabulary['ägg|raw_edible'][0] == 'g'
    assert vocabulary['kokta ägg|cooked_drained'][0] == 'g'
    assert vocabulary['ägg|as_sold'] == ('st', row['requirements'])


@pytest.mark.parametrize('name', ['hel kyckling', 'oxsvans med ben', 'rimmat fläsklägg', 'ungnötslever', 'benfri lammstek'])
def test_gross_variable_mass_is_not_an_edible_weight_or_exact_purchase(name):
    row = next(r for r in ROWS if r['name'] == name)
    assert row['gross_inedible_mass'] and row['form'] == 'as_sold'
    for proof in row['reviewed_links']:
        q = proof['quantity']
        assert q['method'] == 'reviewed_as_sold_source_mass_v1'
        assert q['confidence'] == 'estimated' and q['usable_quantity'] == proof['package_quantity']
        assert 'edible_fraction' not in q
    p, f = source(row)
    key = row['requirements'][0].removeprefix('pack:')
    assert compatible(key, p, f)
    assert not compatible(key, p.model_copy(update={'quantity_confidence': 'exact'}), f)
    assert _excluded_by_diet(name, DietPreference.VEGETARIAN)
    assert _excluded_by_diet(name, DietPreference.VEGAN)


def test_fish_based_worcestershire_keeps_vegetarian_and_vegan_exclusions():
    assert _excluded_by_diet('worcestershiresås', DietPreference.VEGETARIAN)
    assert _excluded_by_diet('worcestershiresås', DietPreference.VEGAN)


@pytest.mark.parametrize('name,net,drained', [
    ('svensk ansjovis', 125, 79), ('ätklar inläggningssill', 430, 210), ('saltgurka', 700, 340)])
def test_source_already_drained_quantity_is_not_reduced_again_or_used_as_gross(monkeypatch, name, net, drained):
    from app.services import intake_product_links

    row = copy.deepcopy(next(r for r in ROWS if r['name'] == name))
    p, f = source(row)
    key = row['requirements'][0].removeprefix('pack:')
    monkeypatch.setattr(intake_product_links, 'entries', lambda: {key: row})
    def accepted(product=p, form='preserved_drained'):
        return reviewed_drained_quantity(row['name'], form, row['requirements'], product, f)
    assert accepted() and p.usable_quantity == p.package_quantity == drained
    assert project_reviewed_quantity(p, f, required_unit='g') is p
    assert not accepted(form='as_sold')
    assert not accepted(p.model_copy(update={'usable_quantity': net}))
    assert not accepted(p.model_copy(update={'package_quantity': net}))
    assert not accepted(p.model_copy(update={'quantity_confidence': 'estimated'}))
    # The same reviewed declaration is recorded per store and, since
    # 2026-11-07, applies chain-wide: a wrong value must fail in every copy.
    for link in row['reviewed_links']:
        link['quantity']['source']['declared_drained_g'] = net
    assert not accepted()


def test_new_pecorino_is_separate_from_romano_and_remains_nonvegan():
    vocabulary = library_vocabulary(current_recipes())
    assert vocabulary['lagrad pecorino|as_sold'][1] != vocabulary.get('pecorino romano|as_sold', (None, []))[1]
    assert _excluded_by_diet('lagrad pecorino', DietPreference.VEGAN)


def test_gruyere_requires_its_exact_source_and_unknown_rind_loss():
    row = next(r for r in ROWS if r['name'] == 'gruyère')
    assert row['form'] == 'as_sold' and row['gross_inedible_mass']
    assert len(row['reviewed_links']) == 8
    assert {x['retailer_product_id'] for x in row['reviewed_links']} == {'101774848_ST'}
    p, f = source(row)
    key = row['requirements'][0].removeprefix('pack:')
    assert compatible(key, p, f)
    assert not compatible(key, p.model_copy(update={'name': 'Fontina'}), f)
    assert _excluded_by_diet('gruyère', DietPreference.VEGAN)


@pytest.mark.parametrize('name', ['råa skalade vannameiräkor', 'blåmusselkött utan skal',
                                  'ätklar inläggningssill', 'corned beef på burk'])
def test_shellfish_adaptations_do_not_pass_vegetarian_or_vegan_requests(name):
    assert _excluded_by_diet(name, DietPreference.VEGETARIAN)
    assert _excluded_by_diet(name, DietPreference.VEGAN)


def test_plantain_peel_never_becomes_edible_raw_mass():
    row = next(r for r in ROWS if r['name'] == 'kokbanan med skal')
    assert row['gross_inedible_mass'] and row['form'] == 'as_sold'
    p, f = source(row)
    key = row['requirements'][0].removeprefix('pack:')
    assert compatible(key, p, f)
    assert not compatible(key, p.model_copy(update={'quantity_confidence': 'exact'}), f)
    assert row['requirements'] != library_vocabulary([])['matbanan|raw_edible'][1]


def test_raw_fresh_chorizo_keeps_gross_mass_and_cannot_become_other_sausage():
    row = next(r for r in ROWS if r['name'] == 'färsk chorizokorv')
    assert row['gross_inedible_mass'] and row['form'] == 'as_sold'
    assert len(row['reviewed_links']) == 3
    p, f = source(row)
    key = row['requirements'][0].removeprefix('pack:')
    assert compatible(key, p, f)
    for name in ('Chorizo', 'Chorizofärs', 'Chorizo BBQ Hot', 'Chorizo lufttorkad'):
        assert not compatible(key, p.model_copy(update={'name': name}), f)
    assert 'mexikansk färsk chorizo|raw_edible' not in library_vocabulary(current_recipes())
    assert _excluded_by_diet('färsk chorizokorv', DietPreference.VEGETARIAN)
    assert _excluded_by_diet('färsk chorizokorv', DietPreference.VEGAN)


def test_whole_fresh_salsiccia_is_source_bound_and_cannot_become_cooked_sausage():
    row = next(r for r in ROWS if r['name'] == 'färsk salsicciakorv')
    assert row['form'] == 'as_sold' and len(row['reviewed_links']) == 8
    assert {x['retailer_product_id'] for x in row['reviewed_links']} == {'101236336_ST'}
    p, f = source(row)
    key = row['requirements'][0].removeprefix('pack:')
    assert compatible(key, p, f)
    for label in ('Salsiccia Smal', 'Salsicciafärs Original', 'Ravioli Salsiccia', 'grekisk lantkorv'):
        assert not compatible(key, p.model_copy(update={'name': label}), f)
    for preference in (DietPreference.VEGETARIAN, DietPreference.VEGAN):
        assert _excluded_by_diet('färsk salsicciakorv', preference)
