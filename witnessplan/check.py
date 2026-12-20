# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Check policy, conflict and lower-bound certificates without importing search."""


def require(condition):
    if not condition:
        raise ValueError("invalid certificate or observation")


def verify(model, cert, *, optimal=False):
    """Replay the certificate without running search. Check every included lower bound."""
    require(model.cases and isinstance(cert, dict))
    if cert.get("status") == "impossible":
        require(set(cert) == {"status", "observations", "cases"})
        labels = cert["cases"]
        require(isinstance(labels, list) and all(isinstance(s, str) for s in labels))
        rows = [r for r in model.cases if r.name in labels]
        require(
            len(rows) == len(labels) > 1
            and all(r.bits == cert["observations"] for r in rows)
        )
        actions = set().union(*(r.actions for r in rows))
        require(all(any(a not in r.actions for r in rows) for a in actions))
        for excluded in rows:
            require(
                any(all(r == excluded or a in r.actions for r in rows) for a in actions)
            )
        return
    fields = {"status", "tree", "worst_cost"}
    if "lower_bound" in cert:
        fields.add("lower_bound")
    elif optimal:
        raise ValueError("missing optimality certificate")
    require(cert.get("status") == "policy" and set(cert) == fields)
    require(type(cert["worst_cost"]) is int)

    def walk(node, rows):
        require(isinstance(node, dict) and rows)
        if set(node) == {"act"}:
            require(
                isinstance(node["act"], str)
                and all(node["act"] in r.actions for r in rows)
            )
            return 0
        require(set(node) == {"read", "0", "1"} and node["read"] in model.reads)
        k = model.reads.index(node["read"])
        return model.costs[k] + max(
            walk(node[b], [r for r in rows if r.bits[k] == b]) for b in "01"
        )

    require(walk(cert["tree"], model.cases) == cert["worst_cost"])
    if "lower_bound" in cert:
        verify_lower_bound(model, cert["lower_bound"], cert["worst_cost"])


def verify_lower_bound(model, claims, target):
    """Check a finite adversary strategy without invoking the optimizer."""
    require(isinstance(claims, dict))
    checked = {}

    def visit(indices, needed):
        key = format(sum(1 << i for i in indices), "x")
        if key in checked:
            require(checked[key] >= needed)
            return
        claim = claims.get(key)
        require(isinstance(claim, dict) and set(claim) == {"bound", "answers"})
        bound, replies = claim["bound"], claim["answers"]
        require(
            type(bound) is int and bound >= needed > 0 and isinstance(replies, dict)
        )
        rows = [model.cases[i] for i in indices]
        # A common leaf would cost zero, even if all reads cost more.
        require(not set.intersection(*(set(r.actions) for r in rows)))
        required = set()
        for j, (name, cost) in enumerate(zip(model.reads, model.costs)):
            if cost >= bound or len({r.bits[j] for r in rows}) == 1:
                continue
            answer = replies.get(name)
            require(type(answer) is int and answer in (0, 1))
            required.add(name)
            child = [i for i in indices if model.cases[i].bits[j] == str(answer)]
            visit(child, bound - cost)
        require(set(replies) == required)
        checked[key] = bound

    if target:
        visit(range(len(model.cases)), target)
    require(set(checked) == set(claims))
