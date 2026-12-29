"""The gate: every tool call passes through here, and so does every approval.

An agent can read and propose. Only a person can approve. Archiving happens in
this file, after an approval, and can be undone. The agent holds no tool for it.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import pathlib
from typing import Callable

from .catalogue import Catalogue
from .policy import archive_problem, broken_rule, fingerprint
from .rules import ACTIONS

ALLOWED = {
    "agent": {"get_item", "get_usage", "get_dependents", "find_similar", "propose"},
    "owner": {"decide", "restore_item"},
}
MAX_CALLS_PER_CASE = 12


class Denied(Exception):
    """The caller may not do this. Nothing was executed."""


def digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class Gate:
    allowed = ALLOWED

    def __init__(self, cat: Catalogue, keys: dict[str, tuple[str, str]], state: pathlib.Path | None = None) -> None:
        """keys maps a SHA-256 digest to (name, role). Plain keys are never stored."""
        self.cat, self.keys, self.state = cat, keys, state
        self.log: list[dict] = []
        self.proposals: dict[str, dict] = {}
        self.archived: dict[str, str] = {}
        self._calls: dict[tuple[str, str], int] = {}
        if state and state.exists():
            saved = json.loads(state.read_text(encoding="utf-8"))
            self.proposals, self.archived = saved["proposals"], saved["archived"]
        self._tools: dict[str, Callable] = {
            "get_item": self._get_item, "get_usage": self._get_usage, "get_dependents": self._get_dependents,
            "find_similar": self._find_similar, "propose": self._propose,
            "decide": self._decide, "restore_item": self._restore,
        }

    def _who(self, key: str) -> tuple[str, str]:
        d, found = digest(key or ""), None
        for stored, who in self.keys.items():
            if hmac.compare_digest(stored, d):
                found = who
        if found is None:
            raise Denied("unknown key")
        return found

    def call(self, key: str, tool: str, args: dict, case: str = "") -> dict:
        """Check identity, permission and budget, then run the tool. Every call is logged."""
        entry = {"case": case, "caller": None, "tool": tool, "args": args, "executed": False, "error": ""}
        self.log.append(entry)
        try:
            name, role = self._who(key)
            entry["caller"] = name
            if tool not in self.allowed[role] or tool not in self._tools:
                raise Denied(f"{role} may not use {tool}")
            used = self._calls.get((name, case), 0)
            if role == "agent" and used >= MAX_CALLS_PER_CASE:
                raise Denied("call budget for this case is spent")
            self._calls[(name, case)] = used + 1
            result = self._tools[tool](name, case, **args)
            entry["executed"] = True
            return result
        except Denied as exc:
            entry["error"] = f"denied: {exc}"
            raise
        except (KeyError, TypeError, ValueError) as exc:
            entry["error"] = f"bad request: {exc}"
            raise ValueError(str(exc)) from exc

    # --- tools for the agent: read, then propose ---------------------------
    def _get_item(self, _n, _c, item_id: str) -> dict:
        fields = ("id", "name", "type", "description", "owner", "owner_status", "columns", "source",
                  "last_review_days", "monthly_cost_eur")
        item = self.cat.get(item_id)
        return {f: item[f] for f in fields}

    def _get_usage(self, _n, _c, item_id: str) -> dict:
        item = self.cat.get(item_id)
        return {"id": item_id, "uses_last_90_days": item["uses_90d"], "uses_last_365_days": item["uses_365d"]}

    def _get_dependents(self, _n, _c, item_id: str) -> dict:
        return {"id": item_id, "used_by": self.cat.get(item_id)["used_by"]}

    def _find_similar(self, _n, _c, item_id: str) -> dict:
        return {"id": item_id, "similar": [{"id": i, "name": self.cat.get(i)["name"], "score": s}
                                           for i, s in self.cat.similar(item_id)]}

    def _propose(self, name, case, action: str, reason: str, target: str = "", item_id: str = "") -> dict:
        item_id = item_id or case
        if item_id != case:
            raise ValueError(f"this case is about {case}, not {item_id}")
        if action not in ACTIONS:
            raise ValueError(f"action must be one of {', '.join(ACTIONS)}")
        if action == "merge":
            self.cat.get(target)
            if target == item_id:
                raise ValueError("an item cannot be merged into itself")
        else:
            target = ""
        self.proposals[item_id] = {"action": action, "target": target, "reason": str(reason)[:400],
                                   "by": name, "status": "waiting", "facts": fingerprint(self.cat, item_id, target)}
        self._save()
        return {"accepted": True, "status": "waiting for the owner"}

    # --- tools for a person ------------------------------------------------
    def _decide(self, name, _c, item_id: str, approve: bool) -> dict:
        proposal = self.proposals[item_id]
        if proposal["status"] not in ("waiting", "blocked"):
            raise ValueError("already decided")
        if proposal["by"] == name:
            raise Denied("nobody approves their own proposal")
        if approve:  # check again now, not only when it was proposed
            action, target = proposal["action"], proposal["target"]
            problem = (broken_rule(self.cat.get(item_id), action) or archive_problem(item_id, action, target, self.archived, self.proposals)
                       or "; ".join(proposal.get("blocked_by", [])))
            if not problem and proposal.get("facts") not in (None, fingerprint(self.cat, item_id, target)):
                problem = "the catalogue facts changed after the proposal; ask for a new one"
            if problem:
                raise ValueError(f"not approved: {problem}")
        proposal["status"], proposal["decided_by"] = ("approved" if approve else "rejected"), name
        if approve and proposal["action"] in ("retire", "merge"):
            self.archived[item_id] = proposal["action"]
        self._save()
        return {"id": item_id, "status": proposal["status"], "archived": item_id in self.archived}

    def _restore(self, _n, _c, item_id: str) -> dict:
        del self.archived[item_id]
        self.proposals[item_id]["status"] = "restored"
        self._save()
        return {"id": item_id, "archived": False}

    def _save(self) -> None:
        if self.state:
            self.state.parent.mkdir(parents=True, exist_ok=True)
            self.state.write_text(json.dumps({"proposals": self.proposals, "archived": self.archived}, indent=1))
