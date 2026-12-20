# SPDX-License-Identifier: AGPL-3.0-only
"""Retained labels, cross-process behavior, optimality and adversarial edits."""

from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from examples.pooled_lab import study as pooled
from examples.handoff_lab import study as handoff
from examples.restart_lab import (
    LABEL,
    REVISION,
    MODEL,
    OPTIONS,
    apply_once,
    evaluate,
    experiment,
)
from examples.retention_oracle import oracle, sample, study
from witnessplan import Limit, RecoveryPlan, main, parse, retain, verify_retention

ROOT = Path(__file__).resolve().parents[1]


def fixture(name):
    return json.loads((ROOT / "docs" / "results" / (name + ".json")).read_text())


class Retention(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = retain(MODEL, "retry", **OPTIONS)

    def test_joint_early_cost_and_message_limit(self):
        self.assertEqual(handoff(), fixture("handoff"))

    def test_shared_receipts_and_weighted_packing(self):
        results = pooled()
        self.assertEqual(results, fixture("pooled"))
        self.assertEqual(len(results["lost_reader_witnesses"]), 7)
        self.assertEqual(
            [x["messages_by_budget_1_to_8"][2] for x in results["six_shards"]], [3, 6]
        )

    def test_pairwise_separation_is_insufficient(self):
        self.assertEqual(MODEL, parse((ROOT / "examples/routes.wp").read_text()))
        self.assertEqual(self.plan["messages"], 3)
        self.assertEqual(self.plan["bits"], 2)
        blocked = {e["mask"] for e in self.plan["blocked"]}
        self.assertEqual(blocked, {mask for mask in range(64) if mask.bit_count() == 3})
        self.assertTrue(all(g["cost"] == 3 for g in self.plan["groups"]))
        for cap, n, b in [(1, None, None), (2, 6, 3), (4, 2, 1), (7, 1, 0)]:
            p = retain(MODEL, "retry", **dict(OPTIONS, budget=cap))
            self.assertEqual((p["messages"], p["bits"]), (n, b))

    def test_unanimous_denial_and_single_value(self):
        m = parse("read a 1\ncase yes 0 -> go\ncase no 1 -> wait")
        opts = dict(before=["a"], budget=0)
        plan = retain(m, "go", **opts)
        runner = RecoveryPlan(m, "go", plan, **opts)
        for k, result in [(0, "allow"), (1, "deny")]:
            trace = runner.recover(
                runner.encode({"a": k}), None, snapshot="id", closed=True
            )
            self.assertEqual(trace["next"], {"act": result})
        self.assertEqual(retain(m, "go", before=[], budget=1)["bits"], 0)
        blocked = retain(m, "go", before=[], budget=0)
        self.assertEqual(blocked["status"], "impossible")
        blocked["blocked"] = []
        with self.assertRaises(ValueError):
            verify_retention(m, "go", blocked, before=[], budget=0)

    def test_no_capture_for_a_permanently_lost_label(self):
        m = parse("read a 1\nread b 1\ncase yes 00 -> go\ncase no 00 -> wait")
        p = retain(m, "go", before=["a"], budget=100)
        self.assertIsNone(p["messages"])
        with self.assertRaises(ValueError):
            RecoveryPlan(m, "go", p, before=["a"], budget=100)

    def test_changed_certificates(self):
        for edit in [
            lambda r: r.update(bits=1),
            lambda r: r.update(budget=4),
            lambda r: r.update(failures=True),
            lambda r: r["values"].reverse(),
            lambda r: r["groups"][0].update(mask=r["groups"][1]["mask"]),
            lambda r: r["groups"][0].update(cost=0),
            lambda r: r["groups"][0]["policy"].pop("unavailable"),
            lambda r: r["lower"].__setitem__(-1, 4),
            lambda r: r["lower"].__setitem__(1, False),
            lambda r: r["blocked"].clear(),
            lambda r: r["blocked"][0]["proof"]["lower_bound"].clear(),
            lambda r: r["blocked"][0].update(mask=3),
        ]:
            modified = deepcopy(self.plan)
            edit(modified)
            with self.assertRaises(ValueError):
                verify_retention(MODEL, "retry", modified, **OPTIONS)

    def test_missing_early_input_and_failed_resume(self):
        data = deepcopy(self.plan)
        runner = RecoveryPlan(MODEL, "retry", data, **OPTIONS)
        data["groups"].clear()
        for v in [
            {},
            {"high": 0, "middle": True, "low": 0},
            {"high": 1, "middle": 1, "low": 1},
        ]:
            with self.assertRaises(ValueError):
                runner.encode(v)
        tag = runner.encode(dict(high=0, middle=1, low=1))
        for bad in [None, "0", False, 3, -1]:
            self.assertEqual(
                runner.recover(bad, None, snapshot="x", closed=True)["next"],
                {"stop": "invalid_tag"},
            )
        self.assertEqual(
            runner.recover(tag, None, snapshot="x", closed=False)["next"],
            {"stop": "attempt_open"},
        )
        for value, stop, spent in [
            (("y", 1), "snapshot_changed", 1),
            (("x", None), "failure_limit_exceeded", 2),
        ]:
            t = runner.recover(tag, lambda key: value, snapshot="x", closed=True)
            self.assertEqual(t["next"], {"stop": stop})
            self.assertEqual(t["spent"], spent)
        with self.assertRaises(ValueError):
            runner.recover(tag, lambda key: ("x", False), snapshot="x", closed=True)

    def test_explicit_worlds_and_partitions(self):
        self.assertEqual(study(), fixture("retention-oracle"))
        source, keys = sample(27)
        model = parse(source)
        m = retain(model, "go", before=keys[::-1], budget=4, failures=1)
        self.assertEqual(
            m["messages"], oracle(model, "go", before=keys, budget=4, failures=1)
        )

    def test_foreign_verdict_cannot_be_paired_with_the_stored_tag(self):
        plan = RecoveryPlan(MODEL, "retry", self.plan, **OPTIONS)
        tag = plan.encode({"high": 0, "middle": 0, "low": 0})
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE orders(shard INTEGER)")
        db.execute(
            "CREATE TABLE recovery(intent TEXT, policy TEXT, tag INTEGER, state TEXT)"
        )
        with db:
            db.execute(
                "INSERT INTO recovery VALUES (?,?,?,'closed')", (LABEL, REVISION, tag)
            )
            db.execute("INSERT INTO orders VALUES (0)")
        wrong = evaluate(db, plan, (tag + 1) % 3, closed=True)
        self.assertEqual(wrong["next"], {"act": "allow"})
        with patch("examples.restart_lab.installed", return_value=plan):
            with self.assertRaises(TypeError):
                apply_once(db, wrong, tag)
            self.assertFalse(apply_once(db, tag=tag))
            self.assertFalse(apply_once(db, tag=(tag + 1) % 3))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM orders").fetchone(), (1,))
            self.assertEqual(
                db.execute("SELECT state FROM recovery").fetchone(), ("closed",)
            )

    def test_writer_termination_and_guarded_retry(self):
        self.assertEqual(experiment(), fixture("restart"))

    def test_cli_and_limit(self):
        args = [
            str(ROOT / "examples/routes.wp"),
            "retry",
            "--before",
            "high",
            "--before",
            "middle",
            "--before",
            "low",
            "--failures",
            "1",
            "--budget",
            "3",
        ]
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["retain", *args]), 0)
        self.assertEqual(json.loads(out.getvalue()), self.plan)
        for raw, code in [(out.getvalue(), 0), ('{"bad":1,"bad":2}', 2)]:
            with patch("sys.stdin", StringIO(raw)), redirect_stderr(StringIO()):
                self.assertEqual(
                    main(["check-retention", *args[:2], "-", *args[2:]]), code
                )
        m = parse(
            "\n".join(
                [f"read a{i} 1" for i in range(4)]
                + [f"case v{i} {i:04b} -> go" for i in range(11)]
            )
        )
        with self.assertRaises(Limit):
            retain(m, "go", before=m.reads, budget=0)
