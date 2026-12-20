# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Condition a decision on evidence and verify a single plan."""

from .check import require, verify
from .model import matching, restrict
from .solver import synthesize


def _report(subset, cert, budget):
    require(budget is None or (type(budget) is int and budget >= 0))
    if not subset.cases:
        require(cert is None)
        decision = {"stop": "outside_model"}
    else:
        verify(subset, cert, optimal=True)
        if cert["status"] == "impossible":
            decision = {"stop": "insufficient_evidence"}
        elif budget is not None and cert["worst_cost"] > budget:
            decision = {"stop": "budget_exceeded"}
        else:
            root = cert["tree"]
            decision = {"act": root["act"]} if "act" in root else {"read": root["read"]}
    return {
        "next": decision,
        "remaining_cases": len(subset.cases),
        "remaining_reads": list(subset.reads),
        "certificate": cert,
    }


def plan(model, answers, *, without=(), budget=None):
    """Replan from a single snapshot. Only future reads count against budget."""
    subset = restrict(model, answers, without)
    cert = synthesize(subset, optimal=True) if subset.cases else None
    return _report(subset, cert, budget)


def verify_plan(model, report, answers, *, without=(), budget=None):
    """Replay a report against caller-supplied evidence, without synthesis."""
    require(isinstance(report, dict))
    expected = _report(
        restrict(model, answers, without), report.get("certificate"), budget
    )
    require(type(report.get("remaining_cases")) is int and report == expected)


def step(model, cert, answers):
    """Return one observation request or action. Never perform effects."""
    verify(model, cert)
    require(cert["status"] == "policy")
    if not matching(model, answers):
        return {"stop": "outside_model"}
    node = cert["tree"]
    while "read" in node:
        key = node["read"]
        if key not in answers:
            return {"read": key}
        node = node[str(answers[key])]
    return {"act": node["act"]}
