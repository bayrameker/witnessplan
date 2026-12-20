# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Assess one proposed action, even when another action is always legal."""

from .check import require
from .decision_check import classification, verify_decision
from .model import Model, matching, restrict
from .solver import synthesize


def _basis(model, action, given, allowed):
    """Delete redundant facts and retain one opposite case per necessary fact."""
    facts = dict(given)
    necessary = {}
    # A witness for an earlier deletion attempt remains possible as facts are removed.
    # Try dropping later declarations first to make tie-breaking reproducible.
    for key in reversed(model.reads):
        if key not in facts:
            continue
        weaker = {k: v for k, v in facts.items() if k != key}
        witness = next(
            (r for r in matching(model, weaker) if (action in r.actions) != allowed),
            None,
        )
        if witness is None:
            facts = weaker
        else:
            necessary[key] = witness.name
    return {"facts": facts, "necessary": necessary}


def assess(
    model: Model, action: str, given: dict, *, snapshot: str, without=(), budget=None
) -> dict:
    """Classify a proposal on one fixed snapshot. No tool or action is executed."""
    require(isinstance(snapshot, str) and snapshot.strip())
    require(budget is None or (type(budget) is int and budget >= 0))
    subset = restrict(classification(model, action), given, without)
    yes = [r.name for r in subset.cases if "allow" in r.actions]
    no = [r.name for r in subset.cases if "deny" in r.actions]
    basis = cert = step = None
    if not subset.cases:
        verdict = "outside_model"
    elif yes and no:
        verdict = "unresolved"
        cert = synthesize(subset, optimal=True)
        if cert["status"] == "impossible":
            step = {"stop": "insufficient_evidence"}
        elif budget is not None and cert["worst_cost"] > budget:
            step = {"stop": "budget_exceeded"}
        else:
            step = {"read": cert["tree"]["read"]}
    else:
        verdict = "allow" if yes else "deny"
        basis = _basis(model, action, given, bool(yes))
    report = dict(
        format="witnessplan/decision-v1",
        snapshot=snapshot,
        action=action,
        given=dict(given),
        without=sorted(without),
        budget=budget,
        verdict=verdict,
        permits=yes,
        forbids=no,
        next=step,
        basis=basis,
        certificate=cert,
    )
    verify_decision(
        model, action, given, report, snapshot=snapshot, without=without, budget=budget
    )
    return report
