/* Read first on the start page. Alternativ D is Smako's interface (owner decision
   2026-12-26); /admin can choose B or C for this browser (stored as smako.ui). Any
   other stored value is from an interface that is gone and opens D. Bookmarks of the
   earlier pages (/personal, /klassisk) arrive here with their own #-names. */
(() => {
  "use strict";
  const EARLIER = { account: "konto", pantry: "skafferi", shopping: "handla", choices: "mat", plan: "mat" };
  const name = location.hash.slice(1).split(/[=&]/)[0], hash = EARLIER[name] ? `#${EARLIER[name]}` : location.hash;
  let stored = null;
  try { stored = localStorage.getItem("smako.ui"); } catch (_) { /* no storage: the default */ }
  if (location.pathname === "/" && ["b", "c"].includes(stored)) location.replace(`/ui/${stored}${hash}`);
  else if (hash !== location.hash) history.replaceState(null, "", hash);
})();
