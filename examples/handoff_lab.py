# SPDX-License-Identifier: AGPL-3.0-only
"""For small tables, trade early query cost against retention at a fixed late cap."""

from functools import cache
import json
from itertools import product

from witnessplan.model import Case, Model, parse
from witnessplan.retention import retain


def joint(model, action, *, before, early_budget, budget, failures):
    """Enumerate reachable early leaf partitions, then minimize tags on each.

    This exhaustive lab is intended for small instances. Refining a reachable
    partition never hurts. We can always assign the same tag to its children.
    """
    assert early_budget >= 0 and len(set(before)) == len(before)
    early = [model.reads.index(key) for key in before]
    late = [j for j in range(len(model.reads)) if j not in early]
    rows = model.cases

    @cache
    def cuts(ids, left):
        result = set()
        for j in early:
            if model.costs[j] > left:
                continue
            zero = frozenset(i for i in ids if rows[i].bits[j] == "0")
            if not zero or zero == ids:
                continue
            rest = left - model.costs[j]
            for a in cuts(zero, rest):
                for b in cuts(ids - zero, rest):
                    result.add(a | b)
        return result or {frozenset([ids])}

    options = cuts(frozenset(range(len(rows))), early_budget)
    cuts.cache_clear()
    counts = []
    for leaves in options:
        # Encode each leaf by a fresh index. Erase the original early
        # columns completely so they cannot leak into late recovery.
        width = (len(leaves) - 1).bit_length()
        names = tuple(f"leaf{i}" for i in range(width))
        labels = {
            i: (format(n, f"0{width}b") if width else "")
            for n, ids in enumerate(sorted(leaves, key=min))
            for i in ids
        }
        projection = Model(
            names + tuple(f"late{j}" for j in late),
            (1,) * width + tuple(model.costs[j] for j in late),
            tuple(
                Case(r.name, labels[i] + "".join(r.bits[j] for j in late), r.actions)
                for i, r in enumerate(rows)
            ),
        )
        result = retain(
            projection, action, before=names, budget=budget, failures=failures
        )
        if result["messages"] is not None:
            counts.append(result["messages"])
    return min(counts, default=None)


def make_model(values, costs, sets, failures):
    early = [f"e{i}" for i in range(len(costs))]
    columns = [s for s in sets for _ in range(failures + 1)]
    lines = [f"read {name} {cost}" for name, cost in zip(early, costs)]
    lines.extend(f"read r{i} 1" for i in range(len(columns)))
    for i, key in enumerate(values):
        for effect in (0, 1):
            bits = "".join(str(int(effect and key in s)) for s in columns)
            verdict = "hold" if effect else "hold retry"
            lines.append(f"case v{i}_{effect} {key}{bits} -> {verdict}")
    return parse("\n".join(lines)), early


def study():
    out = []
    for k in (0, 1):
        values = [f"{i:03b}" for i in range(8)]
        sets = [{v for v in values if v[:2] == f"{i:02b}"} for i in range(4)]
        sets += [{v for v in values if v[-1] == p} for p in "01"]
        m, before = make_model(values, [1, 1, 3], sets, k)
        counts = [
            joint(m, "retry", before=before, early_budget=e, budget=k + 1, failures=k)
            for e in range(5)
        ]
        assert counts == [None, None, 4, 2, 2]
        pairs = [{"00", s} for s in ("01", "10", "11")] + [{"01", "10"}]
        m, before = make_model(["00", "01", "10", "11"], [1, 1], pairs, k)
        diagonal = joint(
            m, "retry", before=before, early_budget=2, budget=k + 1, failures=k
        )
        assert diagonal == 2
        out.append(
            dict(
                failures=k,
                budget=k + 1,
                messages_by_early_budget=counts,
                diagonal_messages=diagonal,
            )
        )
    # Reverse the enumeration order. The oracle enumerates tag assignments,
    # then asks whether a tree can compute that particular assignment.
    if __package__:
        from .retention_oracle import oracle, sample
    else:
        from retention_oracle import oracle, sample

    totals = {"impossible": 0, "feasible": 0}
    for seed in range(256):
        text, before = sample(seed)
        model = parse(text)
        for e, k in product((0, 2, 4, 9), (0, 1)):
            args = dict(
                before=before,
                budget=(seed // 16) % 7 + 1,
                early_budget=e,
                failures=k,
            )
            result = joint(model, "go", **args)
            reference = oracle(model, "go", **args)
            if result != reference:
                raise AssertionError((seed, args, result, reference))
            totals["impossible" if result is None else "feasible"] += 1
    return dict(examples=out, tables=256, comparisons=sum(totals.values()), **totals)


if __name__ == "__main__":
    print(json.dumps(study(), indent=2))
