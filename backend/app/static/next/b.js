/* Alternativ B: a guide with one question per screen and one button to go on, for a
   shopping list. Meals are planned in Alternativ D (owner decision 2026-12-26), which the first
   screen links to. The pantry and the account are opened from the first screen and from the finished list. */
(() => {
  "use strict";
  const N = window.SmakoNext, { el, button, S } = N;
  const main = document.getElementById("main"), next = document.getElementById("next"), back = document.getElementById("back"), busy = document.getElementById("busy");
  const stepLabel = document.getElementById("step"), bar = document.getElementById("bar");
  let disposers = [];
  const live = (node, build) => { const draw = () => node.replaceChildren(...[build()].flat().filter(Boolean)); draw(); disposers.push(N.on(draw)); return node; };
  const go = name => { if (location.hash === `#${name}`) render(); else location.hash = `#${name}`; };
  const head = (title, lead) => { const box = el("div"); box.append(el("h1", title)); if (lead) box.append(el("p", lead, "lead")); return box; };
  const STEPS = ["plats", "varor"];
  const results = () => N.planHasRecipes() ? ["recept", "handla"] : ["handla"];

  async function finish() { if (await N.calculateList()) go(results()[0]); }

  const screens = {
    start() {
      const options = el("div", null, "options");
      const option = (title, note, action, open) => { const b = button(null, open, "option"); b.append(el("span", title, "option-title"), el("span", note, "option-note"), el("span", action, "option-go")); return b; };
      options.append(option("Bara handla", "Skriv vad du behöver. Smako letar upp de butiker där hela listan blir billigast.", "Skriv inköpslista ›", () => go("plats")),
        option("Planera mat och handla", "Välj recept själv eller bland förslag, och få en inköpslista för alltihop.", "Planera veckans mat ›", () => location.assign("/ui/d#mat")));
      const resume = live(el("div"), () => { if (!S.plan) return null; const box = el("div", null, "summary"), recipes = S.plan.plan.personal.slots.filter(s => s.recipe).length;
        box.append(el("p", "Senast", "eyebrow"), el("p", `${recipes ? `${recipes} recept och inköpslista` : "Din inköpslista"} · ${N.totalText()}`), button("Öppna igen", () => go(results()[0]), "text-link")); return box; });
      const mine = live(el("div", null, "links"), () => [button(`Skafferi: ${N.pantrySummary().toLowerCase()}`, () => go("skafferi"), "text-link"), button(N.signedIn() ? "Mitt konto" : "Logga in eller skapa konto", () => go("konto"), "text-link")]);
      return { nodes: [head("Vad vill du göra?", "Smako jämför priserna i butikerna nära dig."), options, resume, mine] };
    },
    plats() {
      const stores = live(el("div"), () => { if (!S.location) return null; const more = el("details"); more.append(el("summary", "Välj butiker själv", "text-link"), N.storePicker()); more.open = screens.plats.open === true; more.addEventListener("toggle", () => { screens.plats.open = more.open; }); return more; });
      return { nodes: [head("Var handlar du?", "Vi jämför butikerna inom några kilometer från ditt postnummer."), N.postcodeBox(), stores], ready: () => Boolean(S.location), hint: "Ange postnummer och tryck Hitta butiker." };
    },
    varor() {
      return { nodes: [head("Vad behöver du?", "Skriv varan som du brukar säga den. Vill du ha ett visst märke väljer du en bestämd vara."), N.itemsEditor(), N.recipeSearch()],
        ready: () => S.items.length > 0, hint: "Lägg till minst en vara.", action: "Hitta billigaste butikerna", onNext: finish };
    },
    recept() {
      if (!N.planHasRecipes()) return screens.handla();
      return { result: true, nodes: [head("Veckans recept", "Inköpen räknas om när du ändrar något."), live(el("div"), () => N.recipesView()), N.recipeSearch()], action: "Visa handlingslistan", onNext: () => go("handla") };
    },
    handla() {
      if (!S.plan) return screens.start();
      const top = live(el("div", null, "summary"), () => { const b = N.basket(); return [el("p", "Det billigaste vi hittade för hela listan", "eyebrow"), el("p", N.totalText(), "sum"), el("p", `${b.store_count} ${b.store_count === 1 ? "butik" : "butiker"} · bocka av medan du handlar`, "meta")]; });
      const links = el("div", null, "links"); links.append(button("Ändra varor", () => go("varor"), "text-link"), button("Börja om", () => { if (confirm("Ta bort den här handlingslistan?")) { N.forgetPlan(); go("start"); } }, "text-link"));
      return { result: true, nodes: [head("Handla"), top, live(el("div"), () => N.storesView()), live(el("div"), () => N.afterShopping({ onPantry: () => go("skafferi") })), links] };
    },
    skafferi() {
      return { side: true, nodes: [head("Skafferi", "Det du har hemma. Recepten använder det först, så du handlar mindre."), N.pantryView()] };
    },
    konto() {
      return { side: true, nodes: [head("Konto"), N.accountView({ onPantry: () => go("skafferi") }), N.aboutLinks()] };
    },
  };

  function render() {
    for (const off of disposers) off(); disposers = [];
    for (const node of main.querySelectorAll(".items")) node.dispose?.();
    let name = (location.hash || "#start").slice(1); if (!screens[name]) name = "start";
    const screen = screens[name](), steps = STEPS, index = steps.indexOf(name), resultSteps = results(), resultIndex = resultSteps.indexOf(name);
    main.replaceChildren(live(el("div"), () => N.errorView()), ...screen.nodes.flat().filter(Boolean));
    back.hidden = name === "start";
    back.onclick = () => go(index > 0 ? steps[index - 1] : resultIndex > 0 ? resultSteps[resultIndex - 1] : screen.result ? "varor" : "start");
    stepLabel.textContent = index >= 0 ? `Steg ${index + 1} av ${steps.length}` : screen.result ? "Klart" : "";
    bar.style.width = name === "start" || screen.side ? "0" : index >= 0 ? `${Math.round(((index + 1) / (steps.length + 1)) * 100)}%` : "100%";
    next.replaceChildren();
    if (name !== "start" && (index >= 0 || screen.action)) {
      const box = live(el("div"), () => { const ready = screen.ready ? screen.ready() : true;
        return [button(screen.action || "Nästa", () => (screen.onNext ? screen.onNext() : go(steps[index + 1])), "btn primary cta", { disabled: !ready }), ready || !screen.hint ? null : el("p", screen.hint, "hint")]; });
      next.append(box);
    }
    window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", render);
  N.on(() => N.showBusy(busy));
  N.start().then(() => N.keepTyped(render));
  render();
})();
