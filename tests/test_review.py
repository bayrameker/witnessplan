# SPDX-License-Identifier: AGPL-3.0-only
import json
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from witnessplan import parse, review, synthesize, verify, verify_review
from witnessplan.reporting import render

ROOT = Path(__file__).resolve().parents[1]


def fixture(name):
    return parse((ROOT / "examples" / (name + ".wp")).read_text())


class ReviewTests(unittest.TestCase):
    def test_repair_and_replay(self):
        old, new = fixture("dispatch"), fixture("dispatch_stale")
        r = review(old, new)
        self.assertEqual((r["gate"], r["failed"]), ("block", 1))
        case = r["cases"][-1]
        self.assertEqual(case["issues"], ["disallowed_action"])
        self.assertEqual(case["current"]["action"], "retry")
        self.assertEqual(case["candidate"]["action"], "use_receipt")
        self.assertEqual((r["current_cost"], r["candidate"]["worst_cost"]), (6, 11))
        with patch("witnessplan.reviews.synthesize", side_effect=AssertionError):
            self.assertEqual(verify_review(old, new, r), "block")
        fixed = review(new, new, r["candidate"])
        self.assertEqual(fixed["gate"], "pass")
        verify(new, r["candidate"], optimal=True)

    def test_renamed_read_missing_only_on_reached_path(self):
        updated = parse("read lookup_hit 1\ncase x 1 -> use_receipt\ncase y 0 -> retry")
        result = review(fixture("dispatch_before"), updated)
        self.assertIsNone(result["current_cost"])
        self.assertFalse(result["cases"][0]["issues"])
        y = result["cases"][1]
        self.assertEqual(y["current"]["missing"], "attempt_closed")
        self.assertEqual(y["issues"], ["missing_read"])
        self.assertEqual(y["candidate"]["action"], "retry")

    def test_impossible_contract_no_replacement(self):
        old, new = fixture("subscriber"), fixture("blind")
        r = review(old, new)
        self.assertEqual(r["candidate"]["status"], "impossible")
        self.assertTrue(all(x["candidate"] is None for x in r["cases"]))
        self.assertEqual(r["gate"], "block")
        self.assertIn("missing", render(r, "markdown"))
        self.assertIn("intact", render(r, "markdown"))
        self.assertEqual(verify_review(old, new, r), "block")

    def test_repricing_and_budget(self):
        old = parse("read a 1\nread b 3\ncase x 00 -> m\ncase y 11 -> n")
        new = parse("read b 3\nread a 7\ncase x 00 -> m\ncase y 11 -> n")
        r = review(old, new, budget=3)
        self.assertEqual((r["current_cost"], r["candidate"]["worst_cost"]), (7, 3))
        self.assertEqual(r["failed"], 2)
        self.assertEqual(r["cases"][0]["issues"], ["budget_exceeded"])
        self.assertEqual(review(old, new, budget=7)["gate"], "pass")
        with self.assertRaises(ValueError):
            verify_review(old, new, r, budget=7)
        with self.assertRaises(ValueError):
            review(old, new, budget=True)

    def test_exact_baseline_matters(self):
        old = parse("read a 1\ncase x 1 -> m n")
        new = parse("read a 1\ncase x 1 -> n")
        cert = synthesize(old)
        cert["tree"]["act"] = "n"
        r = review(old, new, cert, budget=0)
        self.assertEqual(r["gate"], "pass")
        with self.assertRaises(ValueError):
            verify_review(old, new, r, policy=synthesize(old), budget=0)
        with self.assertRaises(ValueError):
            review(fixture("blind"), new)

    def test_tampering(self):
        old, new = fixture("dispatch"), fixture("dispatch_stale")
        for path, value in [
            (["failed"], True),
            (["gate"], "pass"),
            (["current_cost"], 6.0),
            (["cases", 4, "issues"], []),
            (["cases", 4, "current", "path", 0, "value"], True),
            (["candidate", "worst_cost"], 1),
            (["candidate", "lower_bound"], {}),
            (["cases", 4, "candidate", "action"], "retry"),
            (["extra"], "oops"),
        ]:
            r = deepcopy(review(old, new))
            node = r
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            with self.assertRaises(ValueError, msg=path):
                verify_review(old, new, r)

    def test_cli_reports(self):
        models = ["examples/dispatch.wp", "examples/dispatch_stale.wp"]

        def cli(*args, source=""):
            return subprocess.run(
                [sys.executable, "-m", "witnessplan", *args],
                cwd=ROOT,
                input=source,
                text=True,
                capture_output=True,
            )

        for fmt in ("markdown", "json", "html"):
            p = cli("review", *models, "--format", fmt)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn("stale_receipt", p.stdout)
            self.assertNotIn(str(ROOT), p.stdout)
            if fmt == "json":
                raw = p.stdout
        checked = cli("check-review", *models, "-", source=raw)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(
            json.loads(checked.stdout), {"verified": "review", "gate": "block"}
        )
        with tempfile.TemporaryDirectory() as folder:
            policy = Path(folder) / "policy.json"
            policy.write_text(json.dumps(json.loads(raw)["candidate"]))
            self.assertEqual(
                cli("review", models[1], models[1], "--policy", str(policy)).returncode,
                0,
            )
        self.assertEqual(cli("review", *models, "--budget", "-1").returncode, 2)

    def test_removed_case_reported_even_on_pass(self):
        r = review(fixture("dispatch_stale"), fixture("dispatch"))
        self.assertEqual(r["gate"], "pass")
        self.assertEqual(r["removed"], ["stale_receipt"])
        self.assertIn("stale_receipt", render(r, "markdown"))
        self.assertEqual(r["added"], [])

    def test_known_bad_budget_cannot_be_fixed_by_search(self):
        r = review(fixture("dispatch"), fixture("dispatch_stale"), budget=10)
        self.assertIn("No policy fits the budget", render(r, "markdown"))
        self.assertEqual(r["candidate"]["worst_cost"], 11)
        self.assertEqual(
            verify_review(fixture("dispatch"), fixture("dispatch_stale"), r, budget=10),
            "block",
        )

    def test_compare_agrees_for_every_example_pair_with_a_baseline(self):
        from witnessplan import compare

        models = [parse(p.read_text()) for p in (ROOT / "examples").glob("*.wp")]
        for before in models:
            baseline = synthesize(before)
            if baseline["status"] != "policy":
                continue
            for after in models:
                summary = compare(before, after, baseline)
                report = review(before, after, baseline)
                self.assertEqual(report["gate"] == "pass", summary["compatible"])
                self.assertEqual(report["current_cost"], summary["replayed_worst_cost"])
                self.assertEqual(
                    [x["name"] for x in report["cases"] if x["issues"]],
                    [x["case"] for x in summary["failures"]],
                )
                self.assertEqual(
                    verify_review(before, after, report, policy=baseline),
                    report["gate"],
                )

    def test_portable_report_contains_the_checked_record(self):
        from scripts.build_zipapp import build

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "witnessplan.pyz"
            build(target)
            old, new = [
                ROOT / "examples" / (name + ".wp")
                for name in ("dispatch", "dispatch_stale")
            ]
            result = subprocess.run(
                [sys.executable, target, "review", old, new, "--format", "html"],
                text=True,
                capture_output=True,
                cwd=folder,
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            raw = result.stdout.split("const report=", 1)[1].split(";\n", 1)[0]
            self.assertEqual(
                verify_review(
                    fixture("dispatch"), fixture("dispatch_stale"), json.loads(raw)
                ),
                "block",
            )
