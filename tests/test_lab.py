# SPDX-License-Identifier: AGPL-3.0-only
import json
import unittest
from pathlib import Path

from examples.dispatch_lab import (
    MODEL,
    REVISED,
    SCENARIOS,
    SNAPSHOT,
    stale_control,
    trial,
)
from witnessplan_session import verify_trace


class LabTests(unittest.TestCase):
    def test_sqlite_effect_counts(self):
        for strategy, counts in [
            ("retry", (2, 1, 2)),
            ("skip", (1, 0, 1)),
            ("keyed", (1, 1, 1)),
            ("plan", (1, 1, 1)),
        ]:
            for scenario, n in zip(SCENARIOS, counts, strict=True):
                result = trial(scenario, strategy)
                self.assertEqual(result["rows"], n, (strategy, scenario))
                if strategy == "plan":
                    self.assertEqual(
                        result["trace"]["next"], {"act": SCENARIOS[scenario]}
                    )
                    self.assertEqual(
                        result["posts"], 1 + int(scenario == "never_accepted")
                    )

    def test_http_failure(self):
        result = trial("delayed_index", "plan", offline=True)
        self.assertEqual(result["trace"]["spent"], 15)
        self.assertEqual(result["trace"]["events"][1]["value"], None)
        self.assertEqual(result["trace"]["next"], {"act": "use_receipt"})
        self.assertEqual(result["posts"], 1)
        result = trial("never_accepted", "plan", offline=True, budget=14)
        self.assertEqual(result["trace"]["next"], {"stop": "budget_exceeded"})
        self.assertEqual(result["posts"], 1)
        self.assertEqual(result["rows"], 0)

    def test_false_negative_receipt_breaks_the_assumption(self):
        result = trial("delayed_index", "plan", stale=True)
        self.assertEqual(result["trace"]["next"], {"act": "retry"})
        self.assertEqual(result["rows"], 2)

        result = trial("delayed_index", "plan", stale=True, model=REVISED)
        self.assertEqual(result["trace"]["next"], {"act": "use_receipt"})
        self.assertEqual(result["rows"], 1)
        self.assertEqual(result["trace"]["spent"], 11)
        unknown = trial("never_accepted", "plan", model=REVISED, budget=10)
        self.assertEqual(unknown["trace"]["next"], {"stop": "budget_exceeded"})

    def test_published_trace_and_stale_control(self):
        results = Path(__file__).resolve().parents[1] / "docs/results"
        trace = json.loads((results / "trace.json").read_text())
        self.assertEqual(
            verify_trace(MODEL, trace, snapshot=SNAPSHOT, budget=15),
            {"act": "use_receipt"},
        )
        self.assertEqual(trial("delayed_index", "plan", offline=True)["trace"], trace)
        expected = json.loads((results / "matrix.json").read_text())
        self.assertEqual(stale_control(), expected["stale_receipt"])
        with self.assertRaises(ValueError):
            verify_trace(REVISED, trace, snapshot=SNAPSHOT, budget=15)
