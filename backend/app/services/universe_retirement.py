"""Drop process caches of a price universe as soon as it is replaced (2026-12-03).

Several process caches keep up to four entries keyed by object identity: the
product indexes, the inventory digest and the product facts. With two areas
and a few price reloads a day, two of those four entries were replaced
universes: each kept a whole product list (0.4-1.7 GB on the beta server)
alive until newer entries pushed it out, and the facts cache kept old facts
for up to six hours.

The universe manager calls ``retire`` with the universe it replaced; each
cache registers a function that drops only that universe's entries. A plan
still running on the old universe holds its own references, so it is not
affected; the caches are filled again for the new universe as before.
"""
from __future__ import annotations

import logging
from collections.abc import Callable

_HOOKS: list[Callable[[object], None]] = []


def on_retire(hook: Callable[[object], None]) -> Callable[[object], None]:
    """Register ``hook(prepared)``, called with each replaced universe."""
    _HOOKS.append(hook)
    return hook


def retire(prepared) -> None:
    for hook in tuple(_HOOKS):
        try:
            hook(prepared)
        except Exception:
            logging.getLogger(__name__).exception("universe_retire_hook_failed hook=%s",
                                                  getattr(hook, "__qualname__", hook))
