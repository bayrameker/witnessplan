# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Minimize the evidence captured before dispatch under a hard recovery budget."""

from functools import lru_cache
from math import inf

from .model import Limit
from .preflight_check import parameters, state_key, verify_preflight


def preflight(model, action, *, before, budget, failures=0, limit=50000):
    """Plan a single handoff. No writes or reads are performed."""
    early, late = parameters(model, action, before, budget, failures)
    if type(limit) is not int or not 1 <= limit <= 50000:
        raise ValueError("invalid state limit")
    used = 0

    def charge():
        nonlocal used
        used += 1
        if used > limit:
            raise Limit("preflight search or output limit exceeded")

    allow = sum(1 << i for i, r in enumerate(model.cases) if action in r.actions)
    ones = [
        sum(1 << i for i, r in enumerate(model.cases) if r.bits[j] == "1")
        for j in range(len(model.reads))
    ]

    # None denotes an early state. Early queries that have been used are constant
    # on the surviving rows. Later, an erased query must be removed explicitly.
    def options(rows, available, left):
        pre = available is None
        for j in early if pre else available:
            right = rows & ones[j]
            if right == 0 or right == rows:
                continue
            rest = None if pre else tuple(k for k in available if k != j)
            paths = {"0": (rows ^ right, rest, left), "1": (right, rest, left)}
            if not pre and left:
                paths["unavailable"] = (rows, rest, left - 1)
            yield j, paths

    @lru_cache(maxsize=None)
    def cost(rows, available, left):
        charge()
        if available is None:
            if cost(rows, late, left)[0] <= budget:
                return 0, None
        elif rows & allow in (0, rows):
            return 0, None
        best = (inf, None)
        for j, paths in options(rows, available, left):
            price = model.costs[j] + max(cost(*child)[0] for child in paths.values())
            if price < best[0]:
                best = (price, j)
        return best

    def policy(rows, available, left):
        charge()
        _, choice = cost(rows, available, left)
        if choice is None:
            if available is None:
                return {"after": policy(rows, late, left)}
            return {"verdict": "allow" if rows & allow else "deny"}
        paths = next(p for j, p in options(rows, available, left) if j == choice)
        return {
            "read": model.reads[choice],
            **{v: policy(*state) for v, state in paths.items()},
        }

    claims = {}

    def refute(rows, available, left):
        bound = cost(rows, available, left)[0]
        key = state_key(rows, available, left)
        if bound == 0 or key in claims:
            return
        if available is None:
            refute(rows, late, left)
        hard = {}
        for j, paths in options(rows, available, left):
            if model.costs[j] >= bound:
                continue
            branch = max(paths, key=lambda v: cost(*paths[v])[0])
            hard[model.reads[j]] = branch
            refute(*paths[branch])
        claims[key] = {"bound": None if bound == inf else bound, "answers": hard}

    root = ((1 << len(model.cases)) - 1, None, failures)
    try:
        optimum = cost(*root)[0]
        refute(*root)
        report = dict(
            format="witnessplan/preflight-v1",
            action=action,
            before=[model.reads[j] for j in early],
            budget=budget,
            failures=failures,
            status="impossible" if optimum == inf else "feasible",
            capture_cost=None if optimum == inf else optimum,
            policy=None if optimum == inf else policy(*root),
            lower_bound=claims,
        )
    finally:
        cost.cache_clear()
    verify_preflight(
        model, action, report, before=before, budget=budget, failures=failures
    )
    return report
