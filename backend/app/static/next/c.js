/* Alternativ C (owner request 2026-12-19): the tabs with the map and the meal
   plan joined. The map shows the week's shops and the week itself; recipes
   chosen there wait in Matplan with the suggestions until the purchases are worked
   out once (or take a meal's place at once), and that can be undone; the plan marks its campaign items and shows its shops on a small map;
   Handla numbers the shops on a map and asks "Allt i en butik?"; the place is
   chosen on a map. */
(() => {
  "use strict";
  const N = window.SmakoNext, { el, button, money, S, saved, api } = N;
  const main = document.getElementById("main"), busy = document.getElementById("busy"), placeButton = document.getElementById("place"), accountLink = document.getElementById("account"), dialog = document.getElementById("place-dialog");
  let disposers = [];
  const live = (node, build) => { const draw = () => node.replaceChildren(...[build()].flat().filter(Boolean)); draw(); disposers.push(N.on(draw)); return node; };
  // Like live, but drawn again only when key() changes (a map is not rebuilt on every progress tick).
  const keyed = (node, key, build) => { let last, off = null;
    const draw = () => { const k = key(); if (k === last) return; last = k; off?.(); off = null; const made = build(); off = made?.dispose || null; node.replaceChildren(...(made?.node ? [made.node] : [])); };
    draw(); disposers.push(N.on(draw), () => off?.()); return node; };
  const planKey = () => JSON.stringify([S.plan?.plan_id, S.plan?.revision, saved.postcode]);
  const go = hash => { if (location.hash === hash) render(); else location.hash = hash; };
  const link = (text, hash, cls) => el("a", text, cls, { href: hash });
  const plural = (n, one, many) => `${N.number(n)} ${n === 1 ? one : many}`;
  const icon = (id, cls = "icon") => { const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), use = document.createElementNS("http://www.w3.org/2000/svg", "use"); svg.setAttribute("class", cls); svg.setAttribute("aria-hidden", "true"); use.setAttribute("href", `#i-${id}`); svg.append(use); return svg; };
  function sticky(...nodes) { const bar = el("div", null, "sticky"), inner = el("div"); inner.append(...nodes); bar.append(inner); return bar; }
  const placeFirst = () => button("Välj var du handlar", openPlace, "btn primary cta");
  const placeRow = () => live(el("div"), () => { if (!S.location) { const p = el("section", null, "panel"); p.append(el("h2", "Var handlar du?"), N.postcodeBox()); return p; } const row = button(null, openPlace, "row", { "aria-label": `Var du handlar: ${N.placeText()}` });
    row.append(el("span", "Var du handlar", "row-title"), el("span", N.placeText(), "row-value"), icon("chev", "icon sm")); const box = el("section", null, "rows"); box.append(row); return box; });
  function steps(at) { const bar = el("div", null, "flow", { role: "img", "aria-label": `Steg ${at} av 3` }); for (let i = 1; i <= 3; i++) bar.append(el("i", null, i <= at ? "on" : null)); return bar; }
  function choiceRows() {
    return live(el("section", null, "rows", { "aria-label": "Fler val" }), () => N.moreChoices().map(group => {
      const row = button(null, () => openChoice(group), "row", { "aria-label": `${group.title}: ${group.summary()}` });
      row.append(el("span", group.title, "row-title"), el("span", group.summary(), "row-value"), icon("chev", "icon sm")); return row;
    }));
  }
  function openChoice(group) {
    const sheet = el("dialog", null, "sheet", { "aria-labelledby": "choice-title" }), head = el("div", null, "dialog-head"), body = el("div", null, "sheet-body");
    head.append(el("h2", group.title, null, { id: "choice-title" }), button("Klar", () => sheet.close(), "btn small primary"));
    const draw = () => body.replaceChildren(...group.build()); draw(); const off = N.on(draw);
    sheet.append(head, body); document.body.append(sheet);
    sheet.addEventListener("close", () => { off(); sheet.remove(); }, { once: true });
    sheet.addEventListener("click", event => { if (event.target === sheet) sheet.close(); });
    sheet.showModal();
  }

  // ---- The week ------------------------------------------------------------
  const slots = () => [...(S.plan?.plan?.personal?.slots || [])].filter(s => s.recipe).sort((a, b) => a.day - b.day);
  // The map's recipes are bought where the plan is: a plan for another place cannot take them.
  const sameArea = () => N.planHasRecipes() && (S.plan.request?.postal_code || "") === (S.location?.area_postal_code || saved.postcode || "");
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
  // The area's shops with their places, from the map; kept for the visit.
  const shopCache = new Map();
  function areaShops() {
    if (!saved.postcode) return Promise.resolve([]);
    const body = { postal_code: saved.postcode, choices: N.mapChoices(), shopping: N.mapShopping() }, key = JSON.stringify(body);
    if (!shopCache.has(key)) shopCache.set(key, api("/api/store-map", body).then(d => d.stores).catch(error => { shopCache.delete(key); throw error; }));
    return shopCache.get(key);
  }
  // A small map of the week's shops, numbered in the order of the list below it.
  function weekMap({ title = "Veckans butiker", onShop } = {}) {
    const shops = weekShops(); if (!shops.length || !saved.postcode) return null;
    const box = el("section", null, "panel week-map"), stage = el("div", null, "mini-map"), list = el("ol", null, "week-shops");
    box.append(el("h2", title), stage, list);
    for (const w of shops) {
      const li = el("li"), name = el("span", null, "week-shop"); name.append(el("b", String(w.n), "num", { "aria-hidden": "true" }), el("span", w.name));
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

  // ---- A recipe from the map into the week (with undo) -------------------------
  let undo = null; // { text, revision, max_stores }
  const totalNow = () => N.basket()?.total ?? null;
  const change = (before, after) => before == null || after == null ? "" : Math.abs(after - before) < 0.5 ? " Totalen är densamma." : ` Totalen blir ${money(after)} (${after > before ? "+" : "−"}${money(Math.abs(after - before))}).`;
  async function recipeOf(pick, servings) {
    if (!pick.recipe_id) { const r = structuredClone(pick.recipe); if (r.servings !== servings) { for (const i of r.ingredients) i.quantity = Math.max(0.01, Math.round(i.quantity * servings / r.servings * 100) / 100); r.servings = servings; } return r; }
    return (await api(`/api/recipe-library/${encodeURIComponent(pick.recipe_id)}?servings=${servings}`)).recipe;
  }
  async function intoWeek(pick, slot = null) {
    N.storeMap.closeSheets();
    const before = totalNow(), revision = S.plan.revision, type = slot?.meal_type || pick.meal_type;
    let recipe; try { recipe = await recipeOf(pick, N.planServings(type)); } catch (error) { S.error = error.message; N.emit(); return; }
    const picked = pick.pick ? { store_pick: pick.pick } : {};
    const ok = slot ? await N.change("Byter recept och räknar om inköpen", "edit", { slot_id: slot.id, recipe, ...picked })
      : await N.change("Lägger till receptet och räknar om inköpen", "add_recipe", { meal_type: type, recipe, ...picked });
    if (!ok) return;
    undo = { text: `${pick.name} ${slot?.recipe ? `ersätter ${slot.recipe.name}` : "ligger i veckan"}.${change(before, totalNow())}`, revision }; showUndo();
    if ((location.hash || "").startsWith("#karta")) render(); // The week's shops may have changed.
  }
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
  // Beside the map's own "Lägg till", which collects recipes until the purchases are worked out in Matplan.
  function adder(row, { offer, shop, external, status: told }) {
    const type = row.meal_type || "dinner", same = sameArea() ? slots().filter(s => s.meal_type === type) : [];
    if (!same.length) return null;
    const box = el("div", null, "add-week");
    const take = async slot => {
      if (!external) return intoWeek(N.storeMap.pickOf(row, offer, shop), slot);
      await external(recipe => intoWeek(N.storeMap.pickOf({ ...row, name: recipe.name }, offer, shop, recipe), slot));
    };
    const swap = button("Byt mot ett recept i veckan", () => {
      if (choose.hidden === false) { choose.hidden = true; return; }
      choose.replaceChildren(el("p", "Vilket recept ska bytas ut?", "hint"), ...same.map(s => button(`Dag ${s.day}: ${s.recipe.name}`, () => void take(s).catch(error => { told.textContent = error.message; }), "btn small quiet swap-one")));
      choose.hidden = false; choose.querySelector("button")?.focus();
    }, "btn small", { "aria-label": `Byt ett recept i veckan mot ${row.name}` });
    const choose = el("div", null, "swap-list"); choose.hidden = true; box.append(swap, choose);
    return box;
  }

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

  // ---- "Var handlar du?" on a map ---------------------------------------------
  function openPlace() {
    const head = el("div", null, "dialog-head"); head.append(el("h2", "Var handlar du?", null, { id: "place-title" }), button("Klar", () => dialog.close(), "btn small primary"));
    const body = el("div", null, "sheet-body"), stage = el("div", null, "mini-map picker"), hint = el("p", "Tryck på en butik på kartan för att välja den eller ta bort den.", "hint"), list = el("div");
    let mini = null, shown = null;
    // Choosing a shop only changes its pin; a new postcode draws the map again.
    const mark = () => mini?.pins.forEach((e, id) => { const on = S.storeIds.includes(id); e.classList.toggle("chosen", on); e.setAttribute("aria-pressed", String(on)); });
    const drawMap = async () => {
      const key = saved.postcode; if (key === shown) return void mark(); shown = key;
      mini?.dispose(); mini = null; stage.replaceChildren();
      if (!S.location) { stage.hidden = hint.hidden = true; return; }
      stage.hidden = hint.hidden = false;
      try {
        const all = await areaShops(); if (!dialog.open) return;
        mini = await N.storeMap.miniMap(stage, all, { chosen: new Set(S.storeIds), interactive: true, locate: true, onTap: toggle });
        if (!mini) stage.hidden = hint.hidden = true;
      } catch (_) { stage.hidden = hint.hidden = true; }
    };
    const toggle = shop => {
      const ids = new Set(S.storeIds);
      if (ids.has(shop.store_id)) { if (ids.size === 1) return; ids.delete(shop.store_id); } else ids.add(shop.store_id);
      saved.storeMode = "specific"; saved.storeIds = [...ids]; N.chooseStores(); N.emit();
    };
    const stores = N.moreChoices().find(g => g.key === "stores");
    const draw = () => { list.replaceChildren(el("h4", "Butiker att jämföra"), N.storePicker(), ...(stores ? [(() => { const cap = el("div", null, "store-cap"); cap.append(...stores.build()); return cap; })()] : [])); void drawMap(); };
    body.append(N.postcodeBox(), stage, hint, list);
    draw(); const off = N.on(draw);
    dialog.replaceChildren(head, body);
    dialog.addEventListener("close", () => { off(); mini?.dispose(); }, { once: true }); dialog.showModal();
  }

  // ---- The chosen dishes, before the purchases are worked out (owner decision 2026-12-23) ----
  let weekNote = ""; // What filling or swapping could not do.
  const planning = () => N.planHasRecipes() && !screens.mat.editing; // Adding to the plan, not making a new one.
  const madePlan = () => { weekNote = ""; screens.mat.editing = false; go("#mat"); render(); };
  const say = text => { weekNote = text; N.emit(); };
  async function swapPick(pick) {
    try {
      const row = await N.anotherMeal(pick, N.storeMap.picks(), planning());
      if (!row) return say(`Det finns inget annat förslag i stället för ${pick.name}.`);
      weekNote = ""; N.storeMap.swapPick(pick.key, { ...row, about: about(row) });
    } catch (error) { say(error.message); }
  }
  async function addWaiting(rows) {
    const before = totalNow(), revision = S.plan.revision, text = rows.length === 1 ? `${rows[0].name} ligger i veckan.` : `${rows.length} recept ligger i veckan.`;
    if (!await N.addPicks(rows, N.storeMap.removePick)) return false;
    undo = { text: `${text}${change(before, totalNow())}`, revision }; setTimeout(showUndo); return true;
  }
  const mapPicks = () => live(el("div"), () => N.storeMap.picksPanel({ onDone: madePlan, swap: swapPick, note: weekNote, add: addWaiting, fresh: !planning() && sameArea(), full: !N.emptyMeals(N.storeMap.picks()).length }));
  // The one button at the bottom: fill the empty meals, or work out the purchases.
  let filling = ""; // What the button says while the week is being filled.
  function nextStep() {
    if (!S.location) return placeFirst();
    const picks = N.storeMap.picks(), empty = N.emptyMeals(picks).reduce((sum, [, n]) => sum + n, 0);
    if (!empty) return picks.length ? button("Räkna ut inköpen", async () => { if (await N.createFromPicks(picks)) { for (const p of [...picks]) N.storeMap.removePick(p.key); madePlan(); } }, "btn primary cta") : button("Välj minst en måltid", () => {}, "btn primary cta", { disabled: true });
    if (filling) return button(filling, () => {}, "btn primary cta", { disabled: true });
    const label = picks.length ? `Fyll på med ${empty} förslag` : `Fyll veckan med ${empty} förslag`;
    const tell = text => { filling = text; N.emit(); };
    return button(label, async () => {
      S.error = ""; tell("Letar rätter som passar");
      try {
        const { rows, missing, likes } = await N.fillMeals(picks, () => tell("Räknar fram priserna, det tar någon minut"));
        filling = "";
        for (const row of rows) N.storeMap.addRow({ ...row, about: about(row) });
        const lines = [];
        if (missing) lines.push(rows.length ? `Smako hittade bara ${plural(rows.length, "rätt", "rätter")} som passar dina val.` : `Inga rätter passar ${fits()} just nu.`);
        for (const l of likes) lines.push(l.status === "not_available" ? `Ingen middag med ${l.term} passar dina val.` : `${N.capital(l.term)} fick inte plats bland middagarna.`);
        say(lines.join(" ")); if (!rows.length) { S.error = lines[0]; N.emit(); }
        document.querySelector(rows.length ? ".picks" : ".error")?.scrollIntoView({ behavior: "smooth", block: "start" });
      } catch (error) { filling = ""; S.error = error.message; N.emit(); window.scrollTo(0, 0); }
    }, "btn primary cta");
  }

  // ---- Suggestions that fit what is chosen (owner decision 2026-12-22) ------------
  // Nobody gets a whole week made from nothing: a few dishes at a time, with what each costs to add.
  const kindOf = row => row.fish ? "Fisk" : row.vegetarian ? "Vegetariskt" : null;
  const about = row => [`Ca ${Math.round(row.adds.total)} kr till`, kindOf(row), row.total_minutes ? `${row.total_minutes} min` : null, ...(row.likes || []).map(t => `Du gillar ${t}`)].filter(Boolean).join(" · ");
  const NUTRITION = [["kcal", "kcal"], ["protein_g", "g protein"], ["carbs_g", "g kolhydrater"], ["fat_g", "g fett"]];
  const nutritionOf = row => row.nutrition ? `Per portion, uppskattat: ${NUTRITION.filter(([k]) => row.nutrition[k] != null).map(([k, unit]) => `${Math.round(row.nutrition[k])} ${unit}`).join(" · ")}` : "";
  const limited = (type = "dinner") => Object.keys(N.suggestionChoices(type).limits).length > 0;
  const fits = () => limited() ? "dina matval, näringsvärden och butiker" : "dina matval och butiker";
  const rules = () => [limited() ? "Rätterna håller dina gränser för näringsvärden." : null, Number(saved.settings.organic) ? `Priset räknar med minst ${saved.settings.organic} % ekologiskt.` : null].filter(Boolean).join(" ");
  // A list to choose from: ``body()`` is what to ask, ``use(row)`` what a choice does.
  function suggestList({ body, use, label, name, seen }) {
    const list = el("div", null, "suggest-list"), note = el("p", "Letar rätter som passar.", "hint", { role: "status" });
    const card = dish => N.withSizes(dish, { draw: sized, note: s => `ca ${Math.round(s.adds.total)} kr` });
    const sized = (row, sizes) => {
      const c = el("article", null, "suggest"), t = el("div"), home = row.from_pantry.map(i => i.name), facts = nutritionOf(row);
      t.append(el("h3", row.name), el("p", about(row), "meta")); if (facts) t.append(el("p", facts, "meta"));
      if (home.length) t.append(el("p", `Använder ${home.join(", ")} från skafferiet`, "fits"));
      if (sizes) t.append(sizes);
      c.append(t, button(label, () => use(row), "btn small primary", { "aria-label": name(row) })); return c;
    };
    async function load() {
      note.textContent = "Letar rätter som passar."; let data;
      try { data = await api("/api/personal/suggestions", { ...body(), skip: seen.bases }); }
      catch (error) { note.textContent = N.isLostPlan(error) ? "" : error.message; if (N.isLostPlan(error)) N.fail(error); return; }
      if (!list.isConnected) return;
      if (!data.ready) { note.textContent = "Smako räknar fram priserna. Det tar någon minut."; setTimeout(() => { if (list.isConnected) void load(); }, 8000); return; }
      if (!data.suggestions.length) { note.textContent = seen.bases.length ? "Det finns inga fler förslag." : `Inga rätter passar ${fits()} just nu.`; more.hidden = true; return; }
      note.textContent = ""; list.replaceChildren(...data.suggestions.map(card)); more.hidden = false;
      seen.shown = data.suggestions.map(s => s.base_id);
    }
    const more = button("Visa andra förslag", () => { seen.bases = [...seen.bases, ...(seen.shown || [])].slice(-200); void load(); }, "btn small"); more.hidden = true;
    setTimeout(() => void load()); // When the page has the list.
    return [list, note, more];
  }
  // "Byt recept" in the plan: choose among suggestions, then the purchases are worked out once.
  function swapSlot(slot) {
    const dialog = el("dialog", null, "sheet suggestions", { "aria-label": "Välj ett annat recept" }), type = slot.meal_type;
    dialog.append(el("h2", slot.recipe ? `Byt ut ${slot.recipe.name}` : "Välj ett recept"), el("p", ["Priset är ungefär vad rätten lägger till bredvid veckans andra recept.", rules()].filter(Boolean).join(" "), "meta"),
      ...suggestList({ body: () => ({ ...N.suggestionChoices(type, true), swap_slot: slot.id }), seen: { bases: [] }, label: "Välj", name: row => `Välj ${row.name}`,
        use: row => { dialog.close(); void intoWeek({ ...row, meal_type: type, pick: null }, slot); } }), button("Avbryt", () => dialog.close(), "btn quiet"));
    dialog.addEventListener("close", () => dialog.remove()); document.body.append(dialog); dialog.showModal();
  }
  const seen = { key: null, bases: [] };
  function suggestions() {
    const planned = planning(), chosen = N.storeMap.picks();
    if (!S.location || (planned && !sameArea())) return null;
    const box = el("section", null, "panel suggestions");
    box.append(el("h2", planned || chosen.length ? "Förslag som passar dina recept" : "Förslag att välja bland"),
      el("p", planned || chosen.length ? "Priset är ungefär vad rätten lägger till, när skafferiet och det som blir över från dina recept har räknats bort." : "Priset är ungefär vad det kostar att handla rätten. Skafferiet är borträknat.", "meta"));
    if (rules()) box.append(el("p", rules(), "meta"));
    const start = suggestKey(); if (seen.key !== start) { seen.key = start; seen.bases = []; }
    box.append(...suggestList({ seen, label: "Lägg till", name: row => `Lägg till ${row.name}`, use: row => N.storeMap.addRow({ ...row, about: about(row) }),
      body: () => ({ ...N.suggestionChoices("dinner", planned), ...N.suggestionWeek(chosen) }) }));
    return { node: box };
  }
  const suggestKey = () => JSON.stringify([planning() && [S.plan.plan_id, S.plan.revision], N.storeMap.picks().map(p => p.key), S.location?.area_postal_code, S.location && N.suggestionChoices("dinner", planning()), S.state?.revision]);
  const suggested = () => keyed(el("div"), suggestKey, suggestions);

  const screens = {
    hem() {
      const head = el("div"); head.append(el("h1", "Vad vill du göra?"), el("p", "Smako jämför priserna i butikerna nära dig och visar var du handlar vad.", "lead"));
      const ways = el("div", null, "ways");
      const way = (title, note, hash, cls = "") => { const a = el("a", null, `way ${cls}`, { href: hash }), text = el("span"), g = el("span", null, "way-go"); text.append(el("span", title, "way-title"), el("span", note, "way-note")); g.append(icon("chev")); a.append(text, g); return a; };
      ways.append(way("Planera veckans mat", "Få recept efter dina val och en inköpslista för alltihop.", "#mat", "main"),
        way("Kampanjer på kartan", "Se butikerna nära dig och lägg recept på det som är nedsatt direkt i veckan.", "#karta"),
        way("Skriv en inköpslista", "Lägg till det du behöver. Smako letar upp de butiker där hela listan blir billigast.", "#lista"));
      const current = live(el("div"), () => { if (!S.plan) return null; const p = el("section", null, "panel"), b = N.basket(), n = slots().length;
        p.append(el("p", "Din vecka", "eyebrow"), el("h2", n ? `${plural(n, "recept", "recept")} och inköpslista` : "Din inköpslista"), el("p", `${N.totalText()} i ${plural(b.store_count, "butik", "butiker")}`, "meta"));
        const row = el("div", null, "links"); if (n) row.append(link("Visa recepten", "#mat")); row.append(link("Visa på kartan", "#karta"), link("Handla", "#handla")); p.append(row); return p; });
      const navRow = (title, value, hash) => { const a = el("a", null, "row", { href: hash }); a.append(el("span", title, "row-title"), el("span", value, "row-value"), icon("chev", "icon sm")); return a; };
      const mine = live(el("section", null, "rows"), () => [(() => { const row = button(null, openPlace, "row", { "aria-label": `Var du handlar: ${N.placeText()}` }); row.append(el("span", "Var du handlar", "row-title"), el("span", N.placeText(), "row-value"), icon("chev", "icon sm")); return row; })(), navRow("Mina matval", N.foodText(), "#matval"), navRow("Skafferi", N.pantrySummary(), "#skafferi"), navRow(N.signedIn() ? "Mitt konto" : "Logga in eller skapa konto", "", "#konto")]);
      return [head, current, ways, mine];
    },
    lista() {
      const head = el("div"); head.append(el("h1", "Inköpslista"), el("p", "Skriv varan som du brukar säga den. Vill du ha ett visst märke väljer du en bestämd vara.", "lead"));
      const cta = live(el("div"), () => {
        const withRecipes = N.planHasRecipes(), n = S.items.length;
        if (n && !S.location) return placeFirst();
        const m = button(withRecipes ? "Räkna om planen med mina varor" : n ? `Hitta billigaste butikerna för ${n} ${n === 1 ? "vara" : "varor"}` : "Lägg till en vara först", async () => { if (await (withRecipes ? N.updateListInPlan() : N.calculateList())) go("#handla"); }, "btn primary cta", { disabled: !n });
        const nodes = [m];
        if (withRecipes) nodes.push(button("Räkna bara mina varor, utan recepten", async () => { if (await N.calculateList()) go("#handla"); }, "btn quiet small", { disabled: !n }));
        return nodes;
      });
      return [head, placeRow(), N.itemsEditor(), N.recipeSearch(), sticky(cta)];
    },
    mat() {
      if (N.planHasRecipes() && !screens.mat.editing) {
        const head = el("div"); head.append(el("h1", "Din matplan"), live(el("p", null, "lead"), () => document.createTextNode(`${N.totalText()} för recepten och dina egna varor.`)));
        const links = el("div", null, "links"); links.append(button("Ändra val och skapa en ny plan", () => { screens.mat.editing = true; render(); }, "btn small"), button("Hitta recept på kartan", () => go("#karta"), "btn small quiet"), button("Börja om", () => void N.startOver(), "btn small quiet"));
        return [steps(2), head, mapPicks(), live(el("div"), () => N.storeMap.pickNotes()), live(el("div"), () => N.usedView()), keyed(el("div"), planKey, () => weekMap()), links, live(el("div"), () => N.recipesView({ extra: offerBadges, swap: swapSlot })), suggested(), N.recipeSearch(), sticky(button("Till handlingslistan", () => go("#handla"), "btn primary cta"))];
      }
      const head = el("div"); head.append(el("h1", "Planera veckans mat"), el("p", "Välj recept själv eller fyll veckan med förslag. Byt det du inte vill ha och räkna sedan ut inköpen.", "lead"));
      const meals = live(el("div"), () => N.settings("meals")), basic = live(el("section", null, "panel"), () => N.settings("basic"));
      const more = el("section", null, "more"); more.append(el("h2", "Fler val"), choiceRows());
      const own = live(el("section", null, "panel"), () => [el("h2", "Egna varor"), el("p", S.items.length ? `${S.items.length} egna varor räknas ihop med recepten.` : "Behöver du något mer än maten? Lägg till det i inköpslistan, så räknas allt ihop.", "meta"), link(S.items.length ? "Ändra egna varor" : "Lägg till egna varor", "#lista")]);
      const fromMap = el("section", null, "panel"); fromMap.append(el("h2", "Börja med kampanjerna"), el("p", "Välj recept till det som är nedsatt nära dig. Smako fyller på resten av veckan efter dina val.", "meta"), link("Öppna kartan", "#karta"));
      const cta = live(el("div"), nextStep);
      const nodes = [steps(1), head, placeRow(), mapPicks(), suggested(), meals, basic, live(el("div"), () => N.foodNote()), fromMap, more, own, N.recipeSearch(), sticky(cta)];
      if (N.planHasRecipes()) nodes.splice(1, 0, button("‹ Tillbaka till recepten", () => { screens.mat.editing = false; render(); }, "btn quiet small"));
      return nodes;
    },
    handla() {
      if (!S.plan) { const head = el("div"); head.append(el("h1", "Handla"), el("p", "Här hamnar din handlingslista, uppdelad per butik, när du har räknat ut en inköpslista eller skapat en matplan.", "lead")); const ways = el("div", null, "links"); ways.append(link("Skriv en inköpslista", "#lista"), link("Planera veckans mat", "#mat")); return [head, ways]; }
      const head = live(el("div"), () => { const b = N.basket(), box = el("div", null, "total"), text = el("div"); text.append(el("h1", "Handla"), el("p", `${plural(b.store_count, "butik", "butiker")} · det billigaste vi hittade för hela listan`, "meta")); box.append(text, el("strong", N.totalText())); return box; });
      const changed = live(el("div"), () => N.itemsChanged() ? (() => { const p = el("section", null, "panel"); p.append(el("p", "Du har ändrat dina varor sedan listan räknades ut."), link("Räkna om i Inköpslista", "#lista")); return p; })() : null);
      const after = live(el("div"), () => N.afterShopping({ onPantry: () => go("#skafferi") }));
      const tools = el("div", null, "links"); tools.append(button("Börja om med en tom lista", () => { if (confirm("Ta bort den här handlingslistan?")) { N.forgetPlan(); go("#hem"); } }, "btn quiet small"));
      // Tapping a shop on the small map opens its part of the list.
      const toList = s => { const n = numberOf(s), part = [...document.querySelectorAll(".stores details.store")][n - 1]; if (part) { part.open = true; part.scrollIntoView({ behavior: "smooth", block: "start" }); } };
      return [N.planHasRecipes() ? steps(3) : null, head, live(el("div"), () => N.usedView()), keyed(el("div"), planKey, () => weekMap({ title: "Butikerna i ordning", onShop: toList })), live(el("div"), () => oneShop()), changed, live(el("div"), () => N.storesView()), after, tools];
    },
    karta(arg) {
      // "Din vecka": the plan above the map and its shops numbered on it.
      const panel = sameArea() ? live(el("section", null, "panel week-panel"), () => {
        if (!sameArea()) return null;
        const b = N.basket(), list = el("ul", null, "week-meals");
        for (const s of slots()) list.append(el("li", `Dag ${s.day}: ${s.recipe.name}`));
        const row = el("div", null, "links"); row.append(button("Matplanen", () => go("#mat"), "btn small"), button("Handla", () => go("#handla"), "btn small primary"));
        return [el("p", "Din vecka", "eyebrow"), el("h2", `${N.totalText()} i ${plural(b.store_count, "butik", "butiker")}`), list,
          el("p", "De gröna siffrorna på kartan är veckans butiker, i den ordning du handlar. Recept du lägger till väntar i Matplan tills du räknar om inköpen.", "hint"), row];
      }) : null;
      const map = N.storeMap.screen({ openPlace, offer: { adder }, week: sameArea() ? { panel, numberOf, focus: arg || null } : (arg ? { focus: arg } : null) }); disposers.push(map.dispose);
      let postcode = saved.postcode; disposers.push(N.on(() => { if (saved.postcode !== postcode) { postcode = saved.postcode; setTimeout(render); } }));
      return [map.node];
    },
    matval() {
      const head = el("div"); head.append(el("h1", "Mina matval"), el("p", "Gäller i matplanen, på kartan och när du söker recept från andra sidor.", "lead"));
      return [head, N.foodView(), el("p", N.signedIn() ? "Sparas på ditt konto." : "Sparas i den här webbläsaren. Med ett konto följer de med till dina andra enheter.", "hint")];
    },
    skafferi() {
      const head = el("div"); head.append(el("h1", "Skafferi"), el("p", "Det du har hemma. Recepten använder det först, så du handlar mindre.", "lead"));
      return [head, N.pantryView()];
    },
    konto() {
      const head = el("div"); head.append(el("h1", "Konto"));
      return [head, N.accountView({ onPantry: () => go("#skafferi") }), N.aboutLinks()];
    },
  };

  function render() {
    for (const off of disposers) off(); disposers = [];
    for (const node of main.querySelectorAll(".items")) node.dispose?.();
    // #karta/<shop> opens the map with that shop.
    const [name, arg] = (location.hash || "#hem").slice(1).split("/"), screen = screens[name] ? name : "hem";
    document.body.classList.toggle("on-map", screen === "karta");
    main.replaceChildren(live(el("div"), () => N.errorView()), ...screens[screen](arg ? decodeURIComponent(arg) : undefined).flat().filter(Boolean));
    for (const tab of [...document.querySelectorAll(".tabs a")]) { if (tab.dataset.tab === screen) tab.setAttribute("aria-current", "page"); else tab.removeAttribute("aria-current"); }
    window.scrollTo(0, 0);
  }
  function chrome() {
    accountLink.textContent = N.accountLabel();
    placeButton.textContent = S.location ? N.placeText() : "Var handlar du?";
    placeButton.setAttribute("aria-label", S.location ? `Var du handlar: ${N.placeText()}. Ändra` : "Var handlar du?");
    N.showBusy(busy);
    const tab = document.querySelector('.tabs a[data-tab="lista"]'); tab.querySelector(".badge")?.remove();
    if (S.items.length) tab.append(el("span", String(S.items.length), "badge", { "aria-label": `${S.items.length} ${S.items.length === 1 ? "vara" : "varor"}` }));
  }
  placeButton.addEventListener("click", openPlace);
  window.addEventListener("hashchange", render);
  N.on(chrome);
  N.start().then(() => N.keepTyped(() => { render(); chrome(); }));
  render(); chrome();
})();
