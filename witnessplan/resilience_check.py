# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Replay a ternary policy against original permissions without calling search."""

from .check import require


def verify_resilient_policy(model, action, tree, *, failures, cost):
    """Check exact verdicts and tight cost of this tree, not global optimality."""
    require(type(failures) is int and 0 <= failures <= len(model.reads))
    require(type(cost) is int and cost >= 0)
    require(isinstance(action, str) and any(action in r.actions for r in model.cases))

    def visit(node, rows, available, left):
        require(isinstance(node, dict))
        labels = {action in r.actions for r in rows}
        if len(labels) == 1:
            require(node == {"verdict": "allow" if True in labels else "deny"})
            return 0
        key = node.get("read")
        require(isinstance(key, str) and key in available)
        j = model.reads.index(key)
        rest = available - {key}
        keys = {"read"}
        bounds = []
        for bit in "01":
            child = [r for r in rows if r.bits[j] == bit]
            require(child and bit in node)
            keys.add(bit)
            bounds.append(visit(node[bit], child, rest, left))
        if left:
            require("unavailable" in node)
            keys.add("unavailable")
            bounds.append(visit(node["unavailable"], rows, rest, left - 1))
        require(set(node) == keys)
        return model.costs[j] + max(bounds)

    require(visit(tree, model.cases, set(model.reads), failures) == cost)


def run_resilient(model, action, tree, observe, *, failures, cost, snapshot, budget):
    """Use a verified policy on one snapshot. The application owns all writes."""
    from copy import deepcopy

    require(isinstance(snapshot, str) and snapshot.strip())
    require(type(budget) is int and budget >= 0)
    node = deepcopy(tree)
    verify_resilient_policy(model, action, node, failures=failures, cost=cost)
    events = []
    spent = 0

    def stop(reason):
        return dict(events=events, spent=spent, next={"stop": reason})

    if cost > budget:
        return stop("budget_exceeded")
    while "read" in node:
        key = node["read"]
        result = observe(key)
        require(isinstance(result, tuple) and len(result) == 2)
        label, value = result
        require(isinstance(label, str) and label.strip())
        require(value is None or (type(value) is int and value in (0, 1)))
        spent += model.costs[model.reads.index(key)]
        events.append(dict(read=key, snapshot=label, value=value))
        if label != snapshot:
            return stop("snapshot_changed")
        branch = "unavailable" if value is None else str(value)
        if branch not in node:
            return stop("failure_limit_exceeded")
        node = node[branch]
    return dict(events=events, spent=spent, next={"act": node["verdict"]})
