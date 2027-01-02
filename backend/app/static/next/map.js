/* The store map: shops near the postcode, their campaigns, and recipes for each
   campaign item (owner request 2026-12-15). The map itself is loaded when the
   screen opens; without it (an old browser, no WebGL) the same shops are listed.
   Chosen recipes wait in saved.mapPicks until the person makes or updates the plan. */
(() => {
  "use strict";
  const N = window.SmakoNext, { el, button, money, number, api, S, saved, persist, emit } = N;
  const BASE = "/static/next/map/", LOGOS = true;
  const CHAINS = { coop: ["coop.svg", "Coop"], xtra: ["coop.svg", "X:-tra"], ica: ["ica.svg", "ICA"], willys: ["willys.svg", "Willys"], hemkop: ["hemkop.svg", "Hemköp"], citygross: ["citygross.svg", "City Gross"], lidl: ["lidl.svg", "Lidl"] };
  const COLOURS = { coop: "#00693c", xtra: "#00693c", ica: "#e3000b", willys: "#e3000f", hemkop: "#d7182a", citygross: "#d5001c", lidl: "#0050aa" };
  const plural = (n, one, many) => `${number(n)} ${n === 1 ? one : many}`;
  const day = iso => iso ? new Intl.DateTimeFormat("sv-SE", { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${iso}T00:00:00Z`)) : "";
  const km = v => v == null ? "" : v < 1 ? `${Math.round(v * 100) * 10} m` : `${number(Math.round(v * 10) / 10)} km`;
  const libraryId = recipe => recipe?.design ? `${recipe.design.base_id}:${recipe.design.version}:${recipe.design.variant_id}` : null;

  // ---- Chosen recipes ------------------------------------------------------
  // Alternativ D keeps the whole week in its own list, chooses the shop before its recipe (``before``) and has its own bar.
  const list = { key: "mapPicks", added: null, before: null, bar: null };
  const useList = options => Object.assign(list, options);
  const picks = () => saved[list.key] || (saved[list.key] = []);
  const savePicks = () => { persist(); emit(); };
  const pickKey = row => row.recipe_id || row.url;
  const isPicked = row => picks().some(p => p.key === pickKey(row));
  // A chosen recipe and the campaign item it was chosen for.
  const pickOf = (row, offer, shop, recipe = null) => ({ key: pickKey(row), name: row.name, meal_type: row.meal_type || "dinner", recipe_id: row.recipe_id || null, recipe, size: row.size || null,
    store: shop.name, store_id: shop.store_id, offers_only: Boolean(shop.offers_only), item: offer.name,
    pick: offer.product_key ? { slot_id: "new", store_id: shop.store_id, store_name: shop.name.slice(0, 160), product_key: offer.product_key, name: offer.name.slice(0, 240), ...(row.ingredient ? { ingredient: row.ingredient } : {}) } : null });
  // ``instead``: the chosen size of the same dish, which this one replaces.
  async function addPick(row, offer, shop, recipe = null, instead = null) {
    const limits = N.guest(), cap = limits?.recipes || 21;
    if (!instead && picks().length >= cap) throw new Error(limits ? `Som gäst väljer du högst ${cap} recept. Med ett konto får du fler.` : `Du kan välja högst ${cap} recept.`);
    if (list.before && !await list.before(shop)) return;
    const pick = pickOf(row, offer, shop, recipe);
    if (instead) saved[list.key] = picks().map(p => p.key === instead.key ? { ...pick, ...(p.wish ? { wish: p.wish } : {}) } : p);
    else { list.added?.(pick); picks().push(pick); }
    savePicks(); snack();
  }
  // A suggestion chosen before there is a plan waits with the recipes from the map.
  const suggested = row => ({ key: pickKey(row), name: row.name, meal_type: row.meal_type || "dinner", recipe_id: row.recipe_id, recipe: null, base: row.base_id, size: row.size || null, about: row.about || "", ...(row.tried ? { tried: row.tried } : {}) });
  function addRow(row) { if (!picks().some(p => p.key === pickKey(row))) { picks().push(suggested(row)); savePicks(); } }
  function swapPick(key, row) { saved[list.key] = picks().map(p => p.key === key ? suggested(row) : p); savePicks(); }
  function removePick(key) { saved[list.key] = picks().filter(p => p.key !== key); savePicks(); snack(); }
  let snackBar = null;
  function snack() {
    const gone = () => { snackBar?.remove(); snackBar = null; };
    if (!/^#karta(\/|$)/.test(location.hash)) return gone();
    const bar = list.bar ? list.bar() : picks().length ? { text: `${picks().length} recept ${picks().length === 1 ? "valt" : "valda"}`, action: "Visa matplan", hash: "#mat" } : null;
    if (!bar) return gone();
    const host = [...sheets].at(-1) || document.body, key = JSON.stringify(bar); // In the sheet on top, or it cannot be pressed.
    if (snackBar?.parentNode === host && snackBar.dataset.bar === key) return; // Not read out again when nothing is new.
    gone(); snackBar = el("div", null, "snack", { role: "status" });
    snackBar.append(el("span", bar.text), button(bar.action, () => { closeSheets(); location.hash = bar.hash; }, "snack-go"));
    snackBar.dataset.bar = key; host.append(snackBar);
  }
  window.addEventListener("hashchange", () => { snackBar?.remove(); snackBar = null; closeSheets(); });

  // ---- Small parts ---------------------------------------------------------
  function logo(kind, cls = "logo") {
    const [file, name] = CHAINS[kind] || [null, "Butik"], box = el("span", null, `${cls} chain-${kind}`);
    if (LOGOS && file) { const img = el("img", null, null, { src: `${BASE}logos/${file}`, alt: name, draggable: "false" }); img.addEventListener("error", () => box.replaceChildren(el("b", name))); box.append(img); }
    else { const b = el("b", name); b.style.color = COLOURS[kind] || "inherit"; box.append(b); }
    return box;
  }
  function picture(offer, cls = "offer-img") {
    const box = el("span", null, cls, { "aria-hidden": "true" });
    if (offer.picture) {
      const img = el("img", null, null, { src: `/api/store-map/image?store=${encodeURIComponent(offer.store_id)}&item=${encodeURIComponent(offer.product_id)}`, alt: "", loading: "lazy", decoding: "async" });
      img.addEventListener("error", () => { img.remove(); box.classList.add("none"); }); box.append(img);
    } else box.classList.add("none");
    return box;
  }
  function price(offer) {
    const box = el("span", null, "offer-price"), per = offer.unit === "kg" ? "/kg" : "";
    box.append(el("strong", offer.packages > 1 ? `${offer.packages} för ${money(offer.price)}` : `${money(offer.price)}${per}`));
    if (offer.regular_price) box.append(el("small", `ord. ${money(offer.regular_price)}${per}${offer.packages > 1 ? "/st" : ""}`));
    if (offer.member) box.append(el("small", "Medlemspris", "member"));
    if (offer.deposit) box.append(el("small", "+ pant"));
    const most = offer.max_weight_g ? `${number(offer.max_weight_g / 1000)} kg` : offer.max_quantity ? `${offer.max_quantity} ${offer.packages > 1 ? "köp" : "st"}` : "";
    if (most) box.append(el("small", `högst ${most}`));
    return box;
  }
  const sheets = new Set();
  const closeSheets = () => { for (const s of [...sheets]) s.close(); };
  function sheet(title, { onClose } = {}) {
    const dialog = el("dialog", null, "sheet map-sheet", { "aria-label": title }), head = el("div", null, "dialog-head"), body = el("div", null, "sheet-body");
    head.append(el("h2", title), button("Stäng", () => dialog.close(), "btn small quiet"));
    dialog.append(head, body); document.body.append(dialog); sheets.add(dialog);
    dialog.addEventListener("close", () => { sheets.delete(dialog); dialog.remove(); snack(); onClose?.(); }, { once: true });
    dialog.addEventListener("click", event => { if (event.target === dialog) dialog.close(); });
    dialog.showModal(); snack();
    return { dialog, body, head };
  }
  const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
  // A shop from the overview of the south carries its own area's postcode.
  const request = (extra, shop) => ({ postal_code: shop?.area_code || shop?.postal_code || saved.postcode, choices: N.mapChoices(), shopping: N.mapShopping(shop?.area_code || shop?.postal_code || saved.postcode), ...extra });

  // ---- One campaign item ---------------------------------------------------
  // opts.adder(row, context) may give a recipe more buttons beside "Lägg till" (Alternativ C).
  async function openOffer(offer, shop, opts = {}) {
    const { dialog, body } = sheet(offer.name), status = el("p", "Letar recept.", "hint", { role: "status" });
    const top = el("div", null, "offer-top"), text = el("div");
    text.append(price(offer), el("p", [offer.brand, offer.amount, shop.name].filter(Boolean).join(" · "), "meta"), offer.valid_to ? el("p", `Gäller t.o.m. ${day(offer.valid_to)}`, "meta") : "");
    top.append(picture(offer, "offer-img big"), text);
    const mine = el("p", null, "my-food"); mine.append(el("span", `Dina matval: ${N.foodText()}`), button("Ändra", () => { closeSheets(); location.hash = "#matval"; }, "link"));
    const list = el("div", null, "offer-recipes"); body.append(top, mine, status, list);
    let data, outside = null, turn = 0; const sized = {}; // The size looked at, for each dish.
    const outsideBox = el("div", null, "offer-recipes"), foot = el("div");
    const asked = () => request({ store_id: offer.store_id, product_id: offer.product_id, servings: N.planServings(), at_home: N.staplesAtHome(), sort: saved.mapSort === "price" ? "price" : "fit" }, shop);
    const load = async () => { data = await api("/api/store-map/recipes", asked()); void loadOutside(); };
    const SORTS = [["fit", "Passar varan bäst"], ["price", "Billigast per portion"]];
    // The heading with a sort button that opens a list (owner report 2026-12-25: the choices were buttons).
    const sorting = title => {
      const box = el("div", null, "sort-head"), now = saved.mapSort === "price" ? "price" : "fit";
      const row = el("div", null, "sort-list", { id: "map-sort", role: "menu", "aria-label": "Sortera recepten" }), menu = el("div", null, "sort-menu"); row.hidden = true;
      const show = open => { row.hidden = !open; toggle.setAttribute("aria-expanded", String(open)); if (open) row.querySelector('[aria-checked="true"]').focus(); };
      const toggle = button(now === "price" ? "Sortera: billigast" : "Sortera", () => show(row.hidden), "btn small sort", { "aria-expanded": "false", "aria-haspopup": "menu", "aria-controls": "map-sort" });
      menu.addEventListener("focusout", event => { if (!row.hidden && !menu.contains(event.relatedTarget)) show(false); });
      menu.addEventListener("keydown", event => {
        if (row.hidden) return;
        const items = [...row.children], at = items.indexOf(document.activeElement);
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); show(false); toggle.focus(); }
        else if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); items[(at + (event.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus(); }
      });
      for (const [value, label] of SORTS) row.append(button(label, async () => {
        if (value === now) { show(false); toggle.focus(); return; }
        saved.mapSort = value; persist();
        try { await load(); draw(); list.querySelector(".sort")?.focus(); } catch (error) { saved.mapSort = now; persist(); status.textContent = error.message; }
      }, "sort-item", { role: "menuitemradio", "aria-checked": String(value === now) }));
      menu.append(toggle, row); box.append(el("h3", title), menu); return box;
    };
    const about = v => `ca ${number(Math.max(1, Math.round(v)))} kr`;
    // A recipe from another site can have ingredients without a price: then the sum is the least it costs.
    const recipePrice = p => {
      if (!p) return el("p", "Vi kan inte räkna ut priset just nu.", "meta");
      if (p.total === null) return el("p", p.missing.length ? `Smako kan inte räkna ut priset. ${plural(p.missing.length, "ingrediens", "ingredienser")} saknar pris: ${p.missing.join(", ")}.` : "Vi kan inte räkna ut priset just nu.", "meta");
      const box = el("div", null, "recipe-price"), least = p.missing?.length ? v => `minst ${about(v)}` : about;
      if (p.portion !== null) box.append(el("strong", `${N.capital(least(p.portion))} per portion`));
      box.append(el("span", `Att handla för ${p.servings ? plural(p.servings, "portion", "portioner") : "hela receptet"}: ${least(p.total)}${p.packages ? `, med ${p.packages} förpackningar av kampanjvaran` : ""}`));
      if (p.missing?.length) box.append(el("span", `${plural(p.missing.length, "ingrediens", "ingredienser")} saknar pris: ${p.missing.join(", ")}.`));
      if (p.uses_item === false) box.append(el("span", "Smako hittar inte kampanjvaran bland ingredienserna, så den är inte med i priset."));
      return box;
    };
    try { await load(); } catch (error) { status.textContent = error.message; return; }
    const addButton = (row, add, other = null) => {
      const b = button("", async () => {
        if (isPicked(row)) { removePick(pickKey(row)); draw(); return; }
        status.textContent = "";
        b.disabled = true; // A recipe from another site may have to be read first.
        try { await add(); } catch (error) { status.textContent = error.message; status.scrollIntoView({ block: "center" }); } b.disabled = false; draw();
      }, "btn small");
      const draw = () => { const on = isPicked(row); b.textContent = on ? "Tillagt" : other ? `Byt till ${N.sizeName(row)}` : "Lägg till"; b.classList.toggle("primary", !on); b.setAttribute("aria-pressed", String(on)); b.setAttribute("aria-label", other && !on ? `Byt till ${N.sizeName(row)} av ${row.name}` : `${on ? "Ta bort" : "Lägg till"} ${N.sizedName(row)}`); };
      draw(); return b;
    };
    function draw() {
      list.replaceChildren(); status.textContent = "";
      if (!data.checked) list.append(el("p", "Innehållet i varan går inte att kontrollera mot dina allergier och val, så vi visar inga recept för den.", "hint warn"));
      if (data.recipes.length) {
        list.append(data.total > 1 ? sorting("Smakos recept") : el("h3", "Smakos recept"));
        list.append(el("p", "Priset per portion räknar det som går åt. I butiken köper du hela förpackningar. Det du har valt under \"Har du hemma?\" räknas inte med.", "hint"));
        const note = opts.shops?.priceNote(shop); if (note) list.append(el("p", note, "hint"));
      }
      const smako = (row, sizes, all) => {
        const card = el("article", null, "map-recipe"), facts = el("div"), other = isPicked(row) ? null : picks().find(p => all.some(s => pickKey(s) === p.key));
        facts.append(el("h4", row.name), el("p", [all.length > 1 ? null : N.sizeName(row), { breakfast: "Frukost", snack: "Mellanmål" }[row.meal_type], plural(row.ingredients.length, "ingrediens", "ingredienser"), row.active_minutes ? `${row.active_minutes} min` : null].filter(Boolean).join(" · "), "meta"), recipePrice(row.price));
        card.append(facts, addButton(row, async () => addPick(row, offer, shop, null, other), other), sizes || "", (!other && opts.adder?.(row, { offer, shop, status })) || "");
        const more = el("details", null, "recipe-more"), ul = el("ul", null, "ingredients");
        for (const i of row.ingredients) ul.append(el("li", `${number(i.quantity)} ${i.unit} ${i.name}`));
        more.append(el("summary", "Visa ingredienserna"), ul); card.append(more); return card;
      };
      for (const dish of data.recipes) {
        const all = dish.sizes || [dish], start = all.find(s => s.recipe_id === sized[dish.base_id]) || all.find(isPicked);
        list.append(N.withSizes(dish, { start, note: s => s.price && s.price.total !== null ? about(s.price.total) : null, onPick: s => { sized[dish.base_id] = s.recipe_id; }, draw: (row, sizes) => smako(row, sizes, all) }));
      }
      list.append(outsideBox, foot); drawOutside();
    }
    // Recipes from other sites look like Smako's own (owner decision 2027-01-01). Most are read ahead of time;
    // the others have only a name until the person asks. ``outside`` is null while they are on their way.
    const say = error => { status.textContent = error.message; status.scrollIntoView({ block: "center" }); };
    const cardOf = row => [...outsideBox.querySelectorAll(".map-recipe")].find(c => c.dataset.url === row.url);
    const notFor = row => row.read?.draft?.checks?.contains || [];
    async function readNow(row) {
      row.read = await api("/api/store-map/linked-recipe", request({ store_id: offer.store_id, product_id: offer.product_id, servings: N.planServings(), at_home: N.staplesAtHome(), url: row.url }, shop));
      row.open = true; drawOutside();
    }
    // Hands over the recipe. The form opens only when something has to be asked, or when the person wants to change it.
    async function linked(row, onPick, change = false) {
      const first = !row.read; if (first) await readNow(row); // Draws the cards again, so the button pressed is gone.
      if (notFor(row).length) throw new Error(`${row.name} passar inte dina matval.`);
      if (!change && row.read.recipe) { await onPick(structuredClone(row.read.recipe)); if (first) { drawOutside(); cardOf(row)?.querySelector("button")?.focus({ preventScroll: true }); } return; }
      N.linkRecipe(null, { url: row.url, draft: row.read.draft, onPick: recipe => void Promise.resolve(onPick(recipe)).then(drawOutside, say) });
    }
    const addLinked = row => recipe => addPick({ ...row, name: recipe.name }, offer, shop, recipe, picks().find(p => p.key === pickKey(row)) || null);
    function outsideRows(row) {
      const r = row.read, ul = el("ul", null, "ingredients"), of = r.servings && r.from_servings !== r.servings ? ` (${plural(r.from_servings, "portion", "portioner")})` : "";
      for (const i of r.rows) {
        if (i.part) { ul.append(el("li", i.part, "part")); continue; }
        const li = el("li", i.name ? `${number(i.quantity)} ${i.unit} ${i.name}` : i.text);
        if (i.name && i.text) li.append(el("small", `I receptet: ${i.text}${of}`)); else if (!i.name && of && /\d/.test(i.text)) li.append(el("small", `Gäller${of.replace(/[()]/g, "")}`));
        ul.append(li);
      }
      return ul;
    }
    function outsideCard(row) {
      const card = el("article", null, "map-recipe"), facts = el("div"), r = row.read, d = r?.draft, against = notFor(row);
      facts.append(el("h4", row.name), el("p", [r ? plural(r.count, "ingrediens", "ingredienser") : null, d?.source.total_minutes ? `${d.source.total_minutes} min` : null, `Från ${row.site}`].filter(Boolean).join(" · "), "meta"));
      if (against.length) facts.append(el("p", `Passar inte dina matval: ${against.map(f => f.line).join(", ")}.`, "check-self"));
      else if (r) facts.append(recipePrice(r.price));
      if (row.check.length && !against.length) facts.append(el("p", `Kontrollera själv: ${row.check.join(", ")}.${d?.checks?.unclear?.length ? ` Smako vet inte vad de här innehåller: ${d.checks.unclear.join(", ")}.` : ""}`, "check-self"));
      card.append(facts, against.length ? "" : addButton(row, () => linked(row, addLinked(row))), (!against.length && opts.adder?.(row, { offer, shop, status, external: onPick => linked(row, onPick) })) || "");
      const site = text => { const a = el("a", text, null, { target: "_blank", rel: "noopener noreferrer" }); if (/^https:\/\//.test(row.url)) a.href = row.url; return a; };
      if (r) {
        const more = el("details", null, "recipe-more"), acts = el("div", null, "links"), cook = site(`Laga efter receptet hos ${row.site}`); cook.className = "btn small";
        more.open = Boolean(row.open); more.addEventListener("toggle", () => { row.open = more.open; }); more.append(el("summary", "Visa ingredienserna"));
        if (!r.servings) more.append(el("p", "Receptet säger inte hur många portioner det ger. Mängderna gäller hela receptet.", "hint"));
        acts.append(cook, against.length ? "" : button("Ändra ingredienserna", () => void linked(row, addLinked(row), true).catch(say), "btn small quiet", { "aria-label": `Ändra ingredienserna i ${row.name}` }));
        more.append(outsideRows(row), acts); card.append(more);
      } else {
        const acts = el("div", null, "links recipe-more"), note = el("p", null, "hint recipe-more", { role: "status" }); note.hidden = true;
        const show = button("Visa ingredienser och pris", async () => {
          show.disabled = true; note.hidden = false; note.textContent = `Läser receptet hos ${row.site}.`;
          try { await readNow(row); cardOf(row)?.querySelector("summary")?.focus({ preventScroll: true }); }
          catch (error) { show.disabled = false; note.textContent = error.message; }
        }, "btn small quiet show-linked", { "aria-label": `Visa ingredienser och pris för ${row.name}` });
        acts.append(show, site(`Läs hos ${row.site}`)); card.append(acts, note);
      }
      card.dataset.url = row.url; return card;
    }
    function drawOutside() {
      const rows = outside?.recipes || [], title = "Från andra sidor"; outsideBox.replaceChildren(); foot.replaceChildren();
      if (data.external.length && !outside) outsideBox.append(el("h3", title), el("p", "Hämtar recept från andra sidor.", "hint", { role: "status" }));
      else if (rows.length) {
        outsideBox.append(!(data.total > 1) && outside.total > 1 ? sorting(title) : el("h3", title),
          el("p", `Priset räknas som för våra recept. Hur rätten lagas står på receptets egen sida.${rows.some(r => !r.read) ? " En del recept läser Smako först när du trycker på Visa ingredienser och pris." : ""}`, "hint"), ...rows.map(outsideCard));
      }
      if (!data.ready) { foot.append(el("p", "Smako letar fortfarande recept till kampanjerna. De visas här när de är klara.", "hint")); return; }
      if (data.external.length && !outside) return;
      const hidden = data.hidden + (outside?.hidden || 0);
      if (data.checked && !data.recipes.length && !rows.length) foot.append(el("p", hidden ? "Inga recept passar dina matval." : data.missing ? "Butikerna saknar just nu någon ingrediens till recepten för varan." : "Vi har inga recept för varan än.", "hint"));
      if (hidden && data.checked) foot.append(el("p", `${plural(hidden, "recept visas inte eftersom det", "recept visas inte eftersom de")} inte passar dina matval.`, "hint"));
      if (data.missing && data.recipes.length) foot.append(el("p", `${plural(data.missing, "recept visas inte eftersom", "recept visas inte eftersom")} butikerna saknar någon ingrediens.`, "hint"));
    }
    // After Smako's own recipes, which are quicker. Without an answer the names are shown, as before.
    async function loadOutside() {
      const mine = ++turn; outside = data.external.length ? null : { recipes: [], total: 0, hidden: 0 }; if (outside) return;
      let found; try { found = await api("/api/store-map/external-recipes", asked()); } catch { found = { recipes: data.external, total: 0, hidden: 0 }; }
      if (mine === turn && dialog.open) { outside = found; drawOutside(); }
    }
    draw();
    while (!data.ready) {
      await wait(8000); if (!dialog.open) return;
      try { await load(); if (data.ready) draw(); } catch { /* The next round asks again. */ }
    }
  }

  // ---- One shop ------------------------------------------------------------
  const OFFERS_AT_A_TIME = 40;
  function offerRow(offer, shop, opts) {
    const row = button(null, () => void openOffer(offer, shop, opts), "offer"), text = el("span", null, "offer-text");
    text.append(el("strong", offer.name), el("small", [offer.brand, offer.amount].filter(Boolean).join(" · ")));
    text.append(offer.recipes ? el("small", `${plural(offer.recipes, "recept", "recept")} för dig`, "fits") : el("small", !offer.checked ? "Innehållet går inte att kontrollera" : offer.hidden ? "Inga recept passar dina matval" : "Inga recept än"));
    row.append(picture(offer), text, price(offer)); return row;
  }
  // The list is drawn again once, when the recipes are there, so it does not jump while somebody reads it.
  async function whenReady(body, shop, status, opts) {
    for (;;) {
      await wait(8000); if (!status.isConnected) return; // Closed, or another shop is open.
      try { if ((await api("/api/store-map/store", request({ store_id: shop.store_id }, shop))).recipes_ready) return void (status.isConnected && fillShop(body, shop, opts)); } catch { /* The next round asks again. */ }
    }
  }
  // Alternativ D (owner decision 2026-12-31): the shop is chosen, or taken away, at the top of its own page.
  // Under the button: what to do when none of the chosen shops has ordinary prices.
  function chooseBox(shop, shops) {
    const box = el("div", null, "choose-shop"), act = el("div"), told = el("p", null, "hint", { role: "status" }), note = el("div");
    const press = async () => {
      const b = act.firstChild; b.disabled = true; told.textContent = "";
      try { told.textContent = await shops.toggle(shop) || ""; } catch (error) { told.textContent = error.message; }
      b.disabled = false; if (box.isConnected) act.firstChild.focus();
    };
    let was = null;
    const draw = () => {
      const on = shops.has(shop.store_id), next = shops.note(shop);
      if (on !== was) { was = on; act.replaceChildren(button(on ? "Ta bort affären" : "Handla här", press, `btn${on ? "" : " primary"}`)); }
      if ((next?.textContent || "") !== note.textContent) note.replaceChildren(next || "");
    };
    draw(); box.append(act, told, note);
    const off = N.on(() => { if (box.isConnected) draw(); else off(); }); return box;
  }
  async function fillShop(body, shop, opts = {}) {
    const head = el("div", null, "shop-head"), text = el("div");
    text.append(el("p", [shop.address, km(shop.distance_km)].filter(Boolean).join(" · "), "meta"), el("p", shop.campaigns ? `${plural(shop.campaigns, "kampanj", "kampanjer")}${shop.valid_to ? ` · de flesta t.o.m. ${day(shop.valid_to)}` : ""}` : "Inga kampanjer just nu", "meta"));
    if (shop.with_recipes) text.append(el("p", `${number(shop.with_recipes)} av dem har recept för dig`, "meta"));
    if (shop.campaigns_unread) text.append(el("p", "Vi kunde inte läsa butikens kampanjer senast, så några kan saknas här.", "hint unread"));
    head.append(logo(shop.logo, "logo big"), text); const status = el("p", "Hämtar kampanjerna.", "hint", { role: "status" });
    const few = opts.shops && shop.offers_only ? [N.onlyOffers(), el("p", shop.ordinary_prices ? `Smako har butikens kampanjer och vanligt pris på ${plural(shop.ordinary_prices, "vara", "varor")} som har varit på kampanj. Övriga varor har inget pris här.` : "Smako har bara kampanjpriserna i den här butiken. Varor utan kampanj har inget pris här.", "hint only-offers")] : null;
    body.replaceChildren(head, ...(opts.shops ? [chooseBox(shop, opts.shops)] : []), ...(few || (shop.offers_only ? [el("p", shop.ordinary_prices ? `Smako har butikens kampanjer och ordinarie pris på ${plural(shop.ordinary_prices, "vara", "varor")} som har varit på kampanj. Övriga varor köps i andra butiker.` : "Smako har bara kampanjpriserna i den här butiken. Varor utan kampanj köps i andra butiker.", "hint only-offers")]
      : shop.approximate_from ? [el("p", `Kampanjerna är butikens egna. Övriga priser är ungefärliga och kommer från ${shop.approximate_from}.`, "hint only-offers")] : [])), status);
    let data;
    try { data = await api("/api/store-map/store", request({ store_id: shop.store_id }, shop)); } catch (error) { status.textContent = error.message; return; }
    status.textContent = data.recipes_ready ? "" : "Smako letar fortfarande recept till kampanjerna. De visas här när de är klara.";
    if (!data.recipes_ready) void whenReady(body, shop, status, opts);
    if (!data.offers.length && !data.others.length) { status.textContent = shop.offers_only ? "Vi hittar inga kampanjer i butiken just nu." : shop.approximate_from ? "Vi hittar inga kampanjer i butiken just nu, men du kan handla resten av varorna här." : "Smako har butikens vanliga priser och använder dem i matplanen."; return; }
    if (data.offers.length) { const box = el("section", null, "offers"); box.append(el("h3", "Kampanjer med recept"), ...data.offers.map(o => offerRow(o, shop, opts))); body.append(box); }
    if (data.others.length) {
      // Open from the start, a part at a time: a big shop has several hundred.
      const more = el("section", null, "offers"), rest = [...data.others];
      more.append(el("h3", `${data.offers.length ? "Fler kampanjer" : "Kampanjer"} (${data.others_total})`));
      const next = button("", () => draw(), "btn"), draw = () => {
        next.before(...rest.splice(0, OFFERS_AT_A_TIME).map(o => offerRow(o, shop, opts)));
        if (rest.length) next.textContent = `Visa fler (${number(rest.length)} kvar)`; else next.remove();
      };
      more.append(next); draw(); body.append(more);
    }
  }

  // ---- The map -------------------------------------------------------------
  let library = null;
  const script = src => new Promise((resolve, reject) => { const s = el("script", null, null, { src }); s.onload = resolve; s.onerror = reject; document.head.append(s); });
  function loadLibrary() {
    return library ||= (async () => {
      document.head.append(el("link", null, null, { rel: "stylesheet", href: `${BASE}lib/maplibre-gl.css` }));
      const [gl] = await Promise.all([import(`${BASE}lib/maplibre-gl.mjs`), script(`${BASE}lib/pmtiles.js`)]);
      gl.setWorkerUrl(new URL(`${BASE}lib/maplibre-gl-worker.mjs`, location.origin).href);
      gl.addProtocol("pmtiles", new window.pmtiles.Protocol().tile);
      return gl;
    })().catch(error => { library = null; throw error; });
  }
  // Sweden roughly (towns, big roads, water) at every zoom, and on top of it each area we have in detail.
  // A place without its own file shows the rough map closer up, never an empty square (2026-12-29).
  const SWEDEN = "sverige-20261228.pmtiles", DETAILS = ["lund-malmo-20261214.pmtiles", "stockholm-20261228.pmtiles"], DETAILS_FROM = 9;
  // A new visitor sees southern Sweden (owner request 2026-12-19), now up to Falun and Gävle; the north is a drag away.
  const START = [[11.0, 55.1], [19.0, 60.9]];
  const SHOPS_FROM = 10; // Below this zoom the overview shows one marker per town instead of every shop.
  function style() {
    const line = (id, kinds, color, widths, extra = {}) => ({ id, type: "line", "source-layer": "roads", filter: ["in", ["get", "kind"], ["literal", kinds]], layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": color, "line-width": ["interpolate", ["exponential", 1.5], ["zoom"], ...widths] }, ...extra });
    const places = (id, kinds, size, minzoom, color) => ({ id, type: "symbol", "source-layer": "places", minzoom, filter: ["in", ["get", "kind"], ["literal", kinds]],
      layout: { "text-field": ["get", "name"], "text-font": ["medium"], "text-size": size, "text-max-width": 8 }, paint: { "text-color": color, "text-halo-color": "#ffffff", "text-halo-width": 1.5 } });
    const layers = [
      { id: "earth", type: "fill", "source-layer": "earth", paint: { "fill-color": "#f5f4ef" } },
      { id: "green", type: "fill", "source-layer": "landuse", paint: { "fill-color": "#dcead6" } },
      { id: "water", type: "fill", "source-layer": "water", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": "#bcdbe8" } },
      line("paths", ["path"], "#e3e1d8", [13, 0.5, 18, 4], { minzoom: 13 }), line("small", ["minor_road"], "#ffffff", [11, 0.6, 14, 2.5, 18, 16]), line("rail", ["rail"], "#c9cbc6", [10, 0.5, 16, 2]),
      line("major", ["major_road"], "#ffffff", [8, 0.8, 14, 5, 18, 24]), line("motor", ["highway"], "#f3d9a4", [4, 0.6, 7, 1, 14, 6, 18, 26]),
      { id: "names", type: "symbol", "source-layer": "roads", minzoom: 14, filter: ["in", ["get", "kind"], ["literal", ["major_road", "minor_road"]]], layout: { "symbol-placement": "line", "text-field": ["get", "name"], "text-font": ["regular"], "text-size": 11 }, paint: { "text-color": "#6b736e", "text-halo-color": "#ffffff", "text-halo-width": 1.2 } },
      places("parts", ["neighbourhood", "macrohood"], 12, 12, "#68736d"), places("towns", ["locality"], ["interpolate", ["linear"], ["zoom"], 5, 11, 8, 12, 13, 17], 0, "#25332d"),
    ];
    // The same look from each file.
    const from = (source, low, high) => layers.map(l => ({ ...l, id: `${source}-${l.id}`, source, minzoom: Math.max(l.minzoom || 0, low), maxzoom: high }));
    const url = file => `pmtiles://${new URL(`${BASE}${file}`, location.origin).href}`;
    return { version: 8, glyphs: new URL(`${BASE}fonts/`, location.origin).href + "{fontstack}/{range}.pbf",
      sources: Object.fromEntries([["sweden", SWEDEN], ...DETAILS.map((file, i) => [`area${i}`, file])].map(([id, file]) => [id, { type: "vector", url: url(file), attribution: "© OpenStreetMap" }])),
      layers: [{ id: "back", type: "background", paint: { "background-color": "#eef1ec" } }, ...from("sweden", 0, 24), ...DETAILS.flatMap((_, i) => from(`area${i}`, DETAILS_FROM, 24))] };
  }
  // ``few``: show that a shop only has campaign prices (Alternativ D).
  function pin(shop, open, few = false) {
    // Every campaign, not only the ones with recipes: ICA's 99 campaigns looked like one (owner report 2026-12-22).
    const b = button(null, () => open(shop), "pin", { "aria-label": `${shop.name}, ${plural(shop.campaigns, "kampanj", "kampanjer")}${shop.with_recipes ? `, ${number(shop.with_recipes)} med recept` : ""}${few && shop.offers_only ? ", bara kampanjpriser" : ""}` });
    b.append(logo(shop.logo, "pin-logo")); if (shop.campaigns) b.append(el("span", String(shop.campaigns), "pin-badge"));
    if (few && shop.offers_only) { b.classList.add("few"); b.append(el("span", "%", "pin-few", { "aria-hidden": "true" })); } return b;
  }
  // Kilometres between two [longitude, latitude] points.
  function distance([a, b], [c, d]) {
    const r = Math.PI / 180, x = Math.sin((d - b) * r / 2) ** 2 + Math.cos(b * r) * Math.cos(d * r) * Math.sin((c - a) * r / 2) ** 2;
    return 12742 * Math.asin(Math.sqrt(x));
  }
  const spot = s => [s.longitude, s.latitude];
  // The shops worth seeing around a point: the six nearest and all within 4 km.
  function around(gl, at, stores) {
    const bounds = new gl.LngLatBounds(at, at);
    stores.map(s => [distance(at, spot(s)), s]).sort((a, b) => a[0] - b[0]).filter(([d], i) => i < 6 || d <= 4).forEach(([, s]) => bounds.extend(spot(s)));
    return bounds;
  }
  const townsOf = areas => areas.length > 6 ? `${areas.length} kommuner` : inWords(areas.map(a => a.area_name));
  const inWords = names => names.length > 1 ? `${names.slice(0, -1).join(", ")} och ${names.at(-1)}` : names.join("");
  async function drawMap(box, { stores, areas, home }, { open, stillHere, located, openArea, few = false }) {
    const gl = await loadLibrary(); if (!stillHere()) return null;
    // On a phone the map starts below the text and runs under the tab bar: keep the south in the part that shows.
    const rect = box.getBoundingClientRect(), hidden = matchMedia("(min-width:900px)").matches ? 0 : Math.max(0, Math.min(rect.height / 2, rect.bottom - innerHeight + 72));
    const whole = { padding: { top: 16, left: 16, right: 16, bottom: 16 + hidden } };
    const near = stores.filter(s => s.latitude != null);
    const start = new gl.LngLatBounds(...START);
    const map = new gl.Map({ container: box, style: style(), bounds: home ? around(gl, home, near) : start, fitBoundsOptions: home ? { padding: 56, maxZoom: 14 } : whole,
      minZoom: 4, maxZoom: 17, maxBounds: [[4, 53], [31, 71]], attributionControl: false, dragRotate: false, pitchWithRotate: false,
      locale: { "NavigationControl.ZoomIn": "Zooma in", "NavigationControl.ZoomOut": "Zooma ut", "Map.Title": "Karta över butikerna" } });
    map.touchZoomRotate.disableRotation(); map.on("error", () => {}); // A tile that fails leaves a blank square; the shops stay.
    map.addControl(new gl.NavigationControl({ showCompass: false }), "top-right"); map.addControl(new gl.AttributionControl({ compact: false }), "bottom-left");
    // "Visa var jag är": the browser asks the person; the position never leaves the browser.
    let me = null;
    const find = button(null, () => {
      if (!navigator.geolocation) return void located(null, "Din webbläsare kan inte visa var du är. Ange postnummer eller zooma in på kartan.");
      find.setAttribute("aria-busy", "true");
      navigator.geolocation.getCurrentPosition(position => {
        find.removeAttribute("aria-busy"); if (!stillHere()) return;
        const at = [position.coords.longitude, position.coords.latitude];
        (me ||= new gl.Marker({ element: el("span", null, "here", { role: "img", "aria-label": "Du är här" }) }).setLngLat(at).addTo(map)).setLngLat(at);
        const nearest = Math.min(Infinity, ...near.map(s => distance(at, spot(s))));
        if (nearest > 25 && home) return void located(at, "Butikerna på kartan ligger långt från dig. Ange ett postnummer där du är.");
        if (nearest > 25) { map.fitBounds(start, whole); return void located(at, `Smako har inga butiker nära dig än. Just nu finns Smako i ${townsOf(areas || [])}.`); }
        map.fitBounds(around(gl, at, near), { padding: 56, maxZoom: 14 }); located(at, null);
      }, () => { find.removeAttribute("aria-busy"); located(null, "Smako fick inte veta var du är. Tillåt platsen i webbläsaren, ange postnummer eller zooma in på kartan."); },
      { enableHighAccuracy: false, timeout: 15000, maximumAge: 300000 });
    }, "locate", { "aria-label": "Visa var jag är", title: "Visa var jag är" });
    find.append(el("span", null, "locate-icon", { "aria-hidden": "true" }));
    map.addControl({ onAdd() { const box = el("div", null, "maplibregl-ctrl maplibregl-ctrl-group"); box.append(find); return box; }, onRemove() {} }, "top-right");
    if (home) new gl.Marker({ element: el("span", null, "here postcode", { role: "img", "aria-label": "Ditt postnummer" }) }).setLngLat(home).addTo(map);
    // Shops nearest last, so the nearest lies on top where pins meet.
    const pins = new Map(), shops = [];
    for (const s of [...near].reverse()) { const e = pin(s, open, few); pins.set(s.store_id, e); shops.push({ at: spot(s), shown: false, marker: new gl.Marker({ element: e, anchor: "bottom" }).setLngLat(spot(s)) }); }
    // Without a postcode there is one marker per town until the person zooms in.
    // Towns whose names would lie on each other share one, named after the one with most shops.
    const shopsShown = () => !areas?.length || map.getZoom() >= SHOPS_FROM;
    const count = list => plural(list.reduce((n, a) => n + a.stores, 0), "butik", "butiker");
    const label = list => `${list[0].area_name}${list.length > 2 ? " m.fl." : list.length > 1 ? ` och ${list[1].area_name}` : ""} · ${count(list)}`;
    const meet = (a, b) => Math.abs(a.x - b.x) < 4 * (label(a.list).length + label(b.list).length) + 26 && Math.abs(a.y - b.y) < 38;
    function together() {
      const groups = [...areas].sort((a, b) => b.stores - a.stores).map(a => ({ ...map.project([a.longitude, a.latitude]), list: [a] }));
      for (let i = 0; i < groups.length; i++) {
        const j = groups.findIndex((g, k) => k > i && meet(groups[i], g));
        if (j > 0) { groups[i].list.push(...groups.splice(j, 1)[0].list); i = -1; } // A longer name can meet others.
      }
      return groups.map(g => g.list.sort((a, b) => b.stores - a.stores));
    }
    let towns = [], drawnAs = "";
    const townMarkers = () => {
      const lists = shopsShown() ? [] : together(), as = JSON.stringify(lists.map(l => l.map(a => a.area_name)));
      if (as === drawnAs) return; drawnAs = as;
      towns.forEach(m => m.remove());
      towns = lists.map(list => new gl.Marker({ element: button(label(list), () => openArea(list), "pin town", { "aria-label": `${inWords(list.map(a => a.area_name))}, ${count(list)}. Zooma in` }) })
        .setLngLat([list[0].longitude, list[0].latitude]).addTo(map));
    };
    // Only the shops in and near the view are on the map: a thousand markers are heavy to move on a phone.
    const shopMarkers = () => {
      const view = map.getBounds(), w = (view.getEast() - view.getWest()) / 4, h = (view.getNorth() - view.getSouth()) / 4, all = !areas?.length;
      const wanted = ([x, y]) => all || (shopsShown() && x > view.getWest() - w && x < view.getEast() + w && y > view.getSouth() - h && y < view.getNorth() + h);
      for (const s of shops) { const on = wanted(s.at); if (on !== s.shown) { s.shown = on; if (on) s.marker.addTo(map); else s.marker.remove(); } }
    };
    let step = null;
    const zoomed = () => { const now = Math.round(map.getZoom() * 4); if (now === step && step !== null) return; step = now; if (areas?.length) townMarkers(); shopMarkers(); };
    map.on("zoom", zoomed); map.on("moveend", () => { step = null; zoomed(); }); zoomed();
    return { map, pins, gl, shopsShown };
  }
  // offer: options for the campaign items (see openOffer). week (Alternativ C): the plan's shops,
  // numbered, a panel above the map, and a shop to open first.
  // shops (Alternativ D): the shops are chosen here. { has, toggle, note, priceNote, place }: is it chosen, choose it or take it
  // away, what to say when none has ordinary prices, whose prices a recipe has, and the postcode that moves the map.
  // everywhere: every shop although there is a postcode, for a shop in another place.
  function screen({ openPlace, offer: offers = {}, week = null, shops = null, everywhere = false }) {
    let alive = true, drawn = null, timer = null, data = null, me = null;
    const offerOpts = shops ? { ...offers, shops } : offers;
    const overview = everywhere || !saved.postcode, wide = matchMedia("(min-width:900px)");
    const root = el("div", null, "map-screen"), head = el("div", null, "map-head"), side = el("aside", null, "map-side"), stage = el("div", null, "map-stage"), box = el("div", null, "map-box"), list = el("section", null, "map-list");
    const lead = el("p", "Hämtar butikerna.", "lead", { role: "status" }), notice = el("p", null, "hint", { role: "status" });
    const place = el("div", null, "links");
    place.append(shops ? shops.place() : button(saved.postcode ? N.placeText() : "Ange postnummer", openPlace, "btn small", { "aria-label": saved.postcode ? `Var du handlar: ${N.placeText()}. Ändra` : "Ange postnummer" }),
      button("Mina matval", () => { location.hash = "#matval"; }, "btn small quiet"));
    head.append(el("h1", "Kampanjer nära dig"), lead, notice, place);
    const legend = shops ? el("div", null, "map-legend") : el("p", "Tryck på en butik för att se kampanjerna. Siffran visar hur många kampanjer butiken har.", "hint map-legend"); legend.hidden = true;
    if (shops) { const signs = el("ul", null, "map-signs"), sign = (node, text) => { const li = el("li"); node.setAttribute("aria-hidden", "true"); li.append(node, text); signs.append(li); };
      sign(el("span", null, "sign-tick"), "Affär du har valt"); sign(el("b", "%", "pin-few"), "Bara kampanjpriser"); sign(el("span", "12", "pin-badge"), "Antal kampanjer");
      legend.append(el("p", "Tryck på en affär för att se kampanjerna och välja att handla där.", "hint"), signs); }
    head.append(legend); stage.append(box); side.append(head, ...(week?.panel ? [week.panel] : []), list); root.append(side, stage);
    function open(shop) {
      drawn?.pins.forEach((e, id) => e.classList.toggle("on", id === shop.store_id));
      if (wide.matches) { const panel = el("section", null, "map-shop"), inner = el("div"); panel.append(button("‹ Alla butiker", () => { panel.remove(); head.hidden = list.hidden = false; drawn?.pins.forEach(e => e.classList.remove("on")); }, "btn small quiet"), el("h2", shop.name), inner);
        side.querySelector(".map-shop")?.remove(); head.hidden = list.hidden = true; side.append(panel); void fillShop(inner, shop, offerOpts); }
      else { const s = sheet(shop.name, { onClose: () => drawn?.pins.forEach(e => e.classList.remove("on")) }); void fillShop(s.body, shop, offerOpts); }
    }
    function openArea(areas) {
      const codes = new Set(areas.map(a => a.area_postal_code)), shops = data.stores.filter(s => codes.has(s.postal_code) && s.latitude != null);
      if (!drawn || !shops.length) return;
      const bounds = new drawn.gl.LngLatBounds(spot(shops[0]), spot(shops[0])); shops.forEach(s => bounds.extend(spot(s)));
      // One town shows its shops, and several come apart, also when they are too wide for the screen.
      const { center, zoom } = drawn.map.cameraForBounds(bounds, { padding: 48, maxZoom: 13 }), least = areas.length > 1 ? drawn.map.getZoom() + 1 : SHOPS_FROM + .1;
      drawn.map.easeTo(zoom >= least ? { center, zoom } : { center: [areas[0].longitude, areas[0].latitude], zoom: least });
    }
    function shopRow(s) {
      const r = button(null, () => open(s), "row"), t = el("span"), far = me && s.latitude != null ? distance(me, spot(s)) : s.distance_km;
      t.append(el("span", s.name, "row-title"), el("span", [km(far), plural(s.campaigns, "kampanj", "kampanjer"), s.with_recipes ? `${number(s.with_recipes)} med recept` : null, s.campaigns_unread ? "några kampanjer kan saknas" : null, s.offers_only && !shops ? (s.ordinary_prices ? "kampanjer och några ordinarie priser" : "bara kampanjpriser") : null].filter(Boolean).join(" · "), "row-note"));
      if (!shops) { r.append(logo(s.logo), t, el("span")); return r; }
      const line = el("div", null, "shop-line"), on = shops.has(s.store_id); if (s.offers_only) t.append(N.onlyOffers());
      const b = button(on ? "Ta bort" : "Handla här", async () => { b.disabled = true; let told; try { told = await shops.toggle(s); } catch (error) { told = error.message; } b.disabled = false; notice.textContent = told || "";
        [...list.querySelectorAll(".shop-line")].find(n => n.dataset.shop === s.store_id)?.querySelector(".btn")?.focus({ preventScroll: true }); }, `btn small${on ? " quiet" : ""}`, { "aria-label": on ? `Ta bort ${s.name}` : `Handla på ${s.name}` });
      line.dataset.shop = s.store_id; line.classList.toggle("mine", on); r.append(logo(s.logo), t); line.append(r, b); return line;
    }
    // Chosen shops are green with a tick, on the map as in the list.
    function marks() {
      drawn?.pins.forEach((e, id) => { const on = shops.has(id); e.dataset.label ||= e.getAttribute("aria-label"); e.classList.toggle("mine", on); e.setAttribute("aria-label", `${e.dataset.label}${on ? ", vald" : ""}`); });
    }
    const off = shops ? N.on(() => { marks(); shopList(); snack(); }) : null;
    let shownKey = null;
    function shopList() {
      if (!data) return;
      const rows = el("div", null, "rows"), without = data.stores.filter(s => s.latitude == null);
      const towns = overview && drawn && !drawn.shopsShown();
      // Moving the map redraws the list only when other shops come into view.
      const key = JSON.stringify([towns, towns ? null : visible().map(s => [s.store_id, s.with_recipes, s.campaigns, shops?.has(s.store_id)]), me]);
      if (key === shownKey) return; shownKey = key;
      if (towns) {
        // The whole south: the towns, each zooms the map in.
        list.replaceChildren(el("h2", "Orterna"));
        for (const a of data.areas) { const r = button(null, () => openArea([a]), "row"), t = el("span"); t.append(el("span", a.area_name, "row-title"), el("span", plural(a.stores, "butik", "butiker"), "row-note")); r.append(t, el("span")); rows.append(r); }
        return void list.append(rows);
      }
      const shown = visible();
      list.replaceChildren(el("h2", "Butikerna"));
      if (!shown.length) list.append(el("p", "Inga butiker här. Zooma ut eller flytta kartan.", "hint"));
      shown.forEach(s => rows.append(shopRow(s))); list.append(rows);
      if (!overview && without.length) list.append(el("p", `Vi vet inte var ${without.map(s => s.name).join(", ")} ligger, så ${without.length === 1 ? "den" : "de"} finns bara i listan.`, "hint"));
    }
    function visible() {
      if (overview && drawn) {
        // The shops in view, nearest the person (or the middle of the map) first.
        const view = drawn.map.getBounds(), from = me || drawn.map.getCenter().toArray();
        return data.stores.filter(s => s.latitude != null && view.contains(spot(s))).sort((a, b) => distance(from, spot(a)) - distance(from, spot(b)));
      }
      return me ? [...data.stores].sort((a, b) => (a.latitude == null) - (b.latitude == null) || (a.latitude != null && distance(me, spot(a)) - distance(me, spot(b)))) : data.stores;
    }
    const located = (at, message) => { if (at) me = at; notice.textContent = message || ""; shopList(); };
    async function load(first = true) {
      let found;
      try { found = await api(overview ? "/api/store-map/all" : "/api/store-map", overview ? { choices: N.mapChoices(), shopping: shops ? {} : N.mapShopping() } : request({})); }
      catch (error) { if (alive) { lead.textContent = error.message; if (first && !overview) stage.hidden = true; } return; }
      if (!alive) return;
      data = found;
      // Which place a shop belongs to decides which prices Smako reads when it is chosen.
      if (shops) for (const s of data.stores) { s.area_code = s.postal_code || data.area_postal_code; s.area_name = data.area_name || data.areas?.find(a => a.area_postal_code === s.area_code)?.area_name; }
      const waiting = data.recipes_ready ? "" : " Smako letar recept till kampanjerna, det tar ungefär en minut.";
      lead.textContent = overview
        ? (data.areas.length ? `Smako har kampanjer från ${plural(data.stores.length, "butik", "butiker")} i ${townsOf(data.areas)}. Zooma in där du vill handla, ange ditt postnummer eller tryck på knappen som visar var du är.${waiting}` : "Kampanjerna går inte att visa just nu. Försök igen om en stund.")
        : `${plural(data.stores.length, "butik", "butiker")} i ${data.area_name}.${waiting}`;
      legend.hidden = !data.recipes_ready;
      if (!data.recipes_ready) timer = setTimeout(() => void load(false), 8000);
      if (drawn) { for (const s of data.stores) { const e = drawn.pins.get(s.store_id); if (e) { e.querySelector(".pin-badge")?.remove(); if (s.campaigns) e.append(el("span", String(s.campaigns), "pin-badge")); } } shopList(); return; }
      shopList();
      if (!first) return;
      try {
        drawn = await drawMap(box, { stores: data.stores, areas: overview ? data.areas : null, home: overview ? null : [data.longitude, data.latitude] }, { open, openArea, located, stillHere: () => alive, few: Boolean(shops) });
        if (!alive) { drawn?.map.remove(); return; }
        if (drawn && overview) { drawn.map.on("moveend", shopList); shopList(); }
        root.dataset.map = drawn ? "drawn" : "none";
        if (drawn && week) markWeek(drawn, week, data.stores);
        const first = week?.focus && data.stores.find(s => s.store_id === week.focus);
        if (shops) {
          marks();
          // Without a postcode the map opens where the person's shops are.
          const at = overview && drawn && data.stores.find(s => s.latitude != null && (first ? s === first : shops.has(s.store_id)));
          if (at) drawn.map.fitBounds(around(drawn.gl, spot(at), data.stores.filter(s => s.latitude != null)), { padding: 56, maxZoom: 14, animate: false });
        }
        if (first) open(first);
      } catch (_) { if (alive) { root.dataset.map = "none"; stage.hidden = true; list.prepend(el("p", "Kartan går inte att visa i din webbläsare. Välj butik i listan i stället.", "hint")); } }
    }
    void load();
    snack();
    return { node: root, dispose() { alive = false; off?.(); clearTimeout(timer); drawn?.map.remove(); drawn = null; } };
  }

  // ---- The week's shops (Alternativ C) ---------------------------------------
  // week.numberOf(shop): the shop's number in the week's shopping order, or nothing.
  function markWeek(drawn, week, stores) {
    for (const s of stores) { const e = drawn.pins.get(s.store_id); if (!e) continue; const n = week.numberOf?.(s);
      e.classList.toggle("in-week", Boolean(n)); e.querySelector(".pin-number")?.remove();
      if (n) { e.append(el("span", String(n), "pin-number", { "aria-hidden": "true" })); e.setAttribute("aria-label", `${e.getAttribute("aria-label")}. Butik ${n} i din vecka`); } }
  }
  // A small map of some shops: numbered (the shopping order) or chosen (tap to choose).
  // Interaction is optional; without a map library the caller's list is enough.
  async function miniMap(box, shops, { numbers = null, chosen = null, onTap = null, interactive = false, locate = false } = {}) {
    const placed = shops.filter(s => s.latitude != null); if (!placed.length) return null;
    const gl = await loadLibrary(); if (!box.isConnected) return null;
    const bounds = new gl.LngLatBounds(spot(placed[0]), spot(placed[0])); placed.forEach(s => bounds.extend(spot(s)));
    const map = new gl.Map({ container: box, style: style(), bounds, fitBoundsOptions: { padding: 44, maxZoom: 14 }, minZoom: 4, maxZoom: 17, maxBounds: [[4, 53], [31, 71]],
      interactive, attributionControl: false, dragRotate: false, pitchWithRotate: false, locale: { "NavigationControl.ZoomIn": "Zooma in", "NavigationControl.ZoomOut": "Zooma ut", "Map.Title": "Karta över butikerna" } });
    map.on("error", () => {}); map.addControl(new gl.AttributionControl({ compact: true }), "bottom-left");
    if (interactive) { map.touchZoomRotate.disableRotation(); map.addControl(new gl.NavigationControl({ showCompass: false }), "top-right"); }
    if (locate && navigator.geolocation) {
      let me = null;
      const find = button(null, () => { find.setAttribute("aria-busy", "true");
        navigator.geolocation.getCurrentPosition(p => { find.removeAttribute("aria-busy"); const at = [p.coords.longitude, p.coords.latitude];
          (me ||= new gl.Marker({ element: el("span", null, "here", { role: "img", "aria-label": "Du är här" }) }).addTo(map)).setLngLat(at);
          map.fitBounds(around(gl, at, placed), { padding: 44, maxZoom: 14 }); }, () => find.removeAttribute("aria-busy"), { enableHighAccuracy: false, timeout: 15000, maximumAge: 300000 });
      }, "locate", { "aria-label": "Visa var jag är", title: "Visa var jag är" });
      find.append(el("span", null, "locate-icon", { "aria-hidden": "true" }));
      map.addControl({ onAdd() { const c = el("div", null, "maplibregl-ctrl maplibregl-ctrl-group"); c.append(find); return c; }, onRemove() {} }, "top-right");
    }
    const pins = new Map();
    for (const s of [...placed].reverse()) {
      const n = numbers?.get(s.store_id), on = chosen?.has(s.store_id);
      const label = `${s.name}${n ? `, butik ${n}` : ""}`;
      const e = onTap ? button(null, () => onTap(s), "pin", { "aria-label": label, ...(chosen ? { "aria-pressed": String(Boolean(on)) } : {}) }) : el("span", null, "pin", { role: "img", "aria-label": label });
      e.append(logo(s.logo, "pin-logo")); if (n) { e.classList.add("in-week"); e.append(el("span", String(n), "pin-number", { "aria-hidden": "true" })); }
      if (chosen) e.classList.toggle("chosen", Boolean(on));
      pins.set(s.store_id, e); new gl.Marker({ element: e, anchor: "bottom" }).setLngLat(spot(s)).addTo(map);
    }
    return { map, pins, dispose: () => map.remove() };
  }

  // ---- In the plan ---------------------------------------------------------
  // Alternativ C gives ``swap`` (another suggestion in a meal's place), ``note`` (after filling the
  // week), ``add`` (instead of addPicks), ``full`` (the page's own button works out the purchases) and ``fresh`` (a new week although there is a plan).
  function picksPanel({ onDone, swap = null, note = "", add = null, fresh = false, full = false }) {
    const rows = picks(); if (!rows.length) return null;
    const box = el("section", null, "panel picks"), has = N.planHasRecipes() && !fresh;
    const mapped = rows.every(p => p.item); // Otherwise some are suggestions.
    box.append(el("h2", `${plural(rows.length, "valt recept", "valda recept")}${mapped ? " från kartan" : ""}`));
    if (note) box.append(el("p", note, "hint", { role: "status" }));
    for (const p of rows) {
      const r = el("div", null, "pick"), t = el("div"), acts = el("div", null, "pick-acts");
      t.append(el("strong", p.name), el("p", p.pick ? `${p.item} köps på ${p.store}` : p.item || p.about || "Förslag från Smako", "meta"));
      if (swap && p.base) acts.append(button("Byt", async e => { const b = e?.currentTarget; if (b) b.disabled = true; await swap(p); if (b) b.disabled = false; }, "btn small", { "aria-label": `Byt ${p.name} mot ett annat förslag` }));
      acts.append(button("Ta bort", () => removePick(p.key), "btn small quiet", { "aria-label": `Ta bort ${p.name}` })); r.append(t, acts); box.append(r);
    }
    if (rows.some(p => p.pick)) box.append(el("p", "Kampanjvarorna köps i butiken du valde på kartan. Resten av listan jämför Smako som vanligt.", "hint"));
    // A plan made for another place cannot take these: the picks are bought here.
    const here = has && (S.plan.request?.postal_code || "") === (S.location?.area_postal_code || saved.postcode || "");
    if (here) box.append(button(add ? "Lägg till och räkna om inköpen" : "Lägg till i matplanen", async () => { if (await (add ? add(rows) : N.addPicks(picks(), removePick))) onDone(); }, "btn primary cta"),
      button(rows.length === 1 ? "Skapa en ny matplan med receptet" : `Skapa en ny matplan med de ${rows.length} recepten`, async () => { if (await N.createFromPicks(rows)) { saved.mapPicks = []; savePicks(); onDone(); } }, "btn"),
      el("p", "En ny matplan ersätter den du har nu.", "hint"));
    else if (S.location && swap) {
      if (has) box.append(el("p", "Din matplan är gjord för en annan plats. Recepten blir en ny matplan som ersätter den.", "hint"));
      if (!full) box.append(button("Räkna ut inköpen", async () => { if (await N.createFromPicks(rows)) { saved.mapPicks = []; savePicks(); onDone(); } }, "btn"));
      box.append(el("p", fresh && N.planHasRecipes() ? "Den nya matplanen ersätter den du har nu." : "Smako räknar ut var det är billigast att handla recepten och dina egna varor.", "hint"));
    } else if (S.location) {
      if (has) box.append(el("p", "Din matplan är gjord för en annan plats. Recepten från kartan blir en ny matplan som ersätter den.", "hint"));
      box.append(button(`Skapa matplan med ${plural(rows.length, "recept", "recept")}`, async () => { if (await N.createFromPicks(rows)) { saved.mapPicks = []; savePicks(); onDone(); } }, "btn primary cta"));
    }
    return box;
  }
  // What happened to the campaign items of this plan.
  function pickNotes() {
    const rows = S.plan?.plan?.personal?.checks?.store_picks || []; if (!rows.length) return null;
    const box = el("section", null, "panel picks"); box.append(el("h2", "Kampanjvaror från kartan"));
    const text = r => r.status === "bought" ? `Köps på ${r.store_name}.` : r.status === "other_product" ? `Passade inte receptet. Smako köper ${r.bought || "en annan vara"}${r.bought_store ? ` på ${r.bought_store}` : ""}.` : r.status === "not_needed" ? "Receptet behöver inte köpa varan." : `Går inte att köpa på ${r.store_name} i den mängd receptet behöver, så Smako valde en annan vara.`;
    for (const r of rows) { const p = el("div", null, "pick"), t = el("div"); t.append(el("strong", r.name), el("p", text(r), "meta")); p.append(t); box.append(p); }
    return box;
  }
  N.storeMap = { useList, screen, picksPanel, pickNotes, picks, addRow, swapPick, removePick, libraryId, pickOf, closeSheets, miniMap, logo, distance, refreshBar: snack };
})();
