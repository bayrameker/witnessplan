# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Compile, inspect and verify finite observation contracts."""

import argparse
import json
import sys
from pathlib import Path

from .audit_check import verify_audit
from .check import require, verify
from .model import Limit, parse, restrict
from .outages import audit
from .planning import plan, step, verify_plan
from .reporting import render
from .reviews import review, verify_review
from .revision import compare, extend
from .solver import synthesize


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def _arguments(argv):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    for name, help_text in [
        ("review", "Review a policy change and propose a checked alternative"),
        ("check-review", "Replay a JSON review without search"),
        ("audit", "Find minimal sufficient read sets and blocking outages"),
        ("check-audit", "Verify all outage witnesses and coverage"),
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
        if name in ("check", "check-plan", "check-trace", "check-audit"):
            p.add_argument("file", help="JSON file or - for stdin")
        if name in ("compile", "check"):
            p.add_argument(
                "--optimal",
                action="store_true",
                help="include or require a worst-cost lower bound for policies",
            )
        if name in ("plan", "check-plan", "antt", "audit", "check-audit"):
            p.add_argument(
                "--given",
                default="{}",
                help="JSON object of known bits from this snapshot",
            )
        if name in ("plan", "check-plan", "antt"):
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
        if name in ("review", "check-review", "compare"):
            p.add_argument("updated", type=Path)
            p.add_argument(
                "--policy",
                type=Path,
                help="pin the original policy certificate",
            )
        if name in ("review", "check-review"):
            p.add_argument(
                "--budget", type=int, help="maximum read cost per revised case"
            )
        if name == "check-review":
            p.add_argument("file", help="JSON review or - for stdin")
        if name == "review":
            p.add_argument(
                "--format", choices=("markdown", "json", "html"), default="markdown"
            )
        if name == "compare":
            p.add_argument(
                "--antt",
                action="store_true",
                help="emit a proof for the first disallowed action",
            )
        if name == "extend":
            p.add_argument("proposal", type=Path)
    return cli.parse_args(argv)


def _revision(args, model):
    updated = parse(args.updated.read_text(encoding="utf-8"))
    cert = (
        None
        if args.policy is None
        else json.loads(
            args.policy.read_text(encoding="utf-8"), object_pairs_hook=unique
        )
    )
    if args.policy is not None:
        require(isinstance(cert, dict))
    if args.command == "check-review":
        gate = verify_review(
            model, updated, _load(args.file), policy=cert, budget=args.budget
        )
        print(json.dumps({"verified": "review", "gate": gate}))
        return 0
    if args.command == "review":
        report = review(model, updated, cert, budget=args.budget)
        print(render(report, args.format))
        return int(report["gate"] == "block")
    if cert is None:
        cert = synthesize(model)
    result = compare(model, updated, cert)
    if args.antt:
        from .antt import regression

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


def _load(filename):
    raw = (
        sys.stdin.read()
        if filename == "-"
        else Path(filename).read_text(encoding="utf-8")
    )
    return json.loads(raw, object_pairs_hook=unique)


def _check(args, model, evidence):
    cert = _load(args.file)
    if args.command == "check-audit":
        verify_audit(model, cert)
        print(json.dumps({"verified": "audit"}))
    elif args.command == "check-trace":
        from .session import verify_trace

        decision = verify_trace(model, cert, snapshot=args.snapshot, budget=args.budget)
        print(json.dumps({"verified": "trace", "next": decision}))
    elif args.command == "check-plan":
        verify_plan(model, cert, evidence, without=args.without, budget=args.budget)
        print(json.dumps({"verified": "plan", "next": cert["next"]}))
    else:
        verify(model, cert, optimal=args.optimal)
        result = {"verified": cert["status"]}
        if "lower_bound" in cert:
            result["optimal"] = True
        print(json.dumps(result))
    return 0


def _emit(args, model, evidence):
    from .antt import emit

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


def _run(args, model):
    evidence = (
        json.loads(args.given, object_pairs_hook=unique)
        if hasattr(args, "given")
        else {}
    )
    if args.command in ("audit", "check-audit"):
        model = restrict(model, evidence)
        if not model.cases:
            print("No matching cases. No audit available.", file=sys.stderr)
            return 1
    if args.command in ("check", "check-plan", "check-trace", "check-audit"):
        return _check(args, model, evidence)
    if args.command in ("compare", "review", "check-review"):
        return _revision(args, model)
    if args.command == "antt":
        return _emit(args, model, evidence)
    if args.command == "audit":
        result = audit(model)
        verify_audit(model, result)
        failed = False
    elif args.command == "extend":
        result = extend(model, parse(args.proposal.read_text(encoding="utf-8")))
        failed = result["status"] == "insufficient"
    elif args.command == "plan":
        result = plan(model, evidence, without=args.without, budget=args.budget)
        failed = "stop" in result["next"]
    elif args.command == "step":
        cert = synthesize(model)
        require(cert["status"] == "policy")
        result = step(model, cert, json.loads(args.answers, object_pairs_hook=unique))
        failed = "stop" in result
    else:
        result = synthesize(model, optimal=args.optimal)
        verify(model, result, optimal=args.optimal)
        failed = result["status"] == "impossible"
    print(json.dumps(result, indent=None if args.command == "step" else 2))
    return int(failed)


def main(argv=None):
    args = _arguments(argv)
    try:
        return _run(args, parse(args.model.read_text(encoding="utf-8")))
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
