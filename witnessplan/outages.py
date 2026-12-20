# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Find every minimal sufficient read set and every minimal blocking outage."""

from .check import require
from .model import Model, restrict
from .solver import conflict


def _feasible(rows, available):
    # Equal projected answers force one action across the entire group.
    groups = {}
    for bits, actions in rows:
        key = bits & available
        groups[key] = groups.get(key, actions) & actions
        if not groups[key]:
            return False
    return True


def _minimal(table):
    """For a monotone predicate, only immediate predecessors need checking."""
    for mask, holds in enumerate(table):
        if not holds:
            continue
        remaining = mask
        while remaining:
            bit = remaining & -remaining
            if table[mask ^ bit]:
                break
            remaining ^= bit
        else:
            yield mask


def audit(model: Model) -> dict:
    """Compute availability requirements without assuming a preference over actions."""
    require(model.cases and len(model.reads) <= 16)
    full = (1 << len(model.reads)) - 1
    # Bit i names read i. A projection with no remaining reads is valid.
    rows = [(int(r.bits[::-1] or "0", 2), r.actions) for r in model.cases]
    possible = bytearray(_feasible(rows, mask) for mask in range(full + 1))
    blocked = bytearray(not possible[full ^ mask] for mask in range(full + 1))

    def names(mask):
        return [key for i, key in enumerate(model.reads) if mask & (1 << i)]

    cuts = []
    for mask in _minimal(blocked):
        lost = names(mask)
        witness = conflict(restrict(model, {}, lost))
        if witness is None:
            raise AssertionError("blocking outage has no conflicting group")
        cuts.append({"without": lost, "conflict": witness})
    return {
        "format": "witnessplan/audit-v1",
        "reads": list(model.reads),
        "sufficient": [names(mask) for mask in _minimal(possible)],
        "cuts": cuts,
    }
