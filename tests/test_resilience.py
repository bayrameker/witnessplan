# SPDX-License-Identifier: AGPL-3.0-only
"""Budget boundary, policy tampering and explicit fixed-set scenarios."""

import contextlib
import copy
import io
import json
from itertools import combinations
from pathlib import Path
import unittest

from witnessplan import (
    Limit,
    main,
    parse,
    resilience,
    restrict,
    verify_resilient_policy,
)
from witnessplan.resilience_antt import emit_resilience

ROOT = Path(__file__).resolve().parents[1]
FIVE = ROOT / "examples/five.wp"


def replay(test, model, action, report):
    """Enumerate whole fixed outage sets rather than branching on remaining budget."""
    costs = []
    for row in model.cases:
        for i in range(report["failures"] + 1):
            for lost in combinations(model.reads, i):
                node = report["policy"]
                attempted = set()
                total = 0
                while "read" in node:
                    key = node["read"]
                    test.assertNotIn(key, attempted)
                    attempted.add(key)
                    j = model.reads.index(key)
                    total += model.costs[j]
                    node = node["unavailable" if key in lost else row.bits[j]]
                test.assertEqual(
                    node, {"verdict": "allow" if action in row.actions else "deny"}
                )
                costs.append(total)
    test.assertEqual(max(costs), report["costs"]["hidden"])
    return costs


class ResilienceTests(unittest.TestCase):
    def setUp(self):
        self.model = parse(FIVE.read_text())
        self.report = resilience(self.model, "release", failures=1, budget=4)

    def test_decision_boundary(self):
        self.assertEqual(
            self.report, json.loads((ROOT / "docs/results/five.json").read_text())
        )
        self.assertEqual(
            self.report["costs"],
            dict(nominal=2, announced=3, hidden=4, best_replan=5, worst_replan=5),
        )
        self.assertEqual(
            [r["hidden"] for r in self.report["first_reads"]], [5, 5, 5, 4, 5]
        )
        self.assertEqual(self.report["policy"]["read"], "r4")
        self.assertEqual(len(replay(self, self.model, "release", self.report)), 42)
        self.assertEqual(
            resilience(self.model, "release", failures=1, budget=3)["status"],
            "over_budget",
        )

    def test_second_read_tie_can_still_break_the_budget(self):
        child = restrict(self.model, {"r4": 0})
        report = resilience(child, "release", failures=1, budget=3)
        self.assertEqual(
            report["costs"],
            dict(nominal=2, announced=2, hidden=3, best_replan=3, worst_replan=4),
        )
        self.assertEqual(
            [(r["read"], r["nominal"], r["hidden"]) for r in report["first_reads"]],
            [("r1", 2, 4), ("r2", 2, 3), ("r3", 2, 3), ("r5", 2, 4)],
        )
        self.assertEqual(self.report["policy"]["0"], report["policy"])
        replay(self, child, "release", report)

    def test_unit_and_weighted_fixed_sets(self):
        for prices in ((1, 1, 1), (1, 3, 7)):
            model = parse(
                "".join(f"read r{i} {v}\n" for i, v in enumerate(prices))
                + "case yes 111 -> go\ncase no 000 -> stop"
            )
            for k in range(3):
                result = resilience(model, "go", failures=k)
                self.assertEqual(result["costs"]["hidden"], sum(prices[: k + 1]))
                self.assertEqual(result["costs"]["announced"], prices[k])
                replay(self, model, "go", result)
            if prices[-1] != 1:
                with self.assertRaises(Limit):
                    emit_resilience(
                        model, "go", result["policy"], failures=2, cost=sum(prices)
                    )

    def test_conflict_after_failure_and_existing_collision(self):
        for a, b, k in [("00", "10", 1), ("01", "01", 0)]:
            model = parse(f"read x 1\nread y 1\ncase p {a} -> a\ncase q {b} -> b")
            result = resilience(model, "a", failures=k)
            self.assertEqual(result["status"], "impossible")
            self.assertEqual(
                result["conflict"],
                dict(permits="p", forbids="q", unavailable=["x"] if k else []),
            )
            self.assertNotIn("policy", result)

    def test_zero_and_limits(self):
        result = resilience(self.model, "wait", failures=5, budget=0)
        self.assertEqual(set(result["costs"].values()), {0})
        replay(self, self.model, "wait", result)
        with self.assertRaises(Limit):
            emit_resilience(self.model, "wait", result["policy"], failures=5, cost=0)
        for k in (-1, True, 6, 0.5):
            with self.assertRaises(ValueError):
                resilience(self.model, "release", failures=k)
        with self.assertRaises(ValueError):
            resilience(self.model, "unknown", failures=0)
        with self.assertRaises(ValueError):
            resilience(self.model, "release", failures=0, budget=False)
        with self.assertRaises(Limit):
            resilience(self.model, "release", failures=1, limit=1)

    def test_corrupt_policy_or_price(self):
        for mutate in [
            lambda t: t.pop("unavailable"),
            lambda t: t.update(extra=1),
            lambda t: t["0"].update(read="r4"),
            lambda t: t["1"].update(verdict="allow"),
            lambda t: t["unavailable"].update(unavailable=t["1"]),
        ]:
            tree = copy.deepcopy(self.report["policy"])
            mutate(tree)
            with self.assertRaises(ValueError):
                verify_resilient_policy(self.model, "release", tree, failures=1, cost=4)
        for cost in (True, 3, 5):
            with self.assertRaises(ValueError):
                verify_resilient_policy(
                    self.model, "release", self.report["policy"], failures=1, cost=cost
                )

    def test_cli(self):
        base = ["resilience", str(FIVE), "release", "--failures", "1"]
        for args, expected in [
            ([], 0),
            (["--budget", "3"], 1),
            (["--budget", "3", "--format", "antt"], 1),
            (["--format", "antt"], 0),
            (["--budget", "-1"], 2),
        ]:
            out = io.StringIO()
            with (
                contextlib.redirect_stdout(out),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(base + args), expected)
            if "antt" in args:
                self.assertEqual(
                    out.getvalue(),
                    "" if expected else (ROOT / "examples/five.antt").read_text(),
                )
            elif expected != 2:
                self.assertEqual(
                    json.loads(out.getvalue())["policy"], self.report["policy"]
                )


