"""Business rules that can be checked without a model or an opinion."""
from __future__ import annotations

import hashlib
import json


def broken_rule(item: dict, action: str) -> str:
    """Name the hard rule that an answer breaks, or return nothing."""
    if action == "retire" and item["used_by"]:
        return "never retire an item that another process depends on"
    if action == "transfer" and item["owner_status"] == "active":
        return "transfer is for an item whose owner has left or was never named"
    if action == "keep" and item["owner_status"] != "active":
        return "keep needs an active owner; transfer comes before keep"
    return ""


def archive_problem(item_id: str, action: str, target: str, archived: dict, proposals: dict) -> str:
    """Would archiving this item break something that was archived earlier?"""
    if action == "merge" and target in archived:
        return f"cannot merge {item_id} into {target}: that item is already archived"
    if action in ("retire", "merge") and any(
            how == "merge" and proposals[i]["target"] == item_id for i, how in archived.items()):
        return f"cannot archive {item_id}: another item was merged into it"
    return ""


def fingerprint(cat, item_id: str, target: str = "") -> str:
    """Changes when the catalogue facts behind a proposal change."""
    facts = [cat.get(i) for i in (item_id, target) if i]
    return hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()[:16]
