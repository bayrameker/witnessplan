# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Compile a finite decision contract to an observation-only policy."""

import argparse
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import re
import sys


class Limit(Exception):
    """The search budget was exhausted. This says nothing about feasibility."""


@dataclass(frozen=True)
class Case:
    name: str
    bits: str
    actions: frozenset[str]


@dataclass(frozen=True)
class Model:
    reads: tuple[str, ...]
    costs: tuple[int, ...]
    cases: tuple[Case, ...]


def parse(source):
    reads, costs, rows = [], [], []

    def name(s):
        return re.fullmatch(r"[a-z][a-z0-9_]{0,47}", s)

    for n, line in enumerate(source.splitlines(), 1):
        parts = line.partition("#")[0].split()
        if not parts:
            continue
        match parts:
            case ["read", key, cost] if (
                not rows
                and name(key)
                and key not in reads
                and re.fullmatch("[1-9][0-9]{0,5}", cost)
            ):
                reads.append(key)
                costs.append(int(cost))
            case ["case", label, bits, "->", *actions] if (
                name(label)
                and not any(r.name == label for r in rows)
                and re.fullmatch("[01]+", bits)
                and len(bits) == len(reads)
                and actions
                and all(map(name, actions))
                and len(actions) == len(set(actions))
            ):
                rows.append(Case(label, bits, frozenset(actions)))
            case _:
                raise ValueError(f"invalid or duplicate declaration on line {n}")
        if (
            len(reads) > 16
            or len(rows) > 128
            or sum(len(c.actions) for c in rows) > 512
        ):
            raise Limit("model exceeds 16 reads, 128 cases or 512 allowances")
    if not rows:
        raise ValueError("expected reads followed by cases")
    return Model(tuple(reads), tuple(costs), tuple(rows))


def common(rows):
    return frozenset.intersection(*(r.actions for r in rows))


def conflict(model):
    groups = {}
    for row in model.cases:
        groups.setdefault(row.bits, []).append(row)
    for bits, group in groups.items():
        if not common(group):
            core = group
            for row in group:
                smaller = [r for r in core if r != row]
                if smaller and not common(smaller):
                    core = smaller
            return {
                "status": "impossible",
                "observations": bits,
                "cases": [r.name for r in core],
            }


def synthesize(model, limit=50000):
    blocked = conflict(model)
    if blocked:
        return blocked
    count = 0

    @lru_cache(maxsize=None)
    def best(rows):
        nonlocal count
        count += 1
        if count > limit:
            raise Limit("state budget exceeded")
        choices = common(rows)
        if choices:
            return 0, {"act": min(choices)}
        winner = None
        for i, key in enumerate(model.reads):
            if winner and model.costs[i] >= winner[0]:
                continue
            left = tuple(r for r in rows if r.bits[i] == "0")
            if not left or len(left) == len(rows):
                continue
            right = tuple(r for r in rows if r.bits[i] == "1")
            a, x = best(left)
            b, y = best(right)
            cost = model.costs[i] + max(a, b)
            if winner is None or cost < winner[0]:
                winner = (cost, {"read": key, "0": x, "1": y})
        if winner is None:
            raise AssertionError("indistinguishable conflict escaped grouping")
        return winner

    cost, tree = best(model.cases)
    return {"status": "policy", "worst_cost": cost, "tree": tree}


def require(condition):
    if not condition:
        raise ValueError("invalid certificate or observation")


def verify(model, cert):
    """Replay the certificate without running search. Does not check optimality."""
    require(isinstance(cert, dict))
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
    require(
        cert.get("status") == "policy" and set(cert) == {"status", "tree", "worst_cost"}
    )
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


def step(model, cert, answers):
    """Return one observation request or action. Never perform effects."""
    verify(model, cert)
    require(cert["status"] == "policy" and isinstance(answers, dict))
    require(
        all(
            k in model.reads and type(v) is int and v in (0, 1)
            for k, v in answers.items()
        )
    )
    if not any(
        all(int(r.bits[model.reads.index(k)]) == v for k, v in answers.items())
        for r in model.cases
    ):
        return {"stop": "outside_model"}
    node = cert["tree"]
    while "read" in node:
        key = node["read"]
        if key not in answers:
            return {"read": key}
        node = node[str(answers[key])]
    return {"act": node["act"]}


def extend(model, proposal):
    """Select a minimum total-cost subset of additional observation columns."""
    k = len(model.reads)
    require(proposal.reads[:k] == model.reads and proposal.costs[:k] == model.costs)
    rows = {r.name: r for r in proposal.cases}
    require(len(rows) == len(model.cases))
    for row in model.cases:
        require(
            row.name in rows
            and row.bits == rows[row.name].bits[:k]
            and row.actions == rows[row.name].actions
        )
    blocked = conflict(proposal)
    if blocked:
        return {"status": "insufficient", "conflict": blocked}
    from itertools import combinations

    choices = range(k, len(proposal.reads))
    best = None
    for size in range(len(choices) + 1):
        for indexes in combinations(choices, size):
            cost = sum(proposal.costs[i] for i in indexes)
            if best is not None and cost >= best[0]:
                continue
            groups = {}
            for r in proposal.cases:
                key = r.bits[:k] + "".join(r.bits[i] for i in indexes)
                groups[key] = groups.get(key, r.actions) & r.actions
                if not groups[key]:
                    break
            else:
                best = cost, indexes
    cost, indexes = best
    extra = [proposal.reads[i] for i in indexes]
    lines = [
        f"read {proposal.reads[i]} {proposal.costs[i]}" for i in (*range(k), *indexes)
    ]
    for row in model.cases:
        bits = row.bits + "".join(rows[row.name].bits[i] for i in indexes)
        lines.append(f"case {row.name} {bits} -> " + " ".join(sorted(row.actions)))
    return {
        "status": "sufficient",
        "add": extra,
        "additional_cost": cost,
        "source": "\n".join(lines) + "\n",
    }


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=["compile", "check", "step", "antt", "extend"])
    cli.add_argument("model", type=Path)
    cli.add_argument("extra", nargs="?")
    args = cli.parse_args(argv)
    try:
        model = parse(args.model.read_text(encoding="utf-8"))
        if args.command == "extend":
            require(args.extra is not None)
            proposal = parse(Path(args.extra).read_text(encoding="utf-8"))
            result = extend(model, proposal)
            print(json.dumps(result, indent=2))
            return int(result["status"] == "insufficient")
        if args.command == "check":
            require(args.extra is not None)
            raw = (
                sys.stdin.read()
                if args.extra == "-"
                else Path(args.extra).read_text(encoding="utf-8")
            )
            cert = json.loads(raw, object_pairs_hook=unique)
            verify(model, cert)
            print(json.dumps({"verified": cert["status"]}))
            return 0
        cert = synthesize(model)
        verify(model, cert)
        if args.command == "step":
            require(cert["status"] == "policy")
            answer = step(
                model, cert, json.loads(args.extra or "{}", object_pairs_hook=unique)
            )
            print(json.dumps(answer))
            return int("stop" in answer)
        require(args.extra is None)
        if args.command == "antt":
            from witnessplan_antt import emit

            print(emit(model, cert))
            return 0
        print(json.dumps(cert, indent=2))
        return int(cert["status"] == "impossible")
    except Limit as e:
        print(str(e), file=sys.stderr)
        return 3
    except (OSError, ValueError, RecursionError):
        print("Invalid contract, certificate or observation.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
