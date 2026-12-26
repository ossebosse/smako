"""What the app's background work shares: an ordinary request, and when to start.

The warm-ups of the plan search (nutrition_prewarm, plan_shape_prewarm) were
removed 2026-12-26: people choose their own dishes, and the suggestions, the
map and the purchases read what campaign_recipes and source_facts_prewarm
prepare.
"""
from __future__ import annotations

import asyncio

# A refresh that runs longer than this no longer holds the work back.
REFRESH_WAIT_SECONDS = 3 * 3600


def plain_request(prepared):
    """The everyday choice: dinners for two in every store of the area.

    Per-recipe qualification is kept without likes, dislikes or the number of
    dinners (PersonalPlanner._qualification_context), so this fills it for any
    plain dinner week in the whole area, as the owner's 2026-11-17 speed goal
    asks of Smako as a whole rather than of one city.
    """
    from app.models import PlanRequest

    stores = sorted(s.store_id for s in prepared.request_view().stores)
    return PlanRequest.model_validate({
        "postal_code": prepared.universe.key.postal_codes[0],
        "recipes": 3, "servings": 2, "max_stores": min(2, len(stores)), "allowed_store_ids": stores,
        "purchase_planning_mode": "estimated", "recipe_preferences": {"mode": "complete"},
        "personal": {"allow_nutrition_estimates": True, "use_pantry": True,
                     "staples_at_home": ["salt", "svartpeppar", "rapsolja"],
                     "meals": [{"meal_type": "dinner", "count": 3, "servings": 2, "diet": "mixed",
                                "recipe_choices": {"min_ingredients": 1, "max_ingredients": 40}}]},
    })


async def after_source_preparation(application, delay):
    """Wait while the shared product facts are prepared (source_facts_prewarm)
    and while a price refresh runs on this machine (refresh_activity,
    2026-12-05: memory ran out during the morning refresh), the latter for at
    most REFRESH_WAIT_SECONDS.
    """
    from app.services.refresh_activity import running_now

    loop = asyncio.get_running_loop()
    began = loop.time()
    while True:
        report = getattr(application.state, "source_facts_prewarm", None)
        preparing = isinstance(report, dict) and report.get("status") in {"scheduled", "running"}
        refreshing = loop.time() - began < REFRESH_WAIT_SECONDS and await asyncio.to_thread(running_now)
        if not preparing and not refreshing:
            return
        await asyncio.sleep(delay)
