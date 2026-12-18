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
  const picks = () => saved.mapPicks || (saved.mapPicks = []);
  const savePicks = () => { persist(); emit(); };
  const pickKey = row => row.recipe_id || row.url;
  const isPicked = row => picks().some(p => p.key === pickKey(row));
  function addPick(row, offer, shop, recipe = null) {
    const limits = N.guest(), cap = limits?.recipes || 21;
    if (picks().length >= cap) throw new Error(limits ? `Som gäst väljer du högst ${cap} recept. Med ett konto får du fler.` : `Du kan välja högst ${cap} recept.`);
    picks().push({ key: pickKey(row), name: row.name, meal_type: row.meal_type || "dinner", recipe_id: row.recipe_id || null, recipe,
      store: shop.name, item: offer.name,
      pick: offer.product_key ? { slot_id: "new", store_id: shop.store_id, store_name: shop.name.slice(0, 160), product_key: offer.product_key, name: offer.name.slice(0, 240), ...(row.ingredient ? { ingredient: row.ingredient } : {}) } : null });
    savePicks(); snack();
  }
  function removePick(key) { saved.mapPicks = picks().filter(p => p.key !== key); savePicks(); snack(); }
  let snackBar = null;
  function snack() {
    snackBar?.remove(); snackBar = null;
    if (!picks().length || location.hash !== "#karta") return;
    snackBar = el("div", null, "snack", { role: "status" });
    snackBar.append(el("span", `${picks().length} recept ${picks().length === 1 ? "valt" : "valda"}`), button("Visa matplan", () => { closeSheets(); location.hash = "#mat"; }, "snack-go"));
    ([...sheets].at(-1) || document.body).append(snackBar); // In the sheet on top, or it cannot be pressed.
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
  const request = extra => ({ postal_code: saved.postcode, choices: N.mapChoices(), shopping: N.mapShopping(), ...extra });

  // ---- One campaign item ---------------------------------------------------
  async function openOffer(offer, shop) {
    const { dialog, body } = sheet(offer.name), status = el("p", "Letar recept.", "hint", { role: "status" });
    const top = el("div", null, "offer-top"), text = el("div");
    text.append(price(offer), el("p", [offer.brand, offer.amount, shop.name].filter(Boolean).join(" · "), "meta"), offer.valid_to ? el("p", `Gäller t.o.m. ${day(offer.valid_to)}`, "meta") : "");
    top.append(picture(offer, "offer-img big"), text);
    const mine = el("p", null, "my-food"); mine.append(el("span", `Dina matval: ${N.foodText()}`), button("Ändra", () => { closeSheets(); location.hash = "#matval"; }, "link"));
    const list = el("div", null, "offer-recipes"); body.append(top, mine, status, list);
    let data;
    const load = async () => { data = await api("/api/store-map/recipes", request({ store_id: offer.store_id, product_id: offer.product_id, servings: N.planServings(), at_home: N.staplesAtHome(), sort: saved.mapSort === "price" ? "price" : "fit" })); };
    const SORTS = [["fit", "Passar varan bäst"], ["price", "Billigast per portion"]];
    // The heading with a sort button; the choices show when it is pressed and close again when one is made.
    const sorting = () => {
      const box = el("div", null, "sort-head"), now = saved.mapSort === "price" ? "price" : "fit";
      const row = el("div", null, "chips", { id: "map-sort", role: "radiogroup", "aria-label": "Sortera recepten" }); row.hidden = true;
      const toggle = button(now === "price" ? "Sortera: billigast" : "Sortera", () => {
        row.hidden = !row.hidden; toggle.setAttribute("aria-expanded", String(!row.hidden));
        if (!row.hidden) row.querySelector('[aria-checked="true"]').focus();
      }, "btn small sort", { "aria-expanded": "false", "aria-controls": "map-sort" });
      for (const [value, label] of SORTS) row.append(button(label, async () => {
        if (value === now) { toggle.click(); toggle.focus(); return; }
        saved.mapSort = value; persist();
        try { await load(); draw(); list.querySelector(".sort")?.focus(); } catch (error) { saved.mapSort = now; persist(); status.textContent = error.message; }
      }, "chip", { role: "radio", "aria-checked": String(value === now) }));
      box.append(el("h3", "Smakos recept"), toggle, row); return box;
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
    const addButton = (row, add) => {
      const b = button("", async () => {
        if (isPicked(row)) { removePick(pickKey(row)); draw(); return; }
        status.textContent = "";
        try { await add(); } catch (error) { status.textContent = error.message; status.scrollIntoView({ block: "center" }); } draw();
      }, "btn small");
      const draw = () => { const on = isPicked(row); b.textContent = on ? "Tillagt" : "Lägg till"; b.classList.toggle("primary", !on); b.setAttribute("aria-pressed", String(on)); b.setAttribute("aria-label", `${on ? "Ta bort" : "Lägg till"} ${row.name}`); };
      draw(); return b;
    };
    function draw() {
      list.replaceChildren(); status.textContent = "";
      if (!data.checked) list.append(el("p", "Innehållet i varan går inte att kontrollera mot dina allergier och val, så vi visar inga recept för den.", "hint warn"));
      if (data.recipes.length) {
        list.append(data.total > 1 ? sorting() : el("h3", "Smakos recept"));
        list.append(el("p", "Priset per portion räknar det som går åt. I butiken köper du hela förpackningar. Det du har valt under \"Har du hemma?\" räknas inte med.", "hint"));
      }
      for (const row of data.recipes) {
        const card = el("article", null, "map-recipe"), facts = el("div");
        facts.append(el("h4", row.name), el("p", [{ breakfast: "Frukost", snack: "Mellanmål" }[row.meal_type], plural(row.ingredients.length, "ingrediens", "ingredienser"), row.active_minutes ? `${row.active_minutes} min` : null].filter(Boolean).join(" · "), "meta"), recipePrice(row.price));
        card.append(facts, addButton(row, async () => addPick(row, offer, shop)));
        const more = el("details", null, "recipe-more"), ul = el("ul", null, "ingredients");
        for (const i of row.ingredients) ul.append(el("li", `${number(i.quantity)} ${i.unit} ${i.name}`));
        more.append(el("summary", "Visa ingredienserna"), ul); card.append(more); list.append(card);
      }
      if (data.external.length) {
        list.append(el("h3", "Från andra sidor"), el("p", "Namnet passar varan. Smako läser receptet när du trycker på Visa ingredienser och pris. Hur rätten lagas står på sidan.", "hint"));
        for (const row of data.external) {
          const card = el("article", null, "map-recipe"), facts = el("div"), a = el("a", `Läs hos ${row.site}`, null, { target: "_blank", rel: "noopener noreferrer" });
          if (/^https:\/\//.test(row.url)) a.href = row.url;
          const read = row.read, d = read?.draft, against = d?.checks?.contains || [], lines = (d?.ingredients || []).filter(i => i.status !== "heading");
          facts.append(el("h4", row.name));
          if (d) facts.append(el("p", [plural(lines.length, "ingrediens", "ingredienser"), d.source.total_minutes ? `${d.source.total_minutes} min` : null].filter(Boolean).join(" · "), "meta"));
          if (against.length) facts.append(el("p", `Passar inte dina matval: ${against.map(f => f.line).join(", ")}.`, "check-self"));
          else if (d) facts.append(recipePrice(read.price));
          facts.append(a);
          if (row.check.length && !against.length) facts.append(el("p", `Kontrollera själv: ${row.check.join(", ")}.${d?.checks?.unclear?.length ? ` Smako vet inte vad de här innehåller: ${d.checks.unclear.join(", ")}.` : ""}`, "check-self"));
          card.append(facts, addButton(row, async () => N.linkRecipe(null, { url: row.url, draft: row.read?.draft || null, onPick: recipe => { addPick({ ...row, name: recipe.name }, offer, shop, recipe); draw(); } })));
          if (d) {
            const more = el("details", null, "recipe-more"), ul = el("ul", null, "ingredients");
            for (const i of d.ingredients) ul.append(el("li", i.text, i.status === "heading" ? "part" : null));
            more.open = true; more.append(el("summary", d.servings ? `Ingredienser för ${plural(d.servings, "portion", "portioner")}` : "Ingredienser"), ul); card.append(more);
          } else {
            const note = el("p", null, "hint recipe-more", { role: "status" }); note.hidden = true;
            const show = button("Visa ingredienser och pris", async () => {
              show.disabled = true; note.hidden = false; note.textContent = `Läser receptet hos ${row.site}.`;
              try {
                row.read = await api("/api/store-map/linked-recipe", request({ store_id: offer.store_id, product_id: offer.product_id, servings: N.planServings(), at_home: N.staplesAtHome(), url: row.url }));
                draw(); [...list.querySelectorAll(".map-recipe")].find(c => c.dataset.url === row.url)?.querySelector("summary")?.focus({ preventScroll: true });
              } catch (error) { show.disabled = false; note.textContent = error.message; }
            }, "btn small quiet recipe-more show-linked", { "aria-label": `Visa ingredienser och pris för ${row.name}` });
            card.append(show, note);
          }
          card.dataset.url = row.url; list.append(card);
        }
      }
      if (!data.ready) { list.append(el("p", "Smako letar fortfarande recept till kampanjerna. De visas här när de är klara.", "hint")); return; }
      if (data.checked && !data.recipes.length && !data.external.length) list.append(el("p", data.hidden ? "Inga recept passar dina matval." : data.missing ? "Butikerna saknar just nu någon ingrediens till recepten för varan." : "Vi har inga recept för varan än.", "hint"));
      if (data.hidden && data.checked) list.append(el("p", `${plural(data.hidden, "recept visas inte eftersom det", "recept visas inte eftersom de")} inte passar dina matval.`, "hint"));
      if (data.missing && data.recipes.length) list.append(el("p", `${plural(data.missing, "recept visas inte eftersom", "recept visas inte eftersom")} butikerna saknar någon ingrediens.`, "hint"));
    }
    draw();
    while (!data.ready) {
      await wait(8000); if (!dialog.open) return;
      try { await load(); if (data.ready) draw(); } catch { /* The next round asks again. */ }
    }
  }

  // ---- One shop ------------------------------------------------------------
  function offerRow(offer, shop) {
    const row = button(null, () => void openOffer(offer, shop), "offer"), text = el("span", null, "offer-text");
    text.append(el("strong", offer.name), el("small", [offer.brand, offer.amount].filter(Boolean).join(" · ")));
    text.append(offer.recipes ? el("small", `${plural(offer.recipes, "recept", "recept")} för dig`, "fits") : el("small", !offer.checked ? "Innehållet går inte att kontrollera" : offer.hidden ? "Inga recept passar dina matval" : "Inga recept än"));
    row.append(picture(offer), text, price(offer)); return row;
  }
  // The list is drawn again once, when the recipes are there, so it does not jump while somebody reads it.
  async function whenReady(body, shop, status) {
    for (;;) {
      await wait(8000); if (!status.isConnected) return; // Closed, or another shop is open.
      try { if ((await api("/api/store-map/store", request({ store_id: shop.store_id }))).recipes_ready) return void (status.isConnected && fillShop(body, shop)); } catch { /* The next round asks again. */ }
    }
  }
  async function fillShop(body, shop) {
    const head = el("div", null, "shop-head"), text = el("div");
    text.append(el("p", [shop.address, km(shop.distance_km)].filter(Boolean).join(" · "), "meta"), el("p", shop.campaigns ? `${plural(shop.campaigns, "kampanj", "kampanjer")}${shop.valid_to ? ` · de flesta t.o.m. ${day(shop.valid_to)}` : ""}` : "Inga kampanjer just nu", "meta"));
    if (shop.with_recipes) text.append(el("p", `${number(shop.with_recipes)} av dem har recept för dig`, "meta"));
    head.append(logo(shop.logo, "logo big"), text); const status = el("p", "Hämtar kampanjerna.", "hint", { role: "status" });
    body.replaceChildren(head, ...(shop.offers_only ? [el("p", shop.ordinary_prices ? `Smako har butikens kampanjer och ordinarie pris på ${plural(shop.ordinary_prices, "vara", "varor")} som har varit på kampanj. Övriga varor köps i andra butiker.` : "Smako har bara kampanjpriserna i den här butiken. Varor utan kampanj köps i andra butiker.", "hint only-offers")] : []), status);
    let data;
    try { data = await api("/api/store-map/store", request({ store_id: shop.store_id })); } catch (error) { status.textContent = error.message; return; }
    status.textContent = data.recipes_ready ? "" : "Smako letar fortfarande recept till kampanjerna. De visas här när de är klara.";
    if (!data.recipes_ready) void whenReady(body, shop, status);
    if (!data.offers.length && !data.others.length) { status.textContent = shop.offers_only ? "Vi hittar inga kampanjer i butiken just nu." : "Smako har butikens vanliga priser och använder dem i matplanen."; return; }
    if (data.offers.length) { const box = el("section", null, "offers"); box.append(el("h3", "Kampanjer med recept"), ...data.offers.map(o => offerRow(o, shop))); body.append(box); }
    if (data.others.length) {
      const more = el("details", null, "offers"); if (!data.offers.length) more.open = true;
      const extra = data.others_total - data.others.length;
      more.append(el("summary", `Fler kampanjer (${data.others_total})`)); let filled = false;
      const fill = () => { if (filled || !more.open) return; filled = true; more.append(...data.others.map(o => offerRow(o, shop))); if (extra > 0) more.append(el("p", `Och ${extra} till i butiken.`, "hint")); };
      more.addEventListener("toggle", fill); fill(); body.append(more);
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
  function style() {
    const line = (id, kinds, color, widths, extra = {}) => ({ id, type: "line", source: "area", "source-layer": "roads", filter: ["in", ["get", "kind"], ["literal", kinds]], layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": color, "line-width": ["interpolate", ["exponential", 1.5], ["zoom"], ...widths] }, ...extra });
    const places = (id, kinds, size, minzoom, color) => ({ id, type: "symbol", source: "area", "source-layer": "places", minzoom, filter: ["in", ["get", "kind"], ["literal", kinds]],
      layout: { "text-field": ["get", "name"], "text-font": ["medium"], "text-size": size, "text-max-width": 8 }, paint: { "text-color": color, "text-halo-color": "#ffffff", "text-halo-width": 1.5 } });
    return { version: 8, glyphs: new URL(`${BASE}fonts/`, location.origin).href + "{fontstack}/{range}.pbf",
      sources: { area: { type: "vector", url: `pmtiles://${new URL(`${BASE}lund-malmo-20261214.pmtiles`, location.origin).href}`, attribution: "© OpenStreetMap" } },
      layers: [
        { id: "back", type: "background", paint: { "background-color": "#eef1ec" } },
        { id: "earth", type: "fill", source: "area", "source-layer": "earth", paint: { "fill-color": "#f5f4ef" } },
        { id: "green", type: "fill", source: "area", "source-layer": "landuse", paint: { "fill-color": "#dcead6" } },
        { id: "water", type: "fill", source: "area", "source-layer": "water", filter: ["==", ["geometry-type"], "Polygon"], paint: { "fill-color": "#bcdbe8" } },
        line("paths", ["path"], "#e3e1d8", [13, 0.5, 18, 4], { minzoom: 13 }), line("small", ["minor_road"], "#ffffff", [11, 0.6, 14, 2.5, 18, 16]), line("rail", ["rail"], "#c9cbc6", [10, 0.5, 16, 2]),
        line("major", ["major_road"], "#ffffff", [8, 0.8, 14, 5, 18, 24]), line("motor", ["highway"], "#f3d9a4", [7, 1, 14, 6, 18, 26]),
        { id: "names", type: "symbol", source: "area", "source-layer": "roads", minzoom: 14, filter: ["in", ["get", "kind"], ["literal", ["major_road", "minor_road"]]], layout: { "symbol-placement": "line", "text-field": ["get", "name"], "text-font": ["regular"], "text-size": 11 }, paint: { "text-color": "#6b736e", "text-halo-color": "#ffffff", "text-halo-width": 1.2 } },
        places("parts", ["neighbourhood", "macrohood"], 12, 12, "#68736d"), places("towns", ["locality"], ["interpolate", ["linear"], ["zoom"], 8, 12, 13, 17], 0, "#25332d"),
      ] };
  }
  function pin(shop, open) {
    const b = button(null, () => open(shop), "pin", { "aria-label": `${shop.name}, ${shop.with_recipes ? plural(shop.with_recipes, "kampanj med recept", "kampanjer med recept") : plural(shop.campaigns, "kampanj", "kampanjer")}` });
    b.append(logo(shop.logo, "pin-logo")); if (shop.with_recipes) b.append(el("span", String(shop.with_recipes), "pin-badge")); return b;
  }
  async function drawMap(box, data, open, stillHere) {
    const gl = await loadLibrary(); if (!stillHere()) return null;
    const near = data.stores.filter(s => s.latitude != null), bounds = new gl.LngLatBounds([data.longitude, data.latitude], [data.longitude, data.latitude]);
    for (const s of near.filter((s, i) => i < 6 || s.distance_km <= 4)) bounds.extend([s.longitude, s.latitude]);
    const map = new gl.Map({ container: box, style: style(), bounds, fitBoundsOptions: { padding: 56, maxZoom: 14 }, minZoom: 8, maxZoom: 17, attributionControl: false, dragRotate: false, pitchWithRotate: false,
      locale: { "NavigationControl.ZoomIn": "Zooma in", "NavigationControl.ZoomOut": "Zooma ut", "Map.Title": "Karta över butikerna" } });
    map.touchZoomRotate.disableRotation(); map.on("error", () => {}); // A tile that fails leaves a blank square; the shops stay.
    map.addControl(new gl.NavigationControl({ showCompass: false }), "top-right"); map.addControl(new gl.AttributionControl({ compact: false }), "bottom-left");
    new gl.Marker({ element: el("span", null, "here", { role: "img", "aria-label": "Ditt postnummer" }) }).setLngLat([data.longitude, data.latitude]).addTo(map);
    // Shops nearest last, so the nearest lies on top where pins meet.
    const pins = new Map();
    for (const s of [...near].reverse()) { const e = pin(s, open); pins.set(s.store_id, e); new gl.Marker({ element: e, anchor: "bottom" }).setLngLat([s.longitude, s.latitude]).addTo(map); }
    return { map, pins };
  }
  function screen({ openPlace }) {
    let alive = true, drawn = null, timer = null;
    const wide = matchMedia("(min-width:900px)");
    const root = el("div", null, "map-screen"), head = el("div", null, "map-head"), side = el("aside", null, "map-side"), stage = el("div", null, "map-stage"), box = el("div", null, "map-box"), list = el("section", null, "map-list");
    const lead = el("p", "Hämtar butikerna.", "lead", { role: "status" });
    const place = el("div", null, "links"); place.append(button(saved.postcode ? N.placeText() : "Ange postnummer", openPlace, "btn small", { "aria-label": saved.postcode ? `Var du handlar: ${N.placeText()}. Ändra` : "Ange postnummer" }), button("Mina matval", () => { location.hash = "#matval"; }, "btn small quiet"));
    head.append(el("h1", "Kampanjer nära dig"), lead, place);
    const legend = el("p", "Tryck på en butik för att se kampanjerna. Siffran visar hur många av dem som har recept för dig.", "hint map-legend"); legend.hidden = true;
    head.append(legend); stage.append(box); side.append(head, list); root.append(side, stage);
    function open(shop) {
      drawn?.pins.forEach((e, id) => e.classList.toggle("on", id === shop.store_id));
      if (wide.matches) { const panel = el("section", null, "map-shop"), inner = el("div"); panel.append(button("‹ Alla butiker", () => { panel.remove(); head.hidden = list.hidden = false; drawn?.pins.forEach(e => e.classList.remove("on")); }, "btn small quiet"), el("h2", shop.name), inner);
        side.querySelector(".map-shop")?.remove(); head.hidden = list.hidden = true; side.append(panel); void fillShop(inner, shop); }
      else { const s = sheet(shop.name, { onClose: () => drawn?.pins.forEach(e => e.classList.remove("on")) }); void fillShop(s.body, shop); }
    }
    function shopList(data) {
      const without = data.stores.filter(s => s.latitude == null);
      list.replaceChildren(el("h2", "Butikerna")); const rows = el("div", null, "rows");
      for (const s of data.stores) { const r = button(null, () => open(s), "row"), t = el("span"); t.append(el("span", s.name, "row-title"), el("span", [km(s.distance_km), plural(s.campaigns, "kampanj", "kampanjer"), s.offers_only ? (s.ordinary_prices ? "kampanjer och några ordinarie priser" : "bara kampanjpriser") : null].filter(Boolean).join(" · "), "row-note"));
        r.append(logo(s.logo), t, s.with_recipes ? el("span", String(s.with_recipes), "count", { "aria-label": `${s.with_recipes} med recept` }) : el("span")); rows.append(r); }
      list.append(rows); if (without.length) list.append(el("p", `Vi vet inte var ${without.map(s => s.name).join(", ")} ligger, så ${without.length === 1 ? "den" : "de"} finns bara i listan.`, "hint"));
    }
    async function load(first = true) {
      let data;
      try { data = await api("/api/store-map", request({})); } catch (error) { if (alive) { lead.textContent = error.message; if (first) stage.hidden = true; } return; }
      if (!alive) return;
      lead.textContent = `${plural(data.stores.length, "butik", "butiker")} i ${data.area_name}.${data.recipes_ready ? "" : " Smako letar recept till kampanjerna, det tar ungefär en minut."}`;
      legend.hidden = !data.recipes_ready; shopList(data);
      if (!data.recipes_ready) timer = setTimeout(() => void load(false), 8000);
      if (drawn) { for (const s of data.stores) { const e = drawn.pins.get(s.store_id); if (e) { e.querySelector(".pin-badge")?.remove(); if (s.with_recipes) e.append(el("span", String(s.with_recipes), "pin-badge")); } } return; }
      if (!first) return;
      try { drawn = await drawMap(box, data, open, () => alive); if (!alive) drawn?.map.remove(); }
      catch (_) { if (alive) { stage.hidden = true; list.prepend(el("p", "Kartan går inte att visa i din webbläsare. Välj butik i listan i stället.", "hint")); } }
    }
    if (saved.postcode) void load(); else { lead.textContent = "Ange ditt postnummer, så visar vi butikerna nära dig."; stage.hidden = true; }
    snack();
    return { node: root, dispose() { alive = false; clearTimeout(timer); drawn?.map.remove(); drawn = null; } };
  }

  // ---- In the plan ---------------------------------------------------------
  function picksPanel({ onDone }) {
    const rows = picks(); if (!rows.length) return null;
    const box = el("section", null, "panel picks"), has = N.planHasRecipes();
    box.append(el("h2", `${plural(rows.length, "valt recept", "valda recept")} från kartan`));
    for (const p of rows) { const r = el("div", null, "pick"), t = el("div"); t.append(el("strong", p.name), el("p", p.pick ? `${p.item} köps på ${p.store}` : p.item, "meta")); r.append(t, button("Ta bort", () => removePick(p.key), "btn small quiet", { "aria-label": `Ta bort ${p.name}` })); box.append(r); }
    box.append(el("p", "Kampanjvarorna köps i butiken du valde på kartan. Resten av listan jämför Smako som vanligt.", "hint"));
    // A plan made for another place cannot take these: the picks are bought here.
    const here = has && (S.plan.request?.postal_code || "") === (S.location?.area_postal_code || saved.postcode || "");
    if (here) box.append(button("Lägg till i matplanen", async () => { if (await N.addPicks(picks(), removePick)) onDone(); }, "btn primary cta"),
      button(rows.length === 1 ? "Skapa en ny matplan med receptet" : `Skapa en ny matplan med de ${rows.length} recepten`, async () => { if (await N.createFromPicks(rows, false)) { saved.mapPicks = []; savePicks(); onDone(); } }, "btn"),
      el("p", "En ny matplan ersätter den du har nu.", "hint"));
    else if (S.location) {
      if (has) box.append(el("p", "Din matplan är gjord för en annan plats. Recepten från kartan blir en ny matplan som ersätter den.", "hint"));
      const want = N.plannedMeals(rows);
      box.append(button(`Skapa matplan med ${plural(rows.length, "recept", "recept")}`, async () => { if (await N.createFromPicks(rows, false)) { saved.mapPicks = []; savePicks(); onDone(); } }, "btn primary cta"));
      if (want > rows.length) box.append(button(`Fyll på till ${want} måltider`, async () => { if (await N.createFromPicks(rows, true)) { saved.mapPicks = []; savePicks(); onDone(); } }, "btn"), el("p", "Smako väljer resten efter dina val nedan. Det tar längre tid, eftersom måltiderna väljs en i taget.", "hint"));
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
  N.storeMap = { screen, picksPanel, pickNotes, picks, libraryId };
})();
