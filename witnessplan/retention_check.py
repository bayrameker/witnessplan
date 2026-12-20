# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Verify a partition, its recovery policies and the minimum number of tags."""

from copy import deepcopy
from .check import require
from .model import Case, Limit, Model
from .preflight_check import parameters, verify_preflight
from .resilience_check import verify_resilient_policy

MAX_VALUES = 10
MAX_CLAIMS = 100_000


def inputs(model, action, before, budget, failures):
    early, late = parameters(model, action, before, budget, failures)
    labels = tuple("".join(row.bits[j] for j in early) for row in model.cases)
    values = sorted(set(labels))
    if len(values) > MAX_VALUES:
        raise Limit("more than 10 distinct early values")
    spec = dict(
        format="witnessplan/retention-v1",
        action=action,
        before=[model.reads[j] for j in early],
        budget=budget,
        failures=failures,
        values=values,
    )
    indices = [1 << values.index(v) for v in labels]
    rows = [
        Case(r.name, "".join(r.bits[j] for j in late), r.actions) for r in model.cases
    ]

    def project(mask):
        return Model(
            tuple(model.reads[j] for j in late),
            tuple(model.costs[j] for j in late),
            tuple(r for r, bit in zip(rows, indices, strict=True) if bit & mask),
        )

    return spec, project


def verify_retention(model, action, report, *, before, budget, failures=0):
    """Check all branches and subset inequalities without synthesizing trees."""
    spec, project = inputs(model, action, before, budget, failures)
    require(
        type(report) is dict
        and set(report)
        == set(spec) | {"status", "messages", "bits", "groups", "blocked", "lower"}
    )
    require(all(type(report[k]) is type(v) and report[k] == v for k, v in spec.items()))
    full = (1 << len(spec["values"])) - 1
    blocked = report["blocked"]
    require(type(blocked) is list and len(blocked) <= full)
    forbidden = set()
    size = 0
    for item in blocked:
        require(type(item) is dict and set(item) == {"mask", "proof"})
        mask = item["mask"]
        require(type(mask) is int and 0 < mask <= full and mask not in forbidden)
        proof = item["proof"]
        require(type(proof) is dict and proof.get("status") == "impossible")
        require(type(proof.get("lower_bound")) is dict)
        size += len(proof["lower_bound"])
        if size > MAX_CLAIMS:
            raise Limit("retention proof too large")
        verify_preflight(
            project(mask), action, proof, before=[], budget=budget, failures=failures
        )
        forbidden.add(mask)
    if report["status"] == "impossible":
        require(len(forbidden) == 1 and next(iter(forbidden)).bit_count() == 1)
        require(report["groups"] == [] and report["lower"] == [])
        require(report["messages"] is None and report["bits"] is None)
        return
    groups = report["groups"]
    require(
        report["status"] == "feasible"
        and type(groups) is list
        and 0 < len(groups) <= len(spec["values"])
    )
    require(type(report["messages"]) is int and report["messages"] == len(groups))
    require(
        type(report["bits"]) is int and report["bits"] == (len(groups) - 1).bit_length()
    )
    union = 0
    for group in groups:
        require(type(group) is dict and set(group) == {"mask", "cost", "policy"})
        mask = group["mask"]
        require(type(mask) is int and 0 < mask <= full and mask & union == 0)
        union |= mask
        require(type(group["cost"]) is int and 0 <= group["cost"] <= budget)
        late = project(mask)
        if not any(action in r.actions for r in late.cases):
            require(group["cost"] == 0 and group["policy"] == {"verdict": "deny"})
            continue
        verify_resilient_policy(
            late,
            action,
            group["policy"],
            failures=failures,
            cost=group["cost"],
        )
    require(union == full)
    # Every block not refuted by a supplied proof is provisionally allowed.
    # Omitting a genuine obstruction can only weaken this lower bound.
    lower = report["lower"]
    require(type(lower) is list and len(lower) == full + 1)
    require(
        all(type(n) is int and 0 <= n <= i.bit_count() for i, n in enumerate(lower))
    )
    require(lower[full] == len(groups))
    allowed = [not any(i & b == b for b in forbidden) for i in range(full + 1)]
    for mask in range(1, full + 1):
        block = mask
        while block:
            if allowed[block]:
                require(lower[mask] <= 1 + lower[mask ^ block])
            block = (block - 1) & mask


class RecoveryPlan:
    """A checked installation. The host binds its version and tag to the operation."""

    def __init__(self, model, action, report, *, before, budget, failures=0):
        report = deepcopy(report)
        verify_retention(
            model, action, report, before=before, budget=budget, failures=failures
        )
        require(report["status"] == "feasible")
        self._early = tuple(report["before"])
        self._tags = {
            v: i
            for i, g in enumerate(report["groups"])
            for j, v in enumerate(report["values"])
            if g["mask"] & (1 << j)
        }
        self._trees = tuple(g["policy"] for g in report["groups"])
        self._costs = dict(zip(model.reads, model.costs, strict=True))
        self._budget = budget

    def encode(self, observations):
        """Encode a complete, validated early vector. Persist the returned integer."""
        require(type(observations) is dict and set(observations) == set(self._early))
        require(all(type(v) is int and v in (0, 1) for v in observations.values()))
        vector = "".join(str(observations[k]) for k in self._early)
        require(vector in self._tags)
        return self._tags[vector]

    def recover(self, tag, observe, *, snapshot, closed):
        """Evaluate a closed attempt. No action is executed or authorized by this method."""
        require(type(snapshot) is str and snapshot.strip() and type(closed) is bool)
        events = []
        spent = 0

        def stop(reason):
            return dict(events=events, spent=spent, next={"stop": reason})

        if not closed:
            return stop("attempt_open")
        if type(tag) is not int or not 0 <= tag < len(self._trees):
            return stop("invalid_tag")
        node = self._trees[tag]
        while "read" in node:
            key = node["read"]
            require(spent + self._costs[key] <= self._budget)
            reply = observe(key)
            require(type(reply) is tuple and len(reply) == 2)
            label, value = reply
            require(type(label) is str and label.strip())
            require(value is None or type(value) is int and value in (0, 1))
            spent += self._costs[key]
            events.append(dict(read=key, snapshot=label, value=value))
            if label != snapshot:
                return stop("snapshot_changed")
            branch = "unavailable" if value is None else str(value)
            if branch not in node:
                return stop("failure_limit_exceeded")
            node = node[branch]
        return dict(events=events, spent=spent, next={"act": node["verdict"]})
