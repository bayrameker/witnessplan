# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Compile a finite decision contract to an observation-only policy."""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys

from witnessplan_check import require, verify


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


def synthesize(model, limit=50000, *, optimal=False):
    """Solve exact minimax cost. Optionally include a lower-bound witness."""
    require(model.cases)
    blocked = conflict(model)
    if blocked:
        return blocked

    full = (1 << len(model.cases)) - 1
    ones = [0] * len(model.reads)
    supports = {}
    actions = []
    for i, row in enumerate(model.cases):
        bit = 1 << i
        for j, value in enumerate(row.bits):
            if value == "1":
                ones[j] |= bit
        actions.append(sorted(row.actions))
        for action in row.actions:
            supports[action] = supports.get(action, 0) | bit

    # Store only the best first choice. Materialize the winning tree once.
    cache = {}

    def best(mask):
        if mask in cache:
            return cache[mask]
        if len(cache) >= limit:
            raise Limit("state budget exceeded")
        cache[mask] = None  # Every recursive edge strictly reduces the subset.
        first = (mask & -mask).bit_length() - 1
        for action in actions[first]:
            if mask & supports[action] == mask:
                cache[mask] = (0, action)
                return cache[mask]

        winner = None
        for i, price in enumerate(model.costs):
            right = mask & ones[i]
            if not right or right == mask or (winner and price >= winner[0]):
                continue
            cost = price + max(best(mask ^ right)[0], best(right)[0])
            if winner is None or cost < winner[0]:
                winner = (cost, i)
        if winner is None:
            raise AssertionError("indistinguishable conflict escaped grouping")
        cache[mask] = winner
        return winner

    def tree(mask):
        cost, choice = cache[mask]
        if not cost:
            return {"act": choice}
        right = mask & ones[choice]
        return {"read": model.reads[choice], "0": tree(mask ^ right), "1": tree(right)}

    claims = {}

    def certify(mask):
        # To refute every cheaper tree, give a hard answer for each affordable
        # splitting root. A shared child needs just one claim.
        key = format(mask, "x")
        if key in claims:
            return
        bound = cache[mask][0]
        replies = {}
        for i, price in enumerate(model.costs):
            right = mask & ones[i]
            if price >= bound or right in (0, mask):
                continue
            left = mask ^ right
            hard = right if cache[right][0] > cache[left][0] else left
            replies[model.reads[i]] = int(hard == right)
            certify(hard)
        claims[key] = {"bound": bound, "answers": replies}

    cost = best(full)[0]
    result = {"status": "policy", "worst_cost": cost, "tree": tree(full)}
    if optimal:
        if cost:
            certify(full)
        result["lower_bound"] = claims
    return result


def matching(model, answers):
    require(
        isinstance(answers, dict)
        and all(
            k in model.reads and type(v) is int and v in (0, 1)
            for k, v in answers.items()
        )
    )
    evidence = [(model.reads.index(k), str(v)) for k, v in answers.items()]
    return tuple(r for r in model.cases if all(r.bits[i] == v for i, v in evidence))


def restrict(model, answers, without=()):
    """Condition the listed worlds on evidence, then hide unavailable columns."""
    rows = matching(model, answers)
    require(
        isinstance(without, (list, tuple))
        and all(key in model.reads and key not in answers for key in without)
    )
    require(len(set(without)) == len(without))
    keep = [
        i for i, k in enumerate(model.reads) if k not in answers and k not in without
    ]
    return Model(
        tuple(model.reads[i] for i in keep),
        tuple(model.costs[i] for i in keep),
        tuple(Case(r.name, "".join(r.bits[i] for i in keep), r.actions) for r in rows),
    )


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


