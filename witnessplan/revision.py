# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Compare contracts and choose sufficient interface extensions."""

from .check import require, verify
from .solver import conflict, synthesize


def extend(model, proposal):
    """Select a minimum total-cost subset of additional observation columns."""
    k = len(model.reads)
    require(proposal.reads[:k] == model.reads and proposal.costs[:k] == model.costs)
    rows = {r.name: r for r in proposal.cases}
    require(len(rows) == len(model.cases))
    for row in model.cases:
        require(
            row.name in rows
            and row.bits == rows[row.name].bits[:k]
            and row.actions == rows[row.name].actions
        )
    blocked = conflict(proposal)
    if blocked:
        return {"status": "insufficient", "conflict": blocked}
    from itertools import combinations

    choices = range(k, len(proposal.reads))
    best = None
    for size in range(len(choices) + 1):
        for indexes in combinations(choices, size):
            cost = sum(proposal.costs[i] for i in indexes)
            if best is not None and cost >= best[0]:
                continue
            groups = {}
            for r in proposal.cases:
                key = r.bits[:k] + "".join(r.bits[i] for i in indexes)
                groups[key] = groups.get(key, r.actions) & r.actions
                if not groups[key]:
                    break
            else:
                best = cost, indexes
    cost, indexes = best
    extra = [proposal.reads[i] for i in indexes]
    lines = [
        f"read {proposal.reads[i]} {proposal.costs[i]}" for i in (*range(k), *indexes)
    ]
    for row in model.cases:
        bits = row.bits + "".join(rows[row.name].bits[i] for i in indexes)
        lines.append(f"case {row.name} {bits} -> " + " ".join(sorted(row.actions)))
    return {
        "status": "sufficient",
        "add": extra,
        "additional_cost": cost,
        "source": "\n".join(lines) + "\n",
    }


def replay(model, tree, row):
    """Follow a tree by read name and charge the target model's prices."""
    path = []
    cost = 0
    while "read" in tree:
        key = tree["read"]
        if key not in model.reads:
            return dict(path=path, action=None, cost=None, missing=key)
        j = model.reads.index(key)
        value = row.bits[j]
        path.append(dict(read=key, value=int(value), cost=model.costs[j]))
        cost += model.costs[j]
        tree = tree[value]
    return dict(path=path, action=tree["act"], cost=cost, missing=None)


def compare(before, after, cert=None):
    """Test the prior policy on each revised case. Match reads by name."""
    if cert is None:
        cert = synthesize(before)
    verify(before, cert)
    require(cert["status"] == "policy")
    failures = []
    costs = []
    for row in after.cases:
        result = replay(after, cert["tree"], row)
        path = {step["read"]: step["value"] for step in result["path"]}
        if result["missing"]:
            failures.append(
                dict(case=row.name, path=path, missing_read=result["missing"])
            )
            continue
        costs.append(result["cost"])
        if result["action"] not in row.actions:
            failures.append(
                dict(
                    case=row.name,
                    path=path,
                    selected=result["action"],
                    allowed=sorted(row.actions),
                )
            )
    return {
        "compatible": not failures,
        "checked": len(after.cases),
        "original_worst_cost": cert["worst_cost"],
        "replayed_worst_cost": max(costs) if len(costs) == len(after.cases) else None,
        "failures": failures,
    }
