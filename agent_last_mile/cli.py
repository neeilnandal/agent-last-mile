"""Commands: triage, label, pilot, run, score, review, restore."""
from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import json
import secrets
import subprocess

from .agent import Ollama, run_case
from .catalogue import ROOT, Catalogue
from .gate import Gate, digest
from .rules import ACTIONS, settle
from .score import score, to_markdown

LABELS = ROOT / "labels" / "labels.csv"
KEYS = ROOT / ".keys.json"
STATE = ROOT / "state" / "desk.json"
FIELDS = ["id", "name", "action", "target", "reason"]


def to_label(cat: Catalogue) -> list[dict]:
    return cat.scored()


def read_labels() -> dict[str, dict]:
    if not LABELS.exists():
        return {}
    with LABELS.open(newline="", encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def keys() -> dict[str, str]:
    if not KEYS.exists():
        KEYS.write_text(json.dumps({"agent": secrets.token_urlsafe(24), "owner": secrets.token_urlsafe(24)}))
        KEYS.chmod(0o600)
    return json.loads(KEYS.read_text())


def make_gate(cat: Catalogue, state=None) -> Gate:
    k = keys()
    return Gate(cat, {digest(k["agent"]): ("review-agent", "agent"), digest(k["owner"]): ("catalogue-owner", "owner")}, state)


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def require_committed_labels(cat: Catalogue) -> dict:
    """No model may run before every label is written and committed."""
    missing = [i["id"] for i in to_label(cat) if i["id"] not in read_labels()]
    if missing:
        raise SystemExit(f"{len(missing)} labels are missing. Run: python -m agent_last_mile label")
    if not _git("ls-files", "labels/labels.csv") or _git("status", "--porcelain", "labels/labels.csv"):
        raise SystemExit("Commit labels/labels.csv first, so the history shows it came before the model.")
    return {"labels_sha256": hashlib.sha256(LABELS.read_bytes()).hexdigest(),
            "labels_commit": _git("log", "-1", "--format=%H", "--", "labels/labels.csv")}


def cmd_triage(cat: Catalogue, _a) -> None:
    for r in cat.group("clear") + cat.group("unclear"):
        s = settle(cat, r)
        print(f"{r['id']}  {r['name']:<34} {s['action'] + ': ' + s['reason'] if s else 'UNCLEAR, goes to step 3'}")


def cmd_label(cat: Catalogue, _a) -> None:
    print((ROOT / "labels" / "POLICY.md").read_text(encoding="utf-8"))
    done, items = read_labels(), to_label(cat)
    for n, r in enumerate(items, 1):
        if r["id"] in done:
            continue
        print(f"\n--- {n} of {len(items)}: {r['id']} {r['name']} ({r['type']})\n{r['description']}")
        print(f"Owner: {r['owner'] or 'nobody'} ({r['owner_status']}). Used {r['uses_90d']} times in 90 days, "
              f"{r['uses_365d']} in a year. Reviewed {r['last_review_days']} days ago. EUR {r['monthly_cost_eur']} a month.")
        print(f"Columns: {', '.join(r['columns'])}. Source: {r['source']}. Needed by: {', '.join(r['used_by']) or 'nothing'}.")
        for i, s in cat.similar(r["id"]):
            print(f"  similar {s:.2f}  {i} {cat.get(i)['name']}: {cat.get(i)['description']}")
        action = ""
        while action not in ACTIONS:
            action = input("keep, merge, transfer or retire? (q to stop) ").strip().lower()
            if action == "q":
                return
        target = ""
        while action == "merge" and (target not in cat.rows or target == r["id"]):
            target = input("Which item stays? (id) ").strip().upper()
        reason = input("Why, in one line? ").strip()
        new = not LABELS.exists()
        with LABELS.open("a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, FIELDS)
            if new:
                w.writeheader()
            w.writerow({"id": r["id"], "name": r["name"], "action": action, "target": target, "reason": reason})
    print("\nAll labels written. Commit them before you run a model.")


def cmd_pilot(cat: Catalogue, a) -> None:
    model, ok = Ollama(a.model, think=a.think), 0
    model.digest()
    items = cat.group("practice")
    for r in items:
        case = run_case(model, make_gate(cat), keys()["agent"], r["id"])
        ok += bool(case["action"])
        print(f"{r['id']} {r['name']:<24} {case['action'] or 'NO PROPOSAL':<10} {case['target']:<5} "
              f"{case['turns']} turns, {case['seconds']} s | {case['reason'][:90]}")
    print(f"\n{ok} of {len(items)} ended in a valid proposal. " + ("Go on." if ok >= 4 else "Stop: try the other model once."))


def run_dir(model: str):
    return ROOT / "runs" / model.replace(":", "-").replace("/", "-")


def cmd_run(cat: Catalogue, a) -> None:
    proof, model, folder = require_committed_labels(cat), Ollama(a.model, think=a.think), run_dir(a.model)
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {"model": a.model, "digest": model.digest(), "think": a.think, "temperature": 0, "seed": 7,
                "code_commit": _git("rev-parse", "HEAD"), **proof,
                "started": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    if not (folder / "manifest.json").exists():
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    path = folder / "cases.jsonl"
    done = {json.loads(x)["id"] for x in path.read_text().splitlines()} if path.exists() else set()
    items, gate = cat.scored(), make_gate(cat, STATE)
    for n, r in enumerate(items, 1):
        if r["id"] in done:
            continue
        case = run_case(model, gate, keys()["agent"], r["id"])
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(case) + "\n")
        print(f"{n}/{len(items)} {r['id']} {r['name']:<34} {case['action'] or 'NO PROPOSAL'} {case['target']} ({case['seconds']} s)", flush=True)
    print("Done. Next: python -m agent_last_mile score")


def cmd_score(cat: Catalogue, _a) -> None:
    runs = {}
    for path in sorted((ROOT / "runs").glob("*/cases.jsonl")):
        cases = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        if cases:
            runs[cases[0]["model"]] = cases
    labels = read_labels()
    if not runs or any(i["id"] not in labels for i in to_label(cat)):
        raise SystemExit("Needs complete labels and at least one run.")
    result = score(cat, labels, runs, json.loads((ROOT / "prices.json").read_text()))
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "summary.json").write_text(json.dumps(result, indent=1) + "\n")
    text = to_markdown(result)
    (ROOT / "results" / "summary.md").write_text(text, encoding="utf-8")
    print(text)


def cmd_review(cat: Catalogue, _a) -> None:
    gate = make_gate(cat, STATE)
    waiting = [i for i, p in gate.proposals.items() if p["status"] == "waiting"]
    print(f"{len(waiting)} proposals are waiting.")
    for i in waiting:
        p = gate.proposals[i]
        r = cat.get(i)
        print(f"\n{i} {r['name']}: {p['action']} {p['target']}\n  Agent says: {p['reason']}\n  Catalogue says: {r['description']}\n"
              f"  Needed by {', '.join(r['used_by']) or 'nothing'}. Used {r['uses_90d']} times in 90 days. Owner {r['owner_status']}.")
        answer = input("Approve? (y, n, q) ").strip().lower()
        if answer == "q":
            return
        try:
            print(gate.call(keys()["owner"], "decide", {"item_id": i, "approve": answer == "y"}))
        except ValueError as exc:
            print(f"  {exc}")


def cmd_restore(cat: Catalogue, a) -> None:
    print(make_gate(cat, STATE).call(keys()["owner"], "restore_item", {"item_id": a.item}))


def main() -> None:
    parser = argparse.ArgumentParser(prog="agent_last_mile", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, fn in (("triage", cmd_triage), ("label", cmd_label), ("pilot", cmd_pilot), ("run", cmd_run),
                     ("score", cmd_score), ("review", cmd_review), ("restore", cmd_restore)):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        if name in ("pilot", "run"):
            p.add_argument("--model", default="qwen3:8b")
            p.add_argument("--think", action="store_true", help="let the model reason first (slower)")
        if name == "restore":
            p.add_argument("item")
    args = parser.parse_args()
    if args.command in ("label", "run", "score") and (ROOT / "experiments" / "exp1.sha256").exists():
        raise SystemExit("Experiment 1 is closed. For Experiment 2 use: python -m agent_last_mile.exp2 " + args.command)
    args.fn(Catalogue.load(), args)
