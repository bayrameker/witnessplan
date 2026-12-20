# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Collect and independently replay bounded, single-snapshot read sessions."""

from witnessplan import plan, verify_plan
from witnessplan_check import require


def _scope(snapshot, budget):
    require(isinstance(snapshot, str) and bool(snapshot.strip()))
    require(type(budget) is int and budget >= 0)


def _observation(label, value):
    require(isinstance(label, str) and bool(label.strip()))
    require(value is None or (type(value) is int and value in (0, 1)))


def run_session(model, observe, *, snapshot, budget):
    """Call observe(read_name) for (snapshot_label, 0 | 1 | None). Never execute actions."""
    _scope(snapshot, budget)
    answers, unavailable, events, reports = {}, [], [], []
    spent = 0
    while True:
        report = plan(model, answers, without=unavailable, budget=budget - spent)
        reports.append(report)
        decision = report["next"]
        if "read" not in decision:
            break
        key = decision["read"]
        result = observe(key)
        require(isinstance(result, tuple) and len(result) == 2)
        label, value = result
        _observation(label, value)
        spent += model.costs[model.reads.index(key)]
        events.append(dict(read=key, snapshot=label, value=value))
        if label != snapshot:
            decision = {"stop": "snapshot_changed"}
            break
        if value is None:
            unavailable.append(key)
        else:
            answers[key] = value
    trace = dict(
        format="witnessplan/trace-v1",
        snapshot=snapshot,
        budget=budget,
        reports=reports,
        events=events,
        spent=spent,
        next=decision.copy(),
    )
    verify_trace(model, trace, snapshot=snapshot, budget=budget)
    return trace


def verify_trace(model, trace, *, snapshot, budget):
    """Reconstruct evidence, spend and the terminal result without running search."""
    _scope(snapshot, budget)
    require(
        isinstance(trace, dict)
        and set(trace)
        == {"format", "snapshot", "budget", "reports", "events", "spent", "next"}
    )
    require(trace["format"] == "witnessplan/trace-v1" and trace["snapshot"] == snapshot)
    require(
        type(trace["budget"]) is int
        and trace["budget"] == budget
        and type(trace["spent"]) is int
    )
    reports, events = trace["reports"], trace["events"]
    require(isinstance(reports, list) and isinstance(events, list))
    require(
        len(events) <= len(model.reads)
        and len(reports) in (len(events), len(events) + 1)
    )
    costs = dict(zip(model.reads, model.costs))
    known, missing = {}, []
    balance = budget
    for i, event in enumerate(events):
        report = reports[i]
        verify_plan(model, report, known, without=missing, budget=balance)
        require(isinstance(event, dict) and set(event) == {"read", "snapshot", "value"})
        key = event["read"]
        require(report["next"] == {"read": key})
        balance -= costs[key]
        require(balance >= 0)
        _observation(event["snapshot"], event["value"])
        if event["snapshot"] != snapshot:
            require(i + 1 == len(events) == len(reports))
            terminal = {"stop": "snapshot_changed"}
            break
        if event["value"] is None:
            missing.append(key)
        else:
            known[key] = event["value"]
    else:
        require(len(reports) == len(events) + 1)
        verify_plan(model, reports[-1], known, without=missing, budget=balance)
        terminal = reports[-1]["next"]
        require("read" not in terminal)
    require(trace["spent"] == budget - balance and trace["next"] == terminal)
    return terminal.copy()
