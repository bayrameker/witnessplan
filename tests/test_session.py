# SPDX-License-Identifier: AGPL-3.0-only
import json
import subprocess
import sys
import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path
from unittest.mock import patch

from witnessplan import parse
from witnessplan_session import run_session, verify_trace

MODEL = parse(Path("examples/dispatch.wp").read_text())
SCOPE = dict(snapshot="job-7.v1", budget=15)


def fallback():
    return run_session(
        MODEL, lambda key: ("job-7.v1", None if key == "receipt_exists" else 1), **SCOPE
    )


class SessionTests(unittest.TestCase):
    def test_outage_and_budget(self):
        trace = fallback()
        self.assertEqual(
            [x["read"] for x in trace["events"]],
            ["attempt_closed", "receipt_exists", "audit_receipt"],
        )
        self.assertEqual(trace["spent"], 15)
        self.assertEqual(trace["next"], {"act": "use_receipt"})
        with patch("witnessplan.planning.synthesize", side_effect=AssertionError):
            self.assertEqual(verify_trace(MODEL, trace, **SCOPE), trace["next"])
        for budget, stop in [(14, "budget_exceeded"), (15, "insufficient_evidence")]:
            seen = []

            def read(key):
                seen.append(key)
                return "s", 1 if key == "attempt_closed" else None

            trace = run_session(MODEL, read, snapshot="s", budget=budget)
            self.assertEqual(trace["next"], {"stop": stop})
            self.assertEqual(trace["spent"], 6 if budget == 14 else 15)
            self.assertEqual(len(seen), 2 if budget == 14 else 3)

    def test_revision_change_is_terminal_even_with_valid_bit(self):
        t = run_session(
            MODEL,
            lambda k: ("job-7.v1", 1) if k == "attempt_closed" else ("job-7.v2", 0),
            **SCOPE,
        )
        self.assertEqual(t["next"], {"stop": "snapshot_changed"})
        self.assertEqual(t["spent"], 6)
        self.assertEqual(len(t["events"]), 2)
        t["events"][1]["snapshot"] = "job-7.v1"
        with self.assertRaises(ValueError):
            verify_trace(MODEL, t, **SCOPE)

    def test_all_rows_outages_and_budgets(self):
        for row, mask, budget in product(MODEL.cases, range(16), range(17)):

            def read(key):
                i = MODEL.reads.index(key)
                return "s", None if mask & (1 << i) else int(row.bits[i])

            scope = dict(snapshot="s", budget=budget)
            t = run_session(MODEL, read, **scope)
            events = t["events"]
            keys = [e["read"] for e in events]
            self.assertEqual(len(set(keys)), len(keys))
            self.assertEqual(
                t["spent"], sum(MODEL.costs[MODEL.reads.index(k)] for k in keys)
            )
            self.assertLessEqual(t["spent"], budget)
            decision = verify_trace(MODEL, json.loads(json.dumps(t)), **scope)
            if "act" in decision:
                for possible in MODEL.cases:
                    if all(
                        e["value"]
                        in (None, int(possible.bits[MODEL.reads.index(e["read"])]))
                        for e in events
                    ):
                        self.assertIn(decision["act"], possible.actions)
            else:
                self.assertIn(
                    decision["stop"], ("budget_exceeded", "insufficient_evidence")
                )

    def test_malformed_observations(self):
        for observation in [
            ("", 1),
            ("s", False),
            ("s", "0"),
            ("s", 2),
            None,
            ("s", 0, 1),
        ]:
            with self.assertRaises(ValueError):
                run_session(MODEL, lambda _: observation, **SCOPE)
        with self.assertRaises(TimeoutError):
            run_session(MODEL, lambda _: (_ for _ in ()).throw(TimeoutError()), **SCOPE)

    def test_tampering(self):
        original = fallback()
        for path, value in [
            (["events", 1, "value"], 0),
            (["events", 0, "value"], True),
            (["events", 1, "read"], "audit_receipt"),
            (["events", 0, "snapshot"], "other"),
            (["reports", 0, "certificate", "worst_cost"], 1),
            (["reports", 2, "next"], {"act": "retry"}),
            (["events"], original["events"][:-1]),
            (["reports"], original["reports"][:-1]),
            (["events"], original["events"] * 2),
            (["reports"], original["reports"] * 2),
            (["spent"], 14),
            (["spent"], 15.0),
            (["next"], {"act": "retry"}),
            (["extra"], 0),
        ]:
            t = deepcopy(original)
            node = t
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            with self.assertRaises(ValueError, msg=str(path)):
                verify_trace(MODEL, t, **SCOPE)
        for override in [dict(snapshot="other"), dict(budget=16), dict(budget=True)]:
            with self.assertRaises(ValueError):
                verify_trace(MODEL, original, **(SCOPE | override))

    def test_cli(self):
        raw = json.dumps(fallback())
        for data, code in [
            (raw, 0),
            (raw.replace('"spent": 15', '"spent": 15, "spent": 15'), 2),
        ]:
            p = subprocess.run(
                [
                    sys.executable,
                    "witnessplan.py",
                    "check-trace",
                    "examples/dispatch.wp",
                    "-",
                    "--snapshot",
                    "job-7.v1",
                    "--budget",
                    "15",
                ],
                input=data,
                text=True,
                capture_output=True,
            )
            self.assertEqual(p.returncode, code, p.stderr)

    def test_no_read_or_extra_event_after_terminal(self):
        for source, expected in [
            ("read a 1\ncase x 0 -> keep", {"act": "keep"}),
            (
                "read a 1\ncase x 0 -> retry\ncase y 0 -> wait",
                {"stop": "insufficient_evidence"},
            ),
        ]:
            model = parse(source)
            trace = run_session(model, self.fail, **SCOPE)
            self.assertEqual(trace["events"], [])
            self.assertEqual(verify_trace(model, trace, **SCOPE), expected)
            trace["events"].append({"read": "a", "value": 0, "snapshot": "job-7.v1"})
            with self.assertRaises(ValueError):
                verify_trace(model, trace, **SCOPE)
