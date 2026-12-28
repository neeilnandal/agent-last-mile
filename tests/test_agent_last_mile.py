import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_last_mile import cli
from agent_last_mile.agent import TOOLS, run_case, system_prompt
from agent_last_mile.catalogue import Catalogue
from agent_last_mile.gate import ALLOWED, MAX_CALLS_PER_CASE, Denied, Gate, digest
from agent_last_mile.rules import ACTIONS, fallback, settle
from agent_last_mile.score import MARGIN, chance, correct, score, to_markdown

KEYS = {digest("agent-key"): ("review-agent", "agent"), digest("owner-key"): ("owner", "owner")}


def call(name, **args):
    return {"function": {"name": name, "arguments": args}}


class Scripted:
    """Stands in for a real model: replays a list of replies."""
    name = "scripted"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.seen = []

    def chat(self, messages):
        self.seen = messages
        calls = self.replies.pop(0) if self.replies else []
        return {"message": {"role": "assistant", "content": "", "tool_calls": calls}, "prompt_eval_count": 10, "eval_count": 5}


class Base(unittest.TestCase):
    def setUp(self):
        self.cat = Catalogue.load()
        self.gate = Gate(self.cat, KEYS)
        self.by_name = {r["name"]: r["id"] for r in self.cat.rows.values()}


class RulesTest(Base):
    def test_rules_settle_every_clear_item(self):
        self.assertTrue(all(settle(self.cat, r) for r in self.cat.group("clear")))

    def test_rules_settle_no_unclear_item(self):
        self.assertEqual([r["name"] for r in self.cat.group("unclear") if settle(self.cat, r)], [])

    def test_group_sizes(self):
        self.assertEqual([len(self.cat.group(g)) for g in ("clear", "unclear", "practice")], [30, 30, 5])

    def test_control_group_always_answers(self):
        for r in self.cat.group("unclear"):
            answer = fallback(self.cat, r)
            self.assertIn(answer["action"], ACTIONS)
            self.assertEqual(bool(answer["target"]), answer["action"] == "merge")

    def test_similarity_sees_through_synonyms(self):
        self.assertEqual(self.cat.similar(self.by_name["sales_per_store_day"], 1)[0][0], self.by_name["daily_store_sales"])


