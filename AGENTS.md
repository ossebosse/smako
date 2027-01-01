# Project rules

## Requests for more recipes

- For recipe expansion briefs, start with `docs/recipes/REQUESTING-RECIPES.md`
  and its reusable template/export command. Check the dated request journal
  before starting another batch; the 2026-11-01 request is for 1,000 bases.
  The owner authorized preparing this brief alongside ongoing coverage work;
  an authoring request does not itself import recipes or activate beta.
- Owner preference: classic dishes, balanced cuisines, meaningful ingredient-count
  variants and strict culinary deduplication. Prioritize real uncovered food
  ingredients using coverage evidence and supported demand signals. Product-row
  counts are not popularity; form/fact blockers are not automatically recipe gaps.
- Owner decision 2026-11-27: every dish has a general popularity score 1–5 in
  `backend/app/data/recipe_popularity.json` (see `recipe_popularity.py`). Give
  each new dish a score and a short reason when it is written; compare it with
  dishes of the same meal type and diet. `test_recipe_popularity.py` fails
  without one.

## Product/recipe overview in CI

- Start coverage questions with `docs/COVERAGE-OVERVIEW.md` and the latest
  successful main CI `coverage-overview` artifact. Check its code SHA, frozen
  source date and scope before quoting numbers; it is not live beta status.
- Preserve all 2,200 original import IDs. Distinguish product candidates,
  complete ingredient support and audited whole baskets; timeouts are unknown.
  Read the ranked blockers and recipe opportunities before recommending more
  imports. Never call an unvisited product rejected or a collector key a new food.
- Reference data and regression baselines change only with reviewed evidence;
  never regenerate a baseline merely to turn CI green. See the same document
  for the cold/warm/new-request performance proposal and existing trace tools.

## Product purpose and current architecture

- Read `docs/PRODUCT-GOAL.md` and `docs/PLANNING-ARCHITECTURE.md` before
  planning new feature, performance or architecture work; then read the latest
  assignment in `docs/HANDOFF.md`. These are the persistent product direction.
- Owner priority 2026-10-27: make all 2,200 imported variants usable before
  further general latency tuning or recipe expansion. Preserve the denominator;
  distinguish imported, individually input-resolved and fully checked-out
  recipes. Target 100% in a declared reference scope, not every recipe for
  every user's constraints. Never invent product facts to increase coverage.
- Smako targets complete recipes and the cheapest valid shared shopping list
  within 30–60 seconds for NEW combinations of supported user choices, with
  thousands of recipes. A warm identical-request cache hit is insufficient.
- Preserve the full choice catalogue: location/store selection, up to all
  selected stores as the purchase cap, meals/servings, diet/distribution,
  nutrition/weight, cuisine/variation, preparation limits, taste/allergies,
  organic cost share/animal products, surplus, pantry and extras. Current UI
  limits and a 262-recipe benchmark are not permanent product scope.
- Separate product targets from measured results. Never count a blocked,
  partial or unaudited plan as successful latency; never silently relax user
  constraints or price quality. Global optimality requires a real proof.
- For the new V2 direction, prepare shared versioned data and search the
  current library; historical-publication replay is not a mandatory request
  step. Follow the explicit V1/V2 contract distinction in the architecture.

## Start recurring operations work here

- Read `docs/OPERATIONS.md`, then run
  `.venv\Scripts\python.exe -X utf8 scripts\smako_ops.py status` from this root.
  This is a bounded read-only admin check, not collection or menu generation.
- Use `incidents` and `reproduce --snapshot-id ...` from that same entry point
  for current evidence. Do not begin by scanning all dated release archives.
- For consumer HTTP failures use `app-incident --request-id <actual reference>`.
  Status also reads recent app 5xx metrics. Keep client response time distinct
  from asynchronous metric persistence; unavailable exception evidence is unknown.
- Repairs require a current incident/signature, reviewed runtime, existing
  operation lease and explicit task authority. Preserve unknown/unreachable
  states and separate imported, published, loaded and receipted stages.

## Permanent repository and working discipline

- The permanent local development root is `D:\Projects\Smako`. This repository,
  with its own `.git` directory and main branch `main`, is authoritative
  for new development. Historical dated copies are preserved evidence, not new
  development workspaces. Do not create more standalone dated project copies.
