# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Price action verification with a fixed but undisclosed set of failed reads."""

from itertools import combinations
from typing import NamedTuple

from .check import require
from .model import Limit
from .resilience_check import verify_resilient_policy


class _Prices(NamedTuple):
    nominal: int
    hidden: int
    best: int
    worst: int


_ZERO = _Prices(0, 0, 0, 0)


def _orbits(model, action):
    """Find equal-cost columns whose transpositions preserve the labeled table."""
    labels = {(int(r.bits[::-1] or "0", 2), action in r.actions) for r in model.cases}

    def symmetric(i, j):
        if model.costs[i] != model.costs[j]:
            return False
        pair = (1 << i) | (1 << j)
        return all(
            (x ^ pair, verdict) in labels
            for x, verdict in labels
            if (x >> i ^ x >> j) & 1
        )

    # Swaps with a common representative generate every permutation of a block.
    groups = []
    for j in range(len(model.reads)):
        for group in groups:
            if symmetric(group[0], j):
                group.append(j)
                break
        else:
            groups.append([j])
    return tuple(sum(1 << j for j in group) for group in groups if len(group) > 1)


def resilience(model, action, *, failures, budget=None, limit=50000):
    """Plan for a fixed snapshot. No read is executed and no permission is issued."""
    n = len(model.reads)
    require(type(failures) is int and 0 <= failures <= n)
    require(type(limit) is int and limit > 0)
    require(budget is None or (type(budget) is int and budget >= 0))
    require(isinstance(action, str) and any(action in r.actions for r in model.cases))
    report = dict(
        format="witnessplan/resilience-v1",
        action=action,
        failures=failures,
        budget=budget,
    )
    all_rows = (1 << len(model.cases)) - 1
    allowed = sum(1 << i for i, r in enumerate(model.cases) if action in r.actions)
    ones = [
        sum(1 << i for i, r in enumerate(model.cases) if r.bits[j] == "1")
        for j in range(n)
    ]
    for a in model.cases:
        if action not in a.actions:
            continue
        for b in model.cases:
            if action in b.actions:
                continue
            lost = [key for key, x, y in zip(model.reads, a.bits, b.bits) if x != y]
            if len(lost) <= failures:
                return dict(
                    report,
                    status="impossible",
                    conflict={
                        "permits": a.name,
                        "forbids": b.name,
                        "unavailable": lost,
                    },
                )

    orbits = _orbits(model, action)
    full = (1 << n) - 1
    singles = full ^ sum(orbits)
    block = [next((g for g in orbits if g >> j & 1), 1 << j) for j in range(n)]
    cache = {}
    nodes = 0

    def signature(zero, one, erased):
        if not orbits:
            return zero, one, erased
        # The untried count follows from the block size. A scalar price may be
        # reused across permutations, a concrete query name never may.
        return (zero & singles, one & singles, erased & singles) + tuple(
            ((zero & g).bit_count(), (one & g).bit_count(), (erased & g).bit_count())
            for g in orbits
        )

    def options(rows, zero, one, erased, *, all_roots=False):
        todo = full ^ (zero | one | erased)
        while todo:
            bit = todo & -todo
            j = bit.bit_length() - 1
            todo &= ~(bit if all_roots else block[j])
            high = rows & ones[j]
            if not high or high == rows:
                continue
            children = {
                "0": (rows ^ high, zero | bit, one, erased),
                "1": (high, zero, one | bit, erased),
            }
            if erased.bit_count() < failures:
                children["unavailable"] = (rows, zero, one, erased | bit)
            values = [solve(*state) for state in children.values()]
            price = model.costs[j]
            # D ignores the erasure child. The three other objectives pay
            # for the worst feasible reply, including a failed attempt.
            yield (
                j,
                _Prices(
                    price + max(values[0].nominal, values[1].nominal),
                    price + max(v.hidden for v in values),
                    price + max(v.best for v in values),
                    price + max(v.worst for v in values),
                ),
                children,
            )

    def solve(rows, zero, one, erased):
        if rows & allowed in (0, rows):
            return _ZERO
        key = signature(zero, one, erased)
        if key in cache:
            return cache[key]
        if len(cache) + nodes >= limit:
            raise Limit("resilience search or output limit exceeded")
        # Each child has one fewer unread column. Reserve space before descent.
        cache[key] = None
        prices = [v for _, v, _ in options(rows, zero, one, erased)]
        d = min(v.nominal for v in prices)
        local = [v for v in prices if v.nominal == d]
        cache[key] = _Prices(
            d,
            min(v.hidden for v in prices),
            min(v.best for v in local),
            max(v.worst for v in local),
        )
        return cache[key]

    def policy(rows, zero, one, erased):
        nonlocal nodes
        nodes += 1
        if nodes + len(cache) > limit:
            raise Limit("resilience search or output limit exceeded")
        if rows & allowed in (0, rows):
            return {"verdict": "allow" if rows & allowed else "deny"}
        j, _, children = min(
            options(rows, zero, one, erased), key=lambda x: (x[1].hidden, x[0])
        )
        return {
            "read": model.reads[j],
            **{reply: policy(*state) for reply, state in children.items()},
        }

    start = all_rows, 0, 0, 0
    values = solve(*start)
    announced, lost = 0, ()
    if values.hidden:
        # Removing more columns cannot reduce the announced optimum.
        announced, lost = max(
            (solve(all_rows, 0, 0, sum(1 << j for j in subset)).nominal, subset)
            for subset in combinations(range(n), failures)
        )
    tree = policy(*start)
    verify_resilient_policy(model, action, tree, failures=failures, cost=values.hidden)
    roots = (
        [
            dict(read=model.reads[j], nominal=v.nominal, hidden=v.hidden)
            for j, v, _ in options(*start, all_roots=True)
        ]
        if values.hidden
        else []
    )
    return dict(
        report,
        status="over_budget"
        if budget is not None and values.hidden > budget
        else "feasible",
        costs=dict(
            nominal=values.nominal,
            announced=announced,
            hidden=values.hidden,
            best_replan=values.best,
            worst_replan=values.worst,
        ),
        announced_outage=[model.reads[j] for j in lost],
        first_reads=roots,
        policy=tree,
        search=dict(
            mixed_states=len(cache),
            policy_nodes=nodes,
            interchangeable=[
                [name for i, name in enumerate(model.reads) if g >> i & 1]
                for g in orbits
            ],
        ),
    )
