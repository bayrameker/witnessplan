# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Compile, inspect and verify finite observation contracts."""

import argparse
import json
import sys
from pathlib import Path

from .audit_check import verify_audit
from .check import require, verify
from .decision_check import classification, verify_decision
from .decisions import assess
from .incident_audit import audit_incident_policy
from .incidents import diagnose
from .incident_model import overlap_incidents
from .model import Limit, parse, restrict
from .outages import audit
from .planning import plan, step, verify_plan
from .preflight import preflight
from .preflight_check import verify_preflight
from .reporting import render
from .resilience import resilience
from .retention import retain
from .retention_check import verify_retention
from .reviews import review, verify_review
from .revision import compare, extend
from .solver import synthesize
from .upgrade import InvalidUpgrade, check_upgrade, summarize_upgrade


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def _arguments(argv):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    upgrade = sub.add_parser(
        "upgrade", help="Check a new worker's lookup plan for saved tags"
    )
    upgrade.add_argument("saved", type=Path, help="frozen tag-to-route map")
    upgrade.add_argument("candidate", type=Path, help="readers, plan and budget")
    upgrade.add_argument("--json", action="store_true", help="emit per-tag results")
    race = sub.add_parser("race", help="Replay two workers recovering the same order")
    fmt = race.add_mutually_exclusive_group()
    fmt.add_argument(
        "--json", action="store_true", help="include every scheduled trace"
    )
    fmt.add_argument(
        "--html", action="store_true", help="build an offline interactive comparison"
    )
    race.add_argument(
        "--rule",
        choices=("timeout", "closed", "atomic", "revisit", "key", "stored"),
        help="gate one rule, returning 1 on missing or duplicate writes",
    )
    for name, help_text in [
        (
            "check-incidents",
            "Test a saved tree against the installed routes without replanning",
        ),
        ("retain", "Minimize the number of early values retained as recovery tags"),
        ("check-retention", "Check a recovery partition and prove its tag count"),
        (
            "preflight",
            "Find the least evidence needed before a write to permit recovery",
        ),
        (
            "check-preflight",
            "Verify a preflight tree and its lower bound without search",
        ),
        ("diagnose", "Check for stale or missing replies and price possible upgrades"),
        ("resilience", "Price an action check when reads can fail without notice"),
        ("assess", "Check one proposed action against every compatible case"),
        ("check-decision", "Replay a decision. Only a verified allow exits zero"),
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
        if name in ("assess", "check-decision"):
            p.add_argument("action", help="proposed action declared by the model")
            p.add_argument("--snapshot", required=True)
        if name in ("preflight", "check-preflight", "retain", "check-retention"):
            p.add_argument("action", help="action to classify after dispatch")
            p.add_argument(
                "--before",
                action="append",
                default=[],
                metavar="READ",
                help="available only before dispatch, repeatable",
            )
            p.add_argument(
                "--budget",
                type=int,
                required=True,
                help="maximum recovery cost after dispatch",
            )
            p.add_argument(
                "--failures",
                type=int,
                default=0,
                help="number of possible failed recovery reads",
            )
            if name in ("check-preflight", "check-retention"):
                p.add_argument("file", help="saved plan JSON or - for stdin")
        if name == "diagnose":
            p.add_argument("--format", choices=("json", "antt"), default="json")
            p.add_argument(
                "--guard-upgrades",
                action="store_true",
                help="require a decision to remain possible after any further upgrades",
            )
        if name in ("diagnose", "check-incidents"):
            p.add_argument("action", help="proposed action")
            p.add_argument(
                "--overlap",
                action="store_true",
                help="also combine each pure lag mode with each pure outage",
            )
            p.add_argument("spec", help="incident and upgrade JSON file or - for stdin")
            p.add_argument(
                "--installed",
                action="append",
                default=[],
                metavar="READ",
                help="already upgraded source, repeatable",
            )
            p.add_argument(
                "--budget", type=int, help="worst-case per-decision read budget"
            )
        if name == "check-incidents":
            p.add_argument("file", help="saved tree or planner report, or - for stdin")
        if name == "resilience":
            p.add_argument("action", help="proposed action declared by the model")
            p.add_argument(
                "--failures", type=int, required=True, help="maximum failed attempts"
            )
            p.add_argument(
                "--budget",
                type=int,
                help="block if the hidden optimum exceeds this cost",
            )
            p.add_argument("--format", choices=("json", "antt"), default="json")
        if name == "antt":
            p.add_argument(
                "--action", help="check the binary classifier for a proposal"
            )
        if name in (
            "check",
            "check-plan",
            "check-trace",
            "check-audit",
            "check-decision",
        ):
            p.add_argument("file", help="JSON file or - for stdin")
        if name in ("compile", "check"):
            p.add_argument(
                "--optimal",
                action="store_true",
                help="include or require a worst-cost lower bound for policies",
            )
        if name in (
            "assess",
            "check-decision",
            "plan",
            "check-plan",
            "antt",
            "audit",
            "check-audit",
        ):
            p.add_argument(
                "--given",
                default="{}",
                help="JSON object of known bits from this snapshot",
            )
        if name in ("assess", "check-decision", "plan", "check-plan", "antt"):
            p.add_argument(
                "--without",
                action="append",
                default=[],
                metavar="READ",
                help="unavailable observation, repeatable",
            )
        if name in ("assess", "check-decision", "plan", "check-plan"):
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
    parsed = cli.parse_args(argv)
    if parsed.command == "race" and parsed.html and parsed.rule:
        race.error("--html compares all rules. Use --rule separately.")
    return parsed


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
    from .antt import emit, proposal

    original = restrict(model, evidence, args.without)
    subset = (
        original
        if args.action is None
        else restrict(classification(model, args.action), evidence, args.without)
    )
    if not subset.cases:
        print("No matching cases. No theorem emitted.", file=sys.stderr)
        return 1
    cert = synthesize(subset)
    verify(subset, cert)
    if args.action is not None:
        print("-- Binary classifier for the proposed action " + args.action)
    if evidence or args.without:
        print(
            "-- Conditional model. Given "
            + json.dumps(evidence, sort_keys=True)
            + ". Unavailable "
            + json.dumps(sorted(args.without))
            + "."
        )
    print(
        emit(subset, cert)
        if args.action is None
        else proposal(original, args.action, subset, cert)
    )
    return 0


def _run(args, model):
    evidence = (
        json.loads(args.given, object_pairs_hook=unique)
        if hasattr(args, "given")
        else {}
    )
    if args.command in ("preflight", "check-preflight", "retain", "check-retention"):
        params = dict(before=args.before, budget=args.budget, failures=args.failures)
        if args.command == "check-retention":
            report = _load(args.file)
            verify_retention(model, args.action, report, **params)
        elif args.command == "check-preflight":
            report = _load(args.file)
            verify_preflight(model, args.action, report, **params)
        else:
            planner = retain if args.command == "retain" else preflight
            report = planner(model, args.action, **params)
            print(json.dumps(report, indent=2))
        return int(report["status"] != "feasible")
    if args.command in ("diagnose", "check-incidents"):
        spec = _load(args.spec)
        if args.overlap:
            spec = overlap_incidents(model, args.action, spec)
        if args.command == "check-incidents":
            saved = _load(args.file)
            require(type(saved) is dict)
            tree = saved
            if "format" in saved:
                require(saved.get("action") == args.action)
                if saved["format"] == "witnessplan/incidents-v1":
                    saved = saved.get("current")
                    require(type(saved) is dict)
                else:
                    require(saved["format"] == "witnessplan/resilience-v1")
                tree = saved.get("policy")
            audit_result = audit_incident_policy(
                model,
                args.action,
                spec,
                tree,
                installed=args.installed,
                budget=args.budget,
            )
            audit_result["overlap"] = args.overlap
            print(json.dumps(audit_result, indent=2))
            return int(not audit_result["passes"])
        report = diagnose(
            model,
            args.action,
            spec,
            installed=args.installed,
            budget=args.budget,
            guard_upgrades=args.guard_upgrades,
        )
        if args.format == "antt":
            from .resilience_antt import emit_incident

            current = report["current"]
            if current["status"] != "feasible":
                print(
                    "Installed design does not pass. No theorem emitted.",
                    file=sys.stderr,
                )
                return 1
            print(
                emit_incident(
                    model,
                    args.action,
                    spec,
                    current["policy"],
                    installed=args.installed,
                    cost=current["cost"],
                ),
                end="",
            )
            return 0
        report["overlap"] = args.overlap
        print(json.dumps(report, indent=2))
        return int(report["current"]["status"] != "feasible")
    if args.command == "resilience":
        report = resilience(
            model, args.action, failures=args.failures, budget=args.budget
        )
        if args.format == "antt":
            from .resilience_antt import emit_resilience

            if report["status"] != "feasible":
                print("No in-budget policy. No theorem emitted.", file=sys.stderr)
                return 1
            print(
                emit_resilience(
                    model,
                    args.action,
                    report["policy"],
                    failures=args.failures,
                    cost=report["costs"]["hidden"],
                ),
                end="",
            )
        else:
            print(json.dumps(report, indent=2))
        return int(report["status"] != "feasible")
    if args.command in ("assess", "check-decision"):
        scope = dict(snapshot=args.snapshot, without=args.without, budget=args.budget)
        if args.command == "assess":
            record = assess(model, args.action, evidence, **scope)
            print(json.dumps(record, indent=2))
            return int(record["verdict"] != "allow")
        record = _load(args.file)
        allowed = verify_decision(model, args.action, evidence, record, **scope)
        print(json.dumps({"verified": "decision", "verdict": record["verdict"]}))
        return int(not allowed)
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
    if args.command == "race":
        from .race import compare_rules, summarize

        results = compare_rules()
        if args.html:
            from importlib.resources import files

            page = (
                files("witnessplan").joinpath("race.html").read_text(encoding="utf-8")
            )
            print(
                page.replace(
                    "__TRACES__",
                    json.dumps(results, separators=(",", ":")).replace("<", "\\u003c"),
                )
            )
            return 0
        if args.rule:
            result = results[args.rule]
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(args.rule, result["counts"])
                for case in result["cases"]:
                    if len(case["writers"]) != 1:
                        print(" -> ".join(case["events"]))
                        break
            return int(not result["passed"])
        print(json.dumps(results, indent=2) if args.json else summarize(results))
        return 0
    try:
        if args.command == "upgrade":
            result = check_upgrade(_load(args.saved), _load(args.candidate))
            print(
                json.dumps(result, indent=2) if args.json else summarize_upgrade(result)
            )
            return int(not result["passed"])
        return _run(args, parse(args.model.read_text(encoding="utf-8")))
    except Limit as e:
        print(str(e), file=sys.stderr)
        return 3
    except InvalidUpgrade as exc:
        print(str(exc), file=sys.stderr)
        return 2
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