- Before editing, inspect the working directory, `git rev-parse --show-toplevel`,
  the current branch and `git status --short`. Preserve existing user changes.
- Work on bounded branches and make small, traceable commits. Never force-push,
  rewrite history, reset or clean another task's work as routine preparation.
- Integrate completed, reviewed work into `main`; it is the remote default and
  source for new clones and beta releases. Follow `docs/DEVELOPMENT.md` and
  `docs/BETA.md`. Push alone never activates beta. Other machines use their own
  clean clone; the permanent Windows path above applies to this workstation.
- One controlled writer owns each working copy. If concurrent work is needed,
  use explicitly created Git-worktrees of this same repository and integrate
  their branches deliberately. Check for other writers before backups/merges.
- Keep local data, secrets and environments outside the Git index. Follow
  `docs/DEVELOPMENT.md` for data restoration; ignored files are not automatically
  backed up. Review staged content, tracked sensitive paths and file sizes.
- Development, tests and local consolidation never authorize production
  activation, scheduler/Windows-task changes, live collection or profile changes.
- Read the current `docs/HANDOFF.md` and `docs/CONSOLIDATION.md` before continuing.
  Historical chats keep their old working directories; do not edit Codex databases.

## User-facing language

- Write consumer copy and user-visible server messages by `docs/UI-LANGUAGE.md`:
  plain Swedish to the user, what happened and what to do, no internal terms.
  `backend/tests/test_ui_language.py` guards the vocabulary of the pages.

## Application rules retained from the source projects

- Preserve the existing snapshot, source-strategy, promotion, PriceUniverse,
  GroceryContext, PhysicalStore, provider and CLI architecture. Do not create
  parallel pricing, promotion, assortment or refresh systems.
- Owner clarification 2026-10-28: for every blocked ingredient, first inspect
  alternatives at existing stores and whether Smako rejected a suitable product.
  A new retailer requires a verified physical shop and online-published prices
  for that physical shop; a separate delivery/webshop price is insufficient.
  The external delivery-source pilot was withdrawn; do not integrate or resume it.
  Culinary substitutions require explicit reviewed recipe versions, not false
  identity aliases. Preserve the exact scope of existing online contexts.
- Owner decision 2026-11-13: when a recipe wants a food drained and the product
  declares no drained mass, plan with the package weight and tell the user the
  drained weight can be lower (`drained_weight_from_package`). Only plain
  preserves in liquid qualify; see docs/PLANNING-ARCHITECTURE.md. This applies
  everywhere (plan, shopping list, purchases, pantry).
- Owner decision 2026-11-14: Ät inte is checked on recipe ingredients and
  product names (compounds included) and on declarations when present; only
  composite products need a declaration. Allergies still need complete
  declarations, except fresh produce as its own single ingredient. See
  docs/PLANNING-ARCHITECTURE.md.
- Owner decision 2026-11-15: an extra store must save at least 10 kr; "Allt"
  means a mixed week of dinners; every like is in at least one dinner when
  possible, marked with its extra cost and a cheaper recipe to switch to;
  staples ticked under "Har du hemma?" (salt, pepper, rapeseed oil by default)
  are not bought. See docs/PLANNING-ARCHITECTURE.md (steg 4).
- Owner decisions 2026-11-17: Stora Coop has Coop Online Syd's range in Skåne.
  Where a Stora Coop is priced from it, the name Coop Online Syd is never shown
  and the online shop is never listed or chosen; a saved choice of it means
  the city's Stora Coop. Allergy choices use the stores' own allergen data:
  the store's ingredient declaration (allergens named in it, traces after "kan
  innehålla") and City Gross's GS1 allergen list (`store_allergens.py`).
  Fish and vegetarian dinners have at least one fish (or shellfish) dinner
  with 2–3 dinners and two with 4 or more, as far as the library allows.
