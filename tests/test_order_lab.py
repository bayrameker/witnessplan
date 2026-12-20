# SPDX-License-Identifier: AGPL-3.0-only
"""Integration runs use only a temporary loopback HTTP server and in-memory SQL."""

import json
from pathlib import Path
import unittest

from examples.order_lab import MODEL, LABEL, experiment
from witnessplan import parse, resilience, run_resilient


class OrderTests(unittest.TestCase):
    def test_closed_orders(self):
        actual = experiment()
        expected = json.loads(
            (
                Path(__file__).resolve().parents[1] / "docs/results/order.json"
            ).read_text()
        )
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual["runs"]), 120)
        self.assertEqual(actual["summary"]["blind"]["duplicate"], 25)
        self.assertEqual(actual["summary"]["nominal"]["stopped"], 6)
        for t in actual["runs"]:
            if t["strategy"] == "resilient":
                self.assertEqual(t["retried"], t["case"] == "absent")
                self.assertLessEqual(t["spent"], 5)
                self.assertEqual(t["orders"], 1)
            if t["strategy"] == "keyed":
                self.assertEqual(t["orders"], 1)

    def test_missing_assumptions(self):
        self.assertEqual(resilience(MODEL, "retry", failures=2)["status"], "impossible")
        model = parse(
            "read committed 1\ncase absent 0 -> retry hold\ncase pending 0 -> hold"
        )
        self.assertEqual(
            resilience(model, "retry", failures=0)["conflict"]["unavailable"], []
        )

    def test_live_guardrails(self):
        tree = resilience(MODEL, "retry", failures=1)["policy"]

        def run(observe, budget=5):
            return run_resilient(
                MODEL,
                "retry",
                tree,
                observe,
                failures=1,
                cost=5,
                snapshot=LABEL,
                budget=budget,
            )

        blocked = run(lambda k: self.fail(k), 4)
        self.assertEqual(blocked["next"], {"stop": "budget_exceeded"})
        self.assertEqual(blocked["spent"], 0)
        changed = run(lambda k: ("new", 1))
        self.assertEqual(changed["next"], {"stop": "snapshot_changed"})
        self.assertEqual(changed["spent"], 3)
        lost = run(lambda k: (LABEL, None))
        self.assertEqual(lost["next"], {"stop": "failure_limit_exceeded"})
        self.assertEqual(lost["spent"], 5)
        for bad in ((LABEL, True), (LABEL, 2), 1, (" ", 0)):
            with self.assertRaises(ValueError):
                run(lambda k: bad)
