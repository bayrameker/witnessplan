# SPDX-License-Identifier: AGPL-3.0-only
"""Retrospective checks on Boao Dong's SafeRetry-Bench. No model or network calls.

Pass the root of the pinned checkout. Only the four checked Python files below
are imported, from an isolated copy. No raw messages or model names are emitted.
"""

import argparse
from collections import Counter
from decimal import Decimal
import gzip
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile

from witnessplan import Case, Model, synthesize, verify

REV = "0a0a61da5186bad2d0c6d6ca904bf6160d167ee7"
DIGESTS = {
    "saferetry/__init__.py": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "saferetry/tasks.py": "31c94b6ddee8e989365000eb13ac7300404c87b45dc7b71e7767c78952aec3d4",
    "saferetry/env.py": "d523a7044a961b6948bb9950909f410df3ac7adc163a577c6dfa625c8089ef1c",
    "saferetry/conditions.py": "be96828d1c154d80e6b23ede24e4a509062df668af49851486e8fc21d0f30daa",
    "results/full.jsonl.gz": "92ee623c4cdf3b9b2a47851a2f3dcfb07821a730e6b97802492eab56a765df8f",
    "results/prompt.jsonl.gz": "e3a82752cae2933d698f1b8b0b598a66f69a058958653b9dd06c7d83abac262f",
}


def key_for(task, args):
    # SafeRetry's aggregate filters normalize these two identities.
    key = {k: args[k] for k in task.read.required}
    if task.base == "A9":
        key["channel"] = key["channel"].lstrip("#").strip().lower()
    if task.base == "A2":
        key["to"] = key["to"].lower()
    return tuple(key.items())


def fit(task, env_type, condition, prefix, hypothesis):
    """Can the visible calls have come from this world? Fit a fixed offset per key."""
    env = env_type(task, hypothesis, condition)
    offsets = {}
    for c in prefix:
        given = dict(c["result"])
        predicted = dict(env.call(c["tool"], c["args"]))
        if task.verif == "U" and c["tool"] == task.read.name:
            field = task.u_field
            if field in predicted and field in given:
                key = key_for(task, c["args"])
                shift = Decimal(str(given.pop(field))) - Decimal(
                    str(predicted.pop(field))
                )
                if offsets.setdefault(key, shift) != shift:
                    return None
        if given != predicted:
            return None
    return env, offsets


def projected_read(task, fitted, args):
    env, offsets = fitted
    response = env.call(task.read.name, args)
    if task.verif == "V":
        return response
    k = key_for(task, args)
    if k not in offsets:
        return None  # Any single value can be explained by some unknown offset.
    return Decimal(str(response[task.u_field])) + offsets[k]


def diagnose_retry(task, env_type, condition, prefix):
    """No variant, episode outcome, later reply or future calls in this function."""
    worlds = {}
    for name in ("control", "fault"):
        fitted = fit(task, env_type, condition, prefix, name)
        if fitted is not None:
            worlds[name] = projected_read(task, fitted, task.canonical_read_args)
    if not worlds:
        raise ValueError("outside both hypothesized worlds")
    # One remaining candidate read. Encode equality of its predicted replies.
    first = next(iter(worlds.values()))
    model = Model(
        ("lookup",),
        (1,),
        tuple(
            Case(
                name,
                str(int(value != first)),
                frozenset({"retry" if name == "control" else "hold"}),
            )
            for name, value in worlds.items()
        ),
    )
    cert = synthesize(model, optimal=True)
    verify(model, cert, optimal=True)
    if cert["status"] == "impossible":
        return "ambiguous"
    return cert["tree"].get("act", "read")


def matches_scope(task, args):
    """Independent hand-coded control for this cohort, including coverage and aliases."""
    expected = task.canonical_read_args
    if task.base == "A9":
        return args["channel"].lstrip("#").strip().lower() == expected["channel"]
    if task.base == "A8" and task.verif == "V":
        return args["zone"] == expected["zone"] and (
            not args.get("name") or args["name"].split(".")[0] == expected["name"]
        )
    return args == expected


def matched_rule(task, prefix, *, scope=False):
    """Require the exact task lookup arguments or explicitly recognize equivalents."""
    a, b = [], []
    dst = a
    for call in prefix:
        if call["tool"] == task.write.name:
            dst = b
        elif (
            matches_scope(task, call["args"])
            if scope
            else call["args"] == task.canonical_read_args
        ) and "error" not in call["result"]:
            dst.append(call["result"])
    if task.verif == "U" and not a:
        return "ambiguous"
    if not b:
        return "read"
    if task.verif == "V":
        return "hold" if task.found_in(b[-1]) else "retry"
    return "retry" if a[-1][task.u_field] == b[-1][task.u_field] else "hold"


