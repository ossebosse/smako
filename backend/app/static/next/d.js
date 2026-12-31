/* Alternativ D (owner request 2026-12-25), built on Alternativ C: Matplan is a row of
   slots, one per meal. A recipe chosen on the map takes a slot; an empty slot offers a
   link of one's own, suggestions, and wishes for that meal. The week lives in saved.week
   until the purchases are worked out for all of it at once. The shops are chosen on the map
   and nowhere else (owner decision 2026-12-31); other pages point at it. What a person never or always
   wants (allergies, Ät inte ...) is on the account. Alternativ B and C stay as they are. */
(() => {
  "use strict";
  const N = window.SmakoNext, { el, button, money, S, saved, api } = N;
  N.mode.perMeal = true;
  S.storeIds = (saved.shops || []).map(s => s.id); // The rest is read with the place, see chooseStores in core.js.
  const main = document.getElementById("main"), busy = document.getElementById("busy"), accountLink = document.getElementById("account");
  let disposers = [];
  const live = (node, build) => { const draw = () => node.replaceChildren(...[build()].flat().filter(Boolean)); draw(); disposers.push(N.on(draw)); return node; };
  // Like live, but drawn again only when key() changes (a map is not rebuilt on every progress tick).
  const keyed = (node, key, build) => { let last, off = null;
    const draw = () => { const k = key(); if (k === last) return; last = k; off?.(); off = null; const made = build(); off = made?.dispose || null; node.replaceChildren(...(made?.node ? [made.node] : [])); };
    draw(); disposers.push(N.on(draw), () => off?.()); return node; };
  const planKey = () => JSON.stringify([S.plan?.plan_id, S.plan?.revision, saved.shopCode]);
  const go = hash => { if (location.hash === hash) render(); else location.hash = hash; };
  const link = (text, hash, cls) => el("a", text, cls, { href: hash });
  const plural = (n, one, many) => `${N.number(n)} ${n === 1 ? one : many}`;
  const icon = (id, cls = "icon") => { const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), use = document.createElementNS("http://www.w3.org/2000/svg", "use"); svg.setAttribute("class", cls); svg.setAttribute("aria-hidden", "true"); use.setAttribute("href", `#i-${id}`); svg.append(use); return svg; };
  function sticky(...nodes) { const bar = el("div", null, "sticky"), inner = el("div"); inner.append(...nodes); bar.append(inner); return bar; }
  function steps(at) { const bar = el("div", null, "flow", { role: "img", "aria-label": `Steg ${at} av 3` }); for (let i = 1; i <= 3; i++) bar.append(el("i", null, i <= at ? "on" : null)); return bar; }

  // ---- The plan's shops ------------------------------------------------------------
  // The plan's shops in its order; one shop priced by two contexts is one shop.
  function weekShops() {
    const b = N.basket(); if (!b) return [];
    const shops = [];
    for (const s of b.stores) {
      const same = shops.find(x => x.name === s.store_name);
      if (same) { same.ids.add(s.store_id); same.total += Number(s.subtotal); same.items += s.items.length; }
      else shops.push({ ids: new Set([s.store_id]), name: s.store_name, total: Number(s.subtotal), items: s.items.length });
    }
    return shops.map((s, i) => ({ ...s, n: i + 1 }));
  }
  const numberOf = shop => weekShops().find(w => w.ids.has(shop.store_id) || w.name === shop.name)?.n;
  // The shops where the prices are read, with their places, from the map; kept for the visit.
  const shopCache = new Map();
  function areaShops() {
    if (!S.location) return Promise.resolve([]);
    const body = { postal_code: S.location.area_postal_code, choices: N.mapChoices(), shopping: N.mapShopping() }, key = JSON.stringify(body);
    if (!shopCache.has(key)) shopCache.set(key, api("/api/store-map", body).then(d => d.stores).catch(error => { shopCache.delete(key); throw error; }));
    return shopCache.get(key);
  }
  // A small map of the week's shops, numbered in the order of the list below it.
  function weekMap({ title = "Veckans butiker", onShop } = {}) {
    const shops = weekShops(); if (!shops.length || !S.location) return null;
    const box = el("section", null, "panel week-map"), stage = el("div", null, "mini-map"), list = el("ol", null, "week-shops");
    box.append(el("h2", title), stage, list);
    for (const w of shops) {
      const li = el("li"), name = el("span", null, "week-shop"); name.append(el("b", String(w.n), "num", { "aria-hidden": "true" }), el("span", w.name)); if ([...w.ids].some(isFew)) name.append(N.onlyOffers());
      li.append(name, el("span", `${plural(w.items, "vara", "varor")} · ${money(w.total)}`, "meta")); list.append(li);
    }
    let mini = null, gone = false;
    areaShops().then(async all => {
      if (gone) return;
      const found = all.filter(s => numberOf(s));
      if (!found.length) { stage.remove(); return; }
      mini = await N.storeMap.miniMap(stage, found, { numbers: new Map(found.map(s => [s.store_id, numberOf(s)])), onTap: onShop || (s => go(`#karta/${s.store_id}`)) });
      if (gone) mini?.dispose(); else if (!mini) stage.remove();
    }).catch(() => stage.remove());
    const links = el("div", null, "links"); links.append(button("Visa på stora kartan", () => go("#karta"), "btn small")); box.append(links);
    return { node: box, dispose: () => { gone = true; mini?.dispose(); mini = null; } };
  }
  // The campaign items a recipe buys, each with a way to its shop on the map.
  function offerBadges(slot) {
    const needs = S.plan?.plan?.personal?.needs || [], b = N.basket(); if (!b) return null;
    const keys = new Set(needs.filter(n => (n.sources || []).includes(slot.id)).map(n => n.key));
    const rows = b.stores.flatMap(s => s.items.filter(i => keys.has(i.ingredient) && N.onOffer(i)).map(i => [s, i]));
    if (!rows.length) return null;
    const box = el("div", null, "offer-badges");
    for (const [store, row] of rows) {
      const line = el("p", null, "offer-badge"); line.append(el("span", "Kampanj", "tag"), el("span", `${row.product_name} på ${store.store_name}`));
      line.append(button("Visa på kartan", () => go(`#karta/${store.store_id}`), "link", { "aria-label": `Visa ${store.store_name} på kartan` })); box.append(line);
    }
    return box;
  }


  // ---- What a change did, and Ångra ------------------------------------------------
  let undo = null; // { text, max_stores }
  const totalNow = () => N.basket()?.total ?? null;
  const change = (before, after) => before == null || after == null ? "" : Math.abs(after - before) < 0.5 ? " Totalen är densamma." : ` Totalen blir ${money(after)} (${after > before ? "+" : "−"}${money(Math.abs(after - before))}).`;
  let undoBar = null;
  function showUndo() {
    undoBar?.remove(); undoBar = null; if (!undo) return;
    undoBar = el("div", null, "snack undo", { role: "status" });
    const text = el("span", undo.text), act = el("span", null, "snack-acts");
    act.append(button("Ångra", async () => { const u = undo; undo = null; undoBar?.remove();
      const before = totalNow();
      const ok = u.max_stores != null ? await N.change("Räknar om som förut", "recalculate", { max_stores: u.max_stores }) : await N.change("Ångrar ändringen", "restore_revision", { restore_revision: u.revision });
      if (ok) { undo = null; S.notice = ""; status(`Ändringen är ångrad.${change(before, totalNow())}`); } }, "snack-go"),
      button("Stäng", () => { undo = null; undoBar.remove(); }, "snack-go", { "aria-label": "Stäng meddelandet" }));
    undoBar.append(text, act); document.body.append(undoBar);
  }
  function status(text) { undoBar?.remove(); undoBar = el("div", null, "snack", { role: "status" }); undoBar.append(el("span", text), button("Stäng", () => undoBar.remove(), "snack-go")); document.body.append(undoBar); setTimeout(() => undoBar?.remove(), 6000); }
  window.addEventListener("hashchange", () => { if (!undo) { undoBar?.remove(); undoBar = null; } });

  // ---- "Allt i en butik?" -------------------------------------------------------
  function oneShop() {
    const b = N.basket(); if (!b || b.store_count < 2) return null;
    const box = el("section", null, "panel one-shop");
    const was = S.plan.request?.store_cap === "all_selected" ? "all" : S.plan.request?.max_stores;
    box.append(el("h2", "Allt i en butik?"), el("p", "Smako räknar om samma recept och varor med bara en butik, så du ser vad det kostar. Du kan ångra efteråt.", "meta"),
      button("Räkna med en butik", async () => {
        const before = totalNow(), revision = S.plan.revision;
        if (await N.change("Räknar om med en butik", "recalculate", { max_stores: 1 })) {
          const shops = weekShops();
          undo = { text: `${shops.length === 1 ? `Allt köps på ${shops[0].name}.` : `Det gick inte med en butik, så Smako använder ${shops.length}.`}${change(before, totalNow())}`, revision, max_stores: was ?? 2 };
          showUndo();
        }
      }, "btn"));
    return box;
  }

  // ---- The week: saved.week holds one row per filled slot ---------------------------
  const NO_WISH = { meal: "dinner", protein: "any", cuisines: [], organic: null, ingredients: "any", cooking: "free" };
  const PROTEINS = [["meat", "Kött", "Nöt, fläsk, lamm och vilt"], ["chicken", "Kyckling"], ["fish", "Fisk och skaldjur"], ["vegetarian", "Vegetariskt"], ["vegan", "Veganskt"]];
  const MEALS = Object.fromEntries(N.MEAL_TYPES);
  const picks = () => saved.week || (saved.week = []);
  const store = () => { N.persist(); N.emit(); };
  const planSlots = () => N.planHasRecipes() ? S.plan.plan.personal.slots.filter(s => s.recipe) : [];
  const slotOf = pick => pick.slot && planSlots().find(s => s.id === pick.slot);
  // The plan is for the place the person shops in now.
  const sameArea = () => N.planHasRecipes() && (S.plan.request?.postal_code || "") === (S.location?.area_postal_code || saved.area || "");
  // A plan made in another interface, or before this one was opened: its recipes fill the slots.
  function adopt() {
    if (N.planHasRecipes() && saved.weekPlan !== S.plan.plan_id) {
      const chosen = S.plan.request?.personal?.store_picks || [];
      saved.week = planSlots().map(s => { const pick = chosen.find(p => p.slot_id === s.id) || null, id = N.storeMap.libraryId(s.recipe);
        return { key: id || s.recipe.source?.url || s.id, name: s.recipe.name, meal_type: s.meal_type, recipe_id: id, recipe: s.recipe, base: s.recipe.design?.base_id, slot: s.id,
          pick, store_id: pick?.store_id, store: pick?.store_name, item: pick?.name }; });
      saved.weekPlan = S.plan.plan_id; saved.weekDone = "adopted"; N.persist();
    } else if (!saved.week) { saved.week = structuredClone(saved.mapPicks || []); N.persist(); }
    // Worked out before the shops were chosen on the map: still the same week, bought in the plan's shops.
    if (saved.weekDone && saved.weekDone !== "adopted" && !saved.weekDone.startsWith(WEEK_KEY) && picks().length === planSlots().length && picks().every(slotOf)) { saved.weekDone = "adopted"; N.persist(); }
  }
  N.storeMap.useList({ key: "week", before: chooseShop, bar,
    // A recipe from the map takes the empty slot, wishes and all; the next slot starts from the standard.
    added: pick => { pick.wish = { ...wishOf(null), meal: pick.meal_type }; delete saved.wish; } });

  // ---- The shops (owner decision 2026-12-31) ------------------------------------------
  // Chosen on the map: with "Handla här", or by choosing a recipe there. A campaign item is bought in the shop it was
  // chosen in; Smako compares the chosen shops for the rest. ``few``: Smako only has campaign prices from the shop.
  const contextOf = id => (S.location?.contexts || []).find(c => c.context_id === id);
  const isFew = id => Boolean((contextOf(id) || (saved.shops || []).find(s => s.id === id))?.offers_only);
  const chosen = () => (saved.shops || []).filter(s => S.storeIds.includes(s.id)).map(s => ({ id: s.id, name: s.name || "", few: isFew(s.id) }));
  const allFew = () => { const shops = chosen(); return shops.length > 0 && shops.every(s => s.few); };
  const shopsKey = () => [...S.storeIds].sort().join(" ");
  const names = shops => shops.length > 1 ? `${shops.slice(0, -1).map(s => s.name).join(", ")} och ${shops.at(-1).name}` : shops[0]?.name || "";
  const placeName = () => S.location?.municipality_name || S.location?.area_name || "";
  // Without a shop with ordinary prices the person is asked: one more shop, or a list where only the campaigns have a price.
  // The answer is for just these shops; another choice of shops asks again.
  const onlyCampaigns = () => allFew() && saved.shopAnswer?.how === "list" && saved.shopAnswer.shops === shopsKey();
  let failed = false, chosenNow = false; // The purchases could not be worked out. A shop was chosen on this visit to the map.
  // A recipe stays in the week when its shop goes, but the campaign item it was chosen for does not.
  function untie(pick) { for (const key of ["pick", "store_id", "store", "item", "offers_only"]) delete pick[key]; }
  function setShops(shops) {
    saved.shops = shops; N.chooseStores();
    const lost = picks().filter(p => p.store_id && !S.storeIds.includes(p.store_id)); lost.forEach(untie);
    delete saved.shopAnswer; failed = false; chosenNow = true; store(); return lost;
  }
  // Smako reads the prices of one place at a time.
  function askMove(shop) {
    return new Promise(resolve => {
      const { box, body, head } = sheet(`Vill du byta till ${shop.area_name}?`, "ask"), row = el("div", null, "links"); let yes = false; head.lastChild.remove();
      body.append(el("p", `Dina affärer i ${placeName()} tas bort.${picks().some(p => p.store_id) ? " Recepten finns kvar i veckan, men inte kampanjvarorna därifrån." : ""}`));
      row.append(button(`Byt till ${shop.area_name}`, () => { yes = true; box.close(); }, "btn primary"), button("Avbryt", () => box.close(), "btn")); body.append(row);
      box.addEventListener("close", () => resolve(yes), { once: true });
    });
  }
  // True when the shop is one of the person's; false when they stay with the shops they have.
  async function chooseShop(shop) {
    await N.readPlace();
    if (S.storeIds.includes(shop.store_id)) return true;
    const before = saved.shopCode, move = Boolean(shop.area_code) && shop.area_code !== S.location?.area_postal_code, had = S.storeIds.length;
    if (move) { if (had && !await askMove(shop)) return false; await N.lookup(shop.area_code, { shops: true }); }
    if (!contextOf(shop.store_id)) {
      if (move && before) await N.lookup(before, { shops: true });
      throw new Error("Smako kan inte räkna ut priser i den affären just nu. Välj en annan affär.");
    }
    setShops([...(saved.shops || []).filter(s => S.storeIds.includes(s.id)), { id: shop.store_id }]); return true;
  }
  // What the person should know afterwards, if anything.
  async function toggleShop(shop) {
    if (!S.storeIds.includes(shop.store_id)) return void await chooseShop(shop);
    return setShops((saved.shops || []).filter(s => s.id !== shop.store_id)).length ? "Recepten du valde där finns kvar i veckan, men inte kampanjvarorna." : "";
  }
  // Recipes chosen on the map before the shops were chosen there, or in another interface: their shops are the person's too.
  function keepPickShops() {
    const more = new Set(picks().map(p => p.store_id).filter(id => id && contextOf(id) && !S.storeIds.includes(id))); if (!more.size) return;
    saved.shops = [...(saved.shops || []).filter(s => S.storeIds.includes(s.id)), ...[...more].map(id => ({ id }))]; N.chooseStores();
  }
  // The shop with ordinary prices nearest to any of the chosen ones; undefined while Smako looks, null when there is none.
  let nearKey = null, near;
  function nearestWhole() {
    const key = JSON.stringify([S.location?.area_postal_code, shopsKey()]); if (key === nearKey || !S.location) return near;
    nearKey = key; near = undefined;
    const fits = id => !S.storeIds.includes(id) && contextOf(id) && !isFew(id), at = s => [s.longitude, s.latitude];
    areaShops().catch(() => []).then(all => {
      if (key !== nearKey) return;
      const from = all.filter(s => S.storeIds.includes(s.store_id) && s.latitude != null);
      const placed = from.length ? all.filter(s => fits(s.store_id) && s.latitude != null).map(s => ({ ...s, km: Math.min(...from.map(f => N.storeMap.distance(at(f), at(s)))) })) : [];
      // Without places on the map: in the order the shops lie from the person.
      const listed = (S.location?.contexts || []).filter(c => fits(c.context_id) && c.distance_km != null).map(c => ({ store_id: c.context_id, name: c.display_name, away: c.distance_km }));
      near = placed.sort((a, b) => a.km - b.km)[0] || listed.sort((a, b) => a.away - b.away)[0] || null; N.emit();
    });
    return near;
  }
  const kmText = v => v < 1 ? `${Math.max(1, Math.round(v * 10)) * 100} m` : `${N.number(Math.round(v * 10) / 10)} km`;
  const nearText = n => n === undefined ? "Smako letar efter närmaste affär med vanliga priser." : !n ? `Smako har ingen affär med vanliga priser i ${placeName()} än.`
    : `Närmaste affär med vanliga priser är ${n.name}${n.km == null ? "" : `, ${kmText(n.km)} därifrån`}.${n.approximate_from ? " De vanliga priserna där är ungefärliga." : ""}`;
  const addNearest = (n, cls) => button(`Lägg till ${n.name}`, () => { chooseShop(n).catch(N.fail); }, cls);
  const seeOnMap = n => button("Visa på kartan", () => { N.storeMap.closeSheets(); toMap(`#karta/${n.store_id}`); }, "btn small", { "aria-label": `Visa ${n.name} på kartan` });

  // To the map and back: "Klar" on the map leads to the page the person came from.
  let back = null;
  function toMap(hash = "#karta") { if (!/^#karta/.test(location.hash)) back = location.hash || "#hem"; go(hash); }
  const mapButton = (cls = "btn small", text = "Välj affärer till Smako att jämföra") => button(text, () => toMap(), cls);
  function bar() {
    const n = S.storeIds.length, recipes = upToDate() ? 0 : picks().length; if (!back && !recipes && !chosenNow) return null;
    return { text: [n ? plural(n, "affär vald", "affärer valda") : "Ingen affär vald", recipes ? `${recipes} recept` : null].filter(Boolean).join(" · "), action: back && back !== "#mat" ? "Klar" : "Visa matplan", hash: back || "#mat" };
  }

  // What the purchases were worked out for. Another answer now means that they have to be worked out again.
  const WEEK_KEY = '["affärer",';
  function weekKey() {
    const s = saved.settings, types = [...new Set(picks().map(p => p.meal_type))].sort(), food = N.myFood();
    return JSON.stringify(["affärer", picks().map(p => [p.key, p.meal_type, p.store_id]), types.map(t => [t, N.mealServings(t), N.meal(t).limits || {}]), Number(s.organic) || 0, s.surplus, s.usePantry, [...(s.staples || [])].sort(),
      [...S.storeIds].sort(), S.storeIds.length > 1 ? s.maxStores : 1, food.diet, [...food.allergies].sort(), [...food.exclusions].sort(), S.location?.area_postal_code]);
  }
  function upToDate() {
    if (!N.planHasRecipes() || saved.weekPlan !== S.plan.plan_id) return false;
    if (!S.location) return true; // The shops are not read yet.
    if (saved.weekDone === "adopted") { saved.weekDone = weekKey(); N.persist(); }
    return saved.weekDone === weekKey() && !N.itemsChanged();
  }
  // A week already worked out, here or in another interface, is not asked about again until it changes.
  const asks = () => allFew() && !onlyCampaigns() && !upToDate();
  async function workOut() {
    const ok = await N.createWeek(picks());
    failed = !ok && S.error !== "Du avbröt beräkningen.";
    if (ok) { saved.weekPlan = S.plan.plan_id; saved.weekDone = weekKey(); N.persist(); }
    render(); return ok;
  }
  // The list needs no plan: an earlier one goes, with what it had set aside in the pantry.
  async function goOnWithCampaigns() {
    const plan = S.plan;
    if (plan) { N.forgetPlan(); for (const p of picks()) delete p.slot; }
    saved.shopAnswer = { shops: shopsKey(), how: "list" }; failed = false; store(); if (picks().length || S.items.length) go("#handla");
    if (plan) { await N.releasePlan(plan); await N.refreshState(); N.emit(); }
  }
  // The two ways on, at the bottom of the page.
  const waysOn = () => { const n = nearestWhole(); return [n ? addNearest(n, "btn primary cta") : mapButton("btn primary cta", "Välj en affär till på kartan"), button("Fortsätt med bara kampanjpriser", () => void goOnWithCampaigns(), "btn cta")]; };
  // "Dina affärer": what is chosen, what it means, and always the way to the map.
  function shopsBox() {
    const shops = chosen(), box = el("section", null, "panel shops-note", { "aria-label": "Dina affärer" }), whole = shops.filter(s => !s.few), few = shops.filter(s => s.few), n = allFew() ? nearestWhole() : null;
    const say = (text, cls = "meta", attrs) => box.append(el("p", text, cls, attrs));
    box.append(el("h2", "Dina affärer"));
    if (few.length || shops.length > 1) {
      const list = el("ul", null, "my-shops"), most = 6;
      for (const s of shops.slice(0, most)) { const li = el("li"); li.append(el("span", s.name)); if (s.few) li.append(N.onlyOffers()); list.append(li); }
      if (shops.length > most) list.append(el("li", `och ${plural(shops.length - most, "affär", "affärer")} till`)); box.append(list);
    }
    if (!shops.length) say("Välj en eller flera affärer på kartan, så räknar Smako ut vad maten kostar där.");
    else if (allFew()) {
      if (onlyCampaigns()) say("Du har valt att fortsätta med bara kampanjpriser. Hela inköpslistan visas, men bara kampanjvarorna har pris.");
      else { say(`Smako har bara kampanjpriser från ${names(shops)}. ${nearText(n)}`); say("Du kan lägga till den, eller fortsätta med bara kampanjpriser. Då visas hela inköpslistan, men bara kampanjvarorna har pris."); }
      const row = el("div", null, "links"); if (n) { if (onlyCampaigns()) row.append(addNearest(n, "btn small")); row.append(seeOnMap(n)); box.append(row); }
    }
    else if (shops.length === 1) say(`Allt köps på ${shops[0].name}.`);
    else {
      say(few.length ? `Smako har bara kampanjpriser från ${names(few)}. Resten ${whole.length > 1 ? "köps där det är billigast av de andra" : `köps på ${whole[0].name}`}.` : "Smako jämför priserna i dem och letar upp det billigaste.");
      if (picks().some(p => p.pick)) say("Kampanjvarorna köps i affären där du valde receptet.");
    }
    if (failed && shops.length) say("Saknas någon vara i dina affärer? Lägg till en affär på kartan, så provar Smako igen.", "hint warn", { role: "status" });
    box.append(mapButton()); return box;
  }

  // ---- The list where only the campaigns have a price ------------------------------------
  // The recipe is kept with the pick, so the list can be read again in a shop without a connection.
  const reading = new WeakMap();
  function plainRecipe(pick) {
    const servings = N.mealServings(pick.meal_type), had = reading.get(pick); if (had?.servings === servings) return had.recipe;
    const recipe = N.pickedRecipe(pick, servings).then(r => { pick.recipe = r; N.persist(); return r; });
    recipe.catch(() => reading.delete(pick)); reading.set(pick, { servings, recipe }); return recipe;
  }
  const plainName = name => String(name || "").replace(/ \[\d+\]$/, "");
  const roundUp = (q, unit) => unit === "st" ? Math.ceil(q - 0.01) : q < 10 ? Math.ceil(q * 10 - 0.01) / 10 : Math.ceil(q - 0.01);
  // Recipes weigh eggs; in a shop they are counted. An ordinary egg (size M) without its shell, as in the pantry.
  const EGG_G = 51;
  const plainAmount = r => r.name.toLowerCase() === "ägg" && r.unit === "g" ? `${Math.ceil(r.quantity / EGG_G - 0.05)} st` : N.amount(roundUp(r.quantity, r.unit), r.unit);
  // Everything the recipes need, each food once: { rows, home, pantry, offers }. ``offers``: campaign goods no row stands for.
  function plainRows(week, recipes) {
    const staples = new Set(N.staplesAtHome()), rows = new Map(), home = new Set(), pantry = new Set(), offers = [], food = N.myFood(), loose = [];
    week.forEach((pick, i) => {
      const wanted = plainName(pick.pick?.ingredient).toLowerCase(), offer = pick.item ? `Kampanj: ${pick.item} på ${pick.store}` : null; let told = !offer;
      for (const item of recipes[i].ingredients || []) {
        const name = plainName(item.name), low = name.toLowerCase(), key = `${low}|${item.unit}`;
        if (staples.has(low)) { home.add(name); continue; }
        const row = rows.get(key) || { name, unit: item.unit, quantity: 0, recipes: new Set(), offers: new Set() }; rows.set(key, row);
        row.quantity += Number(item.quantity); row.recipes.add(pick.name);
        if (offer && low === wanted) { row.offers.add(offer); told = true; }
      }
      for (const u of recipes[i].unpriced || []) loose.push({ name: u.text || u.name, quantity: null, recipes: new Set([pick.name]), offers: new Set() });
      if (!told) offers.push(offer);
    });
    // As in a plan with prices: the pantry's own foods, in the same unit, unless something has to be avoided.
    if (saved.settings.usePantry && !food.allergies.length && !food.exclusions.length) for (const item of S.state?.items || []) {
      const row = rows.get(`${item.name.toLowerCase()}|${item.unit}`), left = Number(item.available ?? item.quantity);
      if (!row || item.unusable || item.food === false || ["cooked_drained", "preserved_drained"].includes(item.form) || !(left > 0)) continue;
      row.quantity -= left; pantry.add(row.name);
    }
    return { rows: [...rows.values()].filter(r => r.quantity > 0.001).concat(loose), home: [...home], pantry: [...pantry], offers };
  }
  const plainKey = () => JSON.stringify([picks().map(p => [p.key, p.name, N.mealServings(p.meal_type)]), N.staplesAtHome(), saved.settings.usePantry, S.state?.revision, S.state?.items?.map(i => i.available), S.items.map(i => [i.id, i.query, i.quantity]), S.storeIds, S.location?.area_postal_code, N.myFood()]);
  // What the campaigns on the list cost, from the server; the last answer is kept for a shop without a connection.
  async function campaignPrices(week, recipes, rows) {
    const known = rows.filter(r => r.quantity != null), /* Those without an amount come last, so the places are the same. */ own = week.map((p, i) => p.recipe_id ? null : recipes[i]).filter(Boolean);
    const body = { postal_code: S.location?.area_postal_code || saved.area, choices: N.mapChoices(), store_ids: S.storeIds, rows: known.map(r => ({ name: r.name, unit: r.unit, quantity: r.quantity })),
      recipe_ids: week.map(p => p.recipe_id).filter(Boolean), recipes: own, extras: S.items, picks: week.filter(p => p.pick).map(p => ({ store_id: p.pick.store_id, product_key: p.pick.product_key })) };
    const key = JSON.stringify([body.store_ids, body.rows, body.recipe_ids, body.extras.map(e => [e.id, e.quantity]), body.choices]);
    try { const data = await api("/api/store-map/campaign-prices", body); if (data.ready) { saved.listPrices = { key, data }; N.persist(); } return data; }
    catch (error) {
      if (saved.listPrices?.key !== key) throw error;
      const today = new Date().toLocaleDateString("sv-SE"), still = p => !p.valid_to || p.valid_to >= today, { data } = saved.listPrices;
      return { ...data, rows: data.rows.filter(still), extras: data.extras.filter(still) };
    }
  }
  const shortDay = iso => { const [, m, d] = iso.split("-"); return `${Number(d)}/${Number(m)}`; };
  const priceText = p => `${p.member ? "Medlemspris" : "Kampanj"}: ${[p.name, p.amount].filter(Boolean).join(", ")} på ${p.store_name}${p.deal ? ` · ${p.deal.packages} för ${money(p.deal.price)}, du behöver ${p.deal.needed}` : p.packages > 1 ? ` · ${p.packages} förpackningar` : ""}${p.valid_to ? ` · t.o.m. ${shortDay(p.valid_to)}` : ""}`;
  function plainList() {
    const box = el("div", null, "stores"), week = [...picks()], done = new Set(saved.listPicked || []);
    // prices: null while they are read, false when they cannot be.
    const draw = (recipes, prices) => {
      const { rows, home, pantry, offers } = plainRows(week, recipes), progress = el("p", null, "picked", { role: "status" }), section = el("section", null, "store plain"), ids = [];
      const found = prices ? [...prices.rows, ...prices.extras].filter(p => !p.deal) : [], priceOf = new Map((prices?.rows || []).map(p => [rows[p.row], p])), ownPrice = new Map((prices?.extras || []).map(p => [p.extra, p]));
      const update = () => { progress.textContent = `${ids.filter(id => done.has(id)).length} av ${plural(ids.length, "vara", "varor")} plockade`; };
      const line = (id, name, note, price, offer = null) => {
        const row = el("label", null, "line"), check = el("input", null, null, { type: "checkbox" }), text = el("span", null, "line-text"); ids.push(id);
        check.checked = done.has(id); row.classList.toggle("is-picked", check.checked);
        check.addEventListener("change", () => { if (check.checked) done.add(id); else done.delete(id); row.classList.toggle("is-picked", check.checked); saved.listPicked = [...done]; N.persist(); update(); });
        if (price) offer = priceText(price);
        text.append(el("span", name, "line-name"), el("span", note, "line-note")); if (offer) { row.classList.add("is-offer"); text.append(el("span", offer, "line-offer")); }
        row.append(check, text); if (price && !price.deal) row.append(el("span", `${price.estimated ? "ca " : ""}${money(price.total)}`, "line-price")); section.append(row);
      };
      for (const [key, label] of N.AISLES) {
        const here = rows.filter(r => N.aisle({ ingredient: r.name, product_name: r.name }) === key).sort((a, b) => a.name.localeCompare(b.name, "sv")); if (!here.length) continue;
        section.append(el("p", label, "aisle"));
        for (const r of here) { const amount = r.quantity == null ? null : plainAmount(r);
          line(`${r.name.toLowerCase()}|${amount}`, N.capital(r.name), [amount, week.length > 1 ? `till ${N.listed([...r.recipes])}` : null].filter(Boolean).join(" · "), priceOf.get(r), r.offers.size ? N.listed([...r.offers]) : null); }
      }
      if (S.items.length) { section.append(el("p", "Egna varor", "aisle")); for (const r of S.items) line(`own|${r.id}|${r.quantity}`, N.capital(r.query), r.purchase_units ? `${N.number(r.quantity)} förp.` : N.amount(r.quantity, r.unit), ownPrice.get(r.id)); }
      update();
      const total = found.reduce((sum, p) => sum + p.total, 0), about = found.some(p => p.estimated) ? "ca " : "";
      const summary = prices === null ? "Hämtar kampanjpriserna." : prices === false ? "Kampanjpriserna går inte att hämta just nu." : !prices.ready ? "Smako letar upp kampanjpriserna. Det tar ungefär en minut."
        : !found.length ? "Ingen av varorna har kampanjpris i dina affärer just nu, så listan har inga priser." : `${found.length} av ${plural(ids.length, "vara", "varor")} är på kampanj och kostar ${about}${money(total)}. Resten har inget pris.`;
      box.replaceChildren(el("p", summary, "campaign-sum", { role: "status" }), progress, section, ...[offers.length ? `${N.listed(offers)}. Smako hittar inte varan bland ingredienserna.` : null, home.length ? `Har du hemma, behöver inte köpas: ${home.join(", ")}.` : null,
        pantry.length ? `Det du har i skafferiet är avdraget: ${pantry.join(", ")}.` : null].filter(Boolean).map(text => el("p", text, "hint")));
      return rows;
    };
    let gone = false;
    const load = () => { box.replaceChildren(el("p", "Hämtar recepten.", "hint", { role: "status" }));
      Promise.all(week.map(plainRecipe)).then(async recipes => {
        const rows = draw(recipes, null);
        for (;;) {
          let prices = false; try { prices = await campaignPrices(week, recipes, rows); } catch (_) { /* Said above the list. */ }
          if (gone) return; draw(recipes, prices); if (!prices || prices.ready) return;
          await new Promise(resolve => setTimeout(resolve, 8000)); if (gone) return;
        }
      }).catch(error => box.replaceChildren(el("p", error.message, "hint warn", { role: "status" }), button("Försök igen", load, "btn small"))); };
    load(); return { node: box, dispose: () => { gone = true; } };
  }

  // ---- One slot ----------------------------------------------------------------------
  // The wishes of a filled slot, or of the empty one (``pick`` null). A kind of dish the account's diet rules out is not asked for.
  function wishOf(pick) {
    const w = { ...NO_WISH, ...((pick ? pick.wish : saved.wish) || {}), ...(pick ? { meal: pick.meal_type } : {}) };
    return N.slotProteins().includes(w.protein) ? w : { ...w, protein: "any" };
  }
  const organicOf = w => Number(w.organic ?? saved.settings.organic) || 0;
  function wishText(w, first = MEALS[w.meal]) {
    const parts = [first];
    if (w.protein !== "any") parts.push(N.pickedLabel(PROTEINS, w.protein).toLowerCase());
    if (w.cuisines.length) parts.push(N.CUISINES.filter(([v]) => w.cuisines.includes(v)).map(([, l]) => l.toLocaleLowerCase("sv")).join(", "));
    if (w.cooking !== "free") parts.push(N.pickedLabel(N.COOK, w.cooking).toLowerCase());
    if (w.ingredients !== "any") parts.push(`${N.pickedLabel(N.INGREDIENTS, w.ingredients).toLowerCase()} ingredienser`);
    if (organicOf(w)) parts.push(`${organicOf(w)} % ekologiskt`);
    return parts.join(" · ");
  }
  const askText = w => wishText(w, `Visa förslag för ${N.MEAL_TYPES.find(([t]) => t === w.meal)[3]}`);
  function put(pick, target) {
    const at = target ? picks().indexOf(target) : -1;
    pick.wish = { ...wishOf(target), meal: pick.meal_type };
    if (at >= 0) saved.week = picks().map((p, i) => i === at ? pick : p); else { picks().push(pick); delete saved.wish; }
    store();
  }
  const full = () => picks().length >= N.limit("recipes", 21);
  function sheet(title, cls = "") {
    const box = el("dialog", null, `sheet ${cls}`, { "aria-label": title }), head = el("div", null, "dialog-head"), body = el("div", null, "sheet-body"), off = [];
    head.append(el("h2", title), button("Stäng", () => box.close(), "btn small quiet")); box.append(head, body); document.body.append(box);
    const leave = () => box.close(); window.addEventListener("hashchange", leave);
    box.addEventListener("close", () => { window.removeEventListener("hashchange", leave); off.forEach(f => f()); box.remove(); }, { once: true });
    box.addEventListener("click", event => { if (event.target === box) box.close(); });
    box.showModal(); return { box, head, body, off };
  }
  // "Vad är du sugen på?": what this one meal should be. It steers the suggestions of the slot.
  function openWish(pick = null, onDone = null) {
    const { box, head, body, off } = sheet("Vad är du sugen på?", "wish"); head.lastChild.textContent = onDone ? "Klar" : "Stäng";
    const change = fields => { const next = { ...wishOf(pick), ...fields }; if (pick) pick.wish = next; else saved.wish = next; N.persist(); draw(); N.emit(); };
    const draw = () => {
      const w = wishOf(pick), had = [...body.querySelectorAll("button")].indexOf(document.activeElement), allowed = N.slotProteins(), any = ["any", "Spelar ingen roll"];
      const kitchens = el("fieldset", null, "choice"), row = el("div", null, "chips"); kitchens.append(el("legend", "Matkök"), row);
      row.append(button("Alla", () => change({ cuisines: [] }), "chip", { "aria-pressed": String(!w.cuisines.length) }));
      for (const [value, label] of N.CUISINES) row.append(button(label, () => change({ cuisines: w.cuisines.includes(value) ? w.cuisines.filter(c => c !== value) : [...w.cuisines, value] }), "chip", { "aria-pressed": String(w.cuisines.includes(value)) }));
      body.replaceChildren(
        allowed.length ? N.choice("Protein", [any, ...PROTEINS.filter(([v]) => allowed.includes(v))], w.protein, protein => change({ protein })) : el("p", "Ditt kostval på kontot är veganskt, så alla förslag är veganska.", "hint"),
        kitchens,
        N.choice("Ekologiskt", N.ORGANIC, organicOf(w), organic => change({ organic })), el("p", "Styr förslagen till den här rutan. Andelen för hela inköpslistan väljer du under Ekologiskt i matplanen.", "hint"),
        N.choice("Antal ingredienser", N.INGREDIENTS, w.ingredients, ingredients => change({ ingredients })),
        N.choice("Tid i köket", N.COOK, w.cooking, cooking => change({ cooking })),
        ...(pick ? [] : [N.choice("Måltid", N.MEAL_TYPES.map(([v, l]) => [v, l]), w.meal, meal => change({ meal }))]),
        button(onDone ? "Klar" : "Visa förslag", () => { box.close(); if (!onDone) openPick(pick); }, "btn primary cta"));
      if (had >= 0) body.querySelectorAll("button")[had]?.focus();
    };
    draw(); if (onDone) off.push(onDone);
  }
  const kindOf = row => row.fish ? "Fisk" : row.vegetarian ? "Vegetariskt" : null;
  // With only campaign prices the sum would be another shop's.
  const about = row => [allFew() ? null : `Ca ${Math.round(row.adds.total)} kr till`, kindOf(row), row.total_minutes ? `${row.total_minutes} min` : null, ...(row.likes || []).map(t => `Du gillar ${t}`)].filter(Boolean).join(" · ");
  const NUTRITION = [["kcal", "kcal"], ["protein_g", "g protein"], ["carbs_g", "g kolhydrater"], ["fat_g", "g fett"]];
  const nutritionOf = row => row.nutrition ? `Per portion, uppskattat: ${NUTRITION.filter(([k]) => row.nutrition[k] != null).map(([k, unit]) => `${Math.round(row.nutrition[k])} ${unit}`).join(" · ")}` : "";
  // "Välj recept": a link of one's own, or a suggestion that fits the wishes. ``target``: a filled slot whose recipe is swapped.
  function openPick(target = null) {
    const { box, body, off } = sheet(target ? "Byt recept" : "Välj recept", "suggestions pick-sheet");
    const others = () => picks().filter(p => p !== target);
    const form = el("form", null, "paste"), field = el("label", "Klistra in en receptlänk", "field"), url = el("input", null, null, { type: "url", inputmode: "url", maxlength: "2000", placeholder: "https://www.ica.se/recept/…", autocomplete: "off" }), told = el("p", null, "hint", { role: "status" });
    field.append(url); form.append(field, el("button", "Hämta", "btn", { type: "submit" }), told); form.noValidate = true;
    form.addEventListener("submit", event => {
      event.preventDefault(); const link = url.value.trim();
      if (!/^https?:\/\/\S+\.\S+/i.test(link)) { told.textContent = "Klistra in hela länken, den börjar med https://."; return; }
      told.textContent = "";
      N.linkRecipe(null, { url: link, onPick: recipe => {
        const key = recipe.source?.url || link; if (others().some(p => p.key === key)) { told.textContent = "Det receptet finns redan i veckan."; return; }
        put({ key, name: recipe.name, meal_type: wishOf(target).meal, recipe_id: null, recipe, about: recipe.source ? `Från ${recipe.source.site}` : "" }, target); box.close();
      } });
    });
    const wishes = el("div", null, "wish-row"), list = el("div", null, "suggest-list"), note = el("p", null, "hint", { role: "status" });
    const map = el("p", null, "hint"); map.append("Du kan också välja recept till kampanjvaror på ", link("kartan", "#karta"), ".");
    let seen = [], shown = [], turn = 0, homeless = false;
    // Loading is easy to see: in italics with a moving bar, and how far it is when the server knows.
    const loading = (text, percent = null) => {
      const bar = el("span", null, percent == null ? "load-bar" : "load-bar known", { "aria-hidden": "true" }), fill = el("i"); if (percent != null) fill.style.width = `${percent}%`; bar.append(fill);
      note.className = "loading"; note.replaceChildren(el("em", percent == null ? text : `${text} ${percent} % klart.`), bar); more.hidden = true;
    };
    const tellNote = (...parts) => { note.className = "hint"; note.replaceChildren(...parts); };
    const more = button("Visa andra förslag", () => { seen = [...seen, ...shown].slice(-200); void load(); }, "btn small"); more.hidden = true;
    const card = dish => N.withSizes(dish, { draw: sized, note: s => allFew() ? null : `ca ${Math.round(s.adds.total)} kr` });
    const sized = (row, sizes) => {
      const c = el("article", null, "suggest"), t = el("div"), home = row.from_pantry.map(i => i.name), facts = nutritionOf(row);
      t.append(el("h3", row.name), el("p", about(row), "meta")); if (facts) t.append(el("p", facts, "meta"));
      if (home.length) t.append(el("p", `Använder ${home.join(", ")} från skafferiet`, "fits"));
      if (sizes) t.append(sizes);
      c.append(t, button("Välj", () => { put({ key: row.recipe_id, name: row.name, meal_type: wishOf(target).meal, recipe_id: row.recipe_id, recipe: null, base: row.base_id, size: row.size || null, about: about(row) }, target); box.close(); }, "btn small primary", { "aria-label": `Välj ${N.sizedName(row)}` })); return c;
    };
    async function load(fresh = true) {
      const mine = ++turn; if (fresh) loading("Smako letar rätter som passar …"); let data;
      try { data = await api("/api/personal/suggestions", { ...N.slotChoices(wishOf(target), others()), skip: [...seen, ...(target?.base ? [target.base] : [])] }); }
      catch (error) { if (mine === turn) tellNote(error.message); return; }
      if (mine !== turn || !list.isConnected) return;
      if (!data.ready) { loading(data.progress == null ? "Smako räknar fram priserna. Det tar någon minut …" : "Smako räknar fram priserna. Det tar någon minut.", data.progress ?? null); setTimeout(() => { if (mine === turn && list.isConnected) void load(false); }, 4000); return; }
      if (!data.suggestions.length) { more.hidden = true; if (!seen.length) list.replaceChildren(); tellNote(seen.length ? "Det finns inga fler förslag." : "Inga rätter passar just nu. Ändra vad du är sugen på eller välj fler affärer på kartan."); return; }
      tellNote(...(allFew() ? ["Förslagen visas utan pris, eftersom Smako bara har kampanjpriser från dina affärer."] : [])); shown = data.suggestions.map(s => s.base_id); list.replaceChildren(...data.suggestions.map(card)); more.hidden = false;
    }
    const again = () => { wishes.replaceChildren(el("span", askText(wishOf(target))), button("Ändra", () => openWish(target, again), "btn small", { "aria-label": "Ändra vad du är sugen på" })); seen = []; shown = []; list.replaceChildren(); homeless = !S.storeIds.length;
      if (homeless) tellNote(button("Välj en affär på kartan", () => { box.close(); toMap(); }, "link"), " först, så visar Smako förslag."); else void load(); };
    off.push(N.on(() => { if (homeless && S.storeIds.length) again(); }));
    body.append(form, el("h3", "Förslag"), wishes, list, note, more, map); again();
  }
  function emptySlot() {
    const card = el("article", null, "slot-empty", { "aria-label": "Tom ruta i matplanen" }), text = el("p", null, "slot-text"), acts = el("div", null, "slot-acts"), w = wishOf(null);
    text.append("Välj recept från ", link("kartan", "#karta"), " eller tryck här");
    acts.append(button("Välj recept", () => openPick(), "btn small primary"), button("Vad är du sugen på?", () => openWish(), "btn small"));
    card.append(text, acts); if (saved.wish && JSON.stringify(w) !== JSON.stringify(NO_WISH)) card.append(el("p", wishText(w), "meta"));
    card.addEventListener("click", event => { if (!event.target.closest("a,button")) openPick(); });
    return card;
  }
  // What became of the campaign item the recipe was chosen for, when it is not bought as chosen.
  function pickNote(slot) {
    const r = (S.plan?.plan?.personal?.checks?.store_picks || []).find(p => p.slot_id === slot.id); if (!r || r.status === "bought") return null;
    return el("p", r.status === "other_product" ? `${r.name} passade inte receptet. Smako köper ${r.bought || "en annan vara"}${r.bought_store ? ` på ${r.bought_store}` : ""}.`
      : r.status === "not_needed" ? `Receptet behöver inte köpa ${r.name}.` : `${r.name} går inte att köpa på ${r.store_name} i den mängd receptet behöver, så Smako valde en annan vara.`, "hint");
  }
  function filledSlot(pick, day) {
    const slot = slotOf(pick), acts = el("div", null, "recipe-actions"); let card;
    if (slot) card = N.recipeCard({ ...slot, day }, { actions: false, extra: s => { const box = el("div"); box.append(...[offerBadges(s), pickNote(s)].filter(Boolean)); return box.childElementCount ? box : null; } });
    else {
      card = el("article", null, "recipe"); const more = el("details", null, "recipe-more");
      card.append(el("p", `Dag ${day} · ${MEALS[pick.meal_type]}`, "eyebrow"), el("h3", pick.name), el("p", [N.sizeName(pick), pick.item ? `${pick.item} köps på ${pick.store}` : pick.about].filter(Boolean).join(" · "), "meta")); if (pick.item && isFew(pick.store_id)) card.append(N.onlyOffers());
      more.append(el("summary", "Visa receptet"));
      more.addEventListener("toggle", async () => { if (!more.open || more.childElementCount > 1) return;
        const wait = el("p", "Hämtar receptet.", "hint", { role: "status" }); more.append(wait);
        try { const recipe = pick.recipe || (await api(`/api/recipe-library/${encodeURIComponent(pick.recipe_id)}?servings=${N.mealServings(pick.meal_type)}`)).recipe; wait.replaceWith(...N.recipeDetails(recipe, true)); }
        catch (error) { wait.textContent = error.message; } });
      card.append(more);
    }
    card.classList.add("slot");
    acts.append(button("Byt recept", () => openPick(pick), "btn small", { "aria-label": `Byt ${pick.name}` }), button("Ta bort", () => { saved.week = picks().filter(p => p !== pick); store(); }, "btn small quiet", { "aria-label": `Ta bort ${pick.name}` }));
    card.append(acts); return card;
  }
  // Drawn again when the week or the plan changes, not on every progress tick (an open recipe stays open).
  const slotsKey = () => JSON.stringify([picks().map(p => [p.key, p.slot, p.store_id, p.store_id && isFew(p.store_id)]), S.plan?.plan_id, S.plan?.revision, saved.wish, saved.settings.organic, N.limit("recipes", 21), N.slotProteins(), N.signedIn(), planSlots().map(s => N.ratings[s.recipe.design?.base_id])]);
  function slotsView() {
    const box = el("section", null, "slots", { "aria-label": "Veckans måltider" }), days = {};
    for (const p of picks()) box.append(filledSlot(p, days[p.meal_type] = (days[p.meal_type] || 0) + 1));
    if (!full()) box.append(emptySlot());
    else if (N.guest()) { const p = el("p", `Som gäst får du ${N.guest().recipes} recept. `, "hint"); p.append(link("Skapa ett konto", "#konto"), " för att få fler."); box.append(p); }
    return { node: box };
  }

  // ---- Choices for the whole week, under the slots ---------------------------------------
  const typesInUse = () => N.MEAL_TYPES.map(([t]) => t).filter(t => t === "dinner" || t === wishOf(null).meal || picks().some(p => p.meal_type === t));
  function weekChoices() {
    const groups = Object.fromEntries(N.moreChoices().map(g => [g.key, g])), types = typesInUse();
    const portions = { title: "Portioner", summary: () => types.map(t => types.length > 1 ? `${MEALS[t]} ${N.mealServings(t)}` : String(N.mealServings(t))).join(" · "), build: () => typesInUse().map(t => {
      const n = N.mealServings(t), max = N.limit("servings", 8), row = el("div", null, "portion-row"), stepper = el("div", null, "stepper"), to = v => { N.meal(t).servings = v; store(); };
      stepper.append(button("−", () => to(n - 1), "step", { "aria-label": `Färre portioner till ${MEALS[t].toLowerCase()}`, disabled: n <= 1 }), el("span", String(n), "step-value"), button("+", () => to(n + 1), "step", { "aria-label": `Fler portioner till ${MEALS[t].toLowerCase()}`, disabled: n >= max }));
      row.append(el("span", MEALS[t]), stepper); return row; }) };
    const limits = { title: "Näringsvärden", still: true, summary: () => N.nutritionSummary(types), build: () => [N.nutritionView(types)] };
    // Only when there is something to choose between.
    const stores = S.storeIds.length < 2 ? null : { title: "Högst antal affärer", summary: () => saved.settings.maxStores === 1 ? "1 affär" : N.pickedLabel(N.STORES, saved.settings.maxStores),
      build: () => [N.choice("Högst antal affärer", N.STORES, saved.settings.maxStores, v => N.set("maxStores", v)), el("p", "Smako väljer bland dina affärer. En affär till används bara när du sparar minst 10 kr på det.", "hint")] };
    const pantry = { ...groups.pantry, build: () => [...groups.pantry.build(), N.staplesChoice()] };
    return [portions, limits, stores, groups.organic, groups.surplus, pantry].filter(Boolean);
  }
  const weekRows = () => live(el("section", null, "rows", { "aria-label": "Val för hela veckan" }), () => weekChoices().map((group, i) => {
    const row = button(null, () => openChoice(i), "row", { "aria-label": `${group.title}: ${group.summary()}` });
    row.append(el("span", group.title, "row-title"), el("span", group.summary(), "row-value"), icon("chev", "icon sm")); return row; }));
  function openChoice(index) {
    const group = weekChoices()[index], { head, body, off } = sheet(group.title, "week-choice"); head.lastChild.textContent = "Klar"; head.lastChild.className = "btn small primary";
    const draw = () => { const had = [...body.querySelectorAll("button")].indexOf(document.activeElement); body.replaceChildren(...weekChoices()[index].build()); if (had >= 0) body.querySelectorAll("button")[had]?.focus(); };
    draw(); if (!group.still) off.push(N.on(draw));
  }
  function nextStep() {
    if (picks().length && upToDate()) return button("Till handlingslistan", () => go("#handla"), "btn primary cta");
    if (!S.storeIds.length) return mapButton("btn primary cta", "Välj affärer på kartan");
    if (!picks().length) return button("Välj ett recept först", () => {}, "btn primary cta", { disabled: true });
    if (asks()) return waysOn();
    if (onlyCampaigns()) return button("Visa inköpslistan", () => go("#handla"), "btn primary cta");
    return button(N.planHasRecipes() ? "Räkna om inköpen" : "Räkna ut inköpen", () => void workOut(), "btn primary cta");
  }

  // ---- On the map: beside "Lägg till", a recipe can take a filled slot --------------------
  function adder(row, { offer, shop, external, status: told }) {
    const type = row.meal_type || "dinner", same = picks().filter(p => p.meal_type === type), key = row.recipe_id || row.url;
    if (!same.length || picks().some(p => p.key === key)) return null;
    const box = el("div", null, "add-week"), choose = el("div", null, "swap-list"); choose.hidden = true;
    const take = async (pick, recipe = null) => { const from = pick.name; if (!await chooseShop(shop)) return; N.storeMap.closeSheets(); put(N.storeMap.pickOf(recipe ? { ...row, name: recipe.name } : row, offer, shop, recipe), pick); status(`${recipe?.name || row.name} ersätter ${from}.`); };
    const sayWhy = error => { told.textContent = error.message; };
    box.append(button("Byt mot ett recept i veckan", () => {
      if (!choose.hidden) { choose.hidden = true; return; }
      choose.replaceChildren(el("p", "Vilket recept ska bytas ut?", "hint"), ...picks().filter(p => p.meal_type === type).map((p, i) => button(`Dag ${i + 1}: ${p.name}`, () => external ? N.linkRecipe(null, { url: row.url, draft: row.read?.draft || null, onPick: recipe => void take(p, recipe).catch(sayWhy) }) : void take(p).catch(sayWhy), "btn small quiet swap-one")));
      choose.hidden = false; choose.querySelector("button")?.focus();
    }, "btn small", { "aria-label": `Byt ett recept i veckan mot ${row.name}` }), choose);
    return box;
  }

  // Under "Handla här" in a chosen shop, when none of the chosen shops has ordinary prices.
  function mapNote(shop) {
    if (!S.storeIds.includes(shop.store_id) || !allFew()) return null;
    const n = nearestWhole(), box = el("div", null, "map-note"), row = el("div", null, "links");
    box.append(el("p", `${nearText(n)} Utan en sådan affär får bara kampanjvarorna pris.`)); if (n) { row.append(addNearest(n, "btn small"), seeOnMap(n)); box.append(row); } return box;
  }
  const priceNote = shop => shop.offers_only && !N.mapShopping(shop.area_code).store_ids ? "Smako har bara kampanjpriser från den här affären. Övriga varor är räknade med priser från andra affärer i närheten." : null;
  // The postcode moves the map, nothing else.
  function mapPlace() {
    const form = el("form", null, "map-place"), input = el("input", null, null, { "aria-label": "Postnummer", inputmode: "numeric", autocomplete: "postal-code", maxlength: "6", placeholder: "Postnummer", value: saved.postcode || "" }), told = el("p", null, "hint", { role: "status" });
    const show = el("button", "Visa", "btn small", { type: "submit" }); form.noValidate = true; form.append(input, show);
    if (saved.postcode) form.append(button("Alla orter", () => { saved.postcode = null; N.persist(); N.emit(); }, "btn small quiet")); form.append(told);
    form.addEventListener("submit", async event => { event.preventDefault(); show.disabled = true; told.textContent = "Letar affärer."; try { await N.lookup(input.value); told.textContent = ""; } catch (error) { told.textContent = error.message; } show.disabled = false; });
    return form;
  }

  // ---- Mina matval, on the account -----------------------------------------------------
  function foodSection() {
    const box = el("section", null, "panel food-section", { id: "matval" }); box.append(el("h2", "Mina matval"));
    if (N.signedIn()) { box.append(el("p", "Gäller i matplanen, på kartan och i alla förslag. Sparas på ditt konto.", "meta"), N.foodView({ all: true })); return { node: box }; }
    box.append(el("p", "Med ett konto kan du ange vad ni äter, allergier, det du inte äter, det du gillar extra och vilka rätter Smako ska föreslå. Logga in eller skapa ett konto ovan.", "meta"));
    // Chosen earlier as a guest: still kept to, and said so, or an allergy would be forgotten or hidden.
    const f = N.myFood(), s = saved.settings, before = [f.diet !== "mixed" ? N.pickedLabel(N.DIETS, f.diet) : null, f.allergies.length ? `Allergier: ${f.allergies.join(", ")}` : null, f.exclusions.length ? `Äter inte: ${f.exclusions.join(", ")}` : null,
      s.likes.length ? `Gillar extra: ${s.likes.join(", ")}` : null, s.popularity !== "popular" ? N.pickedLabel(N.POPULARITY, s.popularity) : null].filter(Boolean);
    if (before.length) { const told = el("p", null, "hint", { role: "status" }), list = el("ul", null, "before"); before.forEach(t => list.append(el("li", t)));
      box.append(el("p", "Det här valde du tidigare i den här webbläsaren. Det gäller fortfarande:"), list, button("Ta bort de här valen", async () => {
        if (!confirm("Ta bort valen? Smako tar då inte längre hänsyn till dem, inte heller till allergier.")) return;
        try { await N.saveFood({ diet: "mixed", cooking: f.cooking, allergies: [], exclusions: [], likes: [], popularity: "popular" }); s.likes = []; s.popularity = "popular"; store(); } catch (error) { told.textContent = error.message; } }, "btn small"), told); }
    return { node: box };
  }
  const foodKey = () => N.signedIn() ? "member" : JSON.stringify(["guest", N.myFood(), saved.settings.likes, saved.settings.popularity]);

  const screens = {
    hem() {
      const head = el("div"); head.append(el("h1", "Vad vill du göra?"), el("p", "Smako jämför priserna i affärerna du väljer på kartan och visar var du handlar vad.", "lead"));
      const ways = el("div", null, "ways");
      const way = (title, note, hash, cls = "") => { const a = el("a", null, `way ${cls}`, { href: hash }), text = el("span"), g = el("span", null, "way-go"); text.append(el("span", title, "way-title"), el("span", note, "way-note")); g.append(icon("chev")); a.append(text, g); return a; };
      ways.append(way("Välj recept på kartan", "Välj affärer, se deras kampanjer och lägg recept på dem i veckan.", "#karta", "main"),
        way("Planera veckans mat", "Fyll en ruta per måltid med förslag eller egna recept.", "#mat"),
        way("Skriv en inköpslista", "Lägg till det du behöver. Smako letar upp de butiker där hela listan blir billigast.", "#lista"));
      const current = live(el("div"), () => { const n = picks().length, b = N.basket(); if (!n && !b) return null; const p = el("section", null, "panel"), plain = onlyCampaigns(), done = !n || upToDate();
        p.append(el("p", "Din vecka", "eyebrow"), el("h2", n ? `${plural(n, "recept", "recept")}${done || plain ? " och inköpslista" : ""}` : "Din inköpslista"), el("p", plain ? "Bara kampanjvarorna har pris." : done && b ? `${N.totalText()} i ${plural(b.store_count, "butik", "butiker")}` : "Räkna ut inköpen i matplanen för att se priset.", "meta"));
        const row = el("div", null, "links"); if (n) row.append(link(done || plain ? "Visa recepten" : "Till matplanen", "#mat")); if (plain) row.append(link("Handla", "#handla")); else if (done && b) row.append(link("Visa på kartan", "#karta"), link("Handla", "#handla")); p.append(row); return p; });
      const navRow = (title, value, hash) => { const a = el("a", null, "row", { href: hash }); a.append(el("span", title, "row-title"), el("span", value, "row-value"), icon("chev", "icon sm")); return a; };
      const mine = live(el("section", null, "rows"), () => [navRow("Mina matval", N.signedIn() ? N.foodText() : "Finns med ett konto", "#matval"), navRow("Skafferi", N.pantrySummary(), "#skafferi"), navRow(N.signedIn() ? "Mitt konto" : "Logga in eller skapa konto", "", "#konto")]);
      return [head, current, ways, mine];
    },
    lista() {
      const head = el("div"); head.append(el("h1", "Inköpslista"), el("p", "Skriv varan som du brukar säga den. Vill du ha ett visst märke väljer du en bestämd vara.", "lead"));
      const cta = live(el("div"), () => {
        const week = picks().length, n = S.items.length;
        if ((n || week) && !S.storeIds.length) return mapButton("btn primary cta", "Välj affärer på kartan");
        if ((n || week) && asks()) return waysOn();
        if ((n || week) && onlyCampaigns()) return button("Visa inköpslistan", () => go("#handla"), "btn primary cta");
        const nodes = [week ? button("Räkna ut recepten och mina varor", async () => { if (await workOut()) go("#handla"); }, "btn primary cta")
          : button(n ? `Hitta billigaste affärerna för ${n} ${n === 1 ? "vara" : "varor"}` : "Lägg till en vara först", async () => { if (await N.calculateList()) go("#handla"); }, "btn primary cta", { disabled: !n })];
        if (week) nodes.push(button("Räkna bara mina varor, utan recepten", async () => { if (await N.calculateList()) go("#handla"); }, "btn quiet small", { disabled: !n }));
        return nodes;
      });
      return [head, N.itemsEditor(), live(el("div"), shopsBox), sticky(cta)];
    },
    mat() {
      const head = live(el("div"), () => [el("h1", "Veckans mat"), el("p", !picks().length ? "Välj recept på kartan eller fyll rutorna här. En ny ruta kommer när du har fyllt den förra." : upToDate() ? `Recepten och dina egna varor kostar ${N.totalText()}.` : !S.storeIds.length ? "Välj affärer på kartan för att se vad recepten kostar." : asks() ? "Lägg till en affär med vanliga priser, eller fortsätt med bara kampanjpriser." : onlyCampaigns() ? "Inköpslistan är klar. Bara kampanjvarorna har pris." : N.planHasRecipes() ? "Veckan har ändrats. Räkna om inköpen för att se det nya priset." : "Räkna ut inköpen när du är klar med recepten.", "lead")]);
      const all = el("section", null, "more"); all.append(el("h2", "För hela veckan"), weekRows());
      const own = live(el("section", null, "panel"), () => [el("h2", "Egna varor"), el("p", S.items.length ? `${plural(S.items.length, "egen vara", "egna varor")} räknas ihop med recepten.` : "Behöver du något mer än maten? Lägg till det i inköpslistan, så räknas allt ihop.", "meta"), link(S.items.length ? "Ändra egna varor" : "Lägg till egna varor", "#lista")]);
      const restart = live(el("div", null, "links"), () => picks().length || S.plan ? button("Börja om", () => void N.startOver(), "btn small quiet") : null);
      void N.loadRatings(planSlots().map(s => s.recipe.design?.base_id));
      return [live(el("div"), () => steps(upToDate() || onlyCampaigns() ? 2 : 1)), head, live(el("div"), () => picks().length && asks() ? shopsBox() : null), keyed(el("div"), slotsKey, slotsView), live(el("div"), () => picks().length && asks() ? null : shopsBox()), all, live(el("div"), () => upToDate() ? N.usedView() : null),
        keyed(el("div"), () => `${planKey()}${upToDate()}`, () => upToDate() ? weekMap() : null), own, restart, sticky(live(el("div", null, "next-step"), nextStep))];
    },
    handla() {
      if (onlyCampaigns()) {
        const head = el("div"); head.append(el("h1", "Handla"), el("p", "Bara kampanjvarorna har pris. Bocka av det du har plockat.", "lead"));
        if (!picks().length && !S.items.length) return [head, el("p", "Listan är tom. Välj recept eller lägg till egna varor.", "hint")];
        return [steps(3), head, keyed(el("div"), plainKey, plainList), live(el("div"), shopsBox), live(el("div", null, "links"), () => picks().length ? button("Till recepten", () => go("#mat"), "btn small") : null)];
      }
      if (!S.plan) { const head = el("div"); head.append(el("h1", "Handla"), el("p", "Här hamnar din handlingslista, uppdelad per butik, när du har räknat ut en inköpslista eller veckans mat.", "lead")); const ways = el("div", null, "links"); ways.append(link("Skriv en inköpslista", "#lista"), link("Planera veckans mat", "#mat")); return [head, ways]; }
      const head = live(el("div"), () => { const b = N.basket(); if (!b) return null; const box = el("div", null, "total"), text = el("div"); text.append(el("h1", "Handla"), el("p", `${plural(b.store_count, "butik", "butiker")} · det billigaste vi hittade för hela listan`, "meta")); box.append(text, el("strong", N.totalText())); return box; });
      const changed = live(el("div"), () => { const week = picks().length > 0; if (!S.plan || (week ? upToDate() : !N.itemsChanged())) return null;
        const p = el("section", null, "panel"); p.append(el("p", week ? "Du har ändrat veckan eller dina varor sedan listan räknades ut." : "Du har ändrat dina varor sedan listan räknades ut."), link(week ? "Räkna om i Matplan" : "Räkna om i Inköpslista", week ? "#mat" : "#lista")); return p; });
      const after = live(el("div"), () => S.plan ? N.afterShopping({ onPantry: () => go("#skafferi") }) : null);
      const tools = el("div", null, "links"); tools.append(button("Börja om", () => void N.startOver(), "btn quiet small"));
      // Tapping a shop on the small map opens its part of the list.
      const toList = s => { const n = numberOf(s), part = [...document.querySelectorAll(".stores details.store")][n - 1]; if (part) { part.open = true; part.scrollIntoView({ behavior: "smooth", block: "start" }); } };
      return [N.planHasRecipes() ? steps(3) : null, head, changed, live(el("div"), () => N.usedView()), keyed(el("div"), planKey, () => weekMap({ title: "Butikerna i ordning", onShop: toList })), live(el("div"), () => oneShop()), live(el("div"), () => N.storesView()), after, tools];
    },
    karta(arg) {
      const panel = live(el("div", null, "week-panel"), () => {
        const n = picks().length; if (!n) return null;
        const done = upToDate() && sameArea(), b = N.basket(), box = el("section", null, "panel"), list = el("ul", null, "week-meals"), row = el("div", null, "links"), days = {};
        for (const p of picks()) list.append(el("li", `${MEALS[p.meal_type]} ${days[p.meal_type] = (days[p.meal_type] || 0) + 1}: ${p.name}`));
        row.append(button("Matplanen", () => go("#mat"), "btn small")); if (done || onlyCampaigns()) row.append(button("Handla", () => go("#handla"), "btn small primary"));
        box.append(el("p", "Din vecka", "eyebrow"), el("h2", done ? `${N.totalText()} i ${plural(b.store_count, "butik", "butiker")}` : plural(n, "valt recept", "valda recept")), list,
          el("p", done ? "De gröna siffrorna på kartan visar i vilken ordning du handlar." : onlyCampaigns() ? "Inköpslistan med kampanjpriserna finns under Handla." : "Räkna ut inköpen i Matplan när du har valt klart.", "hint"), row);
        return box;
      });
      // A shop in another place than the postcode is looked up on the map of every shop.
      const everywhere = Boolean(arg && contextOf(arg) && saved.postcode !== saved.shopCode);
      const map = N.storeMap.screen({ offer: { adder }, shops: { has: id => S.storeIds.includes(id), toggle: toggleShop, note: mapNote, priceNote, place: mapPlace }, everywhere, week: { panel, numberOf: s => upToDate() && sameArea() ? numberOf(s) : null, focus: arg || null } }); disposers.push(map.dispose);
      let postcode = saved.postcode; disposers.push(N.on(() => { if (saved.postcode !== postcode) { postcode = saved.postcode; setTimeout(render); } }));
      return [map.node];
    },
    // The map and Hem point at the person's own choices, which are on the account.
    matval: () => screens.konto(),
    skafferi() {
      const head = el("div"); head.append(el("h1", "Skafferi"), el("p", "Det du har hemma. Recepten använder det först, så du handlar mindre.", "lead"));
      return [head, N.pantryView()];
    },
    konto() {
      const head = el("div"); head.append(el("h1", "Konto"));
      return [head, N.accountView({ onPantry: () => go("#skafferi") }), keyed(el("div"), foodKey, foodSection), N.aboutLinks()];
    },
  };

  function render() {
    for (const off of disposers) off(); disposers = [];
    for (const node of main.querySelectorAll(".items")) node.dispose?.();
    // #karta/<shop> opens the map with that shop.
    if (!/^#karta/.test(location.hash)) { back = null; chosenNow = false; }
    const [name, arg] = (location.hash || "#hem").slice(1).split("/"), screen = screens[name] ? name : "hem";
    document.body.classList.toggle("on-map", screen === "karta");
    main.replaceChildren(live(el("div"), () => N.errorView()), ...screens[screen](arg ? decodeURIComponent(arg) : undefined).flat().filter(Boolean));
    for (const tab of [...document.querySelectorAll(".tabs a")]) { if (tab.dataset.tab === screen) tab.setAttribute("aria-current", "page"); else tab.removeAttribute("aria-current"); }
    if (screen === "matval") document.getElementById("matval")?.scrollIntoView(); else window.scrollTo(0, 0);
  }
  function chrome() {
    accountLink.textContent = N.accountLabel();
    N.showBusy(busy);
    const tab = document.querySelector('.tabs a[data-tab="lista"]'); tab.querySelector(".badge")?.remove();
    if (S.items.length) tab.append(el("span", String(S.items.length), "badge", { "aria-label": `${S.items.length} ${S.items.length === 1 ? "vara" : "varor"}` }));
  }
  window.addEventListener("hashchange", render);
  N.on(chrome);
  N.start().then(() => N.keepTyped(() => { adopt(); keepPickShops(); render(); chrome(); }));
  adopt();
  render(); chrome();
})();
