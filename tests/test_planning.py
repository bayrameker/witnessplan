# SPDX-License-Identifier: AGPL-3.0-only
import unittest
from pathlib import Path

import witnessplan as wp


def model(key):
    return wp.parse(
        (Path(__file__).resolve().parents[1] / "examples" / (key + ".wp")).read_text()
    )


class PlanningTests(unittest.TestCase):
    def test_known_signal_saves_entire_path(self):
        m = model("subscriber")
        self.assertEqual(
            wp.plan(m, {"markers_match": 1}, budget=0)["next"], {"act": "deliver"}
        )

    def test_local_decision_despite_global_conflict(self):
        m = model("blind")
        self.assertEqual(wp.plan(m, {"completed": 0})["next"], {"act": "wait"})
        ambiguous = wp.plan(m, {"completed": 1})
        self.assertEqual(ambiguous["next"], {"stop": "insufficient_evidence"})
        self.assertEqual(ambiguous["certificate"]["cases"], ["missing", "intact"])

    def test_unavailable(self):
        report = wp.plan(model("subscriber"), {}, without=["markers_match"])
        self.assertEqual(report["next"], {"stop": "insufficient_evidence"})

    def test_require_lower_bound(self):
        m = wp.parse("read cheap 1\nread expensive 10\ncase a 00 -> x\ncase b 11 -> y")
        cert = {
            "status": "policy",
            "tree": {"read": "expensive", "0": {"act": "x"}, "1": {"act": "y"}},
            "worst_cost": 10,
        }
        wp.verify(m, cert)
        self.assertRaises(ValueError, wp.verify, m, cert, optimal=True)

    def test_expensive_fallback_or_stop(self):
        m = model("dispatch")
        answers = {"lookup_hit": 0, "attempt_closed": 1}
        for budget, decision in [
            (8, {"stop": "budget_exceeded"}),
            (9, {"read": "audit_receipt"}),
        ]:
            report = wp.plan(m, answers, without=["receipt_exists"], budget=budget)
            self.assertEqual(report["next"], decision)
            self.assertEqual(report["certificate"]["worst_cost"], 9)
            wp.verify_plan(
                m, report, answers, without=["receipt_exists"], budget=budget
            )
        blocked = wp.plan(m, answers, without=["receipt_exists", "audit_receipt"])
        self.assertEqual(blocked["certificate"]["observations"], "")
        self.assertEqual(blocked["next"], {"stop": "insufficient_evidence"})

    def test_hidden_columns_change_root(self):
        m = model("dispatch")
        answer = {"lookup_hit": 0}
        self.assertEqual(
            wp.plan(m, answer, budget=5)["next"], {"stop": "budget_exceeded"}
        )
        self.assertEqual(
            wp.plan(m, answer, budget=6)["next"], {"read": "attempt_closed"}
        )
        self.assertEqual(
            wp.plan(m, dict(answer, attempt_closed=0), budget=0)["next"],
            {"act": "wait"},
        )

    def test_inconsistent_evidence(self):
        m = model("dispatch")
        state = {"lookup_hit": 1, "attempt_closed": 0}
        report = wp.plan(m, state)
        self.assertEqual(report["next"], {"stop": "outside_model"})
        self.assertIsNone(report["certificate"])
        wp.verify_plan(m, report, state)
        self.assertRaises(ValueError, wp.verify_plan, m, report, {})
        self.assertRaises(ValueError, wp.synthesize, wp.restrict(m, state))

    def test_reject_invalid_scope(self):
        m = model("dispatch")
        for kwargs in (
            {"budget": -1},
            {"budget": True},
            {"without": ["typo"]},
            {"without": ["lookup_hit"]},
            {"without": ["audit_receipt"] * 2},
            {"without": "audit_receipt"},
        ):
            self.assertRaises(ValueError, wp.plan, m, {"lookup_hit": 0}, **kwargs)

    def test_replay_does_not_optimize(self):
        from unittest.mock import patch

        m = model("dispatch")
        report = wp.plan(m, {"lookup_hit": 0})
        with patch("witnessplan.planning.synthesize", side_effect=AssertionError):
            wp.verify_plan(m, report, {"lookup_hit": 0})
            self.assertRaises(
                ValueError, wp.verify_plan, m, report, {"lookup_hit": 0}, budget=1
            )
            self.assertRaises(ValueError, wp.verify_plan, m, report, {"lookup_hit": 1})
            report["next"] = {"act": "retry"}
            self.assertRaises(ValueError, wp.verify_plan, m, report, {"lookup_hit": 0})

    def test_adversary_must_cover_every_cheaper_split(self):
        m = model("dispatch")
        subset = wp.restrict(m, {"lookup_hit": 0})
        for replacement in (
            {},
            {"attempt_closed": 1},
            {"attempt_closed": 1, "receipt_exists": True},
            {"attempt_closed": 0, "receipt_exists": 0},
            {"attempt_closed": 1, "receipt_exists": 0, "audit_receipt": 1},
        ):
            cert = wp.synthesize(subset, optimal=True)
            cert["lower_bound"]["7"]["answers"] = replacement
            self.assertRaises(ValueError, wp.verify, subset, cert)

    def test_lower_bound_corruptions(self):
        m = wp.restrict(model("dispatch"), {"lookup_hit": 0})
        for name, claim in [
            ("7", {"bound": 5, "answers": {}}),
            ("3", {"bound": True, "answers": {}}),
            ("7", None),
            ("f", {"bound": 1, "answers": {}}),
        ]:
            cert = wp.synthesize(m, optimal=True)
            cert["lower_bound"][name] = claim
            self.assertRaises(ValueError, wp.verify, m, cert)
        cert = wp.synthesize(m, optimal=True)
        del cert["lower_bound"]["3"]
        self.assertRaises(ValueError, wp.verify, m, cert)

    def test_zero_cost_leaf_refutes_forged_bound(self):
        m = wp.parse("read q 5\ncase a 0 -> x\ncase b 1 -> x")
        cert = {
            "status": "policy",
            "tree": {"read": "q", "0": {"act": "x"}, "1": {"act": "x"}},
            "worst_cost": 5,
        }
        wp.verify(m, cert)
        cert["lower_bound"] = {"3": {"bound": 5, "answers": {}}}
        self.assertRaises(ValueError, wp.verify, m, cert)
        wp.verify(m, wp.synthesize(m, optimal=True), optimal=True)

    def test_cheaper_alternative_refutes_forged_bound(self):
        m = wp.parse("read cheap 1\nread expensive 10\ncase a 00 -> x\ncase b 11 -> y")
        cert = {
            "status": "policy",
            "tree": {"read": "expensive", "0": {"act": "x"}, "1": {"act": "y"}},
            "worst_cost": 10,
            "lower_bound": {
                "3": {"bound": 10, "answers": {"cheap": 0}},
                "1": {"bound": 9, "answers": {}},
            },
        }
        self.assertRaises(ValueError, wp.verify, m, cert)

    def test_all_scopes_for_dispatch(self):
        # Each read is known-zero, known-one, unavailable, or still available.
        from itertools import product

        m = model("dispatch")
        for scope in product("01-?", repeat=len(m.reads)):
            known = {
                key: int(value) for key, value in zip(m.reads, scope) if value in "01"
            }
            missing = [key for key, value in zip(m.reads, scope) if value == "-"]
            report = wp.plan(m, known, without=missing)
            wp.verify_plan(m, report, known, without=missing)
            possible = [
                row
                for row in m.cases
                if all(v in "-?" or v == b for v, b in zip(scope, row.bits))
            ]
            self.assertEqual(report["remaining_cases"], len(possible))
            views = {}
            for row in possible:
                bits = tuple(b for v, b in zip(scope, row.bits) if v == "?")
                views[bits] = views.get(bits, row.actions) & row.actions
            if not possible:
                self.assertEqual(report["next"], {"stop": "outside_model"})
            elif not all(views.values()):
                self.assertEqual(report["next"], {"stop": "insufficient_evidence"})
            else:
                self.assertNotIn("stop", report["next"])

    def test_cli_plan_replay(self):
        import json
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        from unittest.mock import patch

        path = str(Path(__file__).resolve().parents[1] / "examples/dispatch.wp")
        options = ["--given", '{"lookup_hit":0}', "--budget", "5"]
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(wp.main(["plan", path, *options]), 1)
        self.assertEqual(
            json.loads(out.getvalue())["next"], {"stop": "budget_exceeded"}
        )
        with patch("sys.stdin", StringIO(out.getvalue())), redirect_stdout(StringIO()):
            self.assertEqual(wp.main(["check-plan", path, "-", *options]), 0)
        with redirect_stderr(StringIO()):
            self.assertEqual(
                wp.main(["plan", path, "--given", '{"lookup_hit":0,"lookup_hit":1}']), 2
            )
            self.assertEqual(
                wp.main(
                    ["antt", path, "--given", '{"lookup_hit":1,"attempt_closed":0}']
                ),
                1,
            )