def compare(before, after, cert=None):
    """Test the prior policy on each revised case. Match reads by name."""
    if cert is None:
        cert = synthesize(before)
    verify(before, cert)
    require(cert["status"] == "policy")
    columns = {name: i for i, name in enumerate(after.reads)}
    failures = []
    costs = []
    for row in after.cases:
        node = cert["tree"]
        path = {}
        cost = 0
        while "read" in node:
            key = node["read"]
            if key not in columns:
                failures.append({"case": row.name, "path": path, "missing_read": key})
                break
            j = columns[key]
            path[key] = int(row.bits[j])
            cost += after.costs[j]
            node = node[row.bits[j]]
        else:
            costs.append(cost)
            if node["act"] not in row.actions:
                failures.append(
                    {
                        "case": row.name,
                        "path": path,
                        "selected": node["act"],
                        "allowed": sorted(row.actions),
                    }
                )
    return {
        "compatible": not failures,
        "checked": len(after.cases),
        "original_worst_cost": cert["worst_cost"],
        "replayed_worst_cost": max(costs) if len(costs) == len(after.cases) else None,
        "failures": failures,
    }


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def _arguments(argv):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    for name, help_text in [
        ("compile", "Optimize a complete contract"),
        ("check", "Replay a policy or impossibility certificate"),
        ("plan", "Choose a next step from current evidence and remaining budget"),
        ("check-plan", "Replay a plan against independently supplied evidence"),
        ("check-trace", "Replay a complete read session without search"),
        ("step", "Follow the original policy from the root"),
        ("compare", "Test an old policy on a revised contract"),
        ("extend", "Select sufficient additional reads"),
        ("antt", "Emit an AnTT module for all or selected cases"),
    ]:
        p = sub.add_parser(name, help=help_text, description=help_text)
        p.add_argument("model", type=Path)
        if name in ("check", "check-plan", "check-trace"):
            p.add_argument("file", help="JSON file or - for stdin")
        if name in ("compile", "check"):
            p.add_argument(
                "--optimal",
                action="store_true",
                help="include or require a worst-cost lower bound for policies",
            )
        if name in ("plan", "check-plan", "antt"):
            p.add_argument(
                "--given",
                default="{}",
                help="JSON object of known bits from this snapshot",
            )
            p.add_argument(
                "--without",
                action="append",
                default=[],
                metavar="READ",
                help="unavailable observation, repeatable",
            )
        if name in ("plan", "check-plan"):
            p.add_argument(
                "--budget", type=int, help="maximum additional cost on every path"
            )
        if name == "check-trace":
            p.add_argument("--snapshot", required=True)
            p.add_argument("--budget", type=int, required=True)
        if name == "step":
            p.add_argument("answers", nargs="?", default="{}")
        if name == "compare":
            p.add_argument("updated", type=Path)
            p.add_argument(
                "--policy",
                type=Path,
                help="saved policy, defaults to compiling the old contract",
            )
            p.add_argument(
                "--antt",
                action="store_true",
                help="emit a proof for the first disallowed action",
            )
        if name == "extend":
            p.add_argument("proposal", type=Path)
    return cli.parse_args(argv)


def main(argv=None):
    args = _arguments(argv)
    try:
        model = parse(args.model.read_text(encoding="utf-8"))
        if args.command == "compare":
            updated = parse(args.updated.read_text(encoding="utf-8"))
            cert = (
                synthesize(model)
                if args.policy is None
                else json.loads(
                    args.policy.read_text(encoding="utf-8"), object_pairs_hook=unique
                )
            )
            result = compare(model, updated, cert)
            if args.antt:
                from witnessplan_antt import regression

                if not set(model.reads) <= set(updated.reads) or not result["failures"]:
                    print(
                        "A disallowed action and all original columns are required.",
                        file=sys.stderr,
                    )
                    return 1
                print(regression(model, updated, cert, result["failures"][0]["case"]))
                return 0
            print(json.dumps(result, indent=2))
            return int(not result["compatible"])
        if args.command == "extend":
            result = extend(model, parse(args.proposal.read_text(encoding="utf-8")))
            print(json.dumps(result, indent=2))
            return int(result["status"] == "insufficient")
        if args.command in ("plan", "check-plan", "antt"):
            evidence = json.loads(args.given, object_pairs_hook=unique)
        if args.command in ("check", "check-plan", "check-trace"):
            raw = (
                sys.stdin.read()
                if args.file == "-"
                else Path(args.file).read_text(encoding="utf-8")
            )
            cert = json.loads(raw, object_pairs_hook=unique)
            if args.command == "check-trace":
                from witnessplan_session import verify_trace

                decision = verify_trace(
                    model, cert, snapshot=args.snapshot, budget=args.budget
                )
                print(json.dumps({"verified": "trace", "next": decision}))
            elif args.command == "check-plan":
                verify_plan(
                    model, cert, evidence, without=args.without, budget=args.budget
                )
                print(json.dumps({"verified": "plan", "next": cert["next"]}))
            else:
                verify(model, cert, optimal=args.optimal)
                result = {"verified": cert["status"]}
                if "lower_bound" in cert:
                    result["optimal"] = True
                print(json.dumps(result))
            return 0
        if args.command == "plan":
            result = plan(model, evidence, without=args.without, budget=args.budget)
            print(json.dumps(result, indent=2))
            return int("stop" in result["next"])
        if args.command == "antt":
            from witnessplan_antt import emit

            subset = restrict(model, evidence, args.without)
            if not subset.cases:
                print("No matching cases. No theorem emitted.", file=sys.stderr)
                return 1
            cert = synthesize(subset)
            verify(subset, cert)
            if evidence or args.without:
                print(
                    "-- Conditional model. Given "
                    + json.dumps(evidence, sort_keys=True)
                    + ". Unavailable "
                    + json.dumps(sorted(args.without))
                    + "."
                )
            print(emit(subset, cert))
            return 0
        if args.command == "step":
            cert = synthesize(model)
            require(cert["status"] == "policy")
            answer = step(
                model, cert, json.loads(args.answers, object_pairs_hook=unique)
            )
            print(json.dumps(answer))
            return int("stop" in answer)
        cert = synthesize(model, optimal=args.optimal)
        verify(model, cert, optimal=args.optimal)
        print(json.dumps(cert, indent=2))
        return int(cert["status"] == "impossible")
    except Limit as e:
        print(str(e), file=sys.stderr)
        return 3
    except (OSError, ValueError, RecursionError) as exc:
        # Only parser diagnostics created here may expose a line number.
        message = (
            str(exc)
            if type(exc) is ValueError
            and str(exc).startswith("invalid or duplicate declaration on line ")
            else "Invalid contract, certificate or observation."
        )
        print(message, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