- Owner decisions 2026-12-05: a person's own recipe (typed or from a link)
  is accepted as chosen; cuisine, time and ingredient-count choices apply to
  the library only, while diet, allergies and Ät inte still apply. Linked
  recipes may convert dl/msk/pieces to grams with reviewed weights and use
  reviewed same-food names, always shown to the person. The person may pick
  the product for a row of their own recipe (`product_keys`); a pack word
  means one package of it; rice/pasta portions use Matvaretabellen; wine and
  spirits are not bought (Systembolaget); common linked names are bound to
  reviewed products (owner-approved-products-20261205.json; add more with
  scripts/review_linked_names.py, never automatically). Stock kinds keep
  their own names; staples without an amount are "Har du hemma?"; a pack
  word without a picked product uses one package in the person's area; a
  written form (färsk, passerad, soltorkad) is never given another. See
  docs/PLANNING-ARCHITECTURE.md and docs/recipes/LINK-IMPORT.md.
- Owner decisions 2026-12-08: a row of a person's own recipe borrows the
  library's reviewed intake identity for its name (pantry_usage.library_identity);
  grated nutmeg is nutmeg, so whole nutmegs are approved for muskot; a
  long-keeping condiment without an amount in a linked recipe is one smallest
  package (`LONG_KEEPING_CONDIMENTS`). See docs/recipes/LINK-IMPORT.md.
- Owner decisions 2026-12-10: in a person's own recipe, vällagrad/lagrad ost
  and hårdost are the library's hard cheese; dairy rows skip plant-based
  products, butter skips blends, no row buys a ready meal or snack, and raw
  meat or fish keeps the library's own list for the food, when the food
  itself is sold; a written chicken fillet is the library's chicken breast.
  A linked red onion counts as a yellow onion's weight, shown as approximate;
  one written piece of a fresh herb is one smallest package. See
  docs/recipes/LINK-IMPORT.md.
- Owner decision 2026-12-12: fresh leek, spring onion, beetroot, fennel and
  mint count as the package weight times Matvaretabellen's edible part
  (`fresh-produce-edible-20261212.json`), always estimated and shown as
  approximate. Only a plain label on a fresh-produce shelf qualifies; add a
  food only with its own reviewed percentage. Apples of a named variety count
  the same way (90 %).
- Owner decisions 2026-12-13: a bought garam masala may contain a little salt
  and sugar (not starch or flour); plain crème fraiche sold in ml counts 1 ml
  as 1 g, shown as approximate; plain tofu ("Tofu Naturell") is firm tofu; a
  fresh herb bundle without a weight weighs its price divided by the store's
  own price per kilo, estimated, at most 150 g, never a pot. Lime and lemon
  juice may be bought as the fresh fruit and squeezed: juice per gram of
  whole fruit from Matvaretabellen's edible part and USDA's juice yield
  (`citrus-juice-yield-20261213.json`), estimated and shown. A recipe's
  "bröd" is any plain soft bread from the store's own bread shelf, whatever
  its name; seeds, bran, enzymes and emulsifiers are allowed, milk, egg,
  cheese, fruit, spices and other fats are not. See
  docs/PLANNING-ARCHITECTURE.md.
- Owner decisions 2026-12-15: lime never replaces lemon or the reverse. Fresh
  green jalapeño counts as the library's green chili at 92 % edible weight,
  estimated, except in recipes that weigh the chili frozen. Meat is approved as
  boneless only when the name or declaration says so. See
  docs/PLANNING-ARCHITECTURE.md.
- Owner decisions 2026-12-15 (store map): an item tapped in one shop on the map
  is bought in that shop even when another is cheaper. Recipes from other sites
  are shown despite allergies Smako cannot check, marked "Kontrollera själv";
  known matches stay hidden. The chains' logos are used until the owner removes
  them. The map suggests only recipes whose ingredients the allowed shops sell.
  See docs/STORE-MAP.md.
- Owner decisions 2026-12-31 (Alternativ D): shops are chosen only on the map;
  no other page asks where the person shops, it points at the map. One price
  area at a time, changed only after a yes. A recipe tapped in a shop chooses
  that shop. "Bara kampanjpriser" has the same sign everywhere, the map pin
  included. Without a shop with ordinary prices, offer the nearest that has them
  or the whole list where only campaign goods have a price, never an ordinary
  or invented one. See docs/STORE-MAP.md.
