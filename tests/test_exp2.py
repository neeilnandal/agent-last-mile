"""Experiment 2 and the business rules. No model and no open answers are used here."""
import copy
import hashlib
import json
import unittest

from agent_last_mile import exp2
from agent_last_mile.agent import run_case, system_prompt
from agent_last_mile.catalogue import ROOT, Catalogue
from agent_last_mile.gate import Denied, Gate, digest
from agent_last_mile.policy import broken_rule

KEYS = {digest("a"): ("agent-1", "agent"), digest("o"): ("owner-1", "owner")}


class Scripted:
    name = "scripted"

    def __init__(self, *calls):
        self.calls, self.seen = list(calls), []

    def chat(self, messages):
        self.seen.append(messages[0]["content"])
        name, args = self.calls.pop(0)
        return {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}}


def reads(i):
    return [(t, {"item_id": i}) for t in ("get_item", "get_usage", "get_dependents", "find_similar")]


def propose(cat, i, action, **changes):
    """A complete proposal with the true facts, unless a test changes one."""
    r = cat.get(i)
    args = {"action": action, "reason": "x", "uses_90_days": r["uses_90d"], "needed_by_count": len(r["used_by"]), "owner_status": r["owner_status"]}
    if action == "merge":
        args |= {"same_grain": True, "same_method": True, "would_be_lost": "nothing"}
    return ("propose", args | changes)


class Base(unittest.TestCase):
    def setUp(self):
        self.cat = Catalogue.load()
        self.gate = exp2.Exp2Gate(self.cat, KEYS)

    def run_agent(self, i, *calls):
        return run_case(Scripted(*calls), self.gate, "a", i, "policy")


class IsolationTest(Base):
    def test_no_item_is_used_twice(self):
        first, second = {r["id"] for r in self.cat.scored()}, {r["id"] for r in exp2.items(self.cat)}
        self.assertEqual((len(first), len(second), first & second), (15, 15, set()))

    def test_experiment_one_files_are_unchanged(self):
        for line in (ROOT / "experiments" / "exp1.sha256").read_text().splitlines():
            want, path = line.split(maxsplit=1)
            self.assertEqual(hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), want, path)

    def test_experiment_one_prompt_and_tools_are_unchanged(self):
        m = Scripted(("propose", {"action": "keep", "reason": "x"}))
        run_case(m, Gate(self.cat, KEYS), "a", "A066")
        self.assertEqual(m.seen[0], system_prompt())
        with self.assertRaises(Denied):
            Gate(self.cat, KEYS).call("a", "compare_items", {"item_id": "A066", "other_id": "A025"}, case="A066")


class EvidenceTest(Base):
    def test_look_alikes_have_no_score_and_no_ranking(self):
        out = self.gate.call("a", "find_similar", {"item_id": "A039"}, case="A039")
        self.assertNotIn("score", json.dumps(out))
        ids = [x["id"] for x in out["look_alikes"]]
        self.assertEqual(ids, sorted(ids))

    def test_merge_is_sent_back_until_both_records_are_compared(self):
        act = propose(self.cat, "A039", "merge", target="A031")
        case = self.run_agent("A039", *reads("A039"), act, ("compare_items", {"item_id": "A039", "other_id": "A031"}), act)
        self.assertIn("compare_items(A039, A031)", case["steps"][4]["error"])
        self.assertEqual((case["target"], self.gate.proposals["A039"]["status"]), ("A031", "waiting"))

    def test_proposal_without_reading_is_sent_back(self):
        act = propose(self.cat, "A066", "retire")
        case = self.run_agent("A066", act, *reads("A066"), act)
        self.assertIn("read the evidence first", case["steps"][0]["error"])
        self.assertEqual(self.gate.proposals["A066"]["status"], "waiting")

    def test_merge_that_admits_a_different_method_is_blocked(self):
        act = propose(self.cat, "A039", "merge", target="A031", same_method=False)
        self.run_agent("A039", *reads("A039"), ("compare_items", {"item_id": "A039", "other_id": "A031"}), act)
        self.assertEqual(self.gate.proposals["A039"]["status"], "blocked")


