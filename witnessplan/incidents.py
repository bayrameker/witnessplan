# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Find indistinguishable histories and price changes to the observation interface."""

from itertools import combinations
from functools import lru_cache

from .check import require
from .incident_model import normalize, profile
from .incident_check import verify_incident_policy
from .model import Limit


def _clauses(worlds):
    """For each opposite pair, at least one signed literal must be true."""
    clauses = {}
    negatives = [w for w in worlds if not w.permits]
    for a in worlds:
        if not a.permits:
            continue
        for b in negatives:
            enable = keep = 0
            for i, (p, q, r, s) in enumerate(
                zip(a.current, b.current, a.replacement, b.replacement)
            ):
                old = all(v not in q for v in p)
                new = all(v not in s for v in r)
                if old and new:
                    break  # Always distinguished, independent of the chosen design.
                if old:
                    keep |= 1 << i
                if new:
                    enable |= 1 << i
            else:
                clauses.setdefault((enable, keep), (a, b))
                if not enable and not keep:
                    return {(0, 0): (a, b)}
    return clauses


def _conflict(reads, mask, clause, pair):
    a, b = pair
    view = {}
    for i, name in enumerate(reads):
        p, q = (
            (a.replacement, b.replacement) if mask >> i & 1 else (a.current, b.current)
        )
        common = next(v for v in p[i] if v in q[i])
        view[name] = None if common == "-" else int(common)

    def names(group):
        return [r for i, r in enumerate(reads) if group >> i & 1]

    return dict(
        permits=dict(case=a.row, incident=a.mode),
        forbids=dict(case=b.row, incident=b.mode),
        identical_replies=view,
        upgrade_one_of=names(clause[0]),
        keep_one_of=names(clause[1]),
    )


def _plan(model, worlds, prices, views, charge):
    # A scenario can occur in BOTH success branches when a read may miss.
    n = len(prices)
    yes = sum(1 << i for i, w in enumerate(worlds) if w.permits)
    masks = [
        {
            branch: sum(1 << i for i, view in enumerate(views) if v in view[j])
            for v, branch in (("0", "0"), ("1", "1"), ("-", "unavailable"))
        }
        for j in range(n)
    ]

    @lru_cache(maxsize=None)
    def solve(rows, unused):
        if rows & yes in (0, rows):
            return 0, None
        charge()
        best = None
        for j in range(n):
            if not unused >> j & 1:
                continue
            children = [rows & group for group in masks[j].values()]
            # A possible response preserving all worlds cannot improve minimax cost.
            if rows in children:
                continue
            price = prices[j] + max(
                solve(ids, unused ^ (1 << j))[0] for ids in children if ids
            )
            if best is None or price < best[0]:
                best = price, j
        if best is None:
            raise RuntimeError("unseparated incident state")
        return best

    def expand(rows, unused):
        charge()
        _, j = solve(rows, unused)
        if j is None:
            return {"verdict": "allow" if rows & yes else "deny"}
        return {
            "read": model.reads[j],
            **{
                branch: expand(rows & group, unused ^ (1 << j))
                for branch, group in masks[j].items()
                if rows & group
            },
        }

    start = (1 << len(worlds)) - 1, (1 << n) - 1
    try:
        return solve(*start)[0], expand(*start)
    finally:
        solve.cache_clear()


def diagnose(
    model, action, spec, *, installed=(), budget=None, guard_upgrades=False, limit=50000
):
    """Price the installed interface and the least setup cost to meet the cap."""
    require(type(guard_upgrades) is bool)
    require(budget is None or (type(budget) is int and budget >= 0))
    require(type(limit) is int and 0 < limit <= 50000)
    worlds, active = normalize(model, action, spec, installed)
    clauses = _clauses(worlds)
    upgrades = spec["upgrades"]
    recommendation = None
    steps = 0

    def charge():
        nonlocal steps
        steps += 1
        if steps > limit:
            raise Limit("incident search limit exceeded")

    def assess(fitted):
        charge()
        mask = sum(1 << j for j, k in enumerate(model.reads) if k in fitted)
        for (enable, keep), pair in clauses.items():
            if not (enable & mask or keep & ~mask):
                return {
                    "status": "impossible",
                    "conflict": _conflict(model.reads, mask, (enable, keep), pair),
                }
        # To falsify an unprotected clause, install its remaining negative
        # literals. No other installation can break this clause with fewer edits.
        risks = (
            (keep & ~mask, enable, keep, pair)
            for (enable, keep), pair in clauses.items()
            if not (enable & mask)
        )
        fail = min(risks, key=lambda item: (item[0].bit_count(), item[0]), default=None)
        regression = None
        if fail is not None:
            add, enable, keep, pair = fail
            regression = dict(
                add=[k for j, k in enumerate(model.reads) if add >> j & 1],
                conflict=_conflict(model.reads, mask | add, (enable, keep), pair),
            )
        prices, views = profile(model, spec, worlds, fitted)
        price, tree = _plan(model, worlds, prices, views, charge)
        verify_incident_policy(
            model, action, spec, tree, installed=sorted(fitted), cost=price
        )
        return dict(
            status=(
                "over_budget"
                if budget is not None and price > budget
                else "fragile"
                if guard_upgrades and regression is not None
                else "feasible"
            ),
            future_conflict=regression,
            cost=price,
            policy=tree,
        )

    current = assess(active)
    least = None
    if current["status"] != "feasible" and (0, 0) not in clauses:
        choices = sorted(upgrades.keys() - active)
        proposals = sorted(
            (sum(upgrades[k]["setup"] for k in subset), len(subset), subset)
            for size in range(1, len(choices) + 1)
            for subset in combinations(choices, size)
        )
        for setup, _, extra in proposals:
            result = assess(active.union(extra))
            if guard_upgrades and result.get("future_conflict") is not None:
                continue
            if result["status"] == "over_budget" and (
                least is None or result["cost"] < least["cost"]
            ):
                least = dict(add=list(extra), setup=setup, cost=result["cost"])
            if result["status"] == "feasible":
                recommendation = dict(add=list(extra), setup=setup, **result)
                break
    return dict(
        format="witnessplan/incidents-v1",
        action=action,
        budget=budget,
        installed=sorted(active),
        guard_upgrades=guard_upgrades,
        current=current,
        recommendation=recommendation,
        over_budget_alternative=least if recommendation is None else None,
    )
