# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Exact minimax synthesis and finite conflict witnesses."""

from .check import require
from .model import Limit


def common(rows):
    return frozenset.intersection(*(r.actions for r in rows))


def conflict(model):
    groups = {}
    for row in model.cases:
        groups.setdefault(row.bits, []).append(row)
    for bits, group in groups.items():
        if not common(group):
            core = group
            for row in group:
                smaller = [r for r in core if r != row]
                if smaller and not common(smaller):
                    core = smaller
            return {
                "status": "impossible",
                "observations": bits,
                "cases": [r.name for r in core],
            }


def synthesize(model, limit=50000, *, optimal=False):
    """Solve exact minimax cost. Optionally include a lower-bound witness."""
    require(model.cases)
    blocked = conflict(model)
    if blocked:
        return blocked

    full = (1 << len(model.cases)) - 1
    ones = [0] * len(model.reads)
    supports = {}
    actions = []
    for i, row in enumerate(model.cases):
        bit = 1 << i
        for j, value in enumerate(row.bits):
            if value == "1":
                ones[j] |= bit
        actions.append(sorted(row.actions))
        for action in row.actions:
            supports[action] = supports.get(action, 0) | bit

    # Store only the best first choice. Materialize the winning tree once.
    cache = {}

    def best(mask):
        if mask in cache:
            return cache[mask]
        if len(cache) >= limit:
            raise Limit("state budget exceeded")
        cache[mask] = None  # Every recursive edge strictly reduces the subset.
        first = (mask & -mask).bit_length() - 1
        for action in actions[first]:
            if mask & supports[action] == mask:
                cache[mask] = (0, action)
                return cache[mask]

        winner = None
        for i, price in enumerate(model.costs):
            right = mask & ones[i]
            if not right or right == mask or (winner and price >= winner[0]):
                continue
            cost = price + max(best(mask ^ right)[0], best(right)[0])
            if winner is None or cost < winner[0]:
                winner = (cost, i)
        if winner is None:
            raise AssertionError("indistinguishable conflict escaped grouping")
        cache[mask] = winner
        return winner

    def tree(mask):
        cost, choice = cache[mask]
        if not cost:
            return {"act": choice}
        right = mask & ones[choice]
        return {"read": model.reads[choice], "0": tree(mask ^ right), "1": tree(right)}

    claims = {}

    def certify(mask):
        # To refute every cheaper tree, give a hard answer for each affordable
        # splitting root. A shared child needs just one claim.
        key = format(mask, "x")
        if key in claims:
            return
        bound = cache[mask][0]
        replies = {}
        for i, price in enumerate(model.costs):
            right = mask & ones[i]
            if price >= bound or right in (0, mask):
                continue
            left = mask ^ right
            hard = right if cache[right][0] > cache[left][0] else left
            replies[model.reads[i]] = int(hard == right)
            certify(hard)
        claims[key] = {"bound": bound, "answers": replies}

    cost = best(full)[0]
    result = {"status": "policy", "worst_cost": cost, "tree": tree(full)}
    if optimal:
        if cost:
            certify(full)
        result["lower_bound"] = claims
    return result
