# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Evaluate one baseline policy and a checked candidate on every revised case."""

import json

from .check import require, verify
from .model import Model
from .revision import replay
from .solver import synthesize


def _case(model, row, baseline, candidate, budget):
    current = replay(model, baseline["tree"], row)
    proposed = None
    if candidate["status"] == "policy":
        proposed = replay(model, candidate["tree"], row)
        require(proposed["action"] in row.actions)
    issues = []
    if current["missing"]:
        issues.append("missing_read")
    elif current["action"] not in row.actions:
        issues.append("disallowed_action")
    if budget is not None and current["cost"] is not None and current["cost"] > budget:
        issues.append("budget_exceeded")
    return dict(
        name=row.name,
        bits=row.bits,
        allowed=sorted(row.actions),
        issues=issues,
        current=current,
        candidate=proposed,
    )


def _report(before, after, baseline, candidate, budget):
    require(budget is None or (type(budget) is int and budget >= 0))
    verify(before, baseline)
    require(baseline["status"] == "policy")
    verify(after, candidate, optimal=True)
    cases = [_case(after, r, baseline, candidate, budget) for r in after.cases]
    failed = sum(bool(row["issues"]) for row in cases)
    costs = [row["current"]["cost"] for row in cases]
    old_names = {r.name for r in before.cases}
    new_names = {r.name for r in after.cases}
    return dict(
        format="witnessplan/review-v1",
        added=sorted(new_names - old_names),
        removed=sorted(old_names - new_names),
        gate="block" if failed else "pass",
        budget=budget,
        failed=failed,
        reads=list(after.reads),
        costs=list(after.costs),
        current_cost=None if None in costs else max(costs),
        baseline=baseline,
        candidate=candidate,
        cases=cases,
    )


def review(before: Model, after: Model, policy=None, *, budget=None) -> dict:
    """Check a baseline under revised prices and rules. Never execute an action."""
    baseline = synthesize(before) if policy is None else policy
    require(isinstance(baseline, dict) and baseline.get("status") == "policy")
    candidate = synthesize(after, optimal=True)
    return _report(before, after, baseline, candidate, budget)


def _canonical(value):
    # JSON comparison distinguishes booleans, integers and floats.
    return json.dumps(value, sort_keys=True, allow_nan=False)


def verify_review(
    before: Model, after: Model, report: dict, *, policy=None, budget=None
) -> str:
    """Replay both certificates without search. Pin a trusted baseline when available."""
    require(isinstance(report, dict))
    baseline = report.get("baseline")
    if policy is not None:
        require(_canonical(baseline) == _canonical(policy))
    expected = _report(before, after, baseline, report.get("candidate"), budget)
    require(_canonical(report) == _canonical(expected))
    return expected["gate"]
