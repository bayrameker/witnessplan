# SPDX-License-Identifier: AGPL-3.0-only
"""Budgeted repairs, schedule collisions, negative controls and real WAL reads."""

from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import unittest

from examples.incident_lab import SPEC, INSTALLED, MODEL, LABEL, trial
from examples.incident_oracle import check, sample
from witnessplan import (
    Limit,
    diagnose,
    parse,
    main,
    overlap_incidents,
    run_incident,
    verify_incident_policy,
    resilience,
)

ROOT = Path(__file__).resolve().parents[1]
ER = ROOT / "examples"
STATUS = parse((ER / "status.wp").read_text())
STATUS_SPEC = json.loads((ER / "status-incidents.json").read_text())


class IncidentTests(unittest.TestCase):
    def test_exact_upgrade_thresholds(self):
        for schedule, level, setup, added in [
            (SPEC, 6, 6, list(INSTALLED)),
            (overlap_incidents(MODEL, "retry", SPEC), 7, 15, ["journal", *INSTALLED]),
        ]:
            short = diagnose(MODEL, "retry", schedule, budget=level - 1)
            self.assertIsNone(short["recommendation"])
            self.assertEqual(short["over_budget_alternative"]["cost"], level)
            good = diagnose(MODEL, "retry", schedule, budget=level)
            self.assertEqual(good["current"]["status"], "impossible")
            self.assertEqual(
                good["current"]["conflict"]["identical_replies"],
                dict.fromkeys(MODEL.reads, 0),
            )
            proposal = good["recommendation"]
            self.assertEqual(
                (proposal["add"], proposal["cost"], proposal["setup"]),
                (added, level, setup),
            )
            verify_incident_policy(
                MODEL,
                "retry",
                schedule,
                proposal["policy"],
                installed=added,
                cost=level,
            )
            with self.assertRaises(ValueError):
                verify_incident_policy(
                    MODEL, "retry", schedule, proposal["policy"], cost=level
                )

    def test_upgrade_can_break_an_interface(self):
        def run(installed, guard=False):
            return diagnose(
                STATUS, "retry", STATUS_SPEC, installed=installed, guard_upgrades=guard
            )

        initial = run([])
        self.assertEqual(initial["current"]["cost"], 2)
        witness = initial["current"]["future_conflict"]
        self.assertEqual(witness["add"], ["heartbeat"])
        self.assertEqual(run(["heartbeat"])["current"]["conflict"], witness["conflict"])
        strict = run([], True)
        self.assertEqual(strict["current"]["status"], "fragile")
        self.assertEqual(strict["recommendation"]["add"], ["accepted"])
        self.assertIsNone(run(["accepted"])["current"]["future_conflict"])
        self.assertEqual(run(["accepted", "heartbeat"])["current"]["cost"], 1)

    def test_snapshot_and_overlap_guardrails(self):
        s = overlap_incidents(MODEL, "retry", SPEC)
        self.assertEqual(len(SPEC["incidents"]), 5)
        self.assertEqual(len(s["incidents"]), 9)
        weak = diagnose(MODEL, "retry", SPEC, installed=INSTALLED)["current"]
        with self.assertRaises(ValueError):
            verify_incident_policy(
                MODEL, "retry", s, weak["policy"], installed=INSTALLED, cost=6
            )
        fitted = (*INSTALLED, "journal")
        tree = diagnose(MODEL, "retry", s, installed=fitted)["current"]["policy"]

        def run(callback, cap=7):
            return run_incident(
                MODEL,
                "retry",
                s,
                tree,
                callback,
                installed=fitted,
                cost=7,
                snapshot=LABEL,
                budget=cap,
            )

        self.assertEqual(run(lambda *a: self.fail(a), 6)["spent"], 0)
        self.assertEqual(
            run(lambda *a: ("older", 0))["next"], {"stop": "snapshot_changed"}
        )
        self.assertEqual(
            run(lambda *a: (LABEL, None))["next"], {"stop": "outside_model"}
        )
        with self.assertRaises(ValueError):
            run(lambda *a: (LABEL, False))
        corrupt = deepcopy(tree)
        corrupt["1"] = {"verdict": "allow"}
        with self.assertRaises(ValueError):
            verify_incident_policy(MODEL, "retry", s, corrupt, installed=fitted, cost=7)

    def test_genuine_stale_success_and_lost_response(self):
        posted = next(r for r in MODEL.cases if r.name == "new_only")
        old = resilience(MODEL, "retry", failures=1)
        blind = trial(posted, None, "resilient", old, behind=("new_store",))
        self.assertEqual(blind["orders"], 2)
        self.assertTrue(all(e["value"] == 0 for e in blind["events"]))
        strong = diagnose(MODEL, "retry", SPEC, installed=INSTALLED)["current"]

        def decide(read):
            return run_incident(
                MODEL,
                "retry",
                SPEC,
                strong["policy"],
                read,
                installed=INSTALLED,
                cost=6,
                snapshot=LABEL,
                budget=6,
            )

        checked = trial(
            posted, None, "upgraded", strong, behind=("new_store",), decide=decide
        )
        self.assertEqual(checked["orders"], 1)
        self.assertFalse(checked["retried"])

    def test_limits_and_malformed_inputs(self):
        for item in (
            {"down": ["bad"]},
            {"maybe": []},
            {"down": ["journal"], "may_miss": ["journal"]},
            {"down": "journal"},
        ):
            with self.assertRaises(ValueError):
                diagnose(MODEL, "retry", dict(incidents={"bad": item}, upgrades={}))
        for invalid in (["bad"], ["journal", "journal"]):
            with self.assertRaises(ValueError):
                diagnose(MODEL, "retry", SPEC, installed=invalid)
        with self.assertRaises(Limit):
            diagnose(MODEL, "retry", SPEC, limit=1)
        with self.assertRaises(ValueError):
            diagnose(MODEL, "retry", SPEC, budget=True)
        for fld in ("setup", "cost", "down_in"):
            bad = deepcopy(SPEC)
            bad["upgrades"]["journal"][fld] = False
            with self.assertRaises(ValueError):
                diagnose(MODEL, "retry", bad)
        fixed = parse("read a 1\ncase left 0 -> retry\ncase right 0 -> wait")
        report = diagnose(
            fixed, "retry", dict(incidents={}, upgrades={"a": {"cost": 1, "setup": 1}})
        )
        self.assertIsNone(report["recommendation"])

    def test_cli_fails_until_the_upgrade_is_live(self):
        for extra, status, name in [
            ([], 1, "incident"),
            (["--overlap", "--budget", "7"], 1, "overlap-plan"),
            (["--installed", "legacy_index", "--installed", "new_store"], 0, None),
        ]:
            out = StringIO()
            args = [
                "diagnose",
                str(ER / "order.wp"),
                "retry",
                str(ER / "order-incidents.json"),
            ]
            with redirect_stdout(out), redirect_stderr(StringIO()):
                code = main(
                    args + (extra if "--budget" in extra else ["--budget", "6", *extra])
                )
            self.assertEqual(code, status)
            if name:
                self.assertEqual(
                    json.loads(out.getvalue()),
                    json.loads((ROOT / "docs/results" / (name + ".json")).read_text()),
                )

    def test_independent_expansion(self):
        self.assertEqual(check(STATUS, "retry", STATUS_SPEC)["fragile"], 1)
        self.assertEqual(check(MODEL, "retry", SPEC)["impossible"], 5)
        self.assertEqual(
            check(MODEL, "retry", overlap_incidents(MODEL, "retry", SPEC))[
                "impossible"
            ],
            13,
        )
        for seed in range(24):
            check(*sample(seed))


