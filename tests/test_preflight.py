# SPDX-License-Identifier: AGPL-3.0-only
"""Enumeration with concrete hidden failures, including malformed proof controls."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from functools import cache
from io import StringIO
from itertools import combinations
import json
from math import inf
from pathlib import Path
from random import Random
import unittest
from unittest.mock import patch

from examples.preflight_lab import study, routed
from witnessplan import Limit, main, parse, preflight, verify_preflight

ROOT = Path(__file__).resolve().parents[1]
COUNTER = ROOT / "examples/counter.wp"


def brute(model, first, erasures, cap):
    early = tuple(range(first))
    late = tuple(range(first, len(model.reads)))
    worlds = []
    for row in model.cases:
        for i in range(erasures + 1):
            for missing in combinations(late, i):
                worlds.append(
                    (
                        tuple(
                            "-" if j in missing else v for j, v in enumerate(row.bits)
                        ),
                        "retry" in row.actions,
                    )
                )

    def children(s, j):
        return [tuple(i for i in s if worlds[i][0][j] == v) for v in "01-"]

    @cache
    def after(s, keys, balance):
        if len({worlds[i][1] for i in s}) <= 1:
            return True
        return any(
            model.costs[j] <= balance
            and all(
                after(child, tuple(k for k in keys if k != j), balance - model.costs[j])
                for child in children(s, j)
                if child
            )
            for j in keys
        )

    @cache
    def needed(s, keys):
        if after(s, late, cap):
            return 0
        return min(
            (
                model.costs[j]
                + max(
                    needed(child, tuple(k for k in keys if k != j))
                    for child in children(s, j)
                    if child
                )
                for j in keys
            ),
            default=inf,
        )

    return needed(tuple(range(len(worlds))), early)


class PreflightTests(unittest.TestCase):
    def test_explicit_worlds(self):
        for seed in range(256):
            rand = Random(seed)
            n = rand.randint(1, 5)
            first = rand.randrange(n + 1)
            k = rand.randint(0, min(2, n - first))
            cap = rand.randrange(8)
            table = [f"read r{i} {rand.randint(1, 4)}" for i in range(n)]
            for j in range(rand.randint(2, 10)):
                bits = format(rand.randrange(2**n), f"0{n}b")
                table.append(
                    f"case w{j} {bits} -> "
                    + ("retry" if j == 0 or rand.randrange(3) == 0 else "hold")
                )
            m = parse("\n".join(table))
            answer = preflight(
                m, "retry", before=m.reads[:first], budget=cap, failures=k
            )
            expected = brute(m, first, k, cap)
            self.assertEqual(
                answer["capture_cost"], None if expected == inf else expected, seed
            )

    def test_fixed_and_adaptive(self):
        self.assertEqual(
            study(), json.loads((ROOT / "docs/results/preflight-lab.json").read_text())
        )

    def test_proof_tampering(self):
        m, early = routed(1, 1)
        opts = dict(before=early, budget=2, failures=1)
        good = preflight(m, "retry", **opts)
        self.assertEqual(good["capture_cost"], 2)

        def flip(claims):
            target = next(c for c in claims.values() if c["answers"])
            target["answers"].clear()

        for change in (
            lambda r: r.update(capture_cost=True),
            lambda r: r.update(budget=1),
            lambda r: r["policy"].update(read="current0"),
            lambda r: r["lower_bound"].clear(),
            lambda r: flip(r["lower_bound"]),
            lambda r: r["policy"]["0"]["0"]["after"].pop("unavailable"),
        ):
            report = deepcopy(good)
            change(report)
            with self.assertRaises(ValueError):
                verify_preflight(m, "retry", report, **opts)
        with self.assertRaises(Limit):
            preflight(m, "retry", **opts, limit=1)

    def test_preflight_cli(self):
        args = [str(COUNTER), "retry", "--before", "prior", "--budget", "1"]
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["preflight", *args]), 0)
        self.assertEqual(
            json.loads(out.getvalue()),
            json.loads((ROOT / "docs/results/preflight.json").read_text()),
        )
        with patch("sys.stdin", StringIO(out.getvalue())):
            self.assertEqual(main(["check-preflight", *args[:2], "-", *args[2:]]), 0)
        with redirect_stderr(StringIO()):
            self.assertEqual(main(["preflight", *args, "--before", "prior"]), 2)
        with redirect_stdout(StringIO()):
            self.assertEqual(main(["preflight", *args[:-1], "0"]), 1)

    def test_late_commit_and_free_capture(self):
        m = parse(COUNTER.read_text() + "case pending 00 -> hold\n")
        for keys in ([], ["prior"], ["current", "prior"]):
            result = preflight(m, "retry", before=keys, budget=5)
            self.assertEqual(result["status"], "impossible")
            result["lower_bound"].clear()
            with self.assertRaises(ValueError):
                verify_preflight(m, "retry", result, before=keys, budget=5)
        m = parse(COUNTER.read_text())
        self.assertEqual(preflight(m, "retry", before=[], budget=2)["capture_cost"], 0)