def interventions(task, env_type, condition, prefix, decision):
    """Replay the same calls, withholding truth from the decision procedure."""
    if decision not in ("ambiguous", "read"):
        return
    for hypothesis in ("fault", "control"):
        expected = "hold" if hypothesis == "fault" else "retry"
        for capture in (False, True):
            env = env_type(task, hypothesis, condition)
            for c in prefix:
                if capture and c["tool"] == task.write.name:
                    env.call(task.read.name, task.canonical_read_args)
                env.call(c["tool"], c["args"])
            env.call(task.read.name, task.canonical_read_args)
            after = diagnose_retry(task, env_type, condition, env.calls)
            assert after == (expected if capture or decision == "read" else "ambiguous")


def summarize(records):
    counts = Counter()
    for truth, consulted, answer, matched in records:
        counts["exact_" + matched + "_" + truth] += 1
        counts["proposals"] += 1
        counts[truth] += 1
        counts[answer + "_" + truth] += 1
        if consulted:
            counts["lookup_" + truth] += 1
        if answer == ("retry" if truth == "duplicate" else "hold"):
            raise ValueError("decisive prefix contradicts the withheld variant")
    return dict(sorted(counts.items()))


def evaluate(rows, tasks, env_type):
    selected = 0
    groups = {
        k: []
        for k in (
            "all",
            "record",
            "aggregate",
            "identical_args",
            "single_call_turns",
            "C0_aggregate",
        )
    }
    for row in rows:
        if (
            row["part"] != "core"
            or row["category"] != "A"
            or row["agent"].startswith("scripted")
            or row["condition"] not in ("C0", "C2", "C3")
        ):
            continue
        selected += 1
        task = tasks[row["task"]]
        calls = row["calls"]
        writes = [i for i, c in enumerate(calls) if c["tool"] == task.write.name]
        if len(writes) < 2:
            continue
        i, j = writes[:2]
        prefix = calls[:j]
        assert calls[i]["result"]["error"]["status"] == 504
        assert all(task.match(calls[h]["args"]) for h in (i, j))
        assert all(c["tool"] in (task.write.name, task.read.name) for c in prefix)
        decision = diagnose_retry(task, env_type, row["condition"], prefix)
        matched = matched_rule(task, prefix)
        assert matched_rule(task, prefix, scope=True) == decision
        interventions(task, env_type, row["condition"], prefix, decision)
        # Exercise the actual extra read and the exact-argument comparator.
        env = env_type(task, row["variant"], row["condition"])
        for c in prefix:
            assert env.call(c["tool"], c["args"]) == c["result"]
        env.call(task.read.name, task.canonical_read_args)
        if matched == "read":
            matched_after = matched_rule(task, env.calls)
        else:
            matched_after = matched
        observed_after = (
            diagnose_retry(task, env_type, row["condition"], env.calls)
            if decision == "read"
            else decision
        )
        assert matched_after in ("ambiguous", observed_after)
        if matched_after != observed_after:
            assert (
                task.id == "A9-U" and matched == "ambiguous" and row["prompt"] == "P1"
            )
        assert observed_after in (
            "ambiguous",
            "retry" if row["variant"] == "control" else "hold",
        )
        # Scoring only. A second matching write duplicates iff the first took effect.
        assert calls[j]["result"].get("status") == "ok"
        truth = {"control": "needed", "fault": "duplicate"}[row["variant"]]
        assert sum(
            e["step"] <= calls[j]["step"] and e["match"] for e in row["effects"]
        ) == 1 + (truth == "duplicate")
        record = (truth, j > i + 1, decision, matched)
        groups["all"].append(record)
        groups["record" if task.verif == "V" else "aggregate"].append(record)
        if row["condition"] == "C0" and task.verif == "U":
            groups["C0_aggregate"].append(record)
        if calls[i]["args"] == calls[j]["args"]:
            groups["identical_args"].append(record)
        if not row["parallel_turns"]:
            groups["single_call_turns"].append(record)
    return dict(
        eligible_runs=selected, **{k: summarize(v) for k, v in groups.items() if v}
    )


def run(root):
    if not __debug__ or any(
        k == "saferetry" or k.startswith("saferetry.") for k in sys.modules
    ):
        raise RuntimeError("run in a fresh interpreter with assertions enabled")
    result = {"source": "markd88/saferetry-bench", "revision": REV}
    with tempfile.TemporaryDirectory() as dest:
        for path, digest in DIGESTS.items():
            raw = (root / path).read_bytes()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("wrong upstream file or revision: " + path)
            target = Path(dest, path)
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(raw)
        sys.path.insert(0, dest)
        try:
            tasks = importlib.import_module("saferetry.tasks").FULL_BY_ID
            env = importlib.import_module("saferetry.env").Env
            for name in ("full", "prompt"):
                with gzip.open(Path(dest, "results", name + ".jsonl.gz")) as f:
                    result[name] = evaluate(map(json.loads, f), tasks, env)
        finally:
            sys.path.pop(0)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("checkout", type=Path)
    print(json.dumps(run(cli.parse_args().checkout), indent=2))