class SavedPolicyTests(unittest.TestCase):
    def test_full_policy_matrix(self):
        from examples.policy_matrix import matrix

        rows = matrix()
        self.assertEqual(
            rows, json.loads((ROOT / "docs/results/policy-matrix.json").read_text())
        )
        self.assertEqual(len(rows), 48)
        for label, floor in [("resilient", 18), ("upgraded", 16), ("overlap", 15)]:
            working = [
                x["setup"]
                for x in rows
                if x["policy"] == label and x["audit"]["passes"]
            ]
            self.assertEqual(min(working), floor)
        for x in rows:
            if x["setup"] == 15 and x["audit"]["installed"] == [
                "journal",
                "legacy_index",
                "new_store",
            ]:
                self.assertEqual(x["duplicates"], 0 if x["policy"] == "overlap" else 2)

    def test_shortest_failure_missing_branch_and_price(self):
        from witnessplan import audit_incident_policy

        tree = {
            "read": "legacy_index",
            "0": {"verdict": "deny"},
            "1": {"verdict": "allow"},
        }
        result = audit_incident_policy(MODEL, "retry", SPEC, tree, budget=0)
        self.assertFalse(result["passes"])
        self.assertEqual(result["over_budget"], 75)
        self.assertEqual(result["outcomes"]["missing_branch"], 6)
        self.assertEqual(result["outcomes"]["false_deny"], 5)
        self.assertEqual(
            set(result["witnesses"]),
            {"missing_branch", "false_deny", "false_allow", "over_budget"},
        )
        self.assertEqual(
            result["witnesses"]["missing_branch"]["events"][0]["value"], None
        )
        for invalid in [
            dict(tree, unavailable=tree),
            dict(tree, dormant={}),
            {},
            {"verdict": "wait"},
        ]:
            with self.assertRaises(ValueError):
                audit_incident_policy(MODEL, "retry", SPEC, invalid)

    def test_cli_changes_routes_without_trusting_recorded_claims(self):
        from unittest.mock import patch

        args = [
            "check-incidents",
            str(ER / "order.wp"),
            "retry",
            str(ER / "order-incidents.json"),
            "-",
            "--overlap",
            "--budget",
            "7",
        ]
        for key in (*INSTALLED, "journal"):
            args.extend(["--installed", key])
        data = resilience(MODEL, "retry", failures=1)
        data["costs"]["hidden"] = 0
        out = StringIO()
        with patch("sys.stdin", StringIO(json.dumps(data))), redirect_stdout(out):
            self.assertEqual(main(args), 1)
        report = json.loads(out.getvalue())
        self.assertEqual(report["outcomes"]["false_allow"], 1)
        self.assertEqual(report["max_cost"], 6)
        self.assertEqual(report["labeled_views"], 72)
        ok = diagnose(
            MODEL,
            "retry",
            overlap_incidents(MODEL, "retry", SPEC),
            installed=(*INSTALLED, "journal"),
        )
        for data, code in [
            (ok, 0),
            (dict(ok, action="hold"), 2),
            (dict(ok, current={}), 2),
            ({"verdict": "deny"}, 1),
        ]:
            with (
                patch("sys.stdin", StringIO(json.dumps(data))),
                redirect_stdout(StringIO()),
                redirect_stderr(StringIO()),
            ):
                self.assertEqual(main(args), code)
