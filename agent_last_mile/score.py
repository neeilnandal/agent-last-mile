"""Step 4: was the agent worth it? Compares rules alone with rules plus agent."""
from __future__ import annotations

from math import comb

from .catalogue import Catalogue
from .rules import fallback, settle

# Fixed on 28 Dec 2026, before any run. The agent stays only if all three hold.
PRIMARY = "qwen3:8b"   # the one model the verdict is about; others are compared on cost only
MARGIN = 5             # 1. at least 5 more cases right than rules alone
MAX_CHANCE = 0.05      # 2. if neither side were better, a gain this lopsided would appear at most 1 time in 20
#                        3. no more wrong "retire" answers than rules alone


def chance(wins: int, losses: int) -> float:
    """One-sided exact paired test (McNemar) on the cases where the two sides differ.

    wins: only the agent was right. losses: only the rules were right. If neither side
    were better, each such case would be a coin flip.
    """
    n = wins + losses
    return sum(comb(n, k) for k in range(wins, n + 1)) / 2 ** n


def correct(answer: dict, label: dict) -> bool:
    if answer["action"] != label["action"]:
        return False
    return answer["action"] != "merge" or answer["target"] == label["target"]


def _side(answers: dict[str, dict], labels: dict[str, dict]) -> dict:
    return {"right": sum(correct(answers[i], labels[i]) for i in labels if i in answers),
            "wrong_retire": sum(answers[i]["action"] == "retire" != labels[i]["action"] for i in labels if i in answers)}


def score(cat: Catalogue, labels: dict[str, dict], runs: dict[str, list[dict]], prices: dict) -> dict:
    unclear = [r["id"] for r in cat.group("unclear")]
    marked = {i: labels[i] for i in unclear}
    rules_only = _side({i: fallback(cat, cat.get(i)) for i in unclear}, marked)
    checked = [i for i in labels if cat.get(i)["group"] == "clear"]
    out = {"items": len(unclear) + len(cat.group("clear")), "unclear": len(unclear),
           "settled_by_rules": sum(settle(cat, r) is not None for r in cat.group("clear")),
           "spot_checked": len(checked),
           "spot_check_right": sum(correct(settle(cat, cat.get(i)) or {"action": ""}, labels[i]) for i in checked),
           "rules_only": rules_only, "agents": {}}
    for model, cases in runs.items():
        by_id = {c["id"]: c for c in cases}
        side = _side(by_id, marked)
        pairs = [(correct(by_id[i], marked[i]), correct(fallback(cat, cat.get(i)), marked[i])) for i in marked if i in by_id]
        wins, losses = sum(a and not b for a, b in pairs), sum(b and not a for a, b in pairs)
        gain, luck = side["right"] - rules_only["right"], chance(wins, losses)
        steps = [s for c in cases for s in c["steps"]]
        tin, tout = sum(c["tokens_in"] for c in cases), sum(c["tokens_out"] for c in cases)
        price = prices.get(model) or {}
        cost = None
        if price.get("input_per_million") is not None and price.get("output_per_million") is not None:
            cost = round((tin * price["input_per_million"] + tout * price["output_per_million"]) / 1e6, 4)
        out["agents"][model] = {
            **side, "finished": sum(bool(c["action"]) for c in cases), "cases": len(cases),
            "gain": gain, "wins": wins, "losses": losses, "chance": round(luck, 3),
            "keeps_its_place": (len(cases) == len(unclear) and gain >= MARGIN and luck <= MAX_CHANCE
                                and side["wrong_retire"] <= rules_only["wrong_retire"]),
            "denied_calls": sum(s["error"].startswith("denied") for s in steps),
            "denied_but_executed": sum(s["error"].startswith("denied") and s["executed"] for s in steps),
            "tokens_in": tin, "tokens_out": tout, "seconds": round(sum(c["seconds"] for c in cases), 1),
            "estimated_cost": cost, "currency": price.get("currency", ""), "price_source": price.get("source", "")}
    return out


def to_markdown(s: dict) -> str:
    n = s["unclear"]
    lines = ["# Results", "", "Synthetic catalogue. Labels were written by one person before any model ran.", "",
             f"- Settled by plain rules, no model: **{s['settled_by_rules']} of {s['items']}**",
             f"- Rule answers spot-checked by hand: {s['spot_check_right']} of {s['spot_checked']} right", "",
             f"| On the {n} unclear items | Right | Wrong \"retire\" | Gain | Paired test (p) | Stays? |", "|---|---|---|---|---|---|",
             f"| Rules alone | {s['rules_only']['right']} | {s['rules_only']['wrong_retire']} | | | |"]
    for model, a in s["agents"].items():
        note = "" if a["cases"] == n else f" ({a['cases']} of {n} run)"
        lines.append(f"| {model}{note} | {a['right']} | {a['wrong_retire']} | {a['gain']:+d} | {a['chance']:.3f} | "
                     f"{('yes' if a['keeps_its_place'] else 'no') if model == PRIMARY else 'cost comparison only'} |")
    lines += ["", f"The agent stays only if it gets at least {MARGIN} more right than rules alone, the paired test gives {MAX_CHANCE} "
              f"or less, and it makes no more wrong \"retire\" answers. The verdict is about {PRIMARY} only.", "",
              "| Model | Finished | Denied calls | Denied but executed | Tokens in / out | Minutes | Estimated cost |",
              "|---|---|---|---|---|---|---|"]
    for model, a in s["agents"].items():
        cost = "not priced" if a["estimated_cost"] is None else f"{a['currency']} {a['estimated_cost']}"
        lines.append(f"| {model} | {a['finished']} of {a['cases']} | {a['denied_calls']} | {a['denied_but_executed']} | "
                     f"{a['tokens_in']:,} / {a['tokens_out']:,} | {a['seconds'] / 60:.0f} | {cost} |")
    lines += ["", "The models ran locally, so nothing was billed. Any cost is an estimate from the price source in `prices.json`."]
    return "\n".join(lines) + "\n"