class SymmetryTests(unittest.TestCase):
    def test_large_contract(self):
        # A shortcut needs all three reads. The fallback needs two of four
        # shared checks and any intact pair. Two columns may be lost.
        from itertools import product

        losses = list(combinations(range(6, 10), 3)) + list(
            product(range(10, 12), range(12, 14), range(14, 16))
        )
        lines = [f"read r{i} 1" for i in range(16)] + [
            "case base 0000000000000000 -> permit"
        ]
        for a, b, extra in product(range(3), range(3, 6), losses):
            bits = "".join("1" if j in (a, b, *extra) else "0" for j in range(16))
            lines.append(f"case n{len(lines)} {bits} -> reject")
        model = parse("\n".join(lines))
        result = resilience(model, "permit", failures=2)
        self.assertEqual(
            result["costs"],
            dict(nominal=3, announced=4, hidden=7, best_replan=10, worst_replan=10),
        )
        self.assertEqual(len(result["first_reads"]), 16)
        self.assertLessEqual(result["search"]["mixed_states"], 9756)
        self.assertEqual(len(replay(self, model, "permit", result)), 14933)

    def test_exchanges_must_preserve_verdict_and_price(self):
        for price in (1, 2):
            model = parse(
                f"read x 1\nread y {price}\ncase p 01 -> allow\ncase m 10 -> unused"
            )
            self.assertEqual(
                resilience(model, "allow", failures=1)["search"]["interchangeable"], []
            )
        model = parse("read x 1\nread y 2\ncase p 00 -> allow\ncase n 11 -> deny")
        self.assertEqual(
            resilience(model, "allow", failures=1)["search"]["interchangeable"], []
        )
