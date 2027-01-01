/* Shared parts of the interfaces (/ui/b, /ui/c and /ui/d): the calls to
   Smako's existing API, the saved choices, and the building blocks both
   layouts arrange in their own way (postcode, own items, meal choices,
   recipes, and the shopping list per store). No planning or pricing happens
   here; see app/models/personal.py for the requests. */
(() => {
  "use strict";
  const el = (tag, text, cls, attrs) => {
    const n = document.createElement(tag);
    if (text != null) n.textContent = text;
    if (cls) n.className = cls;
    if (attrs) for (const [k, v] of Object.entries(attrs)) { if (v === true) n.setAttribute(k, ""); else if (v !== false && v != null) n.setAttribute(k, v); }
    return n;
  };
  const button = (text, onClick, cls = "btn", attrs) => { const b = el("button", text, cls, { type: "button", ...attrs }); b.addEventListener("click", onClick); return b; };
  const number = v => new Intl.NumberFormat("sv-SE", { maximumFractionDigits: 2 }).format(v);
  const money = v => `${new Intl.NumberFormat("sv-SE", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(v)} kr`;
  const amount = (q, u) => u === "g" && q >= 1000 ? `${number(q / 1000)} kg` : u === "ml" && q >= 1000 ? `${number(q / 1000)} l` : `${number(q)} ${u}`;
  // "1 vara", "2 varor".
  const plural = (n, one, many) => `${number(n)} ${n === 1 ? one : many}`;
  const capital = s => s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
  const uuid = () => crypto.randomUUID ? crypto.randomUUID() : "10000000-1000-4000-8000-100000000000".replace(/[018]/g, c => (c ^ crypto.getRandomValues(new Uint8Array(1))[0] & 15 >> c / 4).toString(16));

  const KEY = "smako.next.v1";
  const saved = (() => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (_) { return {}; } })();
  const persist = () => { try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (_) { /* private mode: choices last for this visit */ } };
  const DEFAULTS = { diet: "mixed", cooking: "free", ingredients: "any", avoid: [], allergies: [], likes: [], cuisines: [], variety: "low", maxStores: 2, organic: 0, usePantry: true, surplus: "minimize", popularity: "popular", radius: 3, staples: ["salt", "svartpeppar", "rapsolja"] };
  saved.settings = { ...DEFAULTS, ...(saved.settings || {}) };
  // Each meal type has its own count, portions, distribution and limits.
  // Choices saved before that (one count per meal type, limits for dinners) carry over.
  if (!saved.settings.meals) {
    const o = saved.settings, blank = () => ({ distribution: {}, limits: {} });
    o.meals = { dinner: { on: true, count: o.dinners ?? 3, servings: o.servings ?? 2, ...blank(), limits: { ...(o.nutrition || {}) } },
      breakfast: { on: (o.breakfasts || 0) > 0, count: o.breakfasts || 3, servings: 1, ...blank() },
      snack: { on: (o.snacks || 0) > 0, count: o.snacks || 3, servings: 1, ...blank() } };
    for (const key of ["dinners", "servings", "breakfasts", "snacks", "nutrition"]) delete o[key];
  }

  // Alternativ D sets this: each meal has its own wishes, and only what is saved on the account applies to all of them.
  const mode = { perMeal: false };
  const S = { location: null, storeIds: saved.storeIds || [], state: null, items: [], plan: saved.plan || null, busy: null, error: "", notice: "" };
  const listeners = new Set();
  // What is typed while the page is still loading outlives the redraw when it is loaded (found on beta 2026-12-25).
  function keepTyped(draw) {
    const fields = () => [...document.querySelectorAll("input,textarea")].filter(n => !["checkbox", "radio", "file"].includes(n.type));
    const nameOf = n => n.getAttribute("aria-label") || n.closest("label")?.textContent || n.placeholder || n.name;
    const before = fields().filter(n => n.value !== n.defaultValue || n === document.activeElement)
      .map(n => ({ node: n, name: nameOf(n), value: n.value, typed: n.value !== n.defaultValue, focus: n === document.activeElement, at: n.selectionStart }));
    draw();
    for (const old of before) {
      const now = old.name && !old.node.isConnected && fields().find(n => nameOf(n) === old.name); if (!now) continue;
      if (old.typed && now.value !== old.value) { now.value = old.value; now.dispatchEvent(new Event("input", { bubbles: true })); }
      if (old.focus) { now.focus(); if (old.at != null) now.setSelectionRange(old.at, old.at); }
    }
  }
  let starting = true;
  const tell = () => { for (const fn of [...listeners]) fn(S); };
  const emit = () => starting ? keepTyped(tell) : tell();
  const on = fn => { listeners.add(fn); return () => listeners.delete(fn); };
  // The plan in this browser belongs to somebody the server no longer sees: the sign-in ran out, or
  // the browser is another guest. Found when the page opens, or by the first change that fails.
  const LOST_PLAN = "Den här matplanen går inte att ändra just nu.";
  const isLostPlan = error => error?.status === 404 && error.message === LOST_PLAN;
  const fail = error => { S.error = error?.message || String(error); S.busy = null; if (isLostPlan(error)) { S.error = ""; void refreshState().then(settleLostPlan); } emit(); };
  // Owner decision 2026-12-23: say only what is known. ``planBy`` is who the plan was made as;
  // plans kept before that was saved have none.
  function settleLostPlan() {
    if (!S.plan) return;
    const member = S.state?.account?.status === "SIGNED_IN", by = saved.planBy;
    if (by === "guest" || (by === "member" && member)) { // Nothing the person does brings it back.
      forgetPlan();
      if (["#mat", "#handla"].includes(location.hash)) history.replaceState(null, "", "#mat");
      window.dispatchEvent(new HashChangeEvent("hashchange"));
      S.notice = "Din förra matplan går inte att öppna längre. Välj recept för att göra en ny.";
    } else {
      S.error = by === "member" ? "Du har blivit utloggad. Logga in för att ändra din matplan." : LOST_PLAN; S.planLost = true;
    }
    emit();
  }
  const clearError = () => { if (S.error || S.notice) { S.error = ""; S.notice = ""; } S.planLost = false; };
  // An error belongs to the screen it happened on; another tab starts without it.
  // core.js loads before b.js, c.js and d.js, so this runs before their render on the same change.
  window.addEventListener("hashchange", clearError);

  // ---- API -----------------------------------------------------------------
  async function read(response) {
    const text = await response.text();
    try { return text ? JSON.parse(text) : {}; } catch (_) { return { detail: "Servern svarade oväntat. Försök igen.", unreadable: true }; }
  }
  function message(data, status) {
    if (typeof data?.detail === "string") return data.detail;
    if (Array.isArray(data?.detail) && data.detail[0]?.msg) return "Kontrollera det du har fyllt i och försök igen.";
    return status === 429 ? "Många räknar just nu. Försök igen om en stund." : "Det gick inte att nå Smako. Försök igen.";
  }
  // Without a connection the browser's own words are English ("Failed to fetch").
  async function reach(url, options) {
    try { return await fetch(url, options); }
    catch (error) { if (error instanceof TypeError) throw new Error("Det gick inte att nå Smako. Kontrollera att du har internet och försök igen."); throw error; }
  }
  async function api(url, body, method, options) {
    const response = await reach(url, { ...options, method: method || (body === undefined ? "GET" : "POST"), cache: "no-store", credentials: "same-origin",
      headers: body === undefined ? { Accept: "application/json" } : { "Content-Type": "application/json", Accept: "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body) });
    const data = await read(response);
    // A page instead of data (a proxy's, say) is not an answer, whatever its status.
    if (!response.ok || data.unreadable) { const error = new Error(message(data, response.status)); error.status = response.status; error.data = data; throw error; }
    return data;
  }
  const STAGES = { queued: "Väntar på en ledig plats.", product_facts: "Kontrollerar varor, priser och erbjudanden.", candidate_qualification: "Kontrollerar att varorna passar recepten.",
    week_search: "Sätter ihop måltiderna och jämför vad inköpen kostar.", final_audit: "Kontrollerar hela inköpslistan en sista gång.", saving: "Sparar.", library_preparation: "Förbereder recepten för dina val." };
  const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
  // Long calculations run as a job on the server. The page asks again right after each answer and
  // the server holds the question up to two seconds, so a finished plan shows at once.
  // QA 2026-12-02: a start the server never answered left the page at 0 % for minutes. A start
  // now gives up after START_WAIT_MS and each poll after POLL_WAIT_MS. The start carries its own
  // request id, so a start the server did accept is found again (/api/plan-job-requests).
  const START_WAIT_MS = 20000, POLL_WAIT_MS = 15000;
  async function within(ms, url, options) {
    const controller = new AbortController(), timer = setTimeout(() => controller.abort(), ms), outer = options?.signal;
    if (outer) { if (outer.aborted) controller.abort(); else outer.addEventListener("abort", () => controller.abort(), { once: true }); }
    try { return await fetch(url, { ...options, signal: controller.signal }); } finally { clearTimeout(timer); }
  }
  const requestId = () => (globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2, 12)}`).replace(/[^A-Za-z0-9._-]/g, "");
  async function startJob(url, body) {
    const id = requestId();
    try {
      return await within(START_WAIT_MS, url, { method: "POST", cache: "no-store", credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json", Prefer: "respond-async", "X-Request-ID": id }, body: JSON.stringify(body) });
    } catch (error) {
      if (error.name !== "AbortError" && !(error instanceof TypeError)) throw error;
      try {
        const found = await within(POLL_WAIT_MS, `/api/plan-job-requests/${encodeURIComponent(id)}`, { cache: "no-store", credentials: "same-origin", headers: { Accept: "application/json" } });
        if (found.status === 202) return found;
      } catch (_) { /* not found either: say so below */ }
      throw new Error("Smako svarar inte just nu. Försök igen om en stund.");
    }
  }
  // Owner request 2026-12-20: a calculation can be stopped. "Avbryt" asks the server to stop the
  // job (DELETE on its status address); a job that is already done is kept and shown.
  const cancelled = () => Object.assign(new Error("Du avbröt beräkningen."), { cancelled: true });
  async function cancelJob(b) {
    if (!b || b.done || b.cancelling) return;
    b.cancelling = true; b.text = "Avbryter beräkningen."; emit();
    b.wake?.abort();
    if (!b.statusUrl) return; // Not started yet: the start is stopped as soon as it answers.
    try {
      const response = await within(POLL_WAIT_MS, b.statusUrl, { method: "DELETE", cache: "no-store", credentials: "same-origin", headers: { Accept: "application/json" } });
      if (response.status === 409) { b.cancelling = false; b.text = "Beräkningen är redan klar."; emit(); return; }
    } catch (_) { /* The page stops following the job either way. */ }
    b.stopped = true; b.wake?.abort();
  }
  async function job(url, body, title) {
    const b = S.busy = { title, text: "Skickar till Smako.", started: Date.now(), stage: "starting", percent: 0 }; emit();
    let response = await startJob(url, body);
    let data = await read(response), failures = 0;
    if (response.status === 202) b.statusUrl = data.status_url;
    if (b.cancelling && b.statusUrl) await (b.cancelling = false, cancelJob(b));
    while (response.status === 202) {
      if (b.stopped) { S.busy = null; throw cancelled(); }
      const p = data.progress;
      if (!b.cancelling) b.text = (STAGES[data.stage] || "Smako räknar.") + (p && p.total > 0 && p.unit === "recipes" ? ` ${p.completed} av ${p.total} recept prövade.` : "");
      track(data);
      emit();
      const asked = Date.now();
      b.wake = new AbortController();
      const stop = b.wake.signal;
      try {
        response = await within(POLL_WAIT_MS, data.status_url + "?wait=2", { cache: "no-store", credentials: "same-origin", headers: { Accept: "application/json" }, signal: stop });
        data = { status_url: data.status_url, ...(await read(response)) }; failures = 0;
      }
      catch (error) {
        if (b.stopped || stop.aborted) continue;
        if (++failures > 8) throw new Error("Anslutningen bröts. Ladda om sidan för att se om beräkningen blev klar."); await delay(2000);
      }
      if (b.stopped) continue;
      // A stopped job is gone on the server.
      if (b.cancelling && response.status === 404) { b.stopped = true; continue; }
      // A server without the wait answers at once: keep asking every other second.
      if (response.status === 202 && Date.now() - asked < 1500) await delay(2000 - (Date.now() - asked));
    }
    if (b.stopped) { S.busy = null; throw cancelled(); }
    if (response.ok) { b.percent = 100; b.done = true; emit(); await delay(matchMedia("(prefers-reduced-motion: reduce)").matches ? 150 : 900); }
    S.busy = null;
    if (!response.ok) { const error = new Error(message(data, response.status)); error.status = response.status; error.data = data; throw error; }
    return data;
  }
  // Progress from 0 to 100 %, from the stage the server reports and the work it has counted.
  // Owner feedback 2026-12-20: the bar jumped to about 45 %, stood still while the week was put
  // together and then jumped to about 90 %. Each stage now has the share of the bar that matches
  // the time it usually takes; within a stage the bar follows the counted work, or else moves on
  // with the time spent in it and slows down, so it never reaches the next stage before the
  // server does. What is shown glides towards that value instead of jumping.
  const SPANS = { queued: [0, 3], product_facts: [3, 10], library_preparation: [10, 20], candidate_qualification: [20, 40], week_search: [40, 90], final_audit: [90, 97], saving: [97, 99] };
  const STAGE_SECONDS = { queued: 4, product_facts: 3, library_preparation: 5, candidate_qualification: 5, week_search: 12, final_audit: 3, saving: 1 };
  function engineSeconds(b) { return b.engine ? b.engine.elapsed_seconds + (Date.now() - b.engineAt) / 1000 : null; }
  function track(data) {
    const b = S.busy; if (!b) return;
    if (data.engine) { b.engine = data.engine; b.engineAt = Date.now(); }
    if (data.stage && data.stage !== b.stage) { b.stage = data.stage; b.stageAt = Date.now(); b.stageEngine = engineSeconds(b) ?? 0; }
    if (data.progress?.completed !== b.progress?.completed || data.stage !== b.progressStage) { b.countAt = Date.now(); b.progressStage = data.stage; }
    b.progress = data.progress;
  }
  function target(b) {
    const [lo, hi] = SPANS[b.stage] || [0, 0], p = b.progress;
    if (hi <= lo) return lo;
    if (p && p.total > 0) {
      // Counted work: the units done, and part of the one under way, never a whole unit ahead.
      const part = Math.min(0.9, 1 - Math.exp(-(Date.now() - (b.countAt || Date.now())) / 2000));
      return lo + (hi - lo) * Math.min(1, (p.completed + (p.completed < p.total ? part : 0)) / p.total);
    }
    // The week search is the long part: its pace follows the time the planner has left.
    let seconds = STAGE_SECONDS[b.stage] || 5;
    if (b.stage === "week_search" && b.engine?.limit_seconds) seconds = Math.max(seconds, (b.engine.limit_seconds - (b.stageEngine ?? 0)) / 3);
    const since = (Date.now() - (b.stageAt || b.started)) / 1000, timed = Math.min(0.92, 1 - Math.exp(-since / seconds));
    return lo + (hi - lo) * timed;
  }
  function percent(b) {
    const now = Date.now(), aim = Math.min(99, target(b)), shown = b.shown ?? 0, dt = Math.max(0, (now - (b.shownAt || now)) / 1000);
    // Close most of the gap within about two seconds, at least one point a second.
    b.shown = aim <= shown ? shown : Math.min(aim, shown + Math.max(dt, (aim - shown) * (1 - Math.exp(-dt / 0.8))));
    b.shownAt = now;
    b.percent = Math.max(b.percent || 0, Math.floor(b.shown));
    return b.percent;
  }

  // ---- Place ---------------------------------------------------------------
  // Alternativ D (owner decision 2026-12-31): the shops are only the ones the person has chosen on the map, kept in
  // saved.shops with their names, so that the list can be read without a connection. What was chosen by hand before stays.
  function chosenShops(contexts) {
    const known = new Map(contexts.map(c => [c.context_id, c])), covered = new Set(contexts.map(c => c.base_price_context_id).filter(Boolean));
    if (!saved.shops) {
      const before = saved.storeMode === "specific" ? saved.storeIds || [] : saved.storeMode === "municipality" ? contexts.map(c => c.context_id).filter(id => !covered.has(id)) : [];
      saved.shops = before.filter(id => known.has(id)).map(id => ({ id }));
    }
    for (const shop of saved.shops) { const c = known.get(shop.id); if (c) Object.assign(shop, { name: c.display_name, offers_only: Boolean(c.offers_only) }); }
    S.storeIds = saved.shops.map(s => s.id).filter(id => known.has(id)); persist();
  }
  function chooseStores() {
    const contexts = S.location?.contexts || [];
    if (mode.perMeal) return chosenShops(contexts);
    if (saved.storeMode === "specific" && saved.storeIds?.length) { const known = new Set(contexts.map(c => c.context_id)); S.storeIds = saved.storeIds.filter(id => known.has(id)); }
    else if (saved.storeMode === "municipality") {
      // A Stora Coop priced from Coop Online Syd stands in for the online shop
      // when the whole municipality is chosen; the shop stays selectable by hand.
      const covered = new Set(contexts.map(c => c.base_price_context_id).filter(Boolean));
      S.storeIds = contexts.filter(c => !covered.has(c.context_id)).map(c => c.context_id);
    }
    else {
      // The nearest shops may all have just the week's offers in Smako, or none may lie inside the distance
      // (Kista and Ekerö, 2026-12-29). A recipe needs a shop with the whole range: look as far as the nearest one.
      const near = contexts.filter(c => c.distance_km != null), whole = near.filter(c => !c.offers_only).map(c => c.distance_km);
      S.reach = Math.max(saved.settings.radius, whole.length ? Math.min(...whole) : 0);
      S.storeIds = near.filter(c => c.distance_km <= S.reach).map(c => c.context_id);
    }
    if (!S.storeIds.length) S.storeIds = contexts.map(c => c.context_id);
    saved.storeIds = S.storeIds; persist();
  }
  // ``shops``: the postcode belongs to the shops chosen on the map, not to the person (Alternativ D).
  async function lookup(postcode, { shops = false } = {}) {
    const postal = String(postcode || "").replace(/\s/g, "");
    if (!/^\d{5}$/.test(postal)) throw new Error("Ange ett postnummer med fem siffror.");
    const data = await api(`/api/shopping-location?postal_code=${encodeURIComponent(postal)}`);
    if (data.status !== "eligible" || !data.contexts?.length) throw new Error(data.message || "Vi har inga butiker med priser nära det postnumret än.");
    if (!shops) saved.postcode = postal;
    // In Alternativ D a postcode only moves the map: the chosen shops, and their prices, stay until another shop is chosen.
    if (shops || !mode.perMeal || !S.storeIds.length || S.location?.area_postal_code === data.area_postal_code) { S.location = data; saved.shopCode = postal; saved.area = data.area_postal_code; chooseStores(); }
    persist(); clearError(); emit();
    return data;
  }
  // The start of a calculation: the shops may not have been read when Smako was opened (no connection).
  const readPlace = async () => { if (!S.location && saved.shopCode) await lookup(saved.shopCode, { shops: true }); };
  // Products are prepared per area; a typed postcode is first resolved to its area (Lund, Malmö …).
  const areaCode = () => S.location?.area_postal_code || saved.area || saved.postcode || "22350";
  const placeText = () => S.location ? `${S.location.municipality_name || S.location.area_name} · ${S.storeIds.length} ${S.storeIds.length === 1 ? "butik" : "butiker"}` : "Välj postnummer";

  // ---- Mina matval (owner decision 2026-12-15) --------------------------------
  // What the person eats is saved on the server and used by the map, recipe links and new
  // plans. The plan has its own copy, so one week can differ without changing it.
  const FOOD_KEYS = [["diet", "diet"], ["cooking", "cooking"], ["allergies", "allergies"], ["avoid", "exclusions"]];
  const planFood = () => Object.fromEntries(FOOD_KEYS.map(([mine, theirs]) => [theirs, structuredClone(saved.settings[mine])]));
  const myFood = () => S.state?.food_choices || planFood();
  const foodKey = f => JSON.stringify([f.diet, f.cooking, [...f.allergies].sort(), [...f.exclusions].sort()]);
  const foodDiffers = () => Boolean(S.state?.food_choices) && foodKey(S.state.food_choices) !== foodKey(planFood());
  function useMyFood() { const f = myFood(); for (const [mine, theirs] of FOOD_KEYS) saved.settings[mine] = structuredClone(f[theirs]); saved.foodSeen = foodKey(f); persist(); emit(); }
  // Gillar extra and Vilka rätter are on the account when they were saved in Alternativ D.
  function adoptExtras(f) {
    const key = JSON.stringify([f?.likes, f?.popularity]); if (!f || saved.extrasSeen === key) return;
    if (f.likes) saved.settings.likes = structuredClone(f.likes); if (f.popularity) saved.settings.popularity = f.popularity;
    saved.extrasSeen = key; persist();
  }
  // Another device or a new sign-in: what the account says goes into the plan's choices once.
  function adoptFood() { const f = S.state?.food_choices; adoptExtras(f); if (f && (saved.foodSeen !== foodKey(f) || mode.perMeal)) { for (const [mine, theirs] of FOOD_KEYS) saved.settings[mine] = structuredClone(f[theirs]); saved.foodSeen = foodKey(f); persist(); } }
  async function saveFood(choices, usePlan = true) {
    const write = () => api("/api/personal/food-choices", { revision: S.state.revision, choices }, "PUT");
    let state; try { state = await write(); } catch (error) { if (error.status !== 409) throw error; await readState(); state = await write(); }
    S.state = state; adoptExtras(state.food_choices); saved.foodSeen = foodKey(state.food_choices); if (usePlan) useMyFood(); else { persist(); emit(); }
  }
  // The map's request: Mina matval, and the kitchens chosen for the plan.
  function mapChoices() {
    const f = myFood(); if (mode.perMeal) return { diet: f.diet, allergies: f.allergies, exclusions: f.exclusions };
    return { diet: f.diet, allergies: f.allergies, exclusions: f.exclusions, cuisines: saved.settings.cuisines, dinner: dinnerChoices({ ...saved.settings, cooking: f.cooking }) };
  }
  // The map suggests only recipes that can be bought in the shops the plan may use.
  // In Alternativ D shops with only campaign prices cannot sell a whole recipe, and shops in another place (``code``) say nothing.
  const wholeShops = () => S.storeIds.filter(id => !S.location?.contexts?.find(c => c.context_id === id)?.offers_only);
  const elsewhere = code => Boolean(code) && ![saved.shopCode, S.location?.area_postal_code].includes(code);
  const mapShopping = code => { const n = saved.settings.maxStores; return S.storeIds.length && !(mode.perMeal && (!wholeShops().length || elsewhere(code))) ? { store_ids: S.storeIds.slice(), max_stores: n === "all" ? null : Math.min(Number(n) || 2, 4) } : {}; };
  const staplesAtHome = () => (saved.settings.staples || []).filter(v => STAPLE_NAMES.has(v));
  function foodText() {
    const f = myFood(), parts = [f.diet === "mixed" ? "äter allt" : DIETS.find(d => d[0] === f.diet)[1].toLowerCase()];
    if (f.allergies.length) parts.push(`allergi mot ${f.allergies.join(", ")}`); if (f.exclusions.length) parts.push(`inte ${f.exclusions.join(", ")}`);
    if (f.cooking !== "free" && !mode.perMeal) parts.push(COOK.find(c => c[0] === f.cooking)[1].toLowerCase());
    return parts.join(" · ");
  }
  // ``all`` (Alternativ D): with Gillar extra and Vilka rätter, and without the time, which each slot has.
  function foodView({ all = false } = {}) {
    const box = el("div", null, "settings food"), status = el("p", null, "hint", { role: "status" }); const mine = () => ({ ...structuredClone(myFood()), ...(all ? { likes: [...saved.settings.likes], popularity: saved.settings.popularity } : {}) }); let f = mine();
    let saving = 0;
    const store = async change => { const before = f; f = { ...f, ...change }; saving++; draw(); status.textContent = "Sparar.";
      try { await saveFood(f); f = mine(); status.textContent = "Sparat."; } catch (error) { f = before; status.textContent = error.message; } saving--; draw(); };
    const words = (label, key, placeholder, options, note) => {
      const group = el("fieldset", null, "choice"), row = el("div", null, "chips"), form = el("form", null, "tag-form"), input = el("input", null, null, { placeholder, maxlength: "40", "aria-label": label }); group.append(el("legend", label));
      const put = word => { if (word && !f[key].includes(word)) void store({ [key]: [...f[key], word] }); };
      for (const w of f[key]) row.append(button(`${w} ×`, () => void store({ [key]: f[key].filter(x => x !== w) }), "chip on", { "aria-label": `Ta bort ${w}` }));
      for (const w of options.filter(w => !f[key].includes(w))) row.append(button(`+ ${w}`, () => put(w), "chip small"));
      form.append(input, el("button", "Lägg till", "btn small", { type: "submit" })); form.addEventListener("submit", event => { event.preventDefault(); put(input.value.trim().toLowerCase()); });
      group.append(row, form, el("p", note, "hint")); return group; };
    const draw = () => box.replaceChildren(choice("Vad äter ni?", DIETS, f.diet, v => void store({ diet: v })),
      words("Allergier", "allergies", "Annan allergi", ALLERGENS, "Allergier kräver innehållsförteckning för allt utom färsk frukt och grönt, så de begränsar recepten mer."),
      words("Ät inte", "exclusions", "Till exempel koriander", ["fläsk", "svamp", "oliver"], "Det du undviker tas bort ur recepten och ur varor som nämner det."),
      ...(all ? [words("Gillar extra", "likes", "Till exempel kyckling", [], "Smako försöker ha med det bland förslagen till middag."),
        choice("Vilka rätter?", POPULARITY, f.popularity, v => void store({ popularity: v }))] : [choice("Tid i köket", COOK, f.cooking, v => void store({ cooking: v }))]), status);
    // What is saved must be read first, or a quick tap would replace it.
    let shown = Boolean(S.state);
    if (shown) draw(); else box.append(el("p", "Hämtar dina matval.", "hint", { role: "status" }));
    // The screen can be drawn again while a choice is on its way; then this one follows what was saved.
    const off = on(() => {
      if (!box.isConnected) { off(); return; }
      if (!S.state || saving || (shown && foodKey(f) === foodKey(myFood()))) return;
      shown = true; f = mine(); draw();
    });
    return box;
  }
  function foodNote() {
    if (!foodDiffers()) return null;
    const box = el("section", null, "panel food-note"), row = el("div", null, "links"), status = el("p", null, "hint", { role: "status" });
    row.append(button("Spara som mina matval", async () => { try { await saveFood(planFood(), false); } catch (error) { status.textContent = error.message; } }, "btn small"), button("Använd mina matval", useMyFood, "btn small quiet"));
    box.append(el("p", "Dina val här skiljer sig från Mina matval."), row, status); return box;
  }

  // ---- Own items -----------------------------------------------------------
  const NONFOOD = /(servett|toalettpapper|hushållspapper|diskmedel|diskborste|bakplåtspapper|avfallspåsar|soppåsar|blöj|tvättmedel|sköljmedel|tandkräm|tandborste|schampo|tvål|folie|plastpåsar|batteri|tändstick|våtservett|bindor|tampong|deodorant|rakblad|disktablett|kattmat|hundmat|kattsand)/i;
  async function loadState() {
    const id = S.plan?.plan_id;
    S.state = await api(`/api/personal/state${id ? `?plan_id=${encodeURIComponent(id)}` : ""}`);
    if (id && S.state.plan_known) { saved.planBy = planOwner(); persist(); }
    adoptFood(); S.items = structuredClone(S.state.shopping_items || []); emit(); return S.state;
  }
  const planOwner = () => (S.state?.account?.status === "SIGNED_IN" ? "member" : "guest");
  // The list can be open in another tab or on the phone as well: what was added, removed or
  // changed here is put on top of what is saved, so neither side loses goods (QA 2026-12-27).
  function mergeItems(before, mine, saved) {
    const row = r => JSON.stringify([r.kind, r.query, Number(r.quantity), r.unit, r.product_keys || []]), byId = rows => new Map(rows.map(r => [r.id, r]));
    const old = byId(before), here = byId(mine), there = byId(saved);
    const kept = saved.filter(r => here.has(r.id) || !old.has(r.id)).map(r => { const own = here.get(r.id), was = old.get(r.id); return own && (!was || row(own) !== row(was)) ? own : r; });
    return [...kept, ...mine.filter(r => !there.has(r.id) && (!old.has(r.id) || row(r) !== row(old.get(r.id))))];
  }
  async function readState() {
    const started = S.state, state = await api("/api/personal/state");
    if (S.state !== started && state.revision < S.state.revision) return;  // A save that finished meanwhile is newer.
    S.items = mergeItems(S.state?.shopping_items || [], S.items, state.shopping_items || []); S.state = state;
  }
  async function saveItems() {
    const write = async () => { S.state = await api("/api/personal/shopping-list", { revision: S.state.revision, items: S.items }, "PUT"); };
    try { await write(); } catch (error) { if (error.status !== 409) throw error; await readState(); await write(); }
    emit();
  }
  async function addGeneric(row) {
    clearError();
    S.items.push({ id: uuid(), kind: "generic", query: row.query.slice(0, 120), quantity: row.quantity, unit: row.unit, properties: row.properties || [], confirmed: true, use_pantry: false, food: row.food ?? !NONFOOD.test(row.query) });
    await saveItems();
  }
  async function addProduct(product, typed) {
    clearError();
    const keys = product.matches?.length > 1 ? product.matches.map(m => m.product_key) : [product.product_key];
    if (keys.length > 8) throw new Error("Varan finns i för många varianter. Skriv mer av namnet.");
    const link = await api("/api/personal/product-generic", { query: (typed || product.name || "vara").slice(0, 120), postal_code: areaCode(), product_keys: keys });
    const packs = Boolean(product.purchase_units);
    S.items.push({ id: uuid(), kind: keys.length > 1 ? "one_of" : "exact", query: (product.display_name || product.name).slice(0, 120), quantity: packs ? 1 : product.package_quantity, unit: packs ? "st" : product.package_unit,
      ...(packs ? { purchase_units: true } : {}), product_key: keys.length > 1 ? null : keys[0],
      ...(keys.length > 1 ? { alternatives: keys, alternative_names: product.matches.map(m => (m.display_name || m.name).slice(0, 200)) } : {}),
      properties: [], confirmed: true, use_pantry: false, food: !NONFOOD.test(product.name), generic: link.generic });
    await saveItems();
  }
  // The same product under another identity in other chains. Offered, never added on its own.
  const sameCache = new Map();
  function sameElsewhere(row) {
    const keys = row.alternatives?.length ? row.alternatives : row.product_key ? [row.product_key] : [];
    if (!keys.length || keys.length >= 8) return Promise.resolve([]);
    const cacheKey = keys.join(",");
    if (!sameCache.has(cacheKey)) sameCache.set(cacheKey, api("/api/personal/same-product", { query: row.query.slice(0, 120), postal_code: areaCode(), product_keys: keys, ...(row.generic ? { generic: row.generic } : {}) })
      .then(data => data.products.slice(0, 8 - keys.length)).catch(() => []));
    return sameCache.get(cacheKey);
  }
  async function includeSame(id, others) {
    const row = S.items.find(r => r.id === id); if (!row || !others.length) return;
    const keys = row.alternatives?.length ? row.alternatives : [row.product_key];
    const names = row.alternative_names?.length ? row.alternative_names : [row.query];
    const all = [...keys, ...others.map(o => o.product_key)];
    const link = await api("/api/personal/product-generic", { query: row.query.slice(0, 120), postal_code: areaCode(), product_keys: all, ...(row.generic ? { generic: row.generic } : {}) });
    Object.assign(row, { kind: "one_of", product_key: null, alternatives: all, alternative_names: [...names, ...others.map(o => o.display_name)], properties: [], generic: link.generic });
    await saveItems();
  }
  async function removeItem(id) { S.items = S.items.filter(row => row.id !== id); await saveItems(); }
  const stepOf = row => row.purchase_units || row.unit === "st" ? 1 : row.quantity >= 2000 ? 1000 : row.quantity >= 1000 ? 500 : row.quantity > 250 ? 250 : 100;
  async function changeAmount(id, direction) {
    const row = S.items.find(r => r.id === id); if (!row) return;
    const next = Math.round((row.quantity + direction * stepOf(row)) * 1000) / 1000;
    if (next <= 0) return removeItem(id);
    row.quantity = next; await saveItems();
  }
  const optionAmount = row => `${row.counted || ""}${amount(row.quantity, row.unit)}`;
  async function suggestions(text, signal) {
    const [interpreted, found] = await Promise.all([
      api("/api/personal/interpret-extra", { text }).catch(error => ({ error: error.message })),
      reach(`/api/personal/shopping-suggestions?q=${encodeURIComponent(text)}&postal_code=${encodeURIComponent(areaCode())}`, { cache: "no-store", credentials: "same-origin", signal }).then(read),
    ]);
    const generics = found.generics || [], typedName = interpreted.error ? null : interpreted.query.toLowerCase();
    const options = [], seen = new Set();
    const push = row => { const key = `${row.query.toLowerCase()}|${row.quantity}|${row.unit}`; if (!seen.has(key)) { seen.add(key); options.push(row); } };
    // Pieces and packages as the shops sell them: "gurka 1 st" is 300 g, "tandkräm 1 st" 75 ml.
    const counted = interpreted.unit === "st" ? found.counted : null;
    if (typedName && counted) push({ query: interpreted.query, quantity: counted.quantity, unit: counted.unit, properties: interpreted.properties, food: interpreted.food,
      ...(counted.unit === "st" && !counted.packages ? {} : { counted: `${number(counted.count)} ${counted.packages ? "förp." : "st"}, ${counted.approximate ? "ungefär " : ""}` }) });
    else if (typedName && interpreted.quantity != null) push({ query: interpreted.query, quantity: interpreted.quantity, unit: interpreted.unit, properties: interpreted.properties, food: interpreted.food });
    else if (typedName) {
      const same = generics.find(g => g.query.toLowerCase() === typedName || g.name.toLowerCase() === typedName);
      if (same) push(same);
      else if (found.usual) push({ query: interpreted.query, quantity: found.usual.quantity, unit: found.usual.unit, properties: interpreted.properties, food: interpreted.food });
    }
    generics.forEach(push);
    // QA 2026-12-02: a word no store sells (no generic, no product, no usual amount) is said so,
    // instead of asking for an amount that would not help.
    const products = (found.products || []).filter(p => p.selectable);
    const unknown = Boolean(typedName) && !generics.length && !products.length && !found.usual && !counted && found.status !== "no_area_data";
    return { options, products, unknown, name: typedName ? interpreted.query : text, error: interpreted.error && !options.length ? interpreted.error : "", noArea: found.status === "no_area_data" };
  }

  // ---- Plans ---------------------------------------------------------------
  // The account status always carries guest_limits; they apply only while the owner is a guest.
  const guest = () => S.state?.account?.membership === "guest" ? S.state.account.guest_limits || null : null;
  const limit = (key, fallback) => guest()?.[key] ?? fallback;
  function storeFields() {
    if (mode.perMeal && !S.storeIds.length) throw new Error("Välj först en affär på kartan.");
    if (!S.location || !S.storeIds.length) throw new Error("Ange ditt postnummer först, så vet vi vilka butiker som gäller.");
    const all = saved.settings.maxStores === "all";
    return { postal_code: S.location.area_postal_code || saved.postcode, allowed_store_ids: S.storeIds.slice(),
      ...(all ? { max_stores: S.storeIds.length, store_cap: "all_selected" } : { max_stores: Math.min(Number(saved.settings.maxStores) || 2, S.storeIds.length) }) };
  }
  function baseRequest(meals) {
    const s = saved.settings;
    return { ...storeFields(), membership_price_policy: "all_advertised", purchase_planning_mode: "estimated", memberships: [], diversity_mode: "balanced", varied_budget_percent: 25, strategy: "optimized",
      recipes: meals.find(m => m.meal_type === "dinner")?.count || 0, servings: meals.find(m => m.meal_type === "dinner")?.servings || 1,
      personal: { profile: { likes: s.likes, dislikes: [], exclusions: s.avoid, allergies: s.allergies }, meals, extras: S.items, pantry_revision: S.state.revision, use_pantry: s.usePantry, staples_at_home: staplesAtHome(),
        allow_nutrition_estimates: true, organic_percent: Number(s.organic) || 0, organic_animals: false, surplus_mode: s.surplus,
        popularity_floor: POPULARITY_FLOORS[s.popularity] ?? 3 } };
  }
  // Owner decision 2026-11-27: Smako first keeps dishes most people like (popularity 1–5), then picks the cheapest.
  const POPULARITY = [["popular", "Populära rätter"], ["some", "Lite äventyrligt"], ["all", "Allt, billigast först"]];
  const POPULARITY_FLOORS = { popular: 3, some: 2, all: 1 };
  const COOKING = { quick: { max_active_minutes: 30, max_ingredients: 8 }, everyday: { max_active_minutes: 45, max_ingredients: 12 }, more: { min_ingredients: 13 }, free: {} };
  // Owner decision 2026-11-20: the number of ingredients can be chosen under "Fler val".
  // A choice there replaces the ingredient bounds of "Tid i köket"; its time limit stays.
  const INGREDIENT_LIMITS = { few: { max_ingredients: 8 }, normal: { min_ingredients: 9, max_ingredients: 12 }, many: { min_ingredients: 13 } };
  function dinnerChoices(s) {
    const cooking = COOKING[s.cooking] || {}, chosen = INGREDIENT_LIMITS[s.ingredients];
    if (!chosen) return cooking;
    const { min_ingredients, max_ingredients, ...time } = cooking;
    return { ...time, ...chosen };
  }
  // Limits per portion, in the names the server uses: [key, label, unit, largest allowed, has a lower limit].
  const NUTRIENTS = [["protein_g", "Protein", "g", 300, true], ["carbs_g", "Kolhydrater", "g", 500, true], ["fat_g", "Fett", "g", 300, true], ["kcal", "Energi", "kcal", 4000, false]];
  const WEIGHT = [["weight_g", "Portionsvikt", "g", 3000, true]];
  const PROTEINS = [["vegetarian", "Vegetariskt"], ["chicken", "Kyckling"], ["fish", "Fisk och skaldjur"], ["meat", "Övrigt kött"]];
  const MEAL_TYPES = [["dinner", "Middag", "Antal middagar", "middagar"], ["breakfast", "Frukost", "Antal måltider", "frukostar"], ["snack", "Mellanmål", "Antal måltider", "mellanmål"]];
  const MEAL_ONE_MANY = { dinner: ["middag", "middagar"], breakfast: ["frukost", "frukostar"], snack: ["mellanmål", "mellanmål"] };
  const meal = type => saved.settings.meals[type];
  const mealLabel = type => MEAL_TYPES.find(m => m[0] === type)[1];
  const mealDiet = type => saved.settings.diet === "meat" && type !== "dinner" ? "mixed" : saved.settings.diet;
  // Step 7 (C1): portion weight is hidden until recipes state their ready weight;
  // a limit no recipe can meet only gives "no plan". Saved weight limits are not sent.
  const SHOW_WEIGHT = false;
  function cleanLimits(type, rows = SHOW_WEIGHT ? [...WEIGHT, ...NUTRIENTS] : NUTRIENTS) {
    const out = {}, n = meal(type).limits || {};
    for (const [key, , , max, lower] of rows) for (const side of lower ? ["min", "max"] : ["max"]) {
      const value = n[`${side}_${key}`]; if (Number.isFinite(value) && value >= 0) out[`${side}_${key}`] = Math.min(value, max);
    }
    return out;
  }
  // Only the kinds the diet allows can be counted; a number saved under another diet is ignored.
  const DIET_PROTEINS = { mixed: ["vegetarian", "chicken", "fish", "meat"], meat: ["chicken", "meat"], pescetarian: ["vegetarian", "fish"], vegetarian: [], vegan: [] };
  const proteinsFor = type => PROTEINS.filter(([key]) => (DIET_PROTEINS[mealDiet(type)] || DIET_PROTEINS.mixed).includes(key));
  function cleanDistribution(type) {
    const out = {}, d = meal(type).distribution || {};
    for (const [key] of proteinsFor(type)) if (Number.isInteger(d[key]) && d[key] >= 0) out[key] = Math.min(d[key], 7);
    return out;
  }
  function limitProblem(type, rows) {
    const n = cleanLimits(type, rows);
    for (const [key, label] of rows) if (n[`min_${key}`] != null && n[`max_${key}`] != null && n[`min_${key}`] > n[`max_${key}`]) return `${label}: Minst kan inte vara mer än Högst.`;
    return "";
  }
  function distributionProblem(type) {
    const d = cleanDistribution(type), count = meal(type).count, total = Object.values(d).reduce((a, b) => a + b, 0);
    if (total > count) return `Du har fördelat ${total} rätter men har bara ${count} måltider.`;
    return "";
  }
  const PARTS = { distribution: ["Fördelning", type => distributionProblem(type)], weight: ["Portionsvikt", type => limitProblem(type, WEIGHT)], nutrition: ["Näringsvärden", type => limitProblem(type, NUTRIENTS)] };
  function mealProblem(type) {
    for (const [kind, [title, check]] of Object.entries(PARTS)) { if (kind === "weight" && !SHOW_WEIGHT) continue; const problem = check(type); if (problem) return `${title}: ${problem}`; }
    return "";
  }
  function mealsProblem() {
    for (const [type, label] of MEAL_TYPES) if (meal(type).on && meal(type).count) { const problem = mealProblem(type); if (problem) return `${label}, ${problem.charAt(0).toLowerCase()}${problem.slice(1)}`; }
    return "";
  }
  // At most two of the same dish per meal type, so a week does not repeat one breakfast or dinner three times.
  // "Kött" applies to dinners; breakfasts and snacks keep every recipe to choose from.
  function mealRows() {
    const s = saved.settings, cap = limit("recipes", 21);
    let left = cap;
    return MEAL_TYPES.map(([type]) => {
      const m = s.meals[type], count = Math.max(0, Math.min(m.on ? m.count : 0, 7, left)); left -= count;
      const choices = count ? { min_ingredients: null, max_ingredients: null, max_active_minutes: null, max_total_minutes: null, max_waiting_minutes: null, ...(type === "dinner" ? dinnerChoices(s) : {}) } : null;
      return { meal_type: type, count, servings: Math.max(1, Math.min(m.servings, limit("servings", 8))), diet: mealDiet(type), profile: {},
        distribution: count ? cleanDistribution(type) : {}, limits: count ? cleanLimits(type) : {}, organic_animals: false, recipe_choices: choices, max_same_base_meals: count ? 2 : null };
    });
  }
  function keep(envelope) {
    // The saved copy leaves out the server's long calculation notes, so the page starts quickly next time.
    const plan = structuredClone(envelope);
    if (plan.plan?.personal?.checks) delete plan.plan.personal.checks.planning_diagnostics;
    for (const key of ["data", "source_diagnostics", "debug_info", "optimization_scenarios", "single_store_options", "cheap_ingredients", "ingredients", "plans"]) if (plan.plan && key in plan.plan) delete plan.plan[key];
    S.plan = plan; saved.plan = plan; saved.planBy = planOwner();
    try { persist(); } catch (_) { saved.plan = null; }
    S.items = structuredClone(plan.request.personal.extras || []);
  }
  // ---- Likes (owner decisions 2026-11-15/16) ---------------------------------
  // Every like is in at least one dinner. The plan itself carries the cheapest week
  // without the likes (checks.likes[].without), so showing and switching needs no new search.
  const includedLikes = () => (S.plan?.plan?.personal?.checks?.likes || []).filter(l => l.status === "included" && l.slot_ids?.length);
  function likeOf(slotId) { return includedLikes().find(l => l.slot_ids.includes(slotId)); }
  // One changed dinner, and it is the liked one: the price belongs on that recipe card.
  const onCard = like => like.without?.recipes?.length === 1 && like.slot_ids.includes(like.without.recipes[0].slot_id);
  function likeLine(slot) {
    const like = likeOf(slot.id); if (!like) return null;
    const line = el("div", null, "like"), without = like.without;
    const cost = !without ? null : without.saving <= 0.5 ? "kostar inget extra"
      : onCard(like) && without.recipes[0].slot_id === slot.id ? `${money(without.saving)} dyrare än billigaste alternativet` : null;
    line.append(el("p", [`Du gillar ${like.term}`, cost].filter(Boolean).join(" · "), "like-text"));
    if (cost && without.saving > 0.5) line.append(button("Visa billigare recept", () => withoutDialog(like), "btn small"));
    return line;
  }
  // Otherwise one line for the week: the week without the like differs in other dinners too.
  function likeWeekLines() {
    return includedLikes().filter(l => l.without?.saving > 0.5 && !onCard(l)).map(like => {
      const line = el("div", null, "like like-week");
      line.append(el("p", `Du gillar ${like.term} · utan ${like.term} hade veckan kostat ${money(like.without.saving)} mindre`, "like-text"),
        button(`Visa veckan utan ${like.term}`, () => withoutDialog(like), "btn small"));
      return line;
    });
  }
  function recipeDetails(recipe, open) {
    const ingredients = el("ul", null, "ingredients"); for (const i of recipe.ingredients || []) ingredients.append(el("li", `${number(i.quantity)} ${i.unit} ${i.name}`));
    for (const u of recipe.unpriced || []) ingredients.append(el("li", u.text || u.name));
    const parts = [el("h4", "Ingredienser"), ingredients, el("h4", "Gör så här"), howTo(recipe)];
    if (open) return parts;
    const more = el("details", null, "recipe-more"); more.append(el("summary", "Visa receptet"), ...parts);
    return [more];
  }
  // A recipe from another site is cooked from its own page (owner decision 2027-01-01: a clear button
  // where Smako's recipes have their steps). What the person has written themselves is still shown.
  const SITE_METHOD = /^(Tillagningen finns i originalreceptet på|Gör som på) /;
  function howTo(recipe) {
    const own = (recipe.instructions || []).filter(step => !recipe.source || !SITE_METHOD.test(step));
    const steps = el("ol", null, "steps"); for (const step of own) steps.append(el("li", FORMS.reduce((text, [from, to]) => text.replace(from, to), plainStep(step, recipe))));
    if (!recipe.source) return steps;
    const box = el("div", null, "method"); if (own.length) box.append(steps);
    if (/^https:\/\//.test(recipe.source.url)) box.append(el("a", `Laga efter receptet hos ${recipe.source.site}`, "btn small", { href: recipe.source.url, target: "_blank", rel: "noopener noreferrer" }));
    return box;
  }
  const minutesOf = recipe => recipe?.design?.active_minutes ?? recipe?.design?.time?.active_minutes ?? recipe?.source?.total_minutes;
  function withoutDialog(like) {
    const one = onCard(like), rows = like.without.recipes, label = one ? "Billigare recept" : `Veckan utan ${like.term}`;
    const dialog = el("dialog", null, "sheet cheaper"); dialog.setAttribute("aria-label", label);
    dialog.append(el("p", label, "eyebrow"));
    for (const row of rows) {
      const recipe = row.recipe || { name: row.name }, minutes = minutesOf(recipe);
      dialog.append(el("h2", recipe.name), el("p", [row.instead_of ? `i stället för ${row.instead_of.toLowerCase()}` : null,
        recipe.servings ? plural(recipe.servings, "portion", "portioner") : null, minutes ? `${minutes} min` : null].filter(Boolean).join(" · "), "meta"),
        ...(row.recipe ? recipeDetails(row.recipe, one) : []));
    }
    dialog.append(el("p", `Hela inköpet blir ${money(like.without.saving)} billigare.`));
    const actions = el("div", null, "recipe-actions");
    actions.append(button(one ? "Byt till det här" : "Byt till den här veckan", () => {
      dialog.close();
      void change(one ? "Byter recept och räknar om inköpen" : "Byter recepten och räknar om inköpen", "replace",
        { recipe_ids: Object.fromEntries(rows.map(r => [r.slot_id, r.recipe_id])) });
    }, "btn primary"), button("Behåll", () => dialog.close(), "btn quiet"));
    dialog.append(actions);
    dialog.addEventListener("close", () => dialog.remove());
    document.body.append(dialog); dialog.showModal();
  }
  function likeNotes() {
    const rows = (S.plan?.plan?.personal?.checks?.likes || []).filter(l => l.status !== "included");
    const lowered = S.plan?.plan?.personal?.checks?.popularity?.lowered
      ? [el("p", "Det fanns för få populära rätter för dina val, så planen har även mindre vanliga rätter.", "hint like-note")] : [];
    return [...lowered, ...rows.map(l => el("p", l.status === "not_available" ? `Vi hittade ingen middag med ${l.term} som passar dina val.`
      : `${capital(l.term)} fick inte plats bland middagarna med dina övriga val.`, "hint like-note"))];
  }
  async function refreshState() { try { await readState(); } catch (_) { /* the next save reads it again */ } }
  async function run(title, work) {
    clearError();
    try { await work(); await refreshState(); S.busy = null; emit(); return true; }
    catch (error) { fail(error); return false; }
  }
  const calculateList = () => run("Letar upp de billigaste butikerna", async () => {
    if (!S.items.length) throw new Error("Lägg till minst en vara först.");
    await readPlace(); await saveItems();
    keep(await job("/api/plans", baseRequest([]), "Letar upp de billigaste butikerna"));
  });
  const change = (title, action, fields) => run(title, async () => {
    if (!S.plan) throw new Error("Skapa en plan först.");
    const extra = ["extras", "recalculate"].includes(action) ? { purchase_planning_mode: "estimated", allow_nutrition_estimates: true } : {};
    const result = await job(`/api/personal/plans/${encodeURIComponent(S.plan.plan_id)}/change`, { revision: S.plan.revision, pantry_revision: S.state.revision, action, ...extra, ...fields }, title);
    keep(result.saved); if (result.state) S.state = result.state;
  });
  // ---- Recipes chosen on the store map (map.js) --------------------------------
  async function pickedRecipe(pick, servings) {
    // A week of Alternativ D keeps the recipes it was worked out with, also when the library has moved on.
    if (pick.recipe_id && pick.recipe) {
      if (pick.recipe.servings === servings) return structuredClone(pick.recipe);
      try { return (await api(`/api/recipe-library/${encodeURIComponent(pick.recipe_id)}?servings=${servings}`)).recipe; }
      catch (error) { if (error.status !== 404) throw error; return pickedRecipe({ ...pick, recipe_id: null }, servings); }
    }
    const recipe = pick.recipe_id ? (await api(`/api/recipe-library/${encodeURIComponent(pick.recipe_id)}?servings=${servings}`)).recipe : structuredClone(pick.recipe);
    if (!pick.recipe_id && recipe.servings !== servings) { for (const i of recipe.ingredients) i.quantity = Math.max(0.01, Math.round(i.quantity * servings / recipe.servings * 100) / 100); recipe.servings = servings; }
    return recipe;
  }
  const createFromPicks = picks => run("Skapar din matplan", async () => {
    await saveItems();
    const rows = mealRows(), slots = [];
    if (picks.length > limit("recipes", 21)) throw new Error(`Du har valt fler recept än de ${limit("recipes", 21)} som ryms i planen. Ta bort något.`);
    const personal = [];
    for (const m of rows) {
      const own = picks.filter(p => p.meal_type === m.meal_type); if (own.length > 7) throw new Error("En matplan rymmer sju måltider av varje slag. Ta bort något recept.");
      const count = own.length; if (!count) continue;
      for (let i = 0; i < count; i++) { const slot = { id: uuid().replace(/-/g, ""), day: i + 1, meal_type: m.meal_type, recipe: await pickedRecipe(own[i], m.servings) }; slots.push(slot); if (own[i].pick) personal.push({ ...own[i].pick, slot_id: slot.id }); }
      // The person has picked the dishes, so the week's counts and limits do not choose for them.
      Object.assign(m, { count, distribution: {}, max_same_base_meals: null, recipe_choices: m.recipe_choices || (m.meal_type === "dinner" ? dinnerChoices(saved.settings) : {}) });
    }
    const meals = rows.filter(m => slots.some(s => s.meal_type === m.meal_type)), request = baseRequest(meals);
    Object.assign(request.personal, { slots, ...(personal.length ? { store_picks: personal } : {}) });
    keep(await job("/api/plans", request, "Skapar din matplan"));
  });
  // ---- Alternativ D: every meal is a slot the person fills, worked out together --------
  const mealServings = type => Math.max(1, Math.min(meal(type).servings, limit("servings", 8)));
  // Afterwards each recipe knows its slot in the plan.
  const createWeek = week => run("Räknar ut inköpen", async () => {
    if (week.length > limit("recipes", 21)) throw new Error(`Du har valt fler recept än de ${limit("recipes", 21)} som ryms i planen. Ta bort något.`);
    const problem = MEAL_TYPES.map(([type, label]) => week.some(p => p.meal_type === type) && mealProblem(type) ? `${label}, ${mealProblem(type).toLowerCase()}` : "").find(Boolean);
    if (problem) throw new Error(problem);
    await readPlace(); await saveItems();
    const meals = [], slots = [], personal = [], known = new Set((S.location?.contexts || []).map(c => c.context_id));
    for (const [type] of MEAL_TYPES) {
      const own = week.filter(p => p.meal_type === type), servings = mealServings(type); if (!own.length) continue;
      if (own.length > 7) throw new Error("En matplan rymmer sju måltider av varje slag. Ta bort något recept.");
      // The person has picked the dishes: the wishes of a slot steer its suggestions, not the plan.
      meals.push({ meal_type: type, count: own.length, servings, diet: mealDiet(type), profile: {}, distribution: {}, limits: cleanLimits(type), organic_animals: false, recipe_choices: {}, max_same_base_meals: null });
      for (const [i, pick] of own.entries()) {
        const slot = { id: uuid().replace(/-/g, ""), day: i + 1, meal_type: type, recipe: await pickedRecipe(pick, servings) }; slots.push(slot); pick.nextSlot = slot.id;
        if (pick.pick && known.has(pick.pick.store_id)) personal.push({ ...pick.pick, slot_id: slot.id });
      }
    }
    // What the plan before had set aside in the pantry is free for this one.
    if (S.state?.reservations?.[S.plan?.plan_id]?.length) { await releasePlan(S.plan); await refreshState(); }
    const request = baseRequest(meals);
    Object.assign(request.personal, { slots, ...(personal.length ? { store_picks: personal } : {}) });
    keep(await job("/api/plans", request, "Räknar ut inköpen"));
    for (const pick of week) { pick.slot = pick.nextSlot; delete pick.nextSlot; pick.recipe = slots.find(s => s.id === pick.slot).recipe; }
    persist();
  });
  // What to ask for when suggesting dishes for one slot. ``wish``: { protein, cuisines, organic, ingredients, cooking, meal }.
  function slotChoices(wish, others) {
    const f = myFood(), s = saved.settings, type = wish.meal, only = ["chicken", "fish", "meat"].includes(wish.protein) ? wish.protein : null;
    const diet = wish.protein === "vegan" || f.diet === "vegan" ? "vegan" : wish.protein === "vegetarian" ? "vegetarian" : f.diet === "meat" && type !== "dinner" ? "mixed" : f.diet;
    return { postal_code: areaCode(), choices: { diet, allergies: f.allergies, exclusions: f.exclusions, cuisines: wish.cuisines, dinner: dinnerChoices(wish), every_meal: true },
      shopping: mapShopping(), servings: mealServings(type), meal_type: type, at_home: staplesAtHome(), limits: cleanLimits(type),
      organic_percent: Number(wish.organic ?? s.organic) || 0, use_pantry: s.usePantry, popularity_floor: POPULARITY_FLOORS[s.popularity] ?? 3,
      likes: type === "dinner" ? s.likes : [], mixed: type === "dinner" && !only, ...(only ? { protein: only } : {}),
      recipe_ids: others.filter(p => !p.recipe).map(p => p.recipe_id), recipes: others.filter(p => p.recipe).map(p => p.recipe) };
  }
  // The kinds of dish the person's own diet leaves to choose from.
  const slotProteins = () => ({ mixed: ["meat", "chicken", "fish", "vegetarian", "vegan"], meat: ["meat", "chicken"], pescetarian: ["fish", "vegetarian", "vegan"], vegetarian: ["vegan"], vegan: [] })[myFood().diet] || [];
  // The limits per portion for the kinds of meal in use, in one sheet; not drawn again while somebody types.
  function nutritionView(types) {
    const box = el("div", null, "settings"); box.append(el("p", "Egna gränser per portion. Lämna tomt där du inte har någon gräns.", "hint"));
    for (const type of types) { const status = el("p", "", "hint warn", { role: "status" }), update = () => { status.textContent = limitProblem(type, NUTRIENTS); };
      box.append(el("h3", mealLabel(type)), limitsGrid(type, NUTRIENTS, update), status); update(); }
    box.append(button("Ta bort gränserna", () => { for (const type of types) meal(type).limits = {}; persist(); box.replaceWith(nutritionView(types)); emit(); }, "btn quiet small"));
    return box;
  }
  const nutritionSummary = types => { const n = types.reduce((sum, type) => sum + Object.keys(cleanLimits(type, NUTRIENTS)).length, 0); return n ? ownChoices(n) : "Inga gränser"; };
  // All of them at once, so the purchases are worked out one time (owner decision 2026-12-23).
  const addPicks = (picks, done) => run("Lägger till recepten och räknar om inköpen", async () => {
    const waiting = [...picks], added = [];
    for (const pick of waiting) added.push({ recipe: await pickedRecipe(pick, planServings(pick.meal_type)), meal_type: pick.meal_type, ...(pick.pick ? { store_pick: pick.pick } : {}) });
    const result = await job(`/api/personal/plans/${encodeURIComponent(S.plan.plan_id)}/change`, { revision: S.plan.revision, pantry_revision: S.state.revision, action: "add_recipes", added }, waiting.length > 1 ? "Lägger till recepten och räknar om inköpen" : "Lägger till receptet och räknar om inköpen");
    keep(result.saved); if (result.state) S.state = result.state; for (const pick of waiting) done(pick.key);
  });
  // ---- Suggestions (services/meal_suggestions.py) ------------------------------
  // Everything the person has chosen that decides which dishes fit, for one kind of meal.
  // ``planned``: beside the plan there is, with its portions, instead of a new week.
  function suggestionChoices(type = "dinner", planned = false) {
    const s = saved.settings, dinner = type === "dinner";
    return { postal_code: areaCode(), choices: { ...mapChoices(), diet: mealDiet(type) }, shopping: mapShopping(), servings: planned ? planServings(type) : Math.max(1, Math.min(meal(type).servings, limit("servings", 8))), ...(planned ? { plan_id: S.plan.plan_id } : {}), meal_type: type, at_home: staplesAtHome(),
      limits: cleanLimits(type), organic_percent: Number(s.organic) || 0, use_pantry: s.usePantry, popularity_floor: POPULARITY_FLOORS[s.popularity] ?? 3, ...(dinner ? { likes: s.likes } : { mixed: false }) };
  }
  const suggestionWeek = picks => ({ recipe_ids: picks.map(p => p.recipe_id).filter(Boolean), recipes: picks.filter(p => !p.recipe_id && p.recipe).map(p => p.recipe) });
  async function suggestMeals(body, wait) {
    for (let tries = 0; ; tries++) {
      const data = await api("/api/personal/suggestions", body); if (data.ready) return data;
      if (tries > 30) throw new Error("Priserna är inte klara än. Försök igen om en stund.");
      wait?.(); await new Promise(resolve => setTimeout(resolve, 8000));
    }
  }
  // The empty meals: how many more of each kind the person has asked for than are chosen.
  function emptyMeals(picks) {
    let left = limit("recipes", 21) - picks.length;
    return mealRows().map(m => { const n = Math.max(0, Math.min(left, m.count - picks.filter(p => p.meal_type === m.meal_type).length)); left -= n; return [m.meal_type, n]; }).filter(([, n]) => n > 0);
  }
  // Dishes for the empty meals: { rows, missing, likes }. Nothing is bought or saved.
  async function fillMeals(picks, wait) {
    const problem = mealsProblem(); if (problem) throw new Error(problem);
    const rows = [], likes = []; let missing = 0;
    for (const [type, count] of emptyMeals(picks)) {
      const data = await suggestMeals({ ...suggestionChoices(type), ...suggestionWeek(picks.concat(rows)), count, fill: true, distribution: cleanDistribution(type), varied: saved.settings.variety === "normal" }, wait);
      rows.push(...data.suggestions.map(r => ({ ...r, meal_type: type }))); missing += count - data.suggestions.length;
      likes.push(...(data.likes || []).filter(l => l.status !== "included"));
    }
    return { rows, missing, likes };
  }
  // Another dish for one chosen meal, beside the others.
  async function anotherMeal(pick, picks, planned = false) {
    const others = picks.filter(p => p !== pick), tried = [...(pick.tried || []), pick.base].filter(Boolean);
    const data = await suggestMeals({ ...suggestionChoices(pick.meal_type, planned), ...suggestionWeek(others), count: 1, fill: true, distribution: cleanDistribution(pick.meal_type), varied: saved.settings.variety === "normal", skip: tried });
    return data.suggestions[0] ? { ...data.suggestions[0], meal_type: pick.meal_type, tried } : null;
  }
  const removeRecipe = slotId => change("Tar bort receptet och räknar om inköpen", "remove", { slot_id: slotId });
  const updateListInPlan = () => change("Räknar om inköpslistan", "extras", { extras: S.items });
  const forgetPlan = () => { S.plan = null; saved.plan = null; delete saved.planBy; persist(); emit(); };
  // "Börja om": the plan goes, with what it had set aside in the pantry. Own goods and the pantry stay.
  async function startOver() {
    if (!confirm("Ta bort matplanen och börja om? Dina egna varor och ditt skafferi är kvar.")) return false;
    // The plan goes at once: waiting for the server left "Din vecka" on Hem and the map (owner report 2026-12-25).
    const plan = S.plan;
    clearError(); saved.mapPicks = []; saved.week = []; delete saved.wish; delete saved.shopAnswer; delete saved.listPicked; forgetPlan();
    // Draw Matplan from the start, also when it is the page that is open.
    if (location.hash === "#mat") window.dispatchEvent(new HashChangeEvent("hashchange")); else location.hash = "#mat";
    await releasePlan(plan); await refreshState(); emit();
    return true;
  }
  async function releasePlan(plan) {
    if (!plan || !S.state?.reservations?.[plan.plan_id]?.length) return;
    // Sent to the end even if the page is closed or loaded again meanwhile, or the pantry stays set aside.
    try { await api(`/api/personal/plans/${encodeURIComponent(plan.plan_id)}/change`, { action: "release", revision: plan.revision, pantry_revision: S.state.revision }, "POST", { keepalive: true }); }
    catch (_) { /* Somebody else's or a cleared plan has nothing to give back here. */ }
  }
  const planHasRecipes = () => Boolean(S.plan?.plan?.personal?.slots?.some(slot => slot.recipe));
  const itemsChanged = () => S.plan ? JSON.stringify((S.plan.request.personal.extras || []).map(r => [r.id, r.quantity])) !== JSON.stringify(S.items.map(r => [r.id, r.quantity])) : false;

  // ---- Building blocks -----------------------------------------------------
  function postcodeBox({ onDone, compact } = {}) {
    const box = el("form", null, "place-box"), field = el("label", "Ditt postnummer", "field");
    const input = el("input", null, null, { inputmode: "numeric", autocomplete: "postal-code", maxlength: "6", placeholder: "223 50", value: saved.postcode || "" });
    const go = el("button", compact ? "Ändra" : "Hitta butiker", "btn primary", { type: "submit" }), status = el("p", null, "hint", { role: "status" });
    field.append(input); box.append(field, go, status);
    const show = () => { status.textContent = S.location ? `${S.location.municipality_name || S.location.area_name}: ${S.storeIds.length} butiker ${saved.storeMode === "municipality" ? "i kommunen" : saved.storeMode === "specific" ? "som du har valt" : `inom ${number(Math.ceil((S.reach || saved.settings.radius) * 10) / 10)} km`}.${(saved.storeMode || "radius") === "radius" && S.reach > saved.settings.radius ? " Närmare än så finns ingen butik med alla varor i Smako." : ""}` : "Vi jämför priserna i butikerna nära dig."; };
    show();
    box.addEventListener("submit", async event => { event.preventDefault(); go.disabled = true; status.textContent = "Letar butiker.";
      try { await lookup(input.value); show(); onDone?.(); } catch (error) { status.textContent = error.message; } finally { go.disabled = false; } });
    return box;
  }
  let storeSearch = "";
  function storePicker() {
    const box = el("div", null, "store-picker");
    if (!S.location) { box.append(el("p", "Ange postnummer först.", "hint")); return box; }
    const modes = [["radius", `Nära mig (${saved.settings.radius} km)`], ["municipality", "Hela kommunen"], ["specific", "Välj själv"]];
    const row = el("div", null, "chips", { role: "radiogroup", "aria-label": "Vilka butiker ska jämföras" });
    for (const [value, label] of modes) row.append(button(label, () => { saved.storeMode = value; if (value === "specific") saved.storeIds = S.storeIds; chooseStores(); emit(); }, "chip", { role: "radio", "aria-checked": String((saved.storeMode || "radius") === value) }));
    box.append(row);
    if ((saved.storeMode || "radius") === "radius") {
      const radius = el("div", null, "chips", { role: "radiogroup", "aria-label": "Avstånd" });
      for (const km of [1, 2, 3, 5]) radius.append(button(`${km} km`, () => { saved.settings.radius = km; chooseStores(); emit(); }, "chip small", { role: "radio", "aria-checked": String(saved.settings.radius === km) }));
      box.append(radius);
    }
    const list = el("div", null, "store-list");
    const words = text => text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
    const filter = () => { const wanted = words(storeSearch).split(/\s+/).filter(Boolean); let shown = 0;
      for (const label of list.children) { const hit = wanted.every(word => words(label.textContent).includes(word)); label.hidden = !hit; shown += hit; }
      none.hidden = shown > 0; };
    const none = el("p", "Ingen butik heter så. Prova ett annat ord.", "hint", { role: "status" });
    if (S.location.contexts.length > 8) {
      const field = el("label", "Sök butik", "field"), search = el("input", null, null, { type: "search", placeholder: "Till exempel Willys eller en gata", value: storeSearch, autocomplete: "off" });
      search.addEventListener("input", () => { storeSearch = search.value; filter(); });
      field.append(search); box.append(field);
    }
    for (const context of S.location.contexts) {
      const label = el("label", null, "check"), check = el("input", null, null, { type: "checkbox", "data-store": context.context_id });
      check.checked = S.storeIds.includes(context.context_id);
      check.addEventListener("change", () => { const ids = new Set(S.storeIds); if (check.checked) ids.add(context.context_id); else ids.delete(context.context_id);
        if (!ids.size) { check.checked = true; return; } saved.storeMode = "specific"; saved.storeIds = [...ids]; chooseStores();
        // The picker is drawn again; keep the ticked store where the finger is.
        const before = check.getBoundingClientRect().top; emit();
        const again = [...document.querySelectorAll(".store-list input[data-store]")].find(node => node.dataset.store === context.context_id && node.isConnected);
        if (!again) return;
        // Innermost scrolling box first, then whatever still differs further out.
        // Once more on the next frame: the browser may re-anchor the page itself.
        const settle = () => { if (!again.isConnected) return;
          for (let frame = again.parentElement; ; frame = frame.parentElement) {
            const moved = again.getBoundingClientRect().top - before;
            if (Math.abs(moved) < 1) break;
            if (!frame) { window.scrollBy({ top: moved, behavior: "instant" }); break; }
            if (frame.scrollHeight > frame.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(frame).overflowY)) frame.scrollBy({ top: moved, behavior: "instant" });
          } };
        settle(); requestAnimationFrame(settle);
        again.focus({ preventScroll: true }); });
      label.append(check, el("span", [context.display_name, context.address, context.distance_km == null ? null : `${number(Math.round(context.distance_km * 10) / 10)} km`, context.range_note].filter(Boolean).join(" · ")));
      list.append(label);
    }
    box.append(list, none); filter();
    return box;
  }

  function itemsEditor({ placeholder = "Skriv en vara, till exempel mjölk eller kaffe 500 g", quick = true } = {}) {
    const box = el("section", null, "items"), search = el("div", null, "item-search");
    const input = el("input", null, null, { type: "search", maxlength: "120", autocomplete: "off", placeholder, "aria-label": "Lägg till vara", enterkeyhint: "done" });
    const results = el("div", null, "item-results", { hidden: true }), status = el("p", null, "hint", { role: "status" }), list = el("ul", null, "item-list");
    search.append(input, results); box.append(search, status);
    let timer, controller, generation = 0, first = null;
    const close = () => { results.hidden = true; results.replaceChildren(); first = null; };
    const added = text => { input.value = ""; close(); status.textContent = `${text} är tillagd.`; input.focus(); };
    const guard = work => async () => { try { await work(); } catch (error) { status.textContent = error.message; } };
    async function searchNow() {
      const text = input.value.trim(), mine = ++generation; controller?.abort();
      if (text.length < 2) { close(); return; }
      controller = new AbortController();
      try {
        const found = await suggestions(text, controller.signal); if (mine !== generation) return;
        results.replaceChildren(); results.hidden = false; first = null;
        found.options.forEach((row, index) => { const b = button(null, guard(async () => { await addGeneric(row); added(`${capital(row.query)} · ${optionAmount(row)}`); }), `result${index ? "" : " best"}`);
          b.append(el("span", `${capital(row.name || row.query)} · ${optionAmount(row)}`, "result-name"), el("span", found.unknown ? "Lägg till ändå" : index ? "Lägg till" : "Lägg till · Smako väljer den billigaste", "result-note")); results.append(b); if (!index) first = b; });
        if (found.unknown) results.append(el("p", `Vi hittar ingen vara som heter ”${found.name}” i butikerna. Prova ett annat ord.`, "hint"));
        else if (!found.options.length) results.append(el("p", found.error || (found.noArea ? "Vi har inga varor för ditt postnummer än." : "Skriv också hur mycket du vill ha, till exempel 500 g, 1 l eller 6 st."), "hint"));
        if (found.products.length) {
          const more = el("details", null, "exact"), summary = el("summary", `Välj en bestämd vara (${found.products.length})`); more.append(summary);
          for (const product of found.products.slice(0, 12)) { const b = button(null, guard(async () => { await addProduct(product, text); added(product.display_name || product.name); }), "result");
            b.append(el("span", product.display_name || product.name, "result-name"), el("span", product.package, "result-note")); more.append(b); }
          results.append(more);
        }
      } catch (error) { if (mine === generation && error.name !== "AbortError") { close(); status.textContent = error.message; } }
    }
    input.addEventListener("input", () => { clearTimeout(timer); status.textContent = ""; timer = setTimeout(searchNow, 280); });
    input.addEventListener("keydown", event => { if (event.key === "Enter") { event.preventDefault(); if (first) first.click(); else { clearTimeout(timer); void searchNow(); } } if (event.key === "Escape") close(); });
    document.addEventListener("click", event => { if (!search.contains(event.target)) close(); });
    const common = el("div", null, "chips common");
    function render() {
      list.replaceChildren();
      for (const row of S.items) {
        const li = el("li", null, "item"), text = el("div", null, "item-text");
        text.append(el("span", capital(row.query), "item-name"), el("span", row.kind === "generic" ? "Smako väljer den billigaste" : row.kind === "one_of" ? "Samma vara, billigaste butiken" : row.kind === "campaign" ? "Vara på kampanj" : "Just den här varan", "item-kind"));
        const stepper = el("div", null, "stepper");
        stepper.append(button("−", guard(() => changeAmount(row.id, -1)), "step", { "aria-label": `Mindre ${row.query}` }), el("span", row.purchase_units ? `${number(row.quantity)} förp.` : amount(row.quantity, row.unit), "step-value"),
          button("+", guard(() => changeAmount(row.id, 1)), "step", { "aria-label": `Mer ${row.query}` }));
        li.append(text, stepper, button("×", guard(() => removeItem(row.id)), "remove", { "aria-label": `Ta bort ${row.query}` }));
        if (["exact", "one_of"].includes(row.kind)) {
          const offer = el("div", null, "item-offer"); li.append(offer);
          sameElsewhere(row).then(others => { if (!others.length || !li.isConnected) return;
            const chains = [...new Set(others.flatMap(o => o.chains))];
            offer.append(el("span", `Samma vara finns hos ${chains.join(" och ")} under ett annat namn.`), button("Ta med, välj billigaste", guard(() => includeSame(row.id, others)), "btn small")); });
        }
        list.append(li);
      }
      if (!S.items.length) list.append(el("li", "Listan är tom. Skriv en vara ovan.", "empty"));
      common.replaceChildren();
      if (quick) {
        const have = new Set(S.items.map(r => r.query.toLowerCase()));
        const usual = (S.state?.shopping_common || []).map(c => c.item).filter(i => i.kind === "generic");
        const starters = [["mjölk", 1000, "ml"], ["ägg", 12, "st"], ["bryggkaffe", 500, "g"], ["smör", 500, "g"], ["banan", 500, "g"], ["havregryn", 1000, "g"], ["toalettpapper", 6, "st"]].map(([query, quantity, unit]) => ({ query, quantity, unit, properties: [] }));
        const shown = [];
        for (const row of [...usual, ...starters]) { const key = row.query.toLowerCase(); if (have.has(key) || shown.some(s => s.query.toLowerCase() === key)) continue; shown.push(row); if (shown.length >= 6) break; }
        for (const row of shown) common.append(button(`+ ${capital(row.query)}`, guard(async () => { await addGeneric(row); status.textContent = `${capital(row.query)} · ${amount(row.quantity, row.unit)} är tillagd.`; }), "chip small"));
      }
    }
    box.append(common, list);
    const off = on(render); render();
    box.dispose = off;
    return box;
  }

  const DIETS = [["mixed", "Allt", "Blandat: kött, fisk och vegetariskt"], ["meat", "Kött", "Nöt, fläsk, kyckling med mera"], ["pescetarian", "Fisk och vegetariskt"], ["vegetarian", "Vegetariskt"], ["vegan", "Veganskt"]];
  const COOK = [["quick", "Snabbt", "Högst 30 min i köket"], ["everyday", "Vardag", "Högst 45 min"], ["more", "Gärna mer", "Fler ingredienser, ingen tidsgräns"], ["free", "Spelar ingen roll", ""]];
  const INGREDIENTS = [["any", "Spelar ingen roll"], ["few", "Få", "Högst 8"], ["normal", "Lagom", "9–12"], ["many", "Många", "13 eller fler"]];
  const ALLERGENS = ["jordnötter", "nötter", "mjölk", "ägg", "gluten", "fisk", "skaldjur", "soja", "sesam"];
  // Number fields for limits and counts. Typing does not redraw the dialog, so the next field keeps its place.
  function numberField(store, name, text, label, unit, max, onChange) {
    const wrap = el("label", null, "number-field");
    const input = el("input", null, null, { type: "number", inputmode: "numeric", min: "0", max: String(max), step: "1", placeholder: "–", "aria-label": `${text} ${label.toLowerCase()}${unit ? `, ${unit} per portion` : ""}`, "data-limit": name });
    if (store[name] != null) input.value = String(store[name]);
    input.addEventListener("change", () => {
      const value = input.value.trim() === "" ? null : Math.max(0, Math.min(max, Math.round(Number(input.value))));
      if (value == null || !Number.isFinite(value)) { delete store[name]; input.value = ""; } else { store[name] = value; input.value = String(value); }
      persist(); onChange(); emit();
    });
    wrap.append(el("span", text, "number-side"), input, unit ? el("span", unit, "number-unit") : el("span")); return wrap;
  }
  function limitsGrid(type, rows, status) {
    const grid = el("div", null, "limit-grid"), store = meal(type).limits = meal(type).limits || {};
    for (const [key, label, unit, max, lower] of rows) grid.append(el("span", label, "limit-name"),
      lower ? numberField(store, `min_${key}`, "Minst", label, unit, max, status) : el("span"), numberField(store, `max_${key}`, "Högst", label, unit, max, status));
    return grid;
  }
  const ownChoices = n => `${n} ${n === 1 ? "eget val" : "egna val"}`;
  function partSummary(type, kind) {
    if (kind === "distribution") { const diet = mealDiet(type), n = Object.keys(cleanDistribution(type)).length; return n ? ownChoices(n) : diet !== "mixed" ? DIETS.find(d => d[0] === diet)[1] : "Standard"; }
    const n = Object.keys(cleanLimits(type, kind === "weight" ? WEIGHT : NUTRIENTS)).length; return n ? ownChoices(n) : "Standard";
  }
  function openPart(type, kind) {
    const [title, check] = PARTS[kind], label = mealLabel(type), m = meal(type);
    const dialog = el("dialog", null, "part-dialog", { "aria-labelledby": "part-title" }), top = el("div", null, "dialog-head");
    top.append(el("h2", `${label} · ${title}`, null, { id: "part-title" }), button("Klar", () => dialog.close(), "btn small primary"));
    const status = el("p", "", "hint warn", { role: "status" }), counted = el("p", "", "hint");
    const update = () => { status.textContent = check(type); if (kind === "distribution") { const total = Object.values(cleanDistribution(type)).reduce((a, b) => a + b, 0); counted.textContent = `${total} av ${m.count} måltider fördelade · ${Math.max(0, m.count - total)} kvar`; } };
    const body = el("div", null, "part-body");
    if (kind === "distribution") {
      const store = m.distribution = m.distribution || {}, grid = el("div", null, "limit-grid one");
      const kinds = proteinsFor(type);
      for (const [key, name] of kinds) grid.append(el("span", name, "limit-name"), numberField(store, key, "Antal", name, "", 7, update));
      if (kinds.length) body.append(el("p", "Bestäm hur många av måltiderna som ska vara av ett visst slag. Lämnar du ett fält tomt väljer Smako fritt. Här visas bara det som ditt kostval under Vad äter ni tillåter.", "hint"), grid, counted);
      else body.append(el("p", "Med ditt kostval är alla måltider vegetariska, så det finns inget att fördela.", "hint"));
    } else if (kind === "weight") body.append(el("p", "Lägsta och högsta vikt per portion, färdig att äta. Recept där vikten inte går att uppskatta tas inte med när du har en gräns.", "hint"), limitsGrid(type, WEIGHT, update));
    else body.append(el("p", "Egna gränser per portion. Lämna tomt där du inte har någon gräns.", "hint"), limitsGrid(type, NUTRIENTS, update));
    body.append(status, button("Återställ till Standard", () => { if (kind === "distribution") m.distribution = {}; else for (const [key] of kind === "weight" ? WEIGHT : NUTRIENTS) { delete m.limits[`min_${key}`]; delete m.limits[`max_${key}`]; } persist(); emit(); dialog.close(); openPart(type, kind); }, "btn quiet small"));
    update(); dialog.append(top, body); document.body.append(dialog);
    dialog.addEventListener("close", () => { dialog.remove(); emit(); }, { once: true }); dialog.showModal();
  }
  function mealCounter(text, type, field, min, max, unit) {
    const m = meal(type), value = Math.max(min, Math.min(m[field], max)), change = v => { m[field] = v; persist(); emit(); };
    const group = el("fieldset", null, "choice counter"); group.append(el("legend", text));
    const row = el("div", null, "stepper big");
    row.append(button("−", () => change(Math.max(min, value - 1)), "step", { "aria-label": `Färre ${unit}`, disabled: value <= min }), el("span", `${value}`, "step-value"), button("+", () => change(Math.min(max, value + 1)), "step", { "aria-label": `Fler ${unit}`, disabled: value >= max }));
    group.append(row); return group;
  }
  // One card per meal type in use, and a card to add breakfasts and snacks, one under the other.
  function mealCards() {
    const ms = saved.settings.meals, cap = limit("recipes", 21), used = type => MEAL_TYPES.filter(([t]) => t !== type && ms[t].on).reduce((a, [t]) => a + ms[t].count, 0);
    const box = el("div", null, "settings meals");
    for (const [type, label, countText, unit] of MEAL_TYPES) {
      const m = ms[type]; if (!m.on) continue;
      const min = type === "dinner" ? 0 : 1, max = Math.max(min, Math.min(7, cap - used(type)));
      const card = el("fieldset", null, "meal-card"); card.append(el("legend", label));
      card.append(mealCounter(countText, type, "count", min, max, unit), mealCounter("Portioner per rätt", type, "servings", 1, limit("servings", 8), type === "dinner" ? "portioner" : `portioner ${unit}`));
      const parts = el("div", null, "meal-parts");
      for (const [kind, [title]] of Object.entries(PARTS)) { if (kind === "weight" && !SHOW_WEIGHT) continue; const b = button(null, () => openPart(type, kind), "meal-part", { "aria-label": `${title} för ${label.toLowerCase()}: ${partSummary(type, kind)}` }); b.append(el("strong", title), el("span", partSummary(type, kind))); parts.append(b); }
      card.append(parts);
      const problem = m.count ? mealProblem(type) : ""; if (problem) card.append(el("p", problem, "hint warn", { role: "status" }));
      if (type !== "dinner") card.append(button(`Ta bort ${label.toLowerCase()}`, () => { m.on = false; persist(); emit(); }, "btn quiet small"));
      box.append(card);
      // Breakfasts and snacks are added with small buttons right under the dinner card.
      if (type === "dinner") {
        const missing = MEAL_TYPES.filter(([t]) => t !== "dinner" && !ms[t].on), row = el("div", null, "add-meals");
        for (const [t, name] of missing) {
          const left = cap - used(t);
          row.append(button(`+ ${name}`, () => { const n = ms[t]; n.on = true; n.count = Math.max(1, Math.min(n.count || 3, 7, left)); persist(); emit(); }, "btn quiet small", { "aria-label": `Lägg till ${name.toLowerCase()}`, disabled: left < 1 }));
        }
        if (missing.length) box.append(row);
      }
    }
    const g = guest(); if (g) box.append(el("p", `Som gäst får du ${g.recipes} recept och ${g.servings} portioner per rätt. Med ett konto får du fler.`, "hint"));
    return box;
  }
  // Owner decision 2026-11-15: staples the person has at home are not bought (app/services/staples.py).
  // Owner 2026-11-22: no "Torkade kryddor" choice; there are hundreds of spices, so one choice for eight is not logical.
  // Spices one has can go in the pantry. Earlier saved spice choices are not sent (STAPLE_NAMES).
  const STAPLES = [["Salt", ["salt"]], ["Svartpeppar", ["svartpeppar"]], ["Rapsolja", ["rapsolja"]], ["Olivolja", ["olivolja"]], ["Socker", ["strösocker"]], ["Vetemjöl", ["vetemjöl"]]];
  const STAPLE_NAMES = new Set(STAPLES.flatMap(([, names]) => names));
  function staplesChoice() {
    const have = new Set(saved.settings.staples || []), group = el("fieldset", null, "choice"); group.append(el("legend", "Har du hemma?"));
    const row = el("div", null, "chips");
    for (const [label, names] of STAPLES) {
      const on = names.every(n => have.has(n));
      row.append(button(label, () => set("staples", on ? [...have].filter(n => !names.includes(n)) : [...new Set([...have, ...names])]), "chip", { "aria-pressed": String(on) }));
    }
    group.append(row, el("p", "Det du väljer här köps inte till recepten. Har du satt näringsgränser eller allergier köps det ändå, så att vi kan kontrollera det.", "hint"));
    return group;
  }
  function atHomeView() {
    const rows = S.plan?.plan?.personal?.at_home || [];
    if (!rows.length) return null;
    return el("p", `Har du hemma, behöver inte köpas: ${rows.map(r => r.name).join(", ")}.`, "meta at-home");
  }
  const CUISINES = [["italian", "Italienskt"], ["greek", "Grekiskt"], ["mexican", "Mexikanskt"], ["indian", "Indiskt"], ["thai", "Thailändskt"], ["swedish", "Svenskt"]];
  const set = (key, value) => { saved.settings[key] = value; persist(); emit(); };
  function choice(label, options, current, onPick, cls = "") {
    const group = el("fieldset", null, `choice ${cls}`); group.append(el("legend", label));
    const row = el("div", null, "chips", { role: "radiogroup" });
    for (const [value, text, note] of options) { const b = button(null, () => onPick(value), "chip", { role: "radio", "aria-checked": String(current === value) }); b.append(el("span", text)); if (note) b.append(el("small", note)); row.append(b); }
    group.append(row); return group;
  }
  function tags(label, key, placeholder, suggestions = []) {
    const group = el("fieldset", null, "choice"); group.append(el("legend", label));
    const row = el("div", null, "chips");
    for (const word of saved.settings[key]) row.append(button(`${word} ×`, () => set(key, saved.settings[key].filter(w => w !== word)), "chip on", { "aria-label": `Ta bort ${word}` }));
    for (const word of suggestions.filter(w => !saved.settings[key].includes(w))) row.append(button(`+ ${word}`, () => set(key, [...saved.settings[key], word]), "chip small"));
    const form = el("form", null, "tag-form"), input = el("input", null, null, { placeholder, maxlength: "40", "aria-label": label });
    form.append(input, el("button", "Lägg till", "btn small", { type: "submit" }));
    form.addEventListener("submit", event => { event.preventDefault(); const word = input.value.trim().toLowerCase(); if (word && !saved.settings[key].includes(word)) set(key, [...saved.settings[key], word]); });
    group.append(row, form); return group;
  }
  // Part "basic" is what most people need; "advanced" is everything else Smako can take into account.
  function settings(part) {
    const s = saved.settings, box = el("div", null, `settings ${part}`);
    if (part === "meals") return mealCards();
    if (part === "basic") {
      box.append(choice("Vad äter ni?", DIETS, s.diet, v => set("diet", v)), choice("Tid i köket", COOK, s.cooking, v => set("cooking", v)), staplesChoice());
      return box;
    }
    for (const group of moreChoices()) box.append(...group.build());
    return box;
  }
  const STORES = [[1, "1"], [2, "Högst 2"], [3, "Högst 3"], ["all", "Så många som lönar sig"]];
  const VARIETY = [["low", "Billigast först"], ["normal", "Blanda matkök", "Minst 3 middagar"]];
  const ORGANIC = [[0, "Inget krav"], [25, "25 %"], [50, "50 %"]];
  const SURPLUS = [["minimize", "Så lite som möjligt"], ["allow_larger", "Större köp går bra"]];
  const PANTRY = [[true, "Använd det jag har hemma"], [false, "Räkna utan"]];
  const pickedLabel = (options, current) => options.find(o => o[0] === current)?.[1] || "";
  const listed = (words, none) => words.length ? capital(words.join(", ")) : none;
  // The choices most people leave alone, one group each. Alternativ C shows them as rows that
  // open a sheet; Alternativ B shows them all at once (settings "advanced").
  function moreChoices() {
    const s = saved.settings;
    return [
      { key: "ingredients", title: "Antal ingredienser", summary: () => pickedLabel(INGREDIENTS, s.ingredients), build: () => [choice("Antal ingredienser i middagarna", INGREDIENTS, s.ingredients, v => set("ingredients", v)),
        el("p", s.ingredients === "any" ? "Salt, peppar och vatten räknas inte. Tid i köket kan också begränsa antalet." : "Gäller i stället för antalet som Tid i köket väljer. Tidsgränsen gäller fortfarande.", "hint")] },
      { key: "allergies", title: "Allergier", summary: () => listed(s.allergies, "Inga"), build: () => [tags("Allergier", "allergies", "Annan allergi", ALLERGENS),
        el("p", "Allergier kräver innehållsförteckning för allt utom färsk frukt och grönt, så de begränsar recepten mer.", "hint")] },
      { key: "avoid", title: "Ät inte", summary: () => listed(s.avoid, "Inget"), build: () => [tags("Ät inte", "avoid", "Till exempel koriander", ["fläsk", "svamp", "oliver"]),
        el("p", "Det du undviker tas bort ur recepten och ur varor som nämner det.", "hint")] },
      { key: "likes", title: "Gillar extra", summary: () => listed(s.likes, "Inget"), build: () => [tags("Gillar extra", "likes", "Till exempel kyckling")] },
      { key: "dishes", title: "Vilka rätter?", summary: () => pickedLabel(POPULARITY, s.popularity), build: () => [choice("Vilka rätter?", POPULARITY, s.popularity, v => set("popularity", v)),
        el("p", s.popularity === "all" ? "Smako tar de billigaste rätterna, även sådana som många väljer bort, till exempel lever." : "Smako väljer bland rätter som de flesta gillar och tar sedan de billigaste. Det du skrivit under Gillar extra kommer med ändå.", "hint")] },
      { key: "cuisines", title: "Matkök", summary: () => listed(CUISINES.filter(([v]) => s.cuisines.includes(v)).map(([, l]) => l.toLocaleLowerCase("sv")), "Alla"), build: () => {
        const kitchens = el("fieldset", null, "choice"); kitchens.append(el("legend", "Matkök (inget valt betyder alla)"));
        const row = el("div", null, "chips");
        for (const [value, label] of CUISINES) row.append(button(label, () => set("cuisines", s.cuisines.includes(value) ? s.cuisines.filter(c => c !== value) : [...s.cuisines, value]), "chip", { "aria-pressed": String(s.cuisines.includes(value)) }));
        kitchens.append(row); return [kitchens]; } },
      { key: "variety", title: "Omväxling", summary: () => pickedLabel(VARIETY, s.variety), build: () => [choice("Omväxling", VARIETY, s.variety, v => set("variety", v))] },
      { key: "stores", title: "Butiker att handla i", summary: () => s.maxStores === 1 ? "1 butik" : pickedLabel(STORES, s.maxStores), build: () => [choice("Butiker att handla i", STORES, s.maxStores, v => set("maxStores", v))] },
      { key: "organic", title: "Ekologiskt", summary: () => pickedLabel(ORGANIC, Number(s.organic)), build: () => [choice("Ekologiskt, minst andel av kostnaden", ORGANIC, Number(s.organic), v => set("organic", v))] },
      { key: "surplus", title: "Det som blir över", summary: () => pickedLabel(SURPLUS, s.surplus), build: () => [choice("Det som blir över", SURPLUS, s.surplus, v => set("surplus", v))] },
      { key: "pantry", title: "Skafferiet", summary: () => pickedLabel(PANTRY, s.usePantry), build: () => [choice("Skafferiet", PANTRY, s.usePantry, v => set("usePantry", v))] },
    ];
  }
  function settingsSummary() {
    const s = saved.settings, rows = mealRows().filter(m => m.count), parts = rows.map(m => `${plural(m.count, ...MEAL_ONE_MANY[m.meal_type])} × ${plural(m.servings, "portion", "portioner")}`);
    parts.push(DIETS.find(d => d[0] === s.diet)[1].toLowerCase());
    const cook = COOK.find(c => c[0] === s.cooking); if (cook && s.cooking !== "free") parts.push(cook[1].toLowerCase());
    const many = INGREDIENTS.find(i => i[0] === s.ingredients); if (many && s.ingredients !== "any") parts.push(`${many[1].toLowerCase()} ingredienser`);
    const avoid = [...s.allergies, ...s.avoid]; if (avoid.length) parts.push(`utan ${avoid.join(", ")}`);
    if (rows.some(m => Object.keys(m.limits).length || Object.keys(m.distribution).length)) parts.push("egna val per måltid");
    return parts.join(" · ");
  }

  const MEALS = { dinner: "Middag", breakfast: "Frukost", snack: "Mellanmål" };
  // Same rule as SmakoRecipes.plainStep: "saltet till huvudrätten" becomes "saltet" when the recipe has salt once.
  function plainStep(text, recipe) {
    const names = (recipe?.ingredients || []).map(i => String(i.canonical_name || i.name || "").toLocaleLowerCase("sv"));
    const once = word => { const w = word.toLocaleLowerCase("sv");
      const stem = [/(erna|arna|orna)$/, /(en|et|an|na)$/, /n$/].reduce((v, r) => v.length > 4 && r.test(v) ? v.replace(r, "") : v, w);
      return stem.length >= 3 && names.filter(n => n.includes(stem)).length === 1; };
    return String(text).replace(/\btillbehörets ([a-zåäöé]+)/gi, (all, word) => once(word) ? word : all)
      .replace(/\b([a-zåäöé]+) till huvudrätten\b/gi, (all, word) => once(word) ? word : all);
  }
  const FORMS = [[/\bas_sold\b/g, "som såld"], [/\braw_edible\b/g, "rå, rensad"], [/\bcooked_drained\b/g, "kokt och avrunnen"], [/\bdry\b/g, "torr"]];
  function nutritionText(slotId) {
    const row = (S.plan?.plan?.personal?.checks?.nutrition || []).find(n => n.slot_id === slotId), values = row?.values || {}, parts = [];
    for (const [key, unit] of [["kcal", "kcal"], ["protein_g", "g protein"], ["carbs_g", "g kolhydrater"], ["fat_g", "g fett"]]) {
      const value = values[key] ?? values[`${key}_per_serving`]; if (value != null && value !== "" && Number.isFinite(Number(value))) parts.push(`${number(Math.round(Number(value)))} ${unit}`);
    }
    const left = (row?.left_out || []).join(", ");
    return parts.length ? `Per portion${row.status === "ESTIMATED" ? ", uppskattat" : ""}: ${parts.join(" · ")}${left ? ` (ej medräknat: ${left})` : ""}` : "";
  }
  // Owner request 2026-11-22: members like and dislike dishes; everyone sees the counts.
  const ratings = {}, asked = new Set();
  async function loadRatings(ids) {
    const wanted = ids.filter(id => id && !asked.has(id)); if (!wanted.length) return;
    wanted.forEach(id => asked.add(id));
    try { const data = await api(`/api/member/recipe-ratings?ids=${encodeURIComponent(wanted.join(","))}`); Object.assign(ratings, data.ratings || {}); emit(); }
    catch (_) { wanted.forEach(id => asked.delete(id)); }
  }
  async function rateRecipe(id, value, status) {
    const now = ratings[id]?.mine === value ? 0 : value;
    try { const data = await api(`/api/member/recipe-ratings/${encodeURIComponent(id)}`, { value: now }, "PUT"); Object.assign(ratings, data.ratings || {}); emit(); }
    catch (error) { status.textContent = error.message; status.hidden = false; }
  }
  function ratingRow(recipe) {
    const id = recipe.design?.base_id; if (!id) return null;
    const r = ratings[id] || { likes: 0, dislikes: 0, mine: 0 }, member = S.state?.account?.status === "SIGNED_IN";
    const row = el("div", null, "rating"), status = el("p", null, "hint", { role: "status" }); status.hidden = true;
    const vote = (value, icon, count, label) => button(`${icon} ${number(count)}`, () => member ? void rateRecipe(id, value, status) : (status.textContent = "Logga in som medlem för att gilla och ogilla recept.", status.hidden = false),
      `btn small rate${r.mine === value ? " chosen" : ""}`, { "aria-pressed": String(r.mine === value), "aria-label": `${label}: ${count}` });
    row.append(vote(1, "👍", r.likes, "Gillar"), vote(-1, "👎", r.dislikes, "Gillar inte"));
    if (r.mine === -1) row.append(el("span", "Föreslås inte igen för dig.", "hint"));
    else if (r.mine === 1) row.append(el("span", "Föreslås oftare för dig.", "hint"));
    const box = el("div"); box.append(row, status); return box;
  }
  // The sizes of a dish (services/recipe_sizes.py). Every size that can be bought is shown with its
  // price and the person chooses (owner decision 2026-12-31).
  const SIZES = { simple: "Enkel", standard: "Lagom", extended: "Med allt", base: "Vanlig", protein: "Mer protein" };
  // A recipe in the plan says its size in its variant ID; "base" is mostly a dish with one size.
  const sizeName = row => SIZES[row?.size || /(?:^|-)(simple|standard|extended|protein)$/.exec(row?.design?.variant_id || "")?.[1]] || null;
  const sizedName = row => [row.name, sizeName(row)].filter(Boolean).join(", ");
  const allOf = words => words.length > 1 ? `${words.slice(0, -1).join(", ")} och ${words.at(-1)}` : words.join("");
  // What this size has that the smallest one does not.
  function sizeDifference(row, smallest) {
    if (row === smallest) return null;
    const names = r => r.ingredients.map(i => i.name), more = names(row).filter(n => !names(smallest).includes(n)), less = names(smallest).filter(n => !names(row).includes(n));
    if (!more.length && !less.length) return "Samma ingredienser i andra mängder.";
    return [more.length ? `Även ${allOf(more)}.` : null, less.length ? `Utan ${allOf(less)}.` : null].filter(Boolean).join(" ");
  }
  // ``draw(row, choice)`` makes the card for one size; it is drawn again when the person taps another one.
  function withSizes(dish, { draw, note, start = null, onPick = null }) {
    const sizes = dish.sizes || [dish]; let card = null;
    const show = row => {
      let box = null;
      if (sizes.length > 1) {
        const chips = el("div", null, "chips", { role: "radiogroup", "aria-label": `Välj variant av ${dish.name}` }), more = sizeDifference(row, sizes[0]); box = el("div", null, "sizes");
        for (const s of sizes) {
          const b = button(null, () => { if (s === row) return; onPick?.(s); const old = card; show(s); old.replaceWith(card); card.querySelector('.sizes [aria-checked="true"]').focus({ preventScroll: true }); }, "chip small", { role: "radio", "aria-checked": String(s === row) });
          b.append(el("span", sizeName(s)), el("small", note(s) || plural(s.ingredients.length, "ingrediens", "ingredienser"))); chips.append(b);
        }
        box.append(chips); if (more) box.append(el("p", more, "meta"));
      }
      if (dish.not_sold?.length) { box ||= el("div", null, "sizes"); box.append(el("p", `Går inte att köpa i affärerna just nu: ${allOf(dish.not_sold.map(s => SIZES[s]))}.`, "meta")); }
      card = draw(row, box);
    };
    show(start || sizes.find(s => s.recipe_id === dish.recipe_id) || sizes[0]); return card;
  }
  // extra(slot): more on the card from another interface (Alternativ C: its campaign items).
  function recipeCard(slot, { actions = true, extra = null, swap = null } = {}) {
    const another = swap && (() => swap(slot)); // Without ``swap`` the card has no "Byt recept".
    const card = el("article", null, "recipe"), recipe = slot.recipe;
    card.append(el("p", `Dag ${slot.day} · ${MEALS[slot.meal_type] || "Måltid"}`, "eyebrow"), el("h3", recipe?.name || "Tom måltid"));
    if (!recipe) { if (actions) card.append(...(another ? [button("Föreslå ett recept", another, "btn")] : []), button("Recept från en länk", () => linkRecipe(slot.id), "btn quiet")); return card; }
    const minutes = minutesOf(recipe), many = recipe.ingredients.length + (recipe.unpriced?.length || 0);
    card.append(el("p", [sizeName(recipe), plural(recipe.servings, "portion", "portioner"), plural(many, "ingrediens", "ingredienser"), minutes ? `${minutes} min` : null, recipe.source ? `Från ${recipe.source.site}` : null].filter(Boolean).join(" · "), "meta"));
    const facts = nutritionText(slot.id); if (facts) card.append(el("p", facts, "meta nutrition-facts"));
    if (recipe.unpriced?.length) { const one = recipe.unpriced.length === 1;
      card.append(el("p", `Okänt pris: ${recipe.unpriced.map(u => u.text || u.name).join(", ")}. Smako hittar ingen vara eller mängd för ${one ? "den" : "dem"}. ${one ? "Den" : "De"} står sist i inköpslistan, och totalen räknas utan ${one ? "den" : "dem"}.`, "hint warn")); }
    const rated = ratingRow(recipe); if (rated) card.append(rated);
    if (actions) { const like = likeLine(slot); if (like) card.append(like); }
    const added = extra?.(slot); if (added) card.append(added);
    card.append(...recipeDetails(recipe, false));
    if (actions) { const row = el("div", null, "recipe-actions"); row.append(...(another ? [button("Byt recept", another, "btn")] : []), button("Recept från en länk", () => linkRecipe(slot.id), "btn quiet"), button("Ta bort", () => removeRecipe(slot.id), "btn quiet")); card.append(row); }
    return card;
  }
  // Owner request 2026-11-27: search Smako's recipes and put one in the plan or its ingredients in the shopping list.
  const POPULAR_LABEL = { 5: "Folkfavorit", 4: "Populär" };
  function planServings(type = "dinner") { if (mode.perMeal) return mealServings(type); return (S.plan?.request?.personal?.meals || []).find(m => m.meal_type === type)?.servings || meal(type)?.servings || 2; }
  async function recipeToList(row, status) {
    const servings = planServings(row.meal_type), data = await api(`/api/recipe-library/${encodeURIComponent(row.recipe_id)}?servings=${servings}`);
    const staples = new Set(saved.settings.staples || []); let added = 0;
    for (const r of data.shopping_rows) {
      if (staples.has(r.query)) continue;
      const same = S.items.find(i => i.kind === "generic" && i.query === r.query && i.unit === r.unit);
      if (same) same.quantity = Math.round((same.quantity + r.quantity) * 100) / 100;
      else S.items.push({ id: uuid(), kind: "generic", query: r.query, quantity: r.quantity, unit: r.unit, properties: [], confirmed: true, use_pantry: false, food: true });
      added += 1;
    }
    await saveItems(); emit();
    status.textContent = `${plural(added, "vara", "varor")} från ${row.name} ligger nu i inköpslistan. Räkna om listan för att se priset.`;
  }
  async function recipeToPlan(row, where) {
    const servings = planServings(row.meal_type), data = await api(`/api/recipe-library/${encodeURIComponent(row.recipe_id)}?servings=${servings}`);
    if (where === "new") return change("Lägger till receptet och räknar om inköpen", "add_recipe", { recipe: data.recipe });
    return change("Byter recept och räknar om inköpen", "edit", { slot_id: where, recipe: data.recipe });
  }
  // Owner decision 2026-12-06: a recipe from a link is always added. Read the same way as
  // the dialog "Redigera recept": rows without an amount get an unknown price.
  const LINK_UNITS = { g: "gram", ml: "milliliter", st: "styck" };
  const APPROX = /^ungefärlig vikt enligt Matvaretabellen/i;
  // What a row of a linked recipe tells the person: the recipe's own words, what Smako did
  // (short, without repeating words already in the recipe line) and what is still needed.
  function linkHint(line) {
    const hint = { from: "", notes: [], need: "", approx: false };
    if (!line) return hint;
    hint.from = `I receptet: ${line.text}`;
    if (line.status === "needs_amount") hint.need = "Ange mängden i gram, milliliter eller styck.";
    else if (line.status === "unknown") hint.need = "Smako känner inte igen varan. Skriv ett vanligare namn eller ta bort raden.";
    else if (line.status === "no_amount") hint.need = "Receptet anger ingen mängd. Ange hur mycket du behöver, eller ta bort raden om du har det hemma.";
    else if (line.status === "unit_differs" && LINK_UNITS[line.recipe_unit]) hint.need = `Ange mängden i ${LINK_UNITS[line.recipe_unit]}. Smako kan inte räkna om den här varan åt dig.`;
    const note = line.choices ? (line.note || "").replace(/Receptet låter dig välja:[^.]*\.\s*/, "") : (line.note || "");
    const text = line.text.toLowerCase(), seen = new Set();
    for (let part of note.split(/;\s*|\s+·\s+/)) {
      part = part.trim().replace(/[.;,]+$/, "");
      if (!part) continue;
      if (APPROX.test(part)) { hint.approx = true; continue; }
      if (!/\s/.test(part) && text.includes(part.toLowerCase())) continue; // "finhackad" is already in the line
      if (/^\d[\d,]*\s+\S+$/.test(part) && text.includes(part.toLowerCase())) continue; // "3 klyftor"
      if (/^kryddan köps som en förpackning$/i.test(part) && /förpackning/i.test(note.replace(part, ""))) continue;
      const sentence = capital(part) + ".";
      if (!seen.has(sentence)) { seen.add(sentence); hint.notes.push(sentence); }
    }
    if (line.status === "converted" && !hint.approx && !/förpackning|gram/i.test(note)) hint.notes.push("Smako har räknat om mängden till gram.");
    if (line.optional) hint.notes.push("Valfritt i receptet.");
    return hint;
  }
  // With onPick (the store map) the recipe is handed over instead of put in the plan.
  function linkRecipe(slotId = null, { url: given = "", draft = null, onPick = null } = {}) {
    const dialog = el("dialog", null, "part-dialog link-dialog", { "aria-labelledby": "link-title" }), top = el("div", null, "dialog-head");
    top.append(el("h2", "Recept från en länk", null, { id: "link-title" }), button("Stäng", () => dialog.close(), "btn small quiet"));
    const body = el("div", null, "part-body"), status = el("p", null, "hint", { role: "status" }), form = el("div", null, "link-form"); form.hidden = true;
    const url = el("input", null, null, { type: "url", inputmode: "url", maxlength: "2000", placeholder: "https://www.ica.se/recept/…", "aria-label": "Länk till receptet" });
    body.append(el("p", "Klistra in en länk från till exempel ICA, Arla, Köket, Tasteline eller Recepten.se. Smako hämtar ingredienserna och portionerna. Hur rätten lagas läser du på receptsidan.", "hint"),
      url, button("Hämta ingredienserna", () => void fetchDraft(), "btn primary"), status, form);
    let source = null, instructions = [];
    const name = el("input", null, null, { type: "text", maxlength: "150", "aria-label": "Receptnamn" });
    const servings = el("input", null, null, { type: "number", min: "1", max: "12", value: "4", inputmode: "numeric", "aria-label": "Portioner" });
    const rows = el("div", null, "link-rows"), info = el("div", null, "link-info"), count = el("h3", "Ingredienser", "link-count");
    const recount = () => { const n = rows.children.length, open = rows.querySelectorAll(".link-row.attn").length;
      count.textContent = `Ingredienser (${n})` + (open ? ` · ${plural(open, "rad", "rader")} att se över` : ""); };
    function row(i = { name: "", quantity: "", unit: "g" }, line = null) {
      const r = el("div", null, "link-row"), n = el("input", null, null, { type: "text", maxlength: "120", "aria-label": "Ingrediens", placeholder: "Vara" });
      const q = el("input", null, null, { type: "number", min: "0", step: "any", inputmode: "decimal", "aria-label": "Mängd", placeholder: "Mängd" }), u = el("select", null, null, { "aria-label": "Enhet" });
      for (const unit of ["g", "ml", "st", "kg", "l"]) u.append(el("option", unit, null, { value: unit }));
      n.value = i.name || ""; q.value = i.quantity ?? ""; u.value = i.unit || "g";
      r.line = line; r.fields = [n, q, u];
      const head = el("div", null, "link-line"), amount = el("div", null, "link-amount");
      head.append(n, button("×", () => { r.remove(); recount(); }, "btn small quiet link-remove", { "aria-label": `Ta bort ${i.name || "raden"}`, title: "Ta bort raden" }));
      amount.append(q, u);
      const hint = linkHint(line);
      if (hint.approx) amount.append(el("span", "Ungefärlig vikt", "link-tag", { title: "Enligt Matvaretabellen. Ändra om du vet vikten." }));
      r.append(head, amount);
      if (hint.from) r.append(el("p", hint.from, "link-src"));
      if (hint.notes.length) r.append(el("p", hint.notes.join(" "), "hint link-hint"));
      const need = el("p", hint.need, "link-need"); need.hidden = !hint.need; r.append(need);
      // A row needs a look until it has a name and an amount (or the person accepts an unknown price).
      // An unknown food needs another name; the other notices need an amount.
      const original = n.value.trim();
      const check = () => { const open = r.needsChoice || (line?.status === "unknown" ? n.value.trim() === original : Boolean(hint.need) && !(Number(q.value) > 0 && n.value.trim()));
        r.classList.toggle("attn", Boolean(open)); need.hidden = !hint.need || !open; recount(); };
      if (line?.choices?.length > 1) {
        const ask = el("div", null, "link-choice"), amount0 = q.value, unit0 = u.value; n.value = ""; r.needsChoice = true;
        const show = () => { ask.replaceChildren(el("p", r.needsChoice ? "Receptet låter dig välja. Vilken vill du ha?" : `Du valde ${n.value}.`, "hint"));
          for (const c of line.choices) ask.append(button(c.name, () => { n.value = c.name; if (c.unit === unit0) { q.value = amount0; u.value = unit0; } else { u.value = c.unit; q.value = ""; } r.needsChoice = false; show(); check(); }, "chip", { "aria-pressed": String(!r.needsChoice && n.value === c.name) })); };
        n.addEventListener("input", () => { if (r.needsChoice && n.value.trim()) { r.needsChoice = false; show(); } });
        show(); r.append(ask);
      }
      for (const f of [n, q]) f.addEventListener("input", check);
      rows.append(r); check();
    }
    const where = el("select", null, null, { "aria-label": "Var i planen" }), placed = el("div", null, "link-where");
    function fillWhere() {
      where.replaceChildren(); placed.replaceChildren();
      if (onPick) return true;
      const slots = [...(S.plan?.plan?.personal?.slots || [])].sort((a, b) => a.day - b.day);
      if (!S.plan?.plan?.personal) { placed.append(el("p", "Skapa en matplan först. Sedan kan du lägga in receptet i den.", "hint warn")); return false; }
      if (slots.filter(s => s.meal_type === "dinner").length < 7) where.append(el("option", "Som en ny middag", null, { value: "new" }));
      for (const s of slots) where.append(el("option", `I stället för dag ${s.day}: ${s.recipe?.name || "tom måltid"}`, null, { value: s.id }));
      if (slotId) where.value = slotId;
      placed.append(el("label", "Var i planen", "hint", { for: "link-where" }), where); where.id = "link-where";
      return true;
    }
    const names = el("div", null, "link-names"), nameBox = el("label", null, "field"), servingsBox = el("label", null, "field");
    nameBox.append(el("span", "Receptnamn", "field-label"), name); servingsBox.append(el("span", "Portioner", "field-label"), servings);
    // Never guessed: a guessed number of portions changes every amount (QA 2026-12-27).
    const askServings = el("p", "Receptet säger inte hur många portioner det ger. Fyll i det, så blir mängderna rätt.", "hint warn"); askServings.hidden = true;
    const noServings = missing => { askServings.hidden = !missing; servings.setAttribute("aria-invalid", String(missing)); };
    servings.addEventListener("input", () => noServings(!(Number(servings.value) >= 1)));
    names.append(nameBox, servingsBox);
    const foot = el("div", null, "link-foot");
    foot.append(placed, button(onPick ? "Välj receptet" : "Lägg i matplanen", () => void save(), "btn primary cta link-save"));
    form.append(info, names, askServings, el("p", "Mängderna gäller hela receptet.", "hint"),
      count, rows, button("+ Lägg till ingrediens", () => { row(); rows.lastElementChild.querySelector("input").focus(); }, "btn small quiet link-add"), foot);
    async function fetchDraft() {
      if (!url.value.trim()) { status.textContent = "Klistra in en länk till ett recept först."; return; }
      status.textContent = "Hämtar receptet…";
      try {
        const postal = areaCode(), d = draft && url.value === given ? draft : await api("/api/personal/recipe-from-link", { url: url.value.trim(), ...(/^\d{3}\s?\d{2}$/.test(postal) ? { postal_code: postal } : {}), choices: myFood() });
        name.value = d.name; servings.value = d.servings || ""; noServings(!d.servings); rows.replaceChildren(); info.replaceChildren();
        const optional = [], elsewhere = [], atHome = [];
        for (const line of d.ingredients) {
          if (line.status === "not_bought" && /Systembolaget/.test(line.note || "")) elsewhere.push(line.name);
          if (line.status === "heading" || line.status === "not_bought") continue;
          if (line.status === "pantry") { atHome.push(line.name); continue; }
          if (line.status === "no_amount" && line.optional) { optional.push(line.text); continue; }
          const differs = line.status === "unit_differs" && LINK_UNITS[line.recipe_unit];
          row({ name: line.name, quantity: differs ? "" : (line.quantity ?? ""), unit: differs ? line.recipe_unit : (line.unit || line.recipe_unit || "g") }, line);
        }
        if (!rows.children.length) row();
        source = d.source; instructions = d.instructions;
        const filled = [...rows.children].filter(r => Number(r.fields[1].value) > 0).length;
        const summary = el("p", null, "link-summary");
        summary.append(el("strong", `${filled} av ${d.lines} ingredienser fick en mängd.`), " Fyll i de markerade raderna om du kan. Rader utan mängd, och varor Smako inte hittar i butikerna, står sist i inköpslistan med okänt pris.");
        info.append(summary);
        const found = d.checks?.contains || [], unsure = d.checks?.unclear || [];
        foot.querySelector(".link-save").disabled = Boolean(onPick && found.length);
        if (found.length) info.append(el("p", `Passar inte dina matval: ${found.map(f => f.line).join(", ")}.${onPick ? " Välj ett annat recept." : ""}`, "check-self"));
        if (unsure.length) info.append(el("p", `Kontrollera själv: ${unsure.join(", ")}. Smako vet inte vad ${unsure.length === 1 ? "varan" : "varorna"} innehåller.`, "check-self"));
        else if (!found.length && d.checks?.check?.length) info.append(el("p", `Smako hittar inget i ingredienslistan som går emot dina matval. Läs ändå igenom receptet: ${d.checks.check.join(", ")}.`, "hint"));
        if (guest()?.servings && d.servings > guest().servings) info.append(el("p", `Som gäst planerar du högst ${guest().servings} portioner. Smako räknar om mängderna till ${guest().servings} portioner när du lägger receptet i planen.`, "hint"));
        const facts = el("ul", null, "link-facts");
        if (elsewhere.length) facts.append(el("li", `Köps på Systembolaget och finns inte med i inköpslistan: ${elsewhere.join(", ")}.`));
        if (atHome.length) facts.append(el("li", `Efter smak, räknas som något du har hemma: ${[...new Set(atHome)].join(", ")}.`));
        if (optional.length) facts.append(el("li", `Valfritt i receptet och utan mängd: ${optional.join(", ")}. Lägg till dem som rader om du vill köpa dem.`));
        if (facts.children.length) info.append(facts);
        fillWhere(); recount(); form.hidden = false; status.textContent = "";
      } catch (error) { status.textContent = error.message; }
    }
    async function save() {
      try {
        if (!fillWhere()) return;
        if ([...rows.children].some(r => r.needsChoice)) throw new Error("Receptet låter dig välja vara på någon rad. Välj en vara på varje sådan rad.");
        const ingredients = [], unpriced = [];
        for (const r of rows.children) {
          const [n, q, u] = r.fields, i = { name: n.value.trim(), quantity: Number(q.value), unit: u.value };
          if (!(i.quantity > 0)) { const text = (r.line?.text || "").slice(0, 300); if (i.name || text) unpriced.push({ name: (i.name || text).slice(0, 120), text }); continue; }
          if (!i.name) throw new Error("Skriv vad varan heter på varje rad med en mängd, eller ta bort raden.");
          ingredients.push(i);
        }
        if (!ingredients.length) throw new Error("Minst en ingrediens behöver en mängd.");
        if (!name.value.trim()) throw new Error("Skriv vad receptet heter.");
        let count = Number(servings.value); if (!(count >= 1 && count <= 12)) { servings.focus(); throw new Error("Fyll i hur många portioner receptet ger, 1–12."); }
        // A guest plans at most guest().servings portions: a recipe written for more
        // is counted down, as the sheet says, instead of being refused (beta 2026-12-10).
        const limit = guest()?.servings;
        if (limit && count > limit) { for (const i of ingredients) i.quantity = Math.max(0.01, Math.round(i.quantity * limit / count * 100) / 100); count = limit; }
        const recipe = { name: name.value.trim(), servings: count, ingredients, instructions: instructions.length ? instructions : [`Gör som på ${source.site}.`], source, ...(unpriced.length ? { unpriced: unpriced.slice(0, 40) } : {}) };
        if (onPick) { onPick(recipe); dialog.close(); return; }
        const target = where.value; dialog.close();
        if (target === "new") await change("Lägger till receptet och räknar om inköpen", "add_recipe", { recipe });
        else await change("Byter recept och räknar om inköpen", "edit", { slot_id: target, recipe });
      } catch (error) { status.textContent = error.message; }
    }
    dialog.append(top, body); document.body.append(dialog);
    dialog.addEventListener("close", () => dialog.remove(), { once: true }); dialog.showModal();
    if (given) { url.value = given; void fetchDraft(); } else url.focus();
  }
  function recipeSearch() {
    const box = el("section", null, "panel recipe-search"), form = el("form", null, "search-row"), results = el("div", null, "search-results"), status = el("p", null, "hint", { role: "status" });
    const input = el("input", null, null, { type: "search", placeholder: "Sök recept, till exempel lasagne eller kyckling", "aria-label": "Sök recept", maxlength: "80" });
    form.append(input, button("Sök", null, "btn", { type: "submit" }));
    box.append(el("h2", "Sök recept"), el("p", "Lägg receptet i matplanen eller lägg dess ingredienser i inköpslistan.", "meta"), form,
      button("Lägg till recept från en länk", () => linkRecipe(), "btn quiet link-open"), status, results);
    const slots = () => [...(S.plan?.plan?.personal?.slots || [])].sort((a, b) => a.day - b.day);
    const result = dish => withSizes(dish, { note: () => null, draw: found });
    function found(row, sizes) {
      const card = el("article", null, "recipe search-hit");
      card.append(el("h3", row.name), el("p", [POPULAR_LABEL[row.popularity], plural(row.servings, "portion", "portioner"), plural(row.ingredients.length, "ingrediens", "ingredienser"), row.active_minutes ? `${row.active_minutes} min` : null].filter(Boolean).join(" · "), "meta"));
      if (sizes) card.append(sizes);
      const more = el("details", null, "recipe-more"), list = el("ul", null, "ingredients");
      for (const i of row.ingredients) list.append(el("li", `${number(i.quantity)} ${i.unit} ${i.name}`));
      more.append(el("summary", "Visa ingredienser"), list); card.append(more);
      const actions = el("div", null, "recipe-actions"), done = el("p", null, "hint", { role: "status" });
      if (S.plan?.plan?.personal) {
        const select = el("select", null, null, { "aria-label": "Var i planen" });
        if (row.meal_type === "dinner") select.append(el("option", "Som en ny middag", null, { value: "new" }));
        for (const slot of slots().filter(s => s.meal_type === row.meal_type)) select.append(el("option", `I stället för dag ${slot.day}: ${slot.recipe?.name || "tom måltid"}`, null, { value: slot.id }));
        if (select.options.length) actions.append(select, button("Lägg i matplanen", () => void recipeToPlan(row, select.value), "btn"));
      } else actions.append(el("span", "Skapa en matplan först för att lägga receptet i den.", "hint"));
      actions.append(button("Lägg i inköpslistan", () => void recipeToList(row, done).catch(error => { done.textContent = error.message; }), "btn quiet"));
      card.append(actions, done);
      return card;
    }
    form.addEventListener("submit", async event => {
      event.preventDefault(); const q = input.value.trim(); if (!q) return;
      status.textContent = "Söker…"; results.replaceChildren();
      try {
        const data = await api(`/api/recipe-search?q=${encodeURIComponent(q)}&servings=${planServings()}`);
        status.textContent = data.results.length ? `${plural(data.results.length, "recept", "recept")} hittades.` : "Inga recept hittades. Prova ett annat ord.";
        results.replaceChildren(...data.results.map(result));
      } catch (error) { status.textContent = error.message; }
    });
    return box;
  }
  function recipesView(options) {
    const box = el("div", null, "recipes"), slots = [...(S.plan?.plan?.personal?.slots || [])].sort((a, b) => a.day - b.day || Object.keys(MEALS).indexOf(a.meal_type) - Object.keys(MEALS).indexOf(b.meal_type));
    box.append(...likeNotes(), ...likeWeekLines());
    void loadRatings(slots.map(slot => slot.recipe?.design?.base_id));
    for (const slot of slots) box.append(recipeCard(slot, options));
    if (!slots.length) box.append(el("p", "Planen har inga recept. Den innehåller bara dina egna varor.", "hint"));
    return box;
  }

  const AISLES = [["produce", "Frukt och grönt"], ["bread", "Bröd"], ["protein", "Kött, fågel och fisk"], ["dairy", "Mejeri och ägg"], ["pantry", "Skafferi"], ["frozen", "Fryst"], ["other", "Övrigt"]];
  function aisle(row) {
    const family = row.food_family, text = `${row.ingredient} ${row.product_name}`.toLowerCase();
    if (/fryst|frozen/.test(`${row.product_form || ""} ${text}`)) return "frozen";
    if (row.product_role === "bread" || /bröd|tortilla|pita|baguette|bagel|bulle|limpa/.test(text)) return "bread";
    if (["vegetable", "fruit", "allium", "fungus", "herb"].includes(family)) return "produce";
    if (["meat", "poultry", "fish", "seafood"].includes(family)) return "protein";
    if (["dairy", "egg"].includes(family)) return "dairy";
    // Lemon and lime are bought as fruit, also when a recipe wants the juice; drinks and spices with the taste are not.
    if (row.package_unit !== "ml" && /(^|\s)(citron(er)?|lime(frukt(er)?)?)(\s|$)/i.test(row.product_name) && !/juice|saft|peppar|krydd|te\b|kaka|dryck|vatten/i.test(row.product_name)) return "produce";
    if (["grain", "legume", "condiment", "broth", "fat", "spice", "nut", "seed", "sugar"].includes(family)) return "pantry";
    if (/kyckling|fläsk|nötkött|färs|\blax|torsk|fisk|räk|bacon|korv|skinka|kött/.test(text)) return "protein";
    if (/mjölk|grädde|yoghurt|\bost|smör|ägg|\bfil\b|crème|kvarg|keso/.test(text)) return "dairy";
    if (/banan|äpple|päron|apelsin|citron|lime|tomat|gurka|sallad|lök|potatis|morot|morötter|paprika|vitkål|broccoli|svamp|champinjon|avokado|zucchini|purjo|spenat|persilja|dill|basilika|koriander|ingefära|chili/.test(text) && !/kross|passera|pulver|juice|puré|torkad|buljong|ketchup|konserv/.test(text)) return "produce";
    if (/pasta|spaghetti|ris\b|mjöl|gryn|bönor|linser|ärtor|olja|vinäger|socker|salt|peppar|krydd|buljong|kaffe|\bte\b|tomat|soja|senap|ketchup|honung|nötter|müsli|flingor|läsk|juice|cola/.test(text)) return "pantry";
    return "other";
  }
  const pickedKey = () => `smako.next.picked.${S.plan?.plan_id}.${S.plan?.revision}`;
  const picked = () => { try { return new Set(JSON.parse(localStorage.getItem(pickedKey())) || []); } catch (_) { return new Set(); } };
  // A shop without prices of its own can borrow a nearby shop's (owner decision 2026-12-30); the row says whose.
  const borrowed = row => row.source_provenance?.approximate_from || null;
  function basket() {
    const b = S.plan?.plan?.optimized_basket; if (!b) return null;
    const weighed = b.verification_status === "VERIFIED_WITH_ESTIMATES";
    return { ...b, weighed, estimated: weighed || b.stores.some(s => s.items.some(borrowed)) };
  }
  // How much of what you pay goes into the recipes (as under "Inköp och förbrukning").
  function usedView() {
    const c = S.plan?.plan?.personal?.checks, b = basket();
    const used = c?.new_purchase_used_cost ?? c?.used_ingredient_cost;
    if (!b || used == null || !planHasRecipes() || !(b.total > 0)) return null;
    const about = b.estimated || c.used_cost_basis?.quantity_status === "ESTIMATED", share = Math.max(0, Math.min(100, Math.round(100 * used / b.total)));
    const box = el("section", null, "used"), bar = el("div", null, "used-bar", { role: "img", "aria-label": `${share} procent av inköpet går till recepten` });
    const fill = el("span"); fill.style.width = `${share}%`; bar.append(fill);
    const own = (S.plan.request?.personal?.extras || []).length;
    box.append(el("p", `${about ? "Ca " : ""}${money(used)} av ${money(b.total)} går till recepten`, "used-sum"), bar,
      el("p", own ? "Resten är dina egna varor, pant och det som blir över. Det som blir över läggs i skafferiet när du har handlat, så recepten kan använda det nästa gång."
        : "Resten är pant och det som blir över. Det läggs i skafferiet när du har handlat, så recepten kan använda det nästa gång.", "hint"));
    return box;
  }
  // Owner request 2026-11-20: show which goods are on offer. The plan carries the applied
  // offer (mechanism, member or public, last day); the ordinary price is shown only when known.
  // An offer without an end that saves nothing ("Alltid bra pris!") is the ordinary price.
  const onOffer = row => Boolean(row.price_mechanism && row.price_mechanism !== "regular" && (row.applied_offer?.valid_to || row.regular_total_price > row.total_price));
  // The shops' own offer texts can be codes ("MixMatchPricePromotion"), the whole product
  // text or dates; only the terms a shopper needs are shown ("2 för 27 kr", "Max 2 st/hushåll").
  const OFFER_TERMS = /\d+\s*för\s*\d|\bmax\.?\s*\d|\d+\s*%|\bköp\s+\d|\bta\s+\d|\bper\s+hushåll/i;
  const offerTerms = text => String(text || "").split(/[;\n]|\.\s+(?=[A-ZÅÄÖ])/).map(part => part.trim().replace(/\.$/, ""))
    .filter(part => part && part.length <= 40 && OFFER_TERMS.test(part) && !/\d{4}-\d{2}-\d{2}|\d\.\d+\s*kr/.test(part)).join(", ") || null;
  const offerSaving = row => onOffer(row) && row.regular_total_price > row.total_price ? row.regular_total_price - row.total_price : 0;
  function offerNote(row) {
    if (!onOffer(row)) return row.membership_required ? "medlemspris" : null;
    const end = row.applied_offer?.valid_to, day = end ? new Date(`${end}T12:00:00`) : null;
    const until = day && !Number.isNaN(day.getTime()) ? `t.o.m. ${day.getDate()}/${day.getMonth() + 1}` : null;
    const saving = offerSaving(row);
    return [row.membership_required ? "Medlemspris" : "Kampanj", offerTerms(row.offer_description), until, saving ? `ord. ${money(row.regular_total_price)}` : null].filter(Boolean).join(", ");
  }
  // One look for "only campaign prices" wherever a shop is named: the pin on the map has the same sign.
  const onlyOffers = (text = "Bara kampanjpriser") => { const tag = el("span", null, "only-tag"); tag.append(el("b", "%", null, { "aria-hidden": "true" }), text); return tag; };
  const totalText = () => { const b = basket(); return b ? `${b.estimated ? "ca " : ""}${money(b.total)}` : ""; };
  function storesView({ open = true } = {}) {
    const box = el("div", null, "stores"), b = basket(), done = picked();
    if (!b) return box;
    const names = new Map((S.location?.contexts || []).map(c => [c.context_id, c]));
    const count = b.stores.reduce((n, s) => n + s.items.length, 0), progress = el("p", null, "picked", { role: "status" });
    const update = () => { progress.textContent = `${done.size} av ${plural(count, "vara", "varor")} plockade`; try { localStorage.setItem(pickedKey(), JSON.stringify([...done])); } catch (_) { /* kept for this visit */ } };
    const missing = S.plan?.plan?.personal?.checks?.missing_extras || [];
    if (missing.length) box.append(el("p", `Hittade ingen vara för ${missing.map(m => m.name).join(", ")}. Resten av listan är räknad. Prova ett annat ord för ${missing.length > 1 ? "dem" : "den"}.${missing.filter(m => m.sold_as).map(m => ` Dina butiker har bara ${m.sold_as}, skriv det om du vill ha det.`).join("")}`, "notice", { role: "status" }));
    // Owner decision 2026-12-06: what a recipe from a link names but Smako cannot buy.
    const unpriced = S.plan?.plan?.personal?.checks?.unpriced_ingredients || [];
    if (unpriced.length) box.append(el("p", `Okänt pris – köp själv: ${unpriced.map(u => u.quantity ? `${u.name} ${u.quantity} ${u.unit}` : (u.text || u.name)).join(", ")}. Totalen räknas utan ${unpriced.length > 1 ? "dem" : "den"}.`, "notice", { role: "status" }));
    box.append(progress);
    const offers = b.stores.flatMap(s => s.items).filter(onOffer), saved = offers.reduce((n, row) => n + offerSaving(row), 0);
    if (offers.length) box.append(el("p", `${plural(offers.length, "vara", "varor")} på kampanj${saved >= 1 ? `, du sparar minst ${money(saved)}` : ""}. De är märkta Kampanj eller Medlemspris i listan.`, "offer-summary"));
    // One shop can be priced by two contexts (catalogue and its own campaigns).
    const shops = [];
    const trimmed = row => row.quantity_confidence === "estimated" && row.package_unit === "g" && row.usable_unit === "g" && row.usable_quantity < row.package_quantity && row.purchased_usable_quantity;
    // Crème fraiche sold in ml, counted as grams (owner decision 2026-12-13).
    const approximate = row => row.quantity_confidence === "estimated" && row.package_unit === "ml" && row.usable_unit === "g" && row.purchased_usable_quantity;
    // Limes and lemons bought for their juice (owner decision 2026-12-13).
    const inMillilitres = row => row.quantity_confidence === "estimated" && row.package_unit === "g" && row.usable_unit === "ml" && row.purchased_usable_quantity;
    const squeezed = row => inMillilitres(row) && /citron|lime/i.test(row.product_name);
    for (const store of b.stores) {
      const same = shops.find(shop => shop.store_name === store.store_name);
      if (same) { same.items = [...same.items, ...store.items]; same.subtotal = Number(same.subtotal) + Number(store.subtotal); }
      else shops.push({ ...store, items: [...store.items] });
    }
    for (const store of shops) {
      const section = el("details", null, "store"), context = names.get(store.store_id), head = el("summary");
      section.open = open;
      const title = el("span", null, "store-title"); title.append(el("span", store.store_name, "store-name"), el("span", [context?.address, plural(store.items.length, "vara", "varor")].filter(Boolean).join(" · "), "store-note")); if (mode.perMeal && context?.offers_only) title.append(onlyOffers());
      head.append(title, el("span", `${store.items.some(borrowed) ? "ca " : ""}${money(store.subtotal)}`, "store-sum")); section.append(head);
      const groups = new Map(AISLES.map(([key]) => [key, []]));
      for (const row of store.items) groups.get(aisle(row)).push(row);
      for (const [key, label] of AISLES) {
        const rows = groups.get(key).sort((x, y) => x.product_name.localeCompare(y.product_name, "sv")); if (!rows.length) continue;
        section.append(el("p", label, "aisle"));
        for (const row of rows) {
          const id = `${store.store_id}|${row.product_id}`, line = el("label", null, "line"), check = el("input", null, null, { type: "checkbox" });
          check.checked = done.has(id); line.classList.toggle("is-picked", check.checked);
          check.addEventListener("change", () => { if (check.checked) done.add(id); else done.delete(id); line.classList.toggle("is-picked", check.checked); update(); });
          const text = el("span", null, "line-text"), wanted = String(row.ingredient || "").replace(/ \[\d+\]$/, "");
          const weighed = row.variable_weight || ["sold_by_weight", "variable_weight_package"].includes(row.sale_model);
          text.append(el("span", row.product_name, "line-name"), el("span", [weighed ? `ca ${amount(row.purchased_quantity ?? row.packages_needed * row.package_quantity, row.purchased_unit || row.package_unit)}` : `${row.packages_needed} st × ${amount(row.package_quantity, row.package_unit)}`,
            wanted && wanted.toLowerCase() !== row.product_name.toLowerCase() ? `till ${wanted}` : null, onOffer(row) ? null : row.offer_description || offerNote(row),
            row.drained_weight_from_package ? "vikten är med spad" : null, trimmed(row) ? `ungefär ${amount(Math.round(row.purchased_usable_quantity), "g")} när du har rensat` : null,
            approximate(row) ? `räknat som ungefär ${amount(Math.round(row.purchased_usable_quantity), "g")}` : null,
            squeezed(row) ? `pressa saften, ungefär ${amount(Math.round(row.purchased_usable_quantity), "ml")}` : null,
            // Filmjölk sold by weight (owner request 2027-01-01).
            inMillilitres(row) && !squeezed(row) ? `räknat som ungefär ${amount(Math.round(row.purchased_usable_quantity), "ml")}` : null].filter(Boolean).join(" · "), "line-note"));
          if (onOffer(row)) { line.classList.add("is-offer"); text.append(el("span", offerNote(row), "line-offer")); }
          line.append(check, text, el("span", `${borrowed(row) ? "ca " : ""}${money(row.total_price)}`, "line-price")); section.append(line);
        }
      }
      box.append(section);
    }
    for (const store of b.stores) {
      const from = store.items.map(borrowed).find(Boolean);
      if (from) box.append(el("p", `Vi har inte hyllpriserna i ${store.store_name}. Priser med ”ca” kommer från ${from} och kan skilja sig lite.`, "hint"));
    }
    if (b.weighed) box.append(el("p", "Varor som säljs per vikt har ett uppskattat pris. Det du betalar beror på vad de väger.", "hint"));
    if (b.stores.some(s => s.items.some(i => i.drained_weight_from_package))) box.append(el("p", "Där det står ”vikten är med spad” anger förpackningen ingen vikt utan spad. Smako räknar då med hela vikten, så när du häller av spadet kan det bli mindre än receptet behöver.", "hint"));
    box.append(el("p", "Priserna är de vi senast hämtade från butikerna. Hyllpriset kan ha ändrats.", "hint"));
    update();
    return box;
  }
  // The drawn bag from the ordinary interface: drawn on start, groceries drop in while Smako works,
  // and a check when the plan is ready. It is built once, so the animation is not restarted every second.
  const BAG = `<svg viewBox="0 0 120 96" aria-hidden="true" focusable="false" xmlns="http://www.w3.org/2000/svg">
    <g class="pp-item pp-item-1"><path d="M54 4l6 20 6-20z" fill="#f2a65a" stroke="#c46b2a" stroke-width="2" stroke-linejoin="round"/><path d="M57 4c0-5 3-6 3-6s3 1 3 6" fill="none" stroke="#4f7a45" stroke-width="2" stroke-linecap="round"/></g>
    <g class="pp-item pp-item-2"><circle cx="60" cy="14" r="8" fill="#e35d4a" stroke="#a83a2b" stroke-width="2"/><path d="M60 6c0-3 2-5 4-5" fill="none" stroke="#4f7a45" stroke-width="2" stroke-linecap="round"/></g>
    <g class="pp-item pp-item-3"><path d="M50 18c4-12 16-14 20-12-2 10-12 16-20 12z" fill="#9cc086" stroke="#4f7a45" stroke-width="2" stroke-linejoin="round"/><path d="M52 17c5-4 10-7 15-9" fill="none" stroke="#4f7a45" stroke-width="2" stroke-linecap="round"/></g>
    <g class="pp-bag">
      <path class="pp-draw pp-handle" pathLength="1" d="M47 42c0-17 26-17 26 0" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>
      <path class="pp-draw pp-bag-front" pathLength="1" d="M30 40h60l-6 48H36z" fill="var(--card)" stroke="currentColor" stroke-width="3" stroke-linejoin="round"/>
      <path class="pp-smile" d="M51 62c5 5 13 5 18 0" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>
      <circle class="pp-eye" cx="50" cy="54" r="2.4" fill="currentColor"/><circle class="pp-eye" cx="70" cy="54" r="2.4" fill="currentColor"/>
    </g>
    <path class="pp-check" pathLength="1" d="M47 64l9 9 18-20" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
  </svg>`;
  const clock = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
  let busyBox = null, busyFor = null;
  function busyView() {
    if (!S.busy) { busyFor = null; if (busyBox) busyBox.hidden = true; return busyBox || el("div", null, "busy", { hidden: true }); }
    if (busyFor !== S.busy) {
      // A new calculation: build the view again so the drawing starts over.
      busyFor = S.busy;
      busyBox = el("div", null, "busy");
      const art = el("div", null, "busy-art"); art.innerHTML = BAG;
      const bar = el("div", null, "busy-bar", { role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100", "aria-label": "Hur långt Smako har kommit" });
      bar.append(el("span", null, "busy-fill"));
      busyBox.append(art, el("h2", null, "busy-title"), el("p", null, "busy-text", { role: "status", "aria-live": "polite" }), bar,
        el("p", null, "busy-percent"), el("p", null, "busy-clocks hint"));
      const b = S.busy; busyBox.append(button("Avbryt", () => cancelJob(b), "btn busy-cancel"));
    }
    const b = S.busy, value = b.done ? 100 : percent(b), waited = (Date.now() - b.started) / 1000;
    busyBox.hidden = false; busyBox.dataset.state = b.done ? "done" : "running";
    busyBox.querySelector(".busy-title").textContent = b.done ? "Klart!" : b.title;
    const text = busyBox.querySelector(".busy-text"); if (text.textContent !== b.text) text.textContent = b.text;
    const bar = busyBox.querySelector(".busy-bar"); bar.setAttribute("aria-valuenow", String(value));
    busyBox.querySelector(".busy-fill").style.width = `${value}%`;
    busyBox.querySelector(".busy-percent").textContent = `${value} %`;
    busyBox.querySelector(".busy-clocks").textContent = `${clock(waited)} sedan du tryckte`;
    const stop = busyBox.querySelector(".busy-cancel"); stop.hidden = Boolean(b.done); stop.disabled = Boolean(b.cancelling);
    return busyBox;
  }
  // Puts the busy view in its place without moving it, so the drawing keeps going.
  function showBusy(container) { const view = busyView(); if (container.firstChild !== view) container.replaceChildren(view); }
  function errorView() { if (!S.error && S.notice) return el("p", S.notice, "notice", { role: "status" });
    const box = el("div", null, "error", { role: "alert" }); if (!S.error) { box.hidden = true; return box; } box.append(el("p", S.error));
    if (S.planLost) {
      const ways = el("div", null, "links");
      if (S.state?.account?.status !== "SIGNED_IN") ways.append(button("Logga in", () => { location.hash = "#konto"; }, "btn small primary"));
      ways.append(button("Börja om", () => void startOver(), "btn small"));
      ways.append(button("Stäng", () => { S.error = ""; S.planLost = false; emit(); }, "btn small quiet")); box.append(ways); return box;
    }
    box.append(button("Stäng", () => { S.error = ""; emit(); }, "btn small")); return box; }

  async function start() {
    try { await loadState(); } catch (error) { fail(error); }
    if (S.plan?.request?.personal?.extras && !S.items.length && !S.state?.shopping_initialized) S.items = structuredClone(S.plan.request.personal.extras);
    const chosen = mode.perMeal && saved.shopCode;
    if (chosen || saved.postcode) { try { await lookup(chosen || saved.postcode, { shops: Boolean(chosen) }); } catch (_) { /* asked for again where it is needed */ } }
    if (S.state?.plan_known === false) settleLostPlan();
    emit(); starting = false;
  }
  setInterval(() => { if (S.busy) emit(); }, 1000);

  // Another tab with Smako open: a plan removed or made there is removed or made here too.
  window.addEventListener("storage", event => {
    if (event.key !== KEY || S.busy) return;
    let other; try { other = JSON.parse(event.newValue) || {}; } catch (_) { return; }
    const id = p => p ? `${p.plan_id}.${p.revision}` : ""; if (id(other.plan) === id(saved.plan)) return;
    S.plan = saved.plan = other.plan || null; for (const key of ["planBy", "mapPicks", "week", "weekPlan", "weekDone", "wish", "shopAnswer", "listPicked"]) { if (key in other) saved[key] = other[key]; else delete saved[key]; }
    window.dispatchEvent(new HashChangeEvent("hashchange")); emit();
  });

  window.SmakoNext = { el, button, money, number, amount, S, saved, persist, on, emit, start, keepTyped, lookup, placeText, postcodeBox, storePicker, itemsEditor, settings, moreChoices, settingsSummary, recipesView, recipeSearch, linkRecipe, storesView, areaCode, usedView, atHomeView, busyView, showBusy, errorView,
    mapChoices, mapShopping, staplesAtHome, foodText, foodView, foodNote, planServings, createFromPicks, addPicks, suggestionChoices, suggestionWeek, suggestMeals, emptyMeals, fillMeals, anotherMeal,
    wholeShops, readPlace, calculateList, updateListInPlan, forgetPlan, startOver, isLostPlan, fail, planHasRecipes, itemsChanged, basket, totalText, guest, set,
    // Used by c.js (the map and the plan together).
    chooseStores, onOffer, offerNote, onlyOffers, withSizes, sizeName, sizedName,
    // Used by d.js (one slot per meal).
    mode, saveFood, createWeek, pickedRecipe, releasePlan, AISLES, aisle, slotChoices, slotProteins, mealServings, nutritionView, nutritionSummary, staplesChoice, choice, recipeCard, recipeDetails, loadRatings, ratings, meal, limit, myFood,
    MEAL_TYPES, DIETS, COOK, INGREDIENTS, CUISINES, ORGANIC, POPULARITY, STORES, pickedLabel, listed,
    // Used by mine.js (account, pantry, registering what was bought).
    api, change, keep, loadState, refreshState, mergeItems, suggestions, optionAmount, uuid, capital, stepOf, isNonfood: text => NONFOOD.test(text) };
})();
