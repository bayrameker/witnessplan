# SPDX-License-Identifier: AGPL-3.0-only
"""Cross-check every design on small tables by expanding all concrete replies."""

from functools import cache
from itertools import product
import json
from math import inf
from pathlib import Path
from random import Random

from witnessplan import parse
from witnessplan.incidents import diagnose
from witnessplan.incident_model import overlap_incidents


def possibilities(model, spec, fitted, row, mode):
    desc = spec["incidents"].get(mode, {})
    replies = []
    for key, bit in zip(model.reads, row.bits):
        if key in fitted:
            failed = mode in spec["upgrades"][key].get("down_in", [])
            replies.append(["-"] if failed else [bit])
        elif key in desc.get("down", []):
            replies.append(["-"])
        elif key in desc.get("may_miss", []) and bit == "1":
            replies.append(["0", "1"])
        else:
            replies.append([bit])
    return set(product(*replies))


def price(model, action, spec, selected):
    labeled = frozenset(
        (v, action in row.actions)
        for row in model.cases
        for mode in ("healthy", *spec["incidents"])
        for v in possibilities(model, spec, selected, row, mode)
    )
    rates = [
        spec["upgrades"][k]["cost"] if k in selected else c
        for k, c in zip(model.reads, model.costs)
    ]

    @cache
    def opt(rows, unused):
        if len({v for _, v in rows}) <= 1:
            return 0
        if not unused:
            return inf
        return min(
            rates[j]
            + max(
                opt(frozenset((x, y) for x, y in rows if x[j] == r), unused - {j})
                for r in ("0", "1", "-")
            )
            for j in unused
        )

    value = opt(labeled, frozenset(range(len(rates))))
    opt.cache_clear()
    return value, labeled, rates


def replay(model, tree, views, rates):
    high = 0
    for v, y in views:
        total = 0
        node = tree
        used = set()
        while "read" in node:
            j = model.reads.index(node["read"])
            assert j not in used
            used.add(j)
            total += rates[j]
            node = node["unavailable" if v[j] == "-" else v[j]]
        assert node == {"verdict": "allow" if y else "deny"}
        high = max(high, total)
    return high


def check_conflict(model, action, spec, selected, c):
    reply = tuple(
        "-" if c["identical_replies"][k] is None else str(c["identical_replies"][k])
        for k in model.reads
    )
    for name, y in (("permits", True), ("forbids", False)):
        entry = c[name]
        r = next(r for r in model.cases if r.name == entry["case"])
        assert (action in r.actions) == y
        assert reply in possibilities(model, spec, selected, r, entry["incident"])


def check(model, action, spec):
    names = sorted(spec["upgrades"])
    designs = [
        frozenset(k for k, selected in zip(names, bits) if selected)
        for bits in product([0, 1], repeat=len(names))
    ]
    exact = {s: price(model, action, spec, s) for s in designs}
    unsafe = 0
    fragile = 0
    for fitted, (v, views, rates) in exact.items():
        reports = diagnose(model, action, spec, installed=sorted(fitted))
        r = reports["current"]
        if v == inf:
            assert r["status"] == "impossible"
            check_conflict(model, action, spec, fitted, r["conflict"])
            unsafe += 1
        else:
            assert v == r["cost"] == replay(model, r["policy"], views, rates)
            broken = [s for s in designs if s >= fitted and exact[s][0] == inf]
            future = r["future_conflict"]
            assert bool(broken) == bool(future)
            if broken:
                fragile += 1
                added = frozenset(future["add"])
                assert len(added) == min(len(s - fitted) for s in broken)
                assert fitted | added in broken
                check_conflict(model, action, spec, fitted | added, future["conflict"])
    for guard in (True, False):
        for cap in (2, 5, None):
            viable = []
            for s in designs:
                if exact[s][0] == inf or cap is not None and exact[s][0] > cap:
                    continue
                if guard and any(exact[t][0] == inf for t in designs if s <= t):
                    continue
                viable.append(
                    (sum(spec["upgrades"][k]["setup"] for k in s), len(s), sorted(s))
                )
            report = diagnose(model, action, spec, budget=cap, guard_upgrades=guard)
            choice = report["recommendation"]
            if not viable:
                assert choice is None and report["current"]["status"] != "feasible"
            elif min(viable)[0] == 0:
                assert choice is None and report["current"]["status"] == "feasible"
            else:
                setup, _, extra = min(viable)
                assert (choice["setup"], choice["add"]) == (setup, extra)
                assert choice["cost"] == exact[frozenset(extra)][0]
    return {"designs": len(designs), "impossible": unsafe, "fragile": fragile}


def sample(seed):
    rng = Random(seed)
    keys = "abc"
    source = [f"read {k} {rng.randint(1, 3)}" for k in keys]
    for i, x in enumerate(rng.sample(range(8), rng.randrange(2, 8))):
        y = i % 2 if i < 2 else rng.randrange(2)
        source.append(f"case w{i} {x:03b} -> " + ("yes" if y else "no"))
    modes = {}
    for i in range(3):
        flags = [rng.randrange(4) for _ in keys]
        modes[f"m{i}"] = {
            "down": [k for k, f in zip(keys, flags) if f == 1],
            "may_miss": [k for k, f in zip(keys, flags) if f == 2],
        }
    changes = {
        k: dict(
            setup=rng.randint(1, 4),
            cost=rng.randint(1, 3),
            down_in=[m for m in modes if rng.randrange(4) == 0],
        )
        for k in keys
    }
    return parse("\n".join(source)), "yes", dict(incidents=modes, upgrades=changes)


if __name__ == "__main__":
    root = Path(__file__).parent
    records = {}
    for name in ("status", "order"):
        m = parse((root / (name + ".wp")).read_text())
        s = json.loads((root / (name + "-incidents.json")).read_text())
        records[name] = check(m, "retry", s)
        if name == "order":
            records["overlap"] = check(m, "retry", overlap_incidents(m, "retry", s))
    trials = [check(*sample(seed)) for seed in range(256)]
    records["random"] = {k: sum(t[k] for t in trials) for k in trials[0]}
    print(json.dumps(records, indent=2))
