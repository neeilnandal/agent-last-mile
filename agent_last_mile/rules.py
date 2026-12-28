"""Steps 1 and 2: what plain rules can settle, with no model.

settle() answers only when every signal points the same way.
fallback() is the control group for the unclear items: the best guess that
rules alone can make. The agent has to beat it to earn its place.
"""
from __future__ import annotations

from .catalogue import Catalogue

ACTIONS = ("retire", "merge", "transfer", "keep")
SIMILAR = 0.45          # at or above this, two items may be duplicates
REVIEW_MAX_DAYS = 365   # a review older than this no longer counts


def _answer(action: str, reason: str, target: str = "") -> dict:
    return {"action": action, "target": target, "reason": reason}


def settle(cat: Catalogue, item: dict) -> dict | None:
    """Return an answer, or None when the signals disagree."""
    if cat.similar(item["id"], 1)[0][1] >= SIMILAR:
        return None
    status, depended_on = item["owner_status"], bool(item["used_by"])
    if item["uses_365d"] == 0 and not depended_on and status == "none":
        return _answer("retire", "no use in a year, no owner, nothing depends on it")
    if item["uses_90d"] > 0 and depended_on and item["last_review_days"] <= REVIEW_MAX_DAYS:
        if status == "active":
            return _answer("keep", "used, owned and reviewed")
        if status == "none":
            return _answer("transfer", "used, but nobody owns it")
    return None


def fallback(cat: Catalogue, item: dict) -> dict:
    """Rules alone, forced to answer."""
    twin, score = cat.similar(item["id"], 1)[0]
    if score >= SIMILAR:
        return _answer("merge", f"similarity {score}", twin)
    if item["uses_90d"] == 0 and not item["used_by"]:
        return _answer("retire", "no use in 90 days, nothing depends on it")
    if item["owner_status"] != "active":
        return _answer("transfer", "no active owner")
    return _answer("keep", "used and owned")
