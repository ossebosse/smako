"""What went wrong with a shop's campaigns, said the same morning (owner decision 2026-12-22).

"unread": they could not be read. "new_field": offers are held back until a new
field is reviewed. "few": far fewer usable campaigns than the last good reading.
"""

# A shop that suddenly has less than this share of its usual campaigns needs a look.
LARGE_DROP = 0.4
FEWEST_TO_COMPARE = 15


def note(row, counts, unreviewed, *, usual=None):
    """Sets problem, offer_counts, unreviewed_fields and usual_offers on the shop's schedule row."""
    usual, counts = usual or 0, counts or {"read": 0, "used": 0}
    row.pop("problem", None)
    row["offer_counts"], row["unreviewed_fields"] = counts, unreviewed or []
    if row.get("failed_attempts"):
        row.update(problem="unread", usual_offers=usual)
        return
    few = usual >= FEWEST_TO_COMPARE and counts["used"] < usual * LARGE_DROP
    if row["unreviewed_fields"]:
        row["problem"] = "new_field"
    elif few:
        row["problem"] = "few"
    # A drop that lasts becomes the usual number slowly, so it is said for some mornings.
    row["usual_offers"] = round((usual * 3 + counts["used"]) / 4) if few else counts["used"]