class RevisionTests(unittest.TestCase):
    def test_new_case_rejects_old_policy(self):
        old, new = model("dispatch_before"), model("dispatch")
        result = wp.compare(old, new)
        self.assertFalse(result["compatible"])
        self.assertEqual(
            result["failures"],
            [
                {
                    "case": "delayed_index",
                    "path": {"lookup_hit": 0, "attempt_closed": 1},
                    "selected": "retry",
                    "allowed": ["use_receipt"],
                }
            ],
        )
        self.assertEqual(wp.synthesize(old)["worst_cost"], 3)
        self.assertEqual(wp.synthesize(new)["worst_cost"], 6)
        self.assertTrue(wp.compare(new, old)["compatible"])

    def test_columns_by_name_and_repricing(self):
        before = wp.parse("read a 2\nread b 5\ncase x 00 -> m\ncase y 11 -> n")
        after = wp.parse("read b 2\nread a 7\ncase x 10 -> m\ncase y 01 -> n")
        r = wp.compare(before, after)
        self.assertTrue(r["compatible"])
        self.assertEqual(r["replayed_worst_cost"], 7)

    def test_unavailable_read_reached_only_on_one_path(self):
        after = wp.parse(
            "read lookup_hit 1\ncase x 1 -> use_receipt\ncase y 0 -> retry"
        )
        report = wp.compare(model("dispatch_before"), after)
        self.assertIsNone(report["replayed_worst_cost"])
        self.assertEqual(
            report["failures"],
            [
                {
                    "case": "y",
                    "path": {"lookup_hit": 0},
                    "missing_read": "attempt_closed",
                }
            ],
        )

    def test_saved_policy_is_checked_and_replayed(self):
        before = wp.parse("read a 2\ncase x 1 -> m n")
        after = wp.parse("read a 2\ncase x 1 -> n")
        self.assertFalse(wp.compare(before, after)["compatible"])
        cert = wp.synthesize(before)
        cert["tree"]["act"] = "n"
        self.assertTrue(wp.compare(before, after, cert)["compatible"])
        cert["tree"]["act"] = "other"
        self.assertRaises(ValueError, wp.compare, before, after, cert)

    def test_new_actions_are_declared(self):
        from witnessplan_antt import regression

        old = wp.parse("read a 2\ncase x 1 -> m")
        new = wp.parse("read a 2\ncase y 1 -> n")
        code = regression(old, new, wp.synthesize(old), "y")
        self.assertIn("a_n : Action", code)
        self.assertIn("revisedRule0 : RevisedAllowed a_n", code)
