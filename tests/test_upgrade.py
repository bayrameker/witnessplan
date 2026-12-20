# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker

from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from witnessplan import Limit, check_upgrade


EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "upgrade"


def load(name):
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


def subsets(items):
    for size in range(len(items) + 1):
        yield from combinations(items, size)


class Upgrade(unittest.TestCase):
    def setUp(self):
        self.saved = load("saved.json")
        self.rule = load("reused.json")

    def test_feasible_is_not_a_pass(self):
        result = check_upgrade(self.saved, self.rule)
        self.assertFalse(result["passed"])
        self.assertTrue(result["feasible"])
        tag = result["tags"]["0"]
        self.assertEqual(tag["checked_prefix"], ["shard_0"])
        self.assertEqual(tag["unresolved_routes"], ["hamburg"])
        self.assertEqual(tag["minimum_plan"], ["archive"])
        self.assertTrue(result["tags"]["1"]["passed"])
        self.assertTrue(check_upgrade(self.saved, load("repaired.json"))["passed"])

    def test_removed_archive_and_budget(self):
        del self.rule["readers"]["archive"]
        self.rule["plan"]["0"].append("shard_1")
        result = check_upgrade(self.saved, self.rule)
        self.assertFalse(result["feasible"])
        tag = result["tags"]["0"]
        self.assertTrue(tag["over_budget"])
        self.assertEqual(tag["minimum_reads"], 2)
        self.assertEqual(tag["unresolved_routes"], ["hamburg"])
        self.rule["budget"] = 2
        self.assertTrue(check_upgrade(self.saved, self.rule)["passed"])

    def test_plan_must_respect_budget_even_if_prefix_suffices(self):
        rule = load("repaired.json")
        rule["plan"]["0"].append("shard_0")
        result = check_upgrade(self.saved, rule)
        self.assertFalse(result["passed"])
        self.assertTrue(result["feasible"])
        self.assertEqual(result["tags"]["0"]["unresolved_routes"], [])

    def test_unreachable_and_empty_plan(self):
        rule = dict(budget=0, readers={}, plan={"0": [], "1": []})
        report = check_upgrade(self.saved, rule)
        self.assertFalse(report["passed"])
        self.assertFalse(report["feasible"])
        self.assertIsNone(report["tags"]["0"]["minimum_plan"])
        self.assertIsNone(report["tags"]["0"]["minimum_reads"])

    def test_overlapping_hints_and_readers(self):
        saved = {"v1": ["a", "b", "c"], "v2": ["b", "c"]}
        readers = {"y": ["b", "c"], "x": ["a", "b"]}
        rule = dict(budget=2, readers=readers, plan={"v1": ["y", "x"], "v2": ["y"]})
        result = check_upgrade(saved, rule)
        self.assertTrue(result["passed"])
        self.assertEqual(result["tags"]["v1"]["minimum_plan"], ["x", "y"])
        self.assertEqual(result["tags"]["v2"]["minimum_plan"], ["y"])

    def test_all_three_route_interfaces_against_exhaustive_search(self):
        routes = ["x", "y", "z"]
        groups = [g for g in subsets(routes) if g]
        saved = {"".join(g): list(g) for g in groups}
        for family in subsets(groups):
            readers = {"".join(g): list(g) for g in family}
            plan = {t: list(readers)[:2] for t in saved}
            report = check_upgrade(saved, dict(readers=readers, budget=2, plan=plan))
            for tag, possible in saved.items():

                def missing(chosen):
                    return sorted(
                        r for r in possible if all(r not in readers[n] for n in chosen)
                    )

                got = report["tags"][tag]
                oracle = next((p for p in subsets(readers) if not missing(p)), None)
                expected = None if oracle is None else len(oracle)
                self.assertEqual(got["minimum_reads"], expected)
                self.assertEqual(got["unresolved_routes"], missing(plan[tag]))
                self.assertEqual(got["passed"], not missing(plan[tag]))
                self.assertEqual(
                    got["fits_budget"], expected is not None and expected <= 2
                )
                if expected is not None:
                    self.assertFalse(missing(got["minimum_plan"]))
                    self.assertEqual(len(got["minimum_plan"]), expected)

    def test_reject_incomplete_or_malformed_contract(self):
        for change in (
            dict(budget=True),
            dict(budget=-1),
            dict(budget=1.5),
            dict(typo=1),
            dict(plan={"0": ["shard_0"]}),
            dict(plan={"0": [], "1": ["unknown"]}),
            dict(plan={"0": [], "1": ["archive", "archive"]}),
            dict(readers={"x": ["no_such_route"]}, plan={"0": [], "1": []}),
            dict(readers={"x": []}),
            dict(readers=[]),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_upgrade(self.saved, self.rule | change)
        for group in ([], [""], [1], [["nested"]], ["a", "a"], [" a"], ["a\nb"]):
            with self.assertRaises(ValueError):
                check_upgrade({"0": group}, dict(readers={}, budget=1, plan={"0": []}))

    def test_limits_are_not_decisions(self):
        with self.assertRaises(Limit):
            check_upgrade(
                {"0": [str(i) for i in range(17)]},
                dict(budget=1, readers={}, plan={"0": []}),
            )

    def test_cli_and_duplicate_keys(self):
        def run(saved, rule, *options):
            return subprocess.run(
                [sys.executable, "-m", "witnessplan", "upgrade", saved, rule, *options],
                capture_output=True,
                text=True,
            )

        saved = EXAMPLES / "saved.json"
        rule = EXAMPLES / "reused.json"
        result = run(saved, rule, "--json")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(
            json.loads(result.stdout), check_upgrade(self.saved, self.rule)
        )
        self.assertIn("hamburg", run(saved, rule).stdout)
        self.assertEqual(run(saved, EXAMPLES / "repaired.json").returncode, 0)
        with tempfile.TemporaryDirectory() as work:
            bad = Path(work) / "bad.json"
            bad.write_text('{"0":["sensitive"], "0":["berlin"]}')
            result = run(bad, rule)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn("sensitive", result.stderr)
            bad.write_text(
                json.dumps(
                    {
                        "0": [str(i) for i in range(17)],
                        "1": ["bremen", "hamburg", "berlin"],
                    }
                )
            )
            self.assertEqual(run(bad, rule).returncode, 3)
