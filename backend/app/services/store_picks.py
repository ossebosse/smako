"""Campaign items chosen by tapping a shop on the map.

Owner decision 2026-12-15: an item chosen in a specific shop is bought in that
shop, also when another shop is cheaper. A pick belongs to one meal of the plan.
It narrows that meal's products for the ingredient; everything else is still
compared as usual. If the item cannot cover the need (sold out of the data, or a
household limit), another product for the same ingredient in the same shop is
used. If the shop has none, the ordinary comparison applies and the plan says so.
"""

from __future__ import annotations


def shop_contexts(prepared, store_id):
    """Every price context of the shop: Hemköp has its catalogue and its campaigns."""
    for lead, others in getattr(prepared, "store_companions", dict)().items():
        if store_id == lead or store_id in others:
            return frozenset({lead, *others})
    return frozenset({store_id})


def _name(value):
    return " ".join(str(value or "").casefold().split())


def narrow(resolved, pick, *, contexts, product_key_of, product_of, usable):
    """The products that may cover this row because of the pick.

    Returns (products, status), or None when the row has nothing to do with it.
    ``usable`` says which of some products can be bought in the needed amount.
    """
    here = [(i, c) for i, c in resolved if c.store_id in contexts]
    exact = [(i, c) for i, c in here if product_key_of(i) == pick.product_key]
    if not exact:
        # A product without a barcode gets a new key at every price update.
        exact = [(i, c) for i, c in here if _name(product_of(i).name) == _name(pick.name)]
    if exact and (bought := usable(exact)):
        return bought, "bought"
    if exact or pick.ingredient:
        others = usable(here)
        return (others, "other_product") if others else (resolved, "not_available")
    return None


def picks_by_slot(picks):
    result = {}
    for pick in picks:
        result.setdefault(pick.slot_id, []).append(pick)
    return result


def without_slots(spec, slot_ids):
    """The meal got another recipe, so what was picked for it no longer applies."""
    spec.store_picks = [p for p in spec.store_picks if p.slot_id not in slot_ids]


def allow_pick_stores(request, prepared):
    """Let the plan use the shops the person tapped, on top of the chosen ones."""
    spec = request.personal
    if spec is None or not spec.store_picks or prepared is None:
        return request
    slots = {s.id for s in spec.slots or () if s.recipe is not None}
    picks = [p for p in spec.store_picks if p.slot_id in slots]
    if len(picks) != len(spec.store_picks):
        spec = spec.model_copy(update={"store_picks": picks})
        request = request.model_copy(update={"personal": spec})
    if not picks:
        return request
    leads = list(dict.fromkeys(p.store_id for p in picks))
    keys = {p.product_key for p in picks}
    positions = {i for key in keys for i in prepared.product_search_index.groups.get(key, ())}
    products = prepared.universe.products
    contexts = {}
    for lead in leads:
        shop = shop_contexts(prepared, lead)
        contexts[lead] = {products[i].store_id for i in positions if products[i].store_id in shop} or {lead}
    used = set().union(*contexts.values())
    full = {s.store_id for s in prepared.stores if s.coverage != "offers_only"}
    # A shop known only by its weekly offers cannot sell a whole recipe.
    needed = len(used) + (0 if used & full and any(
        products_catalogue(prepared, context) for context in used & full) else 1)
    allowed = request.allowed_store_ids
    if allowed:
        allowed = tuple(dict.fromkeys((*allowed, *leads)))
    updates = {"allowed_store_ids": allowed}
    if request.store_cap == "all_selected":
        updates["max_stores"] = len(allowed)
    elif needed > request.max_stores:
        if needed <= 3:
            updates["max_stores"] = needed
        else:
            allowed = allowed or tuple(s.store_id for s in prepared.stores
                                       if str(s.price_context_type or "").casefold() != "online_fulfillment")
            updates.update(allowed_store_ids=allowed, store_cap="all_selected", max_stores=len(allowed))
    return request.model_copy(update=updates)


def products_catalogue(prepared, context_id):
    """Whether the price context holds ordinary shelf prices, not only campaigns."""
    base = getattr(prepared, "_base_context_ids", None)
    return base is None or context_id in base
