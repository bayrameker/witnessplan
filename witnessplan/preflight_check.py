# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Check both sides of the pre-dispatch optimum. No optimization or planner import."""

from math import inf
from .check import require
from .model import Limit


def parameters(model, action, before, budget, failures):
    require(type(action) is str and any(action in r.actions for r in model.cases))
    require(
        isinstance(before, (tuple, list))
        and all(type(k) is str and k in model.reads for k in before)
    )
    require(len(before) == len(set(before)))
    require(type(budget) is int and budget >= 0)
    require(type(failures) is int and 0 <= failures <= len(model.reads) - len(before))
    return (
        tuple(i for i, k in enumerate(model.reads) if k in before),
        tuple(i for i, k in enumerate(model.reads) if k not in before),
    )


def state_key(rows, available, left):
    suffix = (
        "early" if available is None else format(sum(1 << j for j in available), "x")
    )
    return f"{rows:x}/{suffix}/{left}"


def verify_preflight(model, action, report, *, before, budget, failures=0):
    """Replay the proposed tree and verify adversary replies to all cheaper alternatives."""
    early, late = parameters(model, action, before, budget, failures)
    require(
        type(report) is dict
        and set(report)
        == {
            "format",
            "action",
            "before",
            "budget",
            "failures",
            "status",
            "capture_cost",
            "policy",
            "lower_bound",
        }
    )
    require(
        report["format"] == "witnessplan/preflight-v1" and report["action"] == action
    )
    require(report["before"] == [model.reads[i] for i in early])
    require(type(report["budget"]) is int and report["budget"] == budget)
    require(type(report["failures"]) is int and report["failures"] == failures)
    claims = report["lower_bound"]
    require(type(claims) is dict)
    seen = set()
    nodes = 0

    def children(ids, j, available, left):
        branch = {b: tuple(i for i in ids if model.cases[i].bits[j] == b) for b in "01"}
        if not all(branch.values()):
            return {}
        rest = None if available is None else tuple(x for x in available if x != j)
        out = {b: (v, rest, left) for b, v in branch.items()}
        if available is not None and left:
            out["unavailable"] = (ids, rest, left - 1)
        return out

    def mixed(ids):
        return len({action in model.cases[i].actions for i in ids}) > 1

    def upper(node, ids, available, left):
        nonlocal nodes
        nodes += 1
        if nodes > 50000:
            raise Limit("preflight tree exceeds 50000 nodes")
        require(type(node) is dict)
        if available is None and "after" in node:
            require(
                set(node) == {"after"}
                and upper(node["after"], ids, late, left) <= budget
            )
            return 0
        if available is not None and not mixed(ids):
            require(
                node
                == {
                    "verdict": "allow"
                    if action in model.cases[ids[0]].actions
                    else "deny"
                }
            )
            return 0
        require(node.get("read") in model.reads)
        j = model.reads.index(node["read"])
        require(j in (early if available is None else available))
        paths = children(ids, j, available, left)
        require(paths and set(node) == {"read", *paths})
        return model.costs[j] + max(upper(node[b], *s) for b, s in paths.items())

    def lower(ids, available, left):
        key = state_key(sum(1 << i for i in ids), available, left)
        claim = claims.get(key)
        require(type(claim) is dict and set(claim) == {"answers", "bound"})
        val = claim["bound"]
        require(val is None or type(val) is int and val > 0)
        bound = inf if val is None else val
        if key in seen:
            return bound
        if len(seen) >= 50000:
            raise Limit("preflight proof exceeds 50000 states")
        seen.add(key)
        require(mixed(ids))
        if available is None:
            require(lower(ids, late, left) > budget)
        answers = claim["answers"]
        require(type(answers) is dict)
        expected = set()
        for j in early if available is None else available:
            if model.costs[j] >= bound:
                continue
            paths = children(ids, j, available, left)
            if paths:
                name = model.reads[j]
                expected.add(name)
                b = answers.get(name)
                require(type(b) is str and b in paths)
                require(model.costs[j] + lower(*paths[b]) >= bound)
        require(expected == set(answers))
        return bound

    root = (tuple(range(len(model.cases))), None, failures)
    price = report["capture_cost"]
    if report["status"] == "impossible":
        require(price is None and report["policy"] is None and lower(*root) == inf)
    else:
        require(report["status"] == "feasible" and type(price) is int and price >= 0)
        require(upper(report["policy"], *root) == price)
        if price:
            require(lower(*root) == price)
    require(seen == set(claims))