- Owner decision 2026-12-31 (sizes of a dish): a dish with several variants shows
  every one that can be bought, with its own name and price, and the person
  chooses; Smako never picks a dearer one silently. Names: Enkel, Lagom, Med allt,
  Vanlig, Mer protein (`recipe_sizes.py`, `SIZES` in `core.js`). See
  docs/STORE-MAP.md.
- Owner decision 2026-12-16 (store map): a suggested recipe shows its price per
  portion (the used share) and what there is to pay for whole packages, from
  the planner's own checkout (`recipe_costs.py`); never a price when an
  ingredient has none. A recipe on another site is read only when the person
  presses "Visa ingredienser och pris"; its price is "Minst ca" with the
  unpriced ingredients named, or left out when too little is known. The server
  counts which ingredients lacked a price, never who asked or which recipe.
  Two foods of a person's own recipe ("ost" and "parmesan") are bought apart
  when that is cheaper. See docs/STORE-MAP.md.
- Owner decision 2026-12-16 (linked recipes): weights from Matvaretabellen, USDA or
  a package, and spelling variants of a known food, may be added without asking;
  ask when one food replaces another or a number is an own estimate. Named pasta
  shapes are pasta; klyftpotatis and mandelpotatis are potatis; a chicken fillet
  is 150 g. See docs/recipes/LINK-IMPORT.md.
- Owner decision 2026-12-17: an ICA shop known only through its campaigns keeps
  the ordinary price its campaigns showed (`stores.regularPrice`), also after
  the campaign ends: one exact barcode, fixed package, that shop only, shown
  with the day it was seen, newest first, at most 60 days (fresh fruit and
  vegetables 14). The shop still counts as a campaign shop
  (`ica_ordinary_prices.py`, `is_remembered_price`). Lidl's old prices are not
  verified and are not used. See docs/PLANNING-ARCHITECTURE.md.
- Owner decision 2026-12-29: a Hemköp shop without a collected range keeps the
  ordinary price its campaigns showed as its actual price, also after the
  campaign, with the day it was seen. It has no last day and is replaced only
  by an actual source: a newer price from the same shop, or that shop's own
  range. Never another shop's price. The article's name and package come from
  Hemköp's range by exact article number, never from the campaign's name
  (`hemkop_shown_prices.py`). See docs/PLANNING-ARCHITECTURE.md.
- Owner decision 2026-12-19: a row of a person's own recipe that says
  vispgrädde keeps that name, is grädde for every other purpose and buys only
  whipping cream (named vispgrädde, or grädde of 30 % fat or more), even when
  none is sold; plain grädde may still be cooking cream. See
  docs/recipes/LINK-IMPORT.md.
- Owner decision 2026-12-27: a Coop shop whose leaflet is switched off
  (`disable_store_offers_flyer`) still gives the campaigns its own store page
  shows. This applies to every such shop. The answer must be proven to be that
  shop's, and every row check still applies.
- Owner decision 2026-12-30: Hemköp Solna Centrum (4138), which has no online
  range, borrows Hemköp Sundbyberg's (4168) ordinary prices as approximate ones
  (`hemkop_nearby_base.py`). Only this pair. The shop's own campaigns and shown
  ordinary prices win, Sundbyberg's campaigns never come along, and the person
  sees "ca" and whose price it is. Another pair needs its own measurement and
  its own owner decision.
- Owner decision 2027-01-01: recipes from other sites are shown on the map like
  Smako's own, with ingredients, time and price. Facts are read ahead of time
  only from the sites in `READ_AHEAD` (`external_recipe_facts.py`); never method
  text or pictures, and the file stays outside Git. Tasteline's terms allow
  private use only, so it is read one recipe at a time when a person asks. A
  full read is live collection. See docs/STORE-MAP.md.
