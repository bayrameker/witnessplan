# SPDX-License-Identifier: AGPL-3.0-only
from contextlib import redirect_stdout
from io import StringIO
from itertools import permutations
import json
import unittest

from witnessplan import main, retry_race
from witnessplan.race import compare_rules


class Race(unittest.TestCase):
    def test_schedule_coverage_and_reference(self):
        expected = {
            "timeout": (0, 16, 44),
            "closed": (16, 40, 4),
            "atomic": (16, 44, 0),
            "revisit": (0, 60, 0),
            "key": (0, 60, 0),
            "stored": (0, 60, 0),
        }
        cases = {
            (e, "".join(s))
            for e in (True, False)
            for s in permutations("aAbBF")
            if s.index("a") < s.index("A") and s.index("b") < s.index("B")
        }
        output = compare_rules()
        self.assertEqual(set(output), set(expected))
        for mode, report in output.items():
            self.assertEqual(len(report["cases"]), 60)
            self.assertEqual(
                {(r["original_would_commit"], r["order"]) for r in report["cases"]},
                cases,
            )
            counts = report["counts"]
            self.assertEqual(
                (counts["missing"], counts["one"], counts["duplicate"]), expected[mode]
            )
            self.assertEqual(report["passed"], expected[mode] == (0, 60, 0))
            for record in report["cases"]:
                f = record["original_would_commit"]
                s = record["order"]
                n = len(record["writers"])
                if mode in ("closed", "atomic"):
                    missing = not f and s.index("F") > max(s.index("a"), s.index("b"))
                    duplicated = (
                        mode == "closed"
                        and not f
                        and s[0] == "F"
                        and set(s[1:3]) == set("ab")
                    )
                    self.assertEqual(n, 1 + duplicated - missing)
                if mode in ("stored", "key"):
                    self.assertEqual(
                        record["writers"],
                        [
                            next(
                                ("original" if x == "F" else x.lower())
                                for x in s
                                if x in "AB" or x == "F" and f
                            )
                        ],
                    )

    def test_a_real_counterexample_and_fix(self):
        cached = retry_race(
            lambda view: view, lambda old, now: old.closed and not old.present
        )
        trace = next(
            r
            for r in cached["cases"]
            if r["order"] == "FabAB" and not r["original_would_commit"]
        )
        self.assertEqual(trace["writers"], ["a", "b"])
        self.assertFalse(cached["passed"])
        fixed = retry_race(
            lambda view: view,
            lambda old, now: old.closed and not now.present,
            revisit=lambda a, b, now: (
                (not a.closed or not b.closed) and now.closed and not now.present
            ),
        )
        self.assertTrue(fixed["passed"])

    def test_explicit_decisions_only(self):
        with self.assertRaises(ValueError):
            retry_race(lambda view: view, lambda old, now: {"retry": False})
        with self.assertRaises(ValueError):
            retry_race(
                lambda view: None, lambda old, now: False, revisit=lambda a, b, now: 1
            )
        self.assertEqual(
            retry_race(lambda view: None, lambda old, now: False)["counts"]["missing"],
            30,
        )

    def test_offline_page_includes_all_schedules(self):
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["race", "--html"]), 0)
        page = out.getvalue()
        self.assertNotIn("__TRACES__", page)
        raw = page.split('<script id="data" type="application/json">')[1].split(
            "</script>"
        )[0]
        self.assertEqual(json.loads(raw), compare_rules())

    def test_cli_gate(self):
        for name, code in (
            ("timeout", 1),
            ("closed", 1),
            ("atomic", 1),
            ("revisit", 0),
            ("stored", 0),
            ("key", 0),
        ):
            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["race", "--rule", name, "--json"]), code)
            self.assertEqual(json.loads(out.getvalue())["passed"], not code)
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["race"]), 0)
        self.assertIn("A wrote -> B wrote", out.getvalue())
