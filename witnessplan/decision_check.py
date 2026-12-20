# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Validate a proposed action against original rows without calling the planner."""

from .check import require, verify
from .model import Case, Model, matching, restrict


def classification(model: Model, action: str) -> Model:
    """Reduce the fixed membership question to a binary observation contract."""
    require(
        isinstance(action, str) and any(action in row.actions for row in model.cases)
    )
    return Model(
        model.reads,
        model.costs,
        tuple(
            Case(
                row.name,
                row.bits,
                frozenset({"allow" if action in row.actions else "deny"}),
            )
            for row in model.cases
        ),
    )


def _check_basis(model, action, given, basis, allowed):
    require(isinstance(basis, dict) and set(basis) == {"facts", "necessary"})
    facts, necessary = basis["facts"], basis["necessary"]
    require(
        isinstance(facts, dict)
        and isinstance(necessary, dict)
        and set(necessary) == set(facts)
    )
    rows = matching(model, facts)
    require(rows and all(k in given and given[k] == v for k, v in facts.items()))
    require(all((action in r.actions) == allowed for r in rows))
    for omitted, witness in necessary.items():
        weaker = {k: v for k, v in facts.items() if k != omitted}
        require(
            any(
                r.name == witness and (action in r.actions) != allowed
                for r in matching(model, weaker)
            )
        )


def verify_decision(
    model: Model,
    action: str,
    given: dict,
    report: dict,
    *,
    snapshot: str,
    without=(),
    budget=None,
) -> bool:
    """Return True only for a valid allow. Invalid records raise ValueError."""
    require(
        isinstance(report, dict)
        and set(report)
        == {
            "format",
            "snapshot",
            "action",
            "given",
            "without",
            "budget",
            "verdict",
            "permits",
            "forbids",
            "next",
            "basis",
            "certificate",
        }
    )
    require(
        report["format"] == "witnessplan/decision-v1" and report["action"] == action
    )
    require(
        isinstance(snapshot, str)
        and snapshot.strip()
        and report["snapshot"] == snapshot
    )
    require(budget is None or (type(budget) is int and budget >= 0))
    require(type(report["budget"]) is type(budget) and report["budget"] == budget)
    model_for_action = classification(model, action)
    subset = restrict(model_for_action, given, without)
    rows = matching(model, report["given"])
    require(report["given"] == given and report["without"] == sorted(without))
    yes = [r.name for r in rows if action in r.actions]
    no = [r.name for r in rows if action not in r.actions]
    require(report["permits"] == yes and report["forbids"] == no)
    cert = report["certificate"]
    if yes and no:
        require(report["verdict"] == "unresolved" and report["basis"] is None)
        verify(subset, cert, optimal=True)
        if cert["status"] == "impossible":
            expected = {"stop": "insufficient_evidence"}
        elif budget is not None and cert["worst_cost"] > budget:
            expected = {"stop": "budget_exceeded"}
        else:
            require("read" in cert["tree"])
            expected = {"read": cert["tree"]["read"]}
        require(report["next"] == expected)
        return False

    require(cert is None and report["next"] is None)
    if not rows:
        require(report["verdict"] == "outside_model" and report["basis"] is None)
        return False
    allowed = bool(yes)
    require(report["verdict"] == ("allow" if allowed else "deny"))
    _check_basis(model, action, given, report["basis"], allowed)
    return allowed