- Owner request 2027-01-01 (blocked ingredients): watermelon and plantain count
  at their edible weight (46 and 65 %), coconut oil and plain filmjölk convert
  between ml and g with Matvaretabellen's weight per dl, always estimated;
  Santa Maria's and Garant's "Tortilla Original" are wheat tortillas without a
  declaration (never for allergy choices); dry pulses without a declaration
  need a bag of at least 450 g. Foods the stores only sell raw or dry are
  cooked in the recipe, as a new version. Six substitutes for foods that are not
  sold were accepted the same day (zucchini, potato starch, roasted chickpea
  flour, chopped kale, whole smoked mackerel, sausage without casing), written
  out in new versions of seven dishes; any other substitute is only proposed.
  See docs/reviews/blocked-ingredients-20270101 and unsold-substitutes-20270101.
- PriceUniverse is shared and source-driven, and `USER_SPECIFIC` offers must
  never enter the shared artifact. Owner decision 2026-11-24: items and store
  prices learned from members' receipts (`member_rewards.py`) may be planned.
  They need a scanned barcode, are marked temporary until two members confirm
  them at least a week apart, and a receipt item whose contents Smako cannot
  know never enters a plan with allergy choices. Other community reports
  stay advisory.
- Keep product identity and price scope exact. Fuzzy names may suggest manual
  review but must never attach authoritative prices automatically.
- `own:coop:730400` is Coop Online Syd: `ONLINE_FULFILLMENT` with
  `online_price`. It is not a physical Lund shelf-price context. Keep Coop's
  physical offer feeds separate.
- Owner override 2026-10-29: assign this source's ordinary prices to Stora Coop
  Lund, Coop Forum/Stora Coop Jägersro and Stora Coop Stadion as their base-price
  source. Retain exact source lineage/times and the Online Syd price label;
  keep each destination's own campaigns and exclude smaller Coop/X:-tra stores.
  This explicitly authorizes the Lund/Malmö association and beta activation.
- Owner decision 2026-12-30: every Stora Coop has ordinary prices from its own
  Coop webshop, or from its area's when it has none of its own. A smaller Coop
  has them only from a webshop of its own. The shops, their webshops and Coop's
  own evidence are in `services/fixtures/coop_webshops.json`; the collection
  queue fetches them. Every new municipality is looked up the same way before it
  goes live (`municipal_cli coop-webshops`, docs/SCALE-PLAN.md); `add` refuses
  until it is done.
- Production Coop crawling is restricted to
  `COOP_ALLOW_FULL_CRAWL=true` and `COOP_ONLINE_CONTEXT_IDS=730400`. Never
  broaden this allowlist without separately verified source and scope evidence.
  The queue has its own list: 730400 and the webshops in `coop_webshops.json`.
- Refreshes must retain valid LKG data on failure, validate candidates before
  atomic activation, report truthful source age, and use the shared operation
  lock. Never overlap a full refresh, source retry, backup or activation.
- Do not weaken freshness or quality gates to make status green. The default
  source states are FRESH under 36 h, AGING from 36 h, and STALE at 48 h.
  Per the user's 2026-10-15 price policy, these are observation-age warnings,
  not expiry dates for qualified ordinary prices. Retain base prices until a
  validated replacement; apply each campaign's actual validity dates for every
  chain. Missing/invalid provenance, source qualification and identity gates
  remain mandatory. Never renew timestamps when retaining prices.
- Never log, document or commit secrets, retailer credentials, raw receipt
  contents, cookies or browser/session identity. Do not implement challenge
  bypasses or undocumented retailer login automation.
- Preserve user work in this directory. Do not reset, clean, or remove data
  unless an exact disposable target has been verified first.
- Use Python 3.12. After relevant changes, run focused tests, Ruff and
  compileall; reuse unchanged, hash-stable verification instead of needlessly
  repeating expensive live collections. Use `-m "not slow" -n auto --dist loadfile`
  for wider local runs and leave the full suite to CI (docs/TESTING.md).

- Permanent municipal acceptance: Coop, Stora Coop and X:-tra must use the same
  official municipality parameter through discovery, store-bound collection,
  validation, OWN, PriceUniverse and refresh selection. Verify Lund and another
  municipality with the same code; distinguish live network evidence from
  retained-data tests. X:-tra publications must come from each official store's
  current source links, never a fixed Skansvägen URL or saved Lund flyer.
  Preserve every discovered/unknown/failed store in coverage and report unknown
  PDF layouts explicitly. This never expands existing user area/store choices
  or authorizes production activation or changes to the pending ICA release.
