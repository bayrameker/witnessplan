# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Exact fixed-width retention for recovery after a worker loses local state."""

from .model import Limit
from .preflight import preflight
from .retention_check import inputs, verify_retention, MAX_CLAIMS


def retain(model, action, *, before, budget, failures=0):
    """Assume all early values are available. Minimize the number of retained labels."""
    spec, project = inputs(model, action, before, budget, failures)
    full = (1 << len(spec["values"])) - 1
    blocked = {}
    viable = {}
    claims = 0

    def finish(groups, lower):
        report = dict(
            **spec,
            status="feasible" if groups else "impossible",
            groups=groups,
            messages=len(groups) if groups else None,
            bits=(len(groups) - 1).bit_length() if groups else None,
            blocked=list(blocked.values()),
            lower=lower,
        )
        verify_retention(
            model, action, report, before=before, budget=budget, failures=failures
        )
        return report

    def price(late, node):
        if "verdict" in node:
            return 0
        return late.costs[late.reads.index(node["read"])] + max(
            price(late, child) for k, child in node.items() if k != "read"
        )

    # An unserviceable subset rules out all of its supersets. Preserve its
    # adversary proof, so even the minimum message count is independently checkable.
    for mask in sorted(range(1, full + 1), key=int.bit_count):
        if any(mask & b == b for b in blocked):
            continue
        late = project(mask)
        if not any(action in r.actions for r in late.cases):
            tree = {"verdict": "deny"}
        else:
            report = preflight(
                late, action, before=(), budget=budget, failures=failures
            )
            if report["status"] == "impossible":
                claims += len(report["lower_bound"])
                if claims > MAX_CLAIMS:
                    raise Limit("retention proof too large")
                item = {"mask": mask, "proof": report}
                if mask.bit_count() == 1:
                    blocked = {mask: item}
                    return finish([], [])
                blocked[mask] = item
                continue
            tree = report["policy"]["after"]
        viable[mask] = dict(mask=mask, policy=tree, cost=price(late, tree))

    # Process subsets in numeric order. Restrict candidate groups to those
    # containing the first remaining value to avoid permutations of tags.
    lower = [0] + [full + 1] * full
    choices = {}
    for mask in range(1, full + 1):
        group = mask
        first = mask & -mask
        while group:
            if group & first and group in viable:
                n = 1 + lower[mask ^ group]
                if n < lower[mask]:
                    lower[mask] = n
                    choices[mask] = group
            group = (group - 1) & mask
    groups = []
    pending = full
    while pending:
        chosen = choices[pending]
        groups.append(viable[chosen])
        pending ^= chosen
    return finish(groups, lower)