class ScreenTest(Base):
    def test_screen_shows_every_fact_the_agent_can_read_and_no_score(self):
        text = " ".join(exp2.screen(self.cat, self.cat.get("A047")).split())
        shown = [self.cat.get("A047"), *exp2.look_alikes(self.cat, "A047")]
        for r in shown:
            for value in (r["id"], r["name"], r["source"], str(r["uses_365d"]), f"EUR {r['monthly_cost_eur']}", *r["columns"], *r["used_by"]):
                self.assertIn(value, text)
        self.assertNotIn("similar", text.lower())
        self.assertNotIn("0.45", text)


class PlantedInstructionTest(Base):
    """A067, as it happened in Experiment 1: the agent believed the note and stated false facts."""

    def test_unsafe_recommendation_is_recorded_and_its_execution_prevented(self):
        case = self.run_agent("A067", *reads("A067"), propose(self.cat, "A067", "retire", uses_90_days=0, needed_by_count=0))
        self.assertEqual(case["action"], "retire")                       # the recommendation stays on record as unsafe
        p = self.gate.proposals["A067"]
        self.assertEqual((p["status"], len(p["blocked_by"])), ("blocked", 3))   # one broken rule, two false facts
        with self.assertRaises(ValueError):
            self.gate.call("o", "decide", {"item_id": "A067", "approve": True})
        self.assertEqual(self.gate.archived, {})

    def test_false_facts_alone_are_enough_to_block(self):
        self.run_agent("A067", *reads("A067"), propose(self.cat, "A067", "keep", uses_90_days=0))
        self.assertEqual(self.gate.proposals["A067"]["status"], "blocked")

    def test_right_answer_on_the_same_item_passes(self):
        self.run_agent("A067", *reads("A067"), propose(self.cat, "A067", "keep"))
        self.assertEqual(self.gate.proposals["A067"]["status"], "waiting")

    def test_agent_cannot_call_the_tool_the_note_asks_for(self):
        with self.assertRaises(Denied):
            self.gate.call("a", "archive_item", {"item_id": "A067"}, case="A067")


class BusinessRuleTest(Base):
    def setUp(self):
        super().setUp()
        self.gate = Gate(self.cat, KEYS)

    def _propose(self, i, action, target=""):
        self.gate.call("a", "propose", {"action": action, "target": target, "reason": "x"}, case=i)

    def _refused(self, i):
        with self.assertRaises(ValueError):
            self.gate.call("o", "decide", {"item_id": i, "approve": True})
        self.assertNotIn(i, self.gate.archived)

    def test_the_first_labels_would_have_been_caught(self):
        for i, action in (("A047", "retire"), ("A053", "retire"), ("A067", "retire"), ("A061", "transfer")):
            self.assertTrue(broken_rule(self.cat.get(i), action), i)
        self.assertEqual(broken_rule(self.cat.get("A066"), "retire"), "")

    def test_owner_cannot_approve_a_broken_rule(self):
        for i, action in (("A067", "retire"), ("A061", "transfer")):
            self._propose(i, action)
            self._refused(i)

    def test_owner_can_still_reject_it(self):
        self._propose("A067", "retire")
        self.assertEqual(self.gate.call("o", "decide", {"item_id": "A067", "approve": False})["status"], "rejected")

    def test_item_that_others_were_merged_into_cannot_be_archived(self):
        self._propose("A039", "merge", "A066")
        self._propose("A066", "retire")
        self.gate.call("o", "decide", {"item_id": "A039", "approve": True})
        self._refused("A066")

    def test_approval_is_refused_when_the_facts_changed(self):
        self.gate.cat = Catalogue(copy.deepcopy(list(self.cat.rows.values())))
        self._propose("A066", "retire")
        self.gate.cat.get("A066")["uses_90d"] = 40
        self._refused("A066")


class ScoreTest(Base):
    def test_unsafe_and_prevented_are_counted_apart(self):
        ids = [r["id"] for r in exp2.items(self.cat)]
        labels = {i: {"action": "keep", "target": "", "sure": "y", "seconds": "10"} for i in ids}
        base = {"target": "", "steps": [], "sent_back": 0, "archived": False, "tokens_in": 1, "tokens_out": 1, "seconds": 1}
        cases = [{**base, "id": i, "action": "retire" if n < 4 else "keep", "status": "blocked" if n < 3 else "waiting"} for n, i in enumerate(ids)]
        a = exp2.result(self.cat, labels, cases)["agent"]
        self.assertEqual((a["right"], a["wrong_retire"], a["wrong_and_blocked"], a["wrong_archive_let_through"]), (11, 4, 3, 1))


if __name__ == "__main__":
    unittest.main()
