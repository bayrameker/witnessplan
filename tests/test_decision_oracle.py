# SPDX-License-Identifier: AGPL-3.0-only
"""Cross-check sparse tables, duplicate views, partial evidence and read prices."""

import unittest
from math import inf
from random import Random

import witnessplan as w


def optimum(rows, reads, costs):
    """Try every informative next read without the compiler or its bit masks."""
    if len(set(y for _, y in rows)) == 1:
        return 0
    values = []
    for i in reads:
        left = [r for r in rows if r[0][i] == "0"]
        right = [r for r in rows if r[0][i] == "1"]
        if not left or not right:
            continue
        values.append(
            costs[i]
            + max(optimum(left, reads - {i}, costs), optimum(right, reads - {i}, costs))
        )
    return min(values, default=inf)


class DecisionOracleTests(unittest.TestCase):
    def test_sparse_contracts(self):
        rng = Random(601)
        for _ in range(2500):
            width = rng.randint(1, 6)
            costs = [rng.randrange(1, 10) for _ in range(width)]
            names = [f"fact{i}" for i in range(width)]
            declarations = [f"read {key} {price}" for key, price in zip(names, costs)]
            rows = [
                ("".join(rng.choices("01", k=width)), rng.choice((False, True)))
                for _ in range(rng.randint(2, 15))
            ]
            rows.append(("".join(rng.choices("01", k=width)), True))
            declarations.extend(
                f"case w{i} {bits} -> hold" + (" send" if yes else "")
                for i, (bits, yes) in enumerate(rows)
            )
            model = w.parse("\n".join(declarations))
            flags = rng.choices(["0", "1", "?", "-"], weights=[2, 2, 5, 2], k=width)
            given = {
                key: int(value) for key, value in zip(names, flags) if value in "01"
            }
            options = dict(
                snapshot="trial",
                budget=rng.randint(0, 30),
                without=[key for key, v in zip(names, flags) if v == "-"],
            )
            remaining = [
                row
                for row in rows
                if all(v in ("?", "-", bit) for v, bit in zip(flags, row[0]))
            ]
            choices = set(y for _, y in remaining)
            expected = {
                frozenset(): "outside_model",
                frozenset([True]): "allow",
                frozenset([False]): "deny",
                frozenset([False, True]): "unresolved",
            }[frozenset(choices)]
            report = w.assess(model, "send", given, **options)
            self.assertEqual(report["verdict"], expected)

            if expected == "unresolved":
                minimum = optimum(
                    remaining, {i for i, f in enumerate(flags) if f == "?"}, costs
                )
                self.assertEqual(report["certificate"].get("worst_cost", inf), minimum)
                reason = (
                    "insufficient_evidence"
                    if minimum == inf
                    else "budget_exceeded"
                    if minimum > options["budget"]
                    else None
                )
                self.assertEqual(report["next"].get("stop"), reason)
