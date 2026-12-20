# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Verify both boundaries of an availability audit without invoking the planner."""

from .check import require, verify
from .model import Model, restrict


def _coverage(reads, groups):
    """Mark supersets and reject any claim already implied by a smaller one."""
    covered = bytearray(1 << len(reads))
    for group in groups:
        require(isinstance(group, list) and len(group) <= len(reads))
        require(all(name in reads for name in group))
        require(len(group) == len(set(group)))
        mask = sum(1 << reads.index(name) for name in group)
        require(not covered[mask])
        covered[mask] = 1

    # Every proper subset can be reached by removing one bit at a time.
    for i in range(len(reads)):
        bit = 1 << i
        for mask in range(len(covered)):
            if mask & bit and covered[mask ^ bit]:
                require(covered[mask] != 1)
                covered[mask] = 2
    return covered


def verify_audit(model: Model, report: dict) -> None:
    """Check sufficiency, conflict witnesses, minimality and exhaustive coverage."""
    require(model.cases and len(model.reads) <= 16)
    require(
        isinstance(report, dict)
        and set(report) == {"format", "reads", "sufficient", "cuts"}
    )
    require(
        report["format"] == "witnessplan/audit-v1"
        and report["reads"] == list(model.reads)
    )
    sets, cuts = report["sufficient"], report["cuts"]
    require(isinstance(sets, list) and isinstance(cuts, list))
    require(len(sets) + len(cuts) <= 1 << (len(model.reads) + 1))
    require(
        all(isinstance(c, dict) and set(c) == {"without", "conflict"} for c in cuts)
    )
    enough = _coverage(model.reads, sets)
    blocked = _coverage(model.reads, [c["without"] for c in cuts])

    for names in sets:
        columns = [model.reads.index(name) for name in names]
        views = {}
        for row in model.cases:
            key = tuple(row.bits[j] for j in columns)
            views.setdefault(key, []).append(row.actions)
        require(all(frozenset.intersection(*choices) for choices in views.values()))

    for cut in cuts:
        cert = cut["conflict"]
        require(isinstance(cert, dict) and cert.get("status") == "impossible")
        verify(restrict(model, {}, cut["without"]), cert)

    # Reversing the table pairs each available mask with its missing complement.
    require(all(bool(a) != bool(b) for a, b in zip(enough, reversed(blocked))))
