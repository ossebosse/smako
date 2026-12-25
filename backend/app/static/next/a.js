/* Alternativ A: five tabs. Home shows the two ways to use Smako: write a
   shopping list, or plan meals. Both end on the Handla tab, store by store.
   The pantry has its own tab and the account is reached from the top. */
(() => {
  "use strict";
  const N = window.SmakoNext, { el, button, S, saved } = N;
  const main = document.getElementById("main"), busy = document.getElementById("busy"), placeButton = document.getElementById("place"), accountLink = document.getElementById("account"), dialog = document.getElementById("place-dialog");
  let disposers = [];
  // A part of the page that is rebuilt whenever something changes.
  const live = (node, build) => { const draw = () => node.replaceChildren(...[build()].flat().filter(Boolean)); draw(); disposers.push(N.on(draw)); return node; };
  const go = hash => { if (location.hash === hash) render(); else location.hash = hash; };
  const link = (text, hash, cls) => el("a", text, cls, { href: hash });

  // Icons are symbols in a.html; this places one.
  const icon = (id, cls = "icon") => { const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), use = document.createElementNS("http://www.w3.org/2000/svg", "use"); svg.setAttribute("class", cls); svg.setAttribute("aria-hidden", "true"); use.setAttribute("href", `#i-${id}`); svg.append(use); return svg; };
  // The bar above the menu: what you have chosen on the left, the next step on the right.
  function sticky(...nodes) { const bar = el("div", null, "sticky"), inner = el("div"); inner.append(...nodes); bar.append(inner); return bar; }
  const placeFirst = () => button("Välj var du handlar", openPlace, "btn primary cta");
  // Until a place is chosen, the screens that need one ask for it first. Afterwards
  // it is changed in this row; the top of the page leads to the map.
  const placeRow = () => live(el("div"), () => { if (!S.location) { const p = el("section", null, "panel"); p.append(el("h2", "Var handlar du?"), N.postcodeBox()); return p; } const row = button(null, openPlace, "row", { "aria-label": `Var du handlar: ${N.placeText()}` });
    row.append(el("span", "Var du handlar", "row-title"), el("span", N.placeText(), "row-value"), icon("chev", "icon sm")); const box = el("section", null, "rows"); box.append(row); return box; });
  // Plan meals in three steps: choose, the recipes, the shopping list.
  function steps(at) {
    const bar = el("div", null, "flow", { role: "img", "aria-label": `Steg ${at} av 3` });
    for (let i = 1; i <= 3; i++) bar.append(el("i", null, i <= at ? "on" : null));
    return bar;
  }
  // A choice most people leave alone: a row with its current value that opens a sheet.
  function choiceRows() {
    return live(el("section", null, "rows", { "aria-label": "Fler val" }), () => N.moreChoices().map(group => {
      const row = button(null, () => openChoice(group), "row", { "aria-label": `${group.title}: ${group.summary()}` });
      row.append(el("span", group.title, "row-title"), el("span", group.summary(), "row-value"), icon("chev", "icon sm"));
      return row;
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

  // Recipes chosen on the map wait here until they are put in the plan.
  const mapPicks = () => live(el("div"), () => N.storeMap.picksPanel({ onDone: () => { screens.mat.editing = false; go("#mat"); render(); } }));

  const screens = {
    hem() {
      const head = el("div"); head.append(el("h1", "Vad vill du göra?"), el("p", "Smako jämför priserna i butikerna nära dig och visar var du handlar vad.", "lead"));
      const ways = el("div", null, "ways");
      const way = (title, note, hash, cls = "") => { const a = el("a", null, `way ${cls}`, { href: hash }), text = el("span"), go = el("span", null, "way-go"); text.append(el("span", title, "way-title"), el("span", note, "way-note")); go.append(icon("chev")); a.append(text, go); return a; };
      ways.append(way("Skriv en inköpslista", "Lägg till det du behöver. Smako letar upp de butiker där hela listan blir billigast.", "#lista", "main"),
        way("Planera veckans mat", "Få recept efter dina val och en inköpslista för alltihop.", "#mat"),
        way("Kampanjer nära dig", "Se butikerna på karta och få recept på det som är nedsatt.", "#karta"));
      const current = live(el("div"), () => { if (!S.plan) return null; const p = el("section", null, "panel"), b = N.basket(), recipes = S.plan.plan.personal.slots.filter(s => s.recipe).length;
        p.append(el("p", "Senast", "eyebrow"), el("h2", recipes ? `${recipes} recept och inköpslista` : "Din inköpslista"), el("p", `${N.totalText()} i ${b.store_count} ${b.store_count === 1 ? "butik" : "butiker"}`, "meta"));
        const row = el("div", null, "links"); if (recipes) row.append(link("Visa recepten", "#mat")); row.append(link("Öppna handlingslistan", "#handla")); p.append(row); return p; });
      const navRow = (title, value, hash) => { const a = el("a", null, "row", { href: hash }); a.append(el("span", title, "row-title"), el("span", value, "row-value"), icon("chev", "icon sm")); return a; };
      const mine = live(el("section", null, "rows"), () => [(() => { const row = button(null, openPlace, "row", { "aria-label": `Var du handlar: ${N.placeText()}` }); row.append(el("span", "Var du handlar", "row-title"), el("span", N.placeText(), "row-value"), icon("chev", "icon sm")); return row; })(), navRow("Mina matval", N.foodText(), "#matval"), navRow("Skafferi", N.pantrySummary(), "#skafferi"), navRow(N.signedIn() ? "Mitt konto" : "Logga in eller skapa konto", "", "#konto")]);
      return [head, ways, current, mine];
    },
    lista() {
      const head = el("div"); head.append(el("h1", "Inköpslista"), el("p", "Skriv varan som du brukar säga den. Vill du ha ett visst märke väljer du en bestämd vara.", "lead"));
      const cta = live(el("div"), () => {
        const withRecipes = N.planHasRecipes(), n = S.items.length;
        if (n && !S.location) return placeFirst();
        const main = button(withRecipes ? "Räkna om planen med mina varor" : n ? `Hitta billigaste butikerna för ${n} ${n === 1 ? "vara" : "varor"}` : "Lägg till en vara först", async () => { if (await (withRecipes ? N.updateListInPlan() : N.calculateList())) go("#handla"); }, "btn primary cta", { disabled: !n });
        const nodes = [main];
        if (withRecipes) nodes.push(button("Räkna bara mina varor, utan recepten", async () => { if (await N.calculateList()) go("#handla"); }, "btn quiet small", { disabled: !n }));
        return nodes;
      });
      return [head, placeRow(), N.itemsEditor(), N.recipeSearch(), sticky(cta)];
    },
    mat() {
      if (N.planHasRecipes() && !screens.mat.editing) {
        const head = el("div"); head.append(el("h1", "Din matplan"), live(el("p", null, "lead"), () => document.createTextNode(`${N.totalText()} för recepten och dina egna varor.`)));
        const links = el("div", null, "links"); links.append(button("Ändra val och skapa en ny plan", () => { screens.mat.editing = true; render(); }, "btn small"), button("Börja om", () => void N.startOver(), "btn small quiet"));
        return [steps(2), head, mapPicks(), live(el("div"), () => N.storeMap.pickNotes()), live(el("div"), () => N.usedView()), links, live(el("div"), () => N.recipesView()), N.recipeSearch(), sticky(button("Till handlingslistan", () => go("#handla"), "btn primary cta"))];
      }
      const head = el("div"); head.append(el("h1", "Planera veckans mat"), el("p", "Välj hur mycket och vad ni äter. Smako föreslår recept som blir billiga att handla till just nu.", "lead"));
      const meals = live(el("div"), () => N.settings("meals")), basic = live(el("section", null, "panel"), () => N.settings("basic"));
      const more = el("section", null, "more"); more.append(el("h2", "Fler val"), choiceRows());
      const own = live(el("section", null, "panel"), () => [el("h2", "Egna varor"), el("p", S.items.length ? `${S.items.length} egna varor räknas ihop med recepten.` : "Behöver du något mer än maten? Lägg till det i inköpslistan, så räknas allt ihop.", "meta"), link(S.items.length ? "Ändra egna varor" : "Lägg till egna varor", "#lista")]);
      // With recipes from the map chosen, their own buttons above make the plan.
      const cta = live(el("div"), () => S.location && N.storeMap.picks().length ? button("Till recepten från kartan", () => document.querySelector(".picks")?.scrollIntoView({ behavior: "smooth", block: "center" }), "btn cta") : S.location ? button("Skapa matplan", async () => { if (await N.createPlan()) { screens.mat.editing = false; go("#mat"); render(); } }, "btn primary cta") : placeFirst());
      const nodes = [steps(1), head, placeRow(), mapPicks(), meals, basic, live(el("div"), () => N.foodNote()), more, own, N.recipeSearch(), sticky(cta)];
      if (N.planHasRecipes()) nodes.splice(1, 0, button("‹ Tillbaka till recepten", () => { screens.mat.editing = false; render(); }, "btn quiet small"));
      return nodes;
    },
    handla() {
      if (!S.plan) { const head = el("div"); head.append(el("h1", "Handla"), el("p", "Här hamnar din handlingslista, uppdelad per butik, när du har räknat ut en inköpslista eller skapat en matplan.", "lead")); const ways = el("div", null, "links"); ways.append(link("Skriv en inköpslista", "#lista"), link("Planera veckans mat", "#mat")); return [head, ways]; }
      const head = live(el("div"), () => { const b = N.basket(), box = el("div", null, "total"), text = el("div"); text.append(el("h1", "Handla"), el("p", `${b.store_count} ${b.store_count === 1 ? "butik" : "butiker"} · det billigaste vi hittade för hela listan`, "meta")); box.append(text, el("strong", N.totalText())); return box; });
      const changed = live(el("div"), () => N.itemsChanged() ? (() => { const p = el("section", null, "panel"); p.append(el("p", "Du har ändrat dina varor sedan listan räknades ut."), link("Räkna om i Inköpslista", "#lista")); return p; })() : null);
      const after = live(el("div"), () => N.afterShopping({ onPantry: () => go("#skafferi") }));
      const tools = el("div", null, "links"); tools.append(button("Börja om med en tom lista", () => { if (confirm("Ta bort den här handlingslistan?")) { N.forgetPlan(); go("#hem"); } }, "btn quiet small"));
      return [N.planHasRecipes() ? steps(3) : null, head, live(el("div"), () => N.usedView()), changed, live(el("div"), () => N.storesView()), after, tools];
    },
    karta() {
      const map = N.storeMap.screen({ openPlace }); disposers.push(map.dispose);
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
      return [head, N.accountView({ onPantry: () => go("#skafferi") })];
    },
  };

  function render() {
    for (const off of disposers) off(); disposers = [];
    for (const node of main.querySelectorAll(".items")) node.dispose?.();
    const name = (location.hash || "#hem").slice(1), screen = screens[name] ? name : "hem";
    document.body.classList.toggle("on-map", screen === "karta");
    main.replaceChildren(live(el("div"), () => N.errorView()), ...screens[screen]().flat().filter(Boolean));
    for (const tab of [...document.querySelectorAll(".tabs a")]) { if (tab.dataset.tab === screen) tab.setAttribute("aria-current", "page"); else tab.removeAttribute("aria-current"); }
    if (screen === "karta") placeButton.setAttribute("aria-current", "page"); else placeButton.removeAttribute("aria-current");
    window.scrollTo(0, 0);
  }
  function chrome() {
    accountLink.textContent = N.accountLabel();
    N.showBusy(busy);
    const tab = document.querySelector('.tabs a[data-tab="lista"]'); tab.querySelector(".badge")?.remove();
    if (S.items.length) tab.append(el("span", String(S.items.length), "badge", { "aria-label": `${S.items.length} ${S.items.length === 1 ? "vara" : "varor"}` }));
  }
  function openPlace() {
    const head = el("div", null, "dialog-head"); head.append(el("h2", "Var handlar du?", null, { id: "place-title" }), button("Klar", () => dialog.close(), "btn small primary"));
    const body = el("div"); const draw = () => body.replaceChildren(N.storePicker()); draw(); const off = N.on(draw);
    dialog.replaceChildren(head, N.postcodeBox(), el("h4", "Butiker att jämföra"), body);
    dialog.addEventListener("close", off, { once: true }); dialog.showModal();
  }
  window.addEventListener("hashchange", render);
  N.on(chrome);
  N.start().then(() => N.keepTyped(() => { render(); chrome(); }));
  render(); chrome();
})();
