# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Export a finite cost and correctness theorem for a finite observation policy."""

from itertools import combinations, product
from math import comb

from .model import Limit
from .resilience_check import verify_resilient_policy


def _wrap(name, term, n):
    return ("(" + name + " ") * n + term + ")" * n


def emit_resilience(model, action, tree, *, failures, cost):
    """Check the input, then emit a closed AnTT module with explicit scenarios."""
    verify_resilient_policy(model, action, tree, failures=failures, cost=cost)
    n = len(model.reads)
    if any(c != 1 for c in model.costs):
        raise Limit("AnTT resilience export requires unit prices")
    if len(model.cases) * sum(comb(n, k) for k in range(failures + 1)) > 128:
        raise Limit("AnTT resilience export exceeds 128 scenarios")

    scenarios = []
    for row in model.cases:
        for k in range(failures + 1):
            for lost in combinations(range(n), k):
                answers = [
                    "lost" if j in lost else ("hi" if x == "1" else "lo")
                    for j, x in enumerate(row.bits)
                ]
                scenarios.append((f"w{len(scenarios)}", row, answers))

    return _emit(
        model, action, tree, cost, scenarios, model.costs, f"At most {failures} lost."
    )


def emit_incident(model, action, spec, tree, *, installed=(), cost):
    """Expand only possible replies. Check the row and incident names on each constructor."""
    from .incident_check import verify_incident_policy
    from .incident_model import normalize, profile

    verify_incident_policy(model, action, spec, tree, installed=installed, cost=cost)
    if cost > 16:
        raise Limit("AnTT incident export supports cost at most 16")
    worlds, active = normalize(model, action, spec, installed)
    prices, views = profile(model, spec, worlds, active)
    rows = {r.name: r for r in model.cases}
    scenarios = []
    modes = []
    for world, fields in zip(worlds, views, strict=True):
        for values in product(*fields):
            if len(scenarios) >= 128:
                raise Limit("AnTT incident export exceeds 128 expanded scenarios")
            modes.append(world.mode)
            answers = [{"0": "lo", "1": "hi", "-": "lost"}[v] for v in values]
            scenarios.append((f"w{len(scenarios)}", rows[world.row], answers))
    details = f"Installed {sorted(active)}. Prices {prices}."
    return _emit(model, action, tree, cost, scenarios, prices, details, modes)


def _emit(model, action, tree, cost, scenarios, prices, details, modes=None):
    n = len(model.reads)

    def expression(node):
        if "verdict" in node:
            return "(done " + node["verdict"] + ")"
        j = model.reads.index(node["read"])
        a, b = (expression(node[v]) if v in node else "invalid" for v in "01")
        missing = (
            expression(node["unavailable"]) if "unavailable" in node else "invalid"
        )
        return _wrap("pay", f"(choose b{j} {a} {b} {missing})", prices[j])

    code = [
        f"-- Action {action}. Columns in order: {' '.join(model.reads)}",
        f"-- {details} Check these rows against the contract.",
        """data Answer : Type 0 where
  lo : Answer
  hi : Answer
  lost : Answer
data Verdict : Type 0 where
  allow : Verdict
  deny : Verdict
data Run : Type 0 where
  done : Verdict → Run
  pay : Run → Run
  invalid : Run
data Fuel : Type 0 where
  empty : Fuel
  more : Fuel → Fuel

data Within : Verdict → Run → Fuel → Type 0 where
  ready : (v : Verdict) (n : Fuel) → Within v (done v) n
  paid : (v : Verdict) (r : Run) (n : Fuel) → Within v r n → Within v (pay r) (more n)

choose : Answer → Run → Run → Run → Run
choose lo a b c = a
choose hi a b c = b
choose lost a b c = c

data View : Type 0 where""",
        "  bits : " + "Answer → " * n + "View",
        "data World : Type 0 where",
    ]
    for i, (w, row, _) in enumerate(scenarios):
        mode = "" if modes is None else " " + modes[i]
        code.append(f"  {w} : World  -- {row.name}{mode}")
    code.append("\nobserve : World → View")
    for w, _, answers in scenarios:
        code.append(f"observe {w} = bits " + " ".join(answers))
    code.append("\ntarget : World → Verdict")
    for w, row, _ in scenarios:
        code.append(f"target {w} = " + ("allow" if action in row.actions else "deny"))
    pattern = "(bits " + " ".join(f"b{i}" for i in range(n)) + ")" if n else "bits"
    code.extend(
        [
            "\ndecide : View → Run",
            f"decide {pattern} = " + expression(tree),
            "\nbounded : (w : World) → Within (target w) (decide (observe w)) "
            + _wrap("more", "empty", cost),
            "unfolding target decide observe choose",
        ]
    )
    for w, row, answers in scenarios:
        node = tree
        depth = 0
        while "read" in node:
            j = model.reads.index(node["read"])
            answer = answers[j]
            node = node[{"lo": "0", "hi": "1", "lost": "unavailable"}[answer]]
            depth += prices[j]
        v = node["verdict"]
        proof = f"ready {v} " + _wrap("more", "empty", cost - depth)
        for i in range(depth):
            r = _wrap("pay", f"(done {v})", i)
            fuel = _wrap("more", "empty", cost - depth + i)
            proof = f"paid {v} {r} {fuel} ({proof})"
        code.append(f"bounded {w} = " + proof)
    return "\n".join(code) + "\n"
