# SPDX-License-Identifier: AGPL-3.0-only
import json
import subprocess
import sys
import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path
from unittest.mock import patch

from witnessplan import assess, parse, plan, verify_decision

ROOT = Path(__file__).resolve().parents[1]
MODEL = parse((ROOT / "examples/deploy.wp").read_text())
SCOPE = {"snapshot": "release-7.rev-b"}
KNOWN = {"tests_passed": 1, "approval_seen": 1}


class DecisionTests(unittest.TestCase):
    def test_specific_proposal_despite_common_fallback(self):
        self.assertEqual(plan(MODEL, KNOWN)["next"], {"act": "hold"})
        r = assess(MODEL, "deploy", KNOWN, **SCOPE)
        self.assertEqual(r["verdict"], "unresolved")
        self.assertEqual(r["next"], {"read": "approval_matches"})
        self.assertEqual(r["permits"], ["approved"])
        self.assertEqual(r["forbids"], ["stale"])
        self.assertIs(verify_decision(MODEL, "deploy", KNOWN, r, **SCOPE), False)
        self.assertEqual(assess(MODEL, "hold", {}, **SCOPE)["verdict"], "allow")

    def test_decisive_basis_and_necessity(self):
        for value, verdict in [(1, "allow"), (0, "deny")]:
            evidence = dict(KNOWN, approval_matches=value)
            r = assess(MODEL, "deploy", evidence, **SCOPE)
            self.assertEqual(r["verdict"], verdict)
            self.assertEqual(
                r["basis"]["facts"],
                {"tests_passed": 1, "approval_matches": 1}
                if value
                else {"approval_matches": 0},
            )
            self.assertIs(
                verify_decision(MODEL, "deploy", evidence, r, **SCOPE), bool(value)
            )
            for fact in r["basis"]["facts"]:
                smaller = r["basis"]["facts"].copy()
                del smaller[fact]
                self.assertEqual(
                    assess(MODEL, "deploy", smaller, **SCOPE)["verdict"], "unresolved"
                )

    def test_no_vacuous_allow(self):
        given = {"approval_seen": 0, "approval_matches": 1}
        r = assess(MODEL, "hold", given, **SCOPE)
        self.assertEqual(r["verdict"], "outside_model")
        self.assertIs(verify_decision(MODEL, "hold", given, r, **SCOPE), False)

    def test_unavailable_and_budget(self):
        for flags, reason in [
            ({"without": ["approval_matches"]}, "insufficient_evidence"),
            ({"budget": 2}, "budget_exceeded"),
        ]:
            r = assess(MODEL, "deploy", KNOWN, **SCOPE, **flags)
            self.assertEqual(r["next"], {"stop": reason})
            self.assertEqual(r["verdict"], "unresolved")
            self.assertIs(
                verify_decision(MODEL, "deploy", KNOWN, r, **SCOPE, **flags), False
            )

    def test_replay_does_not_search(self):
        r = assess(MODEL, "deploy", KNOWN, **SCOPE)
        with patch("witnessplan.decisions.synthesize", side_effect=AssertionError):
            self.assertFalse(verify_decision(MODEL, "deploy", KNOWN, r, **SCOPE))

    def test_external_scope_and_strict_types(self):
        r = assess(MODEL, "deploy", KNOWN, **SCOPE)
        for action, given, opts in [
            ("hold", KNOWN, SCOPE),
            ("deploy", KNOWN, {"snapshot": "release-7.rev-c"}),
            ("deploy", KNOWN, dict(SCOPE, budget=3)),
            ("deploy", KNOWN, dict(SCOPE, without=["approval_matches"])),
            ("deploy", {"tests_passed": 1}, SCOPE),
            ("deploy", dict(KNOWN, approval_seen=True), SCOPE),
        ]:
            with self.assertRaises(ValueError):
                verify_decision(MODEL, action, given, r, **opts)
        for action, opts in [
            ("delete", SCOPE),
            ("deploy", {"snapshot": " "}),
            ("deploy", dict(SCOPE, budget=False)),
        ]:
            with self.assertRaises(ValueError):
                assess(MODEL, action, KNOWN, **opts)

    def test_forged_records(self):
        for evidence, path, value in [
            (KNOWN, ["verdict"], "allow"),
            (KNOWN, ["next"], {"act": "deploy"}),
            (KNOWN, ["forbids"], []),
            (KNOWN, ["certificate", "worst_cost"], 1),
            (KNOWN, ["given", "tests_passed"], True),
            (KNOWN, ["extra"], 0),
            (dict(KNOWN, approval_matches=1), ["basis", "facts", "approval_seen"], 1),
            (
                dict(KNOWN, approval_matches=1),
                ["basis", "necessary", "tests_passed"],
                "approved",
            ),
            (dict(KNOWN, approval_matches=1), ["basis", "facts", "tests_passed"], True),
        ]:
            r = deepcopy(assess(MODEL, "deploy", evidence, **SCOPE))
            node = r
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            with self.assertRaises(ValueError, msg=str(path)):
                verify_decision(MODEL, "deploy", evidence, r, **SCOPE)

    def test_all_action_sets_and_partial_observations(self):
        for actions in product(("x", "y", "x y"), repeat=4):
            model = parse(
                "read a 2\nread b 3\n"
                + "\n".join(f"case c{i} {i:02b} -> {v}" for i, v in enumerate(actions))
            )
            for action in set(" ".join(actions).split()):
                for flags in product(("?", "-", "0", "1"), repeat=2):
                    given = {k: int(f) for k, f in zip(model.reads, flags) if f in "01"}
                    opts = dict(
                        SCOPE,
                        without=[k for k, f in zip(model.reads, flags) if f == "-"],
                    )
                    remaining = [
                        row
                        for row in model.cases
                        if all(v in ("?", "-", bit) for v, bit in zip(flags, row.bits))
                    ]
                    ok = [action in row.actions for row in remaining]
                    expected = (
                        "allow" if all(ok) else "deny" if not any(ok) else "unresolved"
                    )
                    r = assess(model, action, given, **opts)
                    self.assertEqual(r["verdict"], expected)
                    self.assertIs(
                        verify_decision(
                            model, action, given, json.loads(json.dumps(r)), **opts
                        ),
                        expected == "allow",
                    )

    def test_cli_exit_codes(self):
        def run(cmd, given, record=None):
            return subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "witnessplan",
                    cmd,
                    "examples/deploy.wp",
                    "deploy",
                    *(["-"] if record is not None else []),
                    "--snapshot",
                    "b",
                    "--given",
                    json.dumps(given),
                ],
                input=record,
                cwd=ROOT,
                text=True,
                capture_output=True,
            )

        for extra, code in [
            ({}, 1),
            ({"approval_matches": 0}, 1),
            ({"approval_matches": 1}, 0),
        ]:
            given = KNOWN | extra
            p = run("assess", given)
            self.assertEqual(p.returncode, code, p.stderr)
            checked = run("check-decision", given, p.stdout)
            self.assertEqual(checked.returncode, code, checked.stderr)
            self.assertEqual(
                run("check-decision", given, '{"verdict":"allow"}').returncode, 2
            )

    def test_published_decision_records(self):
        from examples.decision_lab import capture

        data = capture()
        self.assertEqual(len(data["records"]), 768)
        for key, name in [("deploy/111/5", "allow"), ("deploy/11?/5", "unresolved")]:
            saved = json.loads(
                (ROOT / "docs" / "results" / (name + ".json")).read_text()
            )
            self.assertEqual(data["records"][key], saved)

    def test_never_use_reduced_basis_to_hide_contradictory_evidence(self):
        complete = dict(KNOWN, approval_matches=1)
        record = assess(MODEL, "deploy", complete, **SCOPE)
        record["given"]["approval_seen"] = 0
        with self.assertRaises(ValueError):
            verify_decision(MODEL, "deploy", record["given"], record, **SCOPE)

    def test_observational_collision_despite_allowed_fallback(self):
        model = parse("read a 1\ncase safe 1 -> publish wait\ncase unknown 1 -> wait")
        r = assess(model, "publish", {"a": 1}, **SCOPE)
        self.assertEqual(r["verdict"], "unresolved")
        self.assertEqual(r["next"], {"stop": "insufficient_evidence"})
        self.assertEqual(r["certificate"]["cases"], ["safe", "unknown"])
        self.assertFalse(verify_decision(model, "publish", {"a": 1}, r, **SCOPE))

    def test_forged_action_classifier(self):
        report = assess(MODEL, "deploy", KNOWN, **SCOPE)
        report["certificate"]["tree"]["0"] = {"act": "allow"}
        with self.assertRaises(ValueError):
            verify_decision(MODEL, "deploy", KNOWN, report, **SCOPE)
