# SPDX-License-Identifier: AGPL-3.0-only
import json
import subprocess
import sys
import unittest
from copy import deepcopy
from itertools import combinations, product
from pathlib import Path
from unittest.mock import patch

from witnessplan import audit, parse, restrict, verify_audit

ROOT = Path(__file__).resolve().parents[1]


def fixture(name):
    return parse((ROOT / "examples" / (name + ".wp")).read_text())


class AuditTests(unittest.TestCase):
    def test_backup_becomes_required(self):
        scope = {"lookup_hit": 0, "attempt_closed": 1}
        first = restrict(fixture("dispatch"), scope)
        second = restrict(fixture("dispatch_stale"), scope)
        a, b = audit(first), audit(second)
        self.assertEqual(a["sufficient"], [["receipt_exists"], ["audit_receipt"]])
        self.assertEqual(b["sufficient"], [["audit_receipt"]])
        self.assertEqual(a["cuts"][0]["without"], ["receipt_exists", "audit_receipt"])
        self.assertEqual(b["cuts"][0]["without"], ["audit_receipt"])
        self.assertEqual(
            b["cuts"][0]["conflict"]["cases"], ["never_accepted", "stale_receipt"]
        )
        with self.assertRaises(ValueError):
            verify_audit(second, a)

    def test_three_way_conflict_when_both_reads_are_lost(self):
        m = parse(
            "read a 1\nread b 1\ncase p 00 -> x y\ncase q 01 -> y z\ncase r 10 -> x z"
        )
        a = audit(m)
        self.assertEqual(a["sufficient"], [["a"], ["b"]])
        self.assertEqual(len(a["cuts"][0]["conflict"]["cases"]), 3)
        verify_audit(m, a)

    def test_limits_of_information(self):
        for completed in (0, 1):
            m = restrict(fixture("blind"), {"completed": completed})
            a = audit(m)
            self.assertEqual(a["sufficient"], [] if completed else [[]])
            self.assertEqual(
                [x["without"] for x in a["cuts"]], [[]] if completed else []
            )
            verify_audit(m, a)
        with self.assertRaises(ValueError):
            audit(restrict(fixture("dispatch"), {"lookup_hit": 1, "attempt_closed": 0}))

    def test_incomplete_or_forged_claims(self):
        m = fixture("dispatch")
        a = audit(m)
        with patch("witnessplan.outages.conflict", side_effect=AssertionError):
            verify_audit(m, a)
        for key in ("sufficient", "cuts"):
            for edit in ("missing", "duplicate", "superset", "unknown", "wrong"):
                b = deepcopy(a)
                entries = b[key]
                if edit == "missing":
                    entries.pop()
                elif edit == "duplicate":
                    entries.append(entries[0])
                else:
                    names = entries[0] if key == "sufficient" else entries[0]["without"]
                    if edit == "superset":
                        names.append("lookup_hit")
                    if edit == "unknown":
                        names.append("unknown")
                    if edit == "wrong":
                        names.clear()
                with self.assertRaises(ValueError, msg=(key, edit)):
                    verify_audit(m, b)
        b = deepcopy(a)
        b["cuts"][0]["conflict"]["observations"] = "impossible"
        with self.assertRaises(ValueError):
            verify_audit(m, b)

    def test_exhaustive_three_action_oracle(self):
        # Directly enumerate one output per visible view, for all 7^4 contracts.
        actions = [set(c) for n in (1, 2, 3) for c in combinations("xyz", n)]
        bits = ["00", "01", "10", "11"]
        for allowed in product(actions, repeat=4):
            src = "read a 2\nread b 1\n" + "\n".join(
                f"case c{i} {b} -> {' '.join(sorted(options))}"
                for i, (b, options) in enumerate(zip(bits, allowed))
            )
            m = parse(src)
            result = audit(m)
            verify_audit(m, result)
            for cols in ([], ["a"], ["b"], ["a", "b"]):
                views = ["".join(b[m.reads.index(k)] for k in cols) for b in bits]
                keys = sorted(set(views))
                possible = any(
                    all(mapping[v] in options for v, options in zip(views, allowed))
                    for mapping in (
                        dict(zip(keys, values))
                        for values in product("xyz", repeat=len(keys))
                    )
                )
                self.assertEqual(
                    any(set(s) <= set(cols) for s in result["sufficient"]), possible
                )
                self.assertEqual(
                    any(set(c["without"]).isdisjoint(cols) for c in result["cuts"]),
                    not possible,
                )

    def test_cli_pipeline(self):
        args = [str(ROOT / "examples/dispatch.wp")]
        opts = ["--given", '{"lookup_hit":0,"attempt_closed":1}']

        def cli(*args, data=""):
            return subprocess.run(
                [sys.executable, "-m", "witnessplan", *args],
                input=data,
                text=True,
                capture_output=True,
                cwd=ROOT,
            )

        result = cli("audit", *args, *opts)
        self.assertEqual(result.returncode, 0, result.stderr)
        checked = cli("check-audit", *args, "-", *opts, data=result.stdout)
        self.assertEqual(json.loads(checked.stdout), {"verified": "audit"})
        self.assertEqual(
            cli("check-audit", *args, "-", data=result.stdout).returncode, 2
        )

    def test_sixteen_substitutable_sources(self):
        src = "".join(f"read r{i} 1\n" for i in range(16))
        model = parse(
            src + "case a " + "0" * 16 + " -> x\ncase b " + "1" * 16 + " -> y"
        )
        report = audit(model)
        verify_audit(model, report)
        self.assertEqual(report["sufficient"], [[name] for name in model.reads])
        self.assertEqual([x["without"] for x in report["cuts"]], [list(model.reads)])

    def test_redundant_true_claim_is_rejected(self):
        model = fixture("dispatch")
        report = audit(model)
        report["sufficient"].append(list(model.reads))
        with self.assertRaises(ValueError):
            verify_audit(model, report)

    def test_empty_scope_no_claim(self):
        p = subprocess.run(
            [
                sys.executable,
                "-m",
                "witnessplan",
                "audit",
                "examples/dispatch.wp",
                "--given",
                '{"lookup_hit":1,"attempt_closed":0}',
            ],
            cwd=ROOT,
            capture_output=True,
        )
        self.assertEqual(p.returncode, 1)
        self.assertFalse(p.stdout)
