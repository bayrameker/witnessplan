# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Evaluate a deployed tree under a different incident model without replanning."""

from math import prod

from .check import require
from .incident_model import normalize, profile
from .model import Limit

BRANCHES = {"0": "0", "1": "1", "-": "unavailable"}


def _validate(model, tree):
    """Even dormant branches must form a well-typed read-once policy."""
    count = 0

    def visit(node, keys):
        nonlocal count
        count += 1
        if count > 50000:
            raise Limit("incident policy exceeds 50000 nodes")
        require(type(node) is dict)
        if "verdict" in node:
            require(set(node) == {"verdict"} and node["verdict"] in ("allow", "deny"))
            return
        key = node.get("read")
        require(type(key) is str and key in keys)
        children = set(node) - {"read"}
        require(children and children <= set(BRANCHES.values()))
        for child in children:
            visit(node[child], keys - {key})

    visit(tree, set(model.reads))


def audit_incident_policy(model, action, spec, tree, *, installed=(), budget=None):
    """Count labeled full views, grouping unqueried replies at each terminal node."""
    require(budget is None or (type(budget) is int and budget >= 0))
    worlds, active = normalize(model, action, spec, installed)
    _validate(model, tree)
    prices, views = profile(model, spec, worlds, active)
    counts = dict(correct=0, false_allow=0, false_deny=0, missing_branch=0)
    witnesses = {}
    worst = excess = 0

    def visit(node, ids, path, cost):
        nonlocal worst, excess
        if node is not None and "read" in node:
            key = node["read"]
            j = model.reads.index(key)
            for value, branch in BRANCHES.items():
                surviving = [i for i in ids if value in views[i][j]]
                if surviving:
                    visit(
                        node.get(branch),
                        surviving,
                        {**path, key: value},
                        cost + prices[j],
                    )
            return
        worst = max(worst, cost)
        actual = None if node is None else node["verdict"]
        for i in ids:
            w = worlds[i]
            target = "allow" if w.permits else "deny"
            result = (
                "missing_branch"
                if actual is None
                else "correct"
                if actual == target
                else "false_" + actual
            )
            # Each unqueried coordinate can independently take any supported reply.
            size = prod(
                len(v) for key, v in zip(model.reads, views[i]) if key not in path
            )
            counts[result] += size
            issues = [] if result == "correct" else [result]
            if budget is not None and cost > budget:
                excess += size
                issues.append("over_budget")
            for issue in issues:
                if issue in witnesses and len(witnesses[issue]["events"]) <= len(path):
                    continue
                witnesses[issue] = dict(
                    case=w.row,
                    incident=w.mode,
                    expected=target,
                    actual=actual,
                    cost=cost,
                    events=[
                        dict(
                            read=k,
                            upgraded=k in active,
                            value=None if v == "-" else int(v),
                        )
                        for k, v in path.items()
                    ],
                )

    visit(tree, range(len(worlds)), {}, 0)
    return dict(
        format="witnessplan/incident-audit-v1",
        action=action,
        installed=sorted(active),
        budget=budget,
        passes=not witnesses,
        labeled_views=sum(counts.values()),
        outcomes=counts,
        max_cost=worst,
        over_budget=excess,
        witnesses=witnesses,
    )