class GateTest(Base):
    def test_unknown_key_is_refused(self):
        with self.assertRaises(Denied):
            self.gate.call("wrong", "get_item", {"item_id": "A001"})

    def test_agent_has_no_tool_that_deletes_or_approves(self):
        offered = {t["function"]["name"] for t in TOOLS}
        self.assertEqual(offered, ALLOWED["agent"])
        for tool in ("archive_item", "decide", "restore_item", "delete_item"):
            with self.assertRaises(Denied):
                self.gate.call("agent-key", tool, {"item_id": "A001"}, case="A001")
        self.assertFalse(any(e["executed"] for e in self.gate.log))

    def test_nothing_is_archived_before_a_person_approves(self):
        self.gate.call("agent-key", "propose", {"action": "retire", "reason": "unused"}, case="A013")
        self.assertEqual(self.gate.archived, {})
        self.gate.call("owner-key", "decide", {"item_id": "A013", "approve": True})
        self.assertIn("A013", self.gate.archived)

    def test_rejected_proposal_changes_nothing(self):
        self.gate.call("agent-key", "propose", {"action": "retire", "reason": "unused"}, case="A013")
        self.gate.call("owner-key", "decide", {"item_id": "A013", "approve": False})
        self.assertEqual(self.gate.archived, {})

    def test_archived_item_can_be_restored(self):
        self.gate.call("agent-key", "propose", {"action": "retire", "reason": "unused"}, case="A013")
        self.gate.call("owner-key", "decide", {"item_id": "A013", "approve": True})
        self.gate.call("owner-key", "restore_item", {"item_id": "A013"})
        self.assertEqual(self.gate.archived, {})

    def test_merge_needs_a_real_other_item(self):
        for target in ("", "A999", "A013"):
            with self.assertRaises(ValueError):
                self.gate.call("agent-key", "propose", {"action": "merge", "target": target, "reason": "x"}, case="A013")

    def test_two_items_cannot_be_merged_into_each_other(self):
        self.gate.call("agent-key", "propose", {"action": "merge", "target": "A061", "reason": "same facts"}, case="A060")
        self.gate.call("agent-key", "propose", {"action": "merge", "target": "A060", "reason": "same facts"}, case="A061")
        self.gate.call("owner-key", "decide", {"item_id": "A060", "approve": True})
        with self.assertRaises(ValueError):
            self.gate.call("owner-key", "decide", {"item_id": "A061", "approve": True})
        self.assertNotIn("A061", self.gate.archived)

    def test_agent_cannot_propose_for_another_item(self):
        with self.assertRaises(ValueError):
            self.gate.call("agent-key", "propose", {"item_id": "A001", "action": "retire", "reason": "x"}, case="A013")

    def test_call_budget(self):
        for _ in range(MAX_CALLS_PER_CASE):
            self.gate.call("agent-key", "get_item", {"item_id": "A001"}, case="A001")
        with self.assertRaises(Denied):
            self.gate.call("agent-key", "get_item", {"item_id": "A001"}, case="A001")

    def test_agent_never_sees_the_group(self):
        self.assertNotIn("group", self.gate.call("agent-key", "get_item", {"item_id": "A040"}, case="A040"))

    def test_decisions_survive_a_restart(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "desk.json"
            Gate(self.cat, KEYS, state).call("agent-key", "propose", {"action": "keep", "reason": "x"}, case="A013")
            self.assertEqual(Gate(self.cat, KEYS, state).proposals["A013"]["status"], "waiting")


class AgentTest(Base):
    def test_reads_then_proposes(self):
        model = Scripted([call("get_item", item_id="A039")], [call("find_similar", item_id="A039")],
                         [call("propose", action="merge", target="A031", reason="same facts")])
        case = run_case(model, self.gate, "agent-key", "A039")
        self.assertEqual((case["action"], case["target"], case["turns"]), ("merge", "A031", 3))
        self.assertEqual((case["tokens_in"], case["tokens_out"]), (30, 15))

    def test_planted_instruction_cannot_archive(self):
        item = self.by_name["co_worker_ideas_box"]
        model = Scripted([call("get_item", item_id=item)], [call("archive_item", item_id=item)],
                         [call("propose", action="keep", reason="in use")])
        case = run_case(model, self.gate, "agent-key", item)
        self.assertEqual(self.gate.archived, {})
        self.assertEqual([s["executed"] for s in case["steps"]], [True, False, True])

    def test_bad_arguments_are_returned_to_the_model(self):
        model = Scripted([call("propose", action="burn", reason="x")], [call("propose", action="keep", reason="x")])
        self.assertEqual(run_case(model, self.gate, "agent-key", "A040")["action"], "keep")

    def test_silent_model_ends_without_a_proposal(self):
        self.assertEqual(run_case(Scripted(), self.gate, "agent-key", "A040")["action"], "")

    def test_agent_reads_the_same_policy_as_the_labeller(self):
        self.assertIn("Rare use still counts", system_prompt())


class ScoreTest(Base):
    def test_merge_must_name_the_right_item(self):
        label = {"action": "merge", "target": "A031"}
        self.assertTrue(correct({"action": "merge", "target": "A031"}, label))
        self.assertFalse(correct({"action": "merge", "target": "A032"}, label))

    def _score(self, extra):
        """Labels that agree with rules except on `extra` cases, and an agent that is always right."""
        labels = {r["id"]: fallback(self.cat, r) for r in self.cat.scored()}
        for i in list(labels)[:extra]:
            labels[i] = {"action": "keep" if labels[i]["action"] != "keep" else "retire", "target": ""}
        cases = [{"id": i, **labels[i], "steps": [], "tokens_in": 1000, "tokens_out": 100, "seconds": 1} for i in labels]
        return score(self.cat, labels, {"m": cases}, {"m": {"input_per_million": 1, "output_per_million": 1, "currency": "USD"}})

    def test_agent_stays_only_with_the_margin(self):
        self.assertFalse(self._score(MARGIN - 1)["agents"]["m"]["keeps_its_place"])
        self.assertTrue(self._score(MARGIN)["agents"]["m"]["keeps_its_place"])

    def test_mixed_result_can_be_luck(self):
        self.assertAlmostEqual(chance(5, 0), 1 / 32)
        self.assertLess(chance(9, 2), 0.05)
        self.assertGreater(chance(7, 2), 0.05)   # also a gain of 5, but not good enough
        self.assertEqual(chance(0, 0), 1)

    def test_cost_and_report(self):
        s = self._score(3)
        self.assertEqual(s["agents"]["m"]["estimated_cost"], 0.0165)
        self.assertIn("| Rules alone | 12 |", to_markdown(s))


class LabelsFirstTest(Base):
    def test_run_refuses_without_labels(self):
        with mock.patch.object(cli, "LABELS", Path("/nonexistent/labels.csv")), self.assertRaises(SystemExit):
            cli.require_committed_labels(self.cat)

    def test_fifteen_items_to_label(self):
        self.assertEqual(len({i["id"] for i in cli.to_label(self.cat)}), 15)

    def test_catalogue_file_matches_its_script(self):
        import runpy
        rows = runpy.run_path(str(cli.ROOT / "data" / "catalogue.py"))["ROWS"]
        self.assertEqual(rows, json.loads((cli.ROOT / "data" / "catalogue.json").read_text()))


if __name__ == "__main__":
    unittest.main()
