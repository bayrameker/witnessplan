# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Check a supplied incident policy on every admitted reply without optimizing."""

from copy import deepcopy
from .check import require
from .incident_model import normalize, profile
from .model import Limit


def verify_incident_policy(model, action, spec, tree, *, installed=(), cost):
    """Check a concrete tree against a caller-supplied deployment and price."""
    require(type(cost) is int and cost >= 0)
    worlds, active = normalize(model, action, spec, installed)
    prices, views = profile(model, spec, worlds, active)
    count = 0

    def visit(node, ids, keys):
        nonlocal count
        count += 1
        if count > 50000:
            raise Limit("incident policy exceeds 50000 nodes")
        require(type(node) is dict)
        labels = {worlds[i].permits for i in ids}
        if len(labels) == 1:
            require(node == {"verdict": "allow" if True in labels else "deny"})
            return 0
        key = node.get("read")
        require(type(key) is str and key in keys)
        j = model.reads.index(key)
        expected = {"read"}
        bounds = []
        for value, branch in (("0", "0"), ("1", "1"), ("-", "unavailable")):
            child = [i for i in ids if value in views[i][j]]
            if child:
                require(branch in node)
                expected.add(branch)
                bounds.append(visit(node[branch], child, keys - {key}))
        require(set(node) == expected)
        return prices[j] + max(bounds)

    require(visit(tree, range(len(worlds)), set(model.reads)) == cost)


def run_incident(
    model, action, spec, tree, observe, *, installed=(), cost, snapshot, budget
):
    """Read via observe(key, upgraded). The caller must enforce the selected path."""
    require(type(snapshot) is str and snapshot.strip())
    require(type(budget) is int and budget >= 0)
    node = deepcopy(tree)
    verify_incident_policy(model, action, spec, node, installed=installed, cost=cost)
    active = frozenset(installed)
    prices = {
        k: spec["upgrades"][k]["cost"] if k in active else c
        for k, c in zip(model.reads, model.costs, strict=True)
    }
    events = []
    spent = 0

    def stop(reason):
        return dict(events=events, spent=spent, next={"stop": reason})

    if cost > budget:
        return stop("budget_exceeded")
    while "read" in node:
        key = node["read"]
        upgraded = key in active
        result = observe(key, upgraded)
        require(type(result) is tuple and len(result) == 2)
        label, value = result
        require(type(label) is str and label.strip())
        require(value is None or (type(value) is int and value in (0, 1)))
        spent += prices[key]
        events.append(dict(read=key, upgraded=upgraded, value=value, snapshot=label))
        if label != snapshot:
            return stop("snapshot_changed")
        branch = "unavailable" if value is None else str(value)
        if branch not in node:
            return stop("outside_model")
        node = node[branch]
    return dict(events=events, spent=spent, next={"act": node["verdict"]})
