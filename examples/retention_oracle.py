# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Bayram Eker
"""Check retention by enumerating partitions and fixed late failure views."""

from collections import Counter, defaultdict
from functools import cache
from itertools import combinations, product
import json
from random import Random


def partitions(keys):
    """Emit every unlabeled partition of the early patterns once."""
    if not keys:
        yield ()
        return
    first = (keys[0],)
    for blocks in partitions(keys[1:]):
        yield (first, *blocks)
        for i, block in enumerate(blocks):
            yield blocks[:i] + (first + block,) + blocks[i + 1 :]


def oracle(model, action, *, before, budget, failures=0, early_budget=None):
    """Return the fewest messages that admit a tree within the cap, or None."""
    early = [model.reads.index(key) for key in before]
    late = [i for i in range(len(model.reads)) if i not in early]
    groups = defaultdict(set)
    for row in model.cases:
        key = tuple(row.bits[i] for i in early)
        for count in range(failures + 1):
            for missing in combinations(late, count):
                view = tuple("-" if i in missing else row.bits[i] for i in late)
                groups[key].add((view, action in row.actions))

    @cache
    def fits(views, unused, left):
        if len({label for _, label in views}) <= 1:
            return True
        for j in unused:
            price = model.costs[late[j]]
            if price > left:
                continue
            children = defaultdict(set)
            for view, label in views:
                children[view[j]].add((view, label))
            if all(
                fits(frozenset(child), unused - {j}, left - price)
                for child in children.values()
            ):
                return True
        return False

    @cache
    def viable(block):
        views = frozenset().union(*(groups[key] for key in block))
        return fits(views, frozenset(range(len(late))), budget)

    def encodable(blocks):
        if early_budget is None:
            return True
        label = {key: i for i, block in enumerate(blocks) for key in block}

        def possible(keys, left):
            if len({label[key] for key in keys}) <= 1:
                return True
            for pos, j in enumerate(early):
                rest = left - model.costs[j]
                if rest < 0:
                    continue
                half = {key for key in keys if key[pos] == "0"}
                if (
                    half
                    and half != keys
                    and possible(half, rest)
                    and possible(keys - half, rest)
                ):
                    return True
            return False

        return possible(set(groups), early_budget)

    try:
        return min(
            (
                len(blocks)
                for blocks in partitions(tuple(groups))
                if all(map(viable, blocks)) and encodable(blocks)
            ),
            default=None,
        )
    finally:
        viable.cache_clear()
        fits.cache_clear()


def sample(seed):
    """Mix lookup functions, complementary views, pure groups and noisy tables."""
    rng = Random(seed)
    n = 1 + seed % 4
    mode = seed // 4 % 4
    early = rng.sample(range(8), rng.randint(2, 5))
    before = ("a", "b", "c")
    names = before + tuple(f"x{i}" for i in range(n))
    costs = [rng.randint(1, 3) for _ in names]
    order = rng.sample(range(len(names)), len(names))
    lines = [f"read {names[i]} {costs[i]}" for i in order]
    for i, key in enumerate(early):
        if mode == 0:
            # Distinct signed projections can require a separate tag each.
            views = [
                (bits, int(bits[i % n]) ^ ((i // n) % 2))
                for bits in product("01", repeat=n)
            ]
        elif mode == 1:
            x = rng.randrange(1 << n)
            views = [(f"{x:0{n}b}", 1), (f"{x ^ ((1 << n) - 1):0{n}b}", 0)]
        else:
            views = [
                (
                    f"{rng.randrange(1 << n):0{n}b}",
                    i % 2 if mode == 2 or not j else rng.randrange(2),
                )
                for j in range(rng.randint(2, 4))
            ]
        for bits, allowed in views:
            raw = f"{key:03b}" + "".join(bits)
            word = "".join(raw[j] for j in order)
            suffix = " go" if allowed else ""
            lines.append(f"case w{len(lines)} {word} -> wait{suffix}")
    return "\n".join(lines), before


def study():
    """Compare exact tag counts, fixed binary widths and feasibility."""
    from witnessplan.model import parse
    from witnessplan.retention import retain

    totals = Counter()
    for seed in range(256):
        source, before = sample(seed)
        model = parse(source)
        late = len(model.reads) - len(before)
        for failures in range(min(late, 2) + 1):
            for budget in (0, 2, 4, 12):
                args = dict(before=before, budget=budget, failures=failures)
                count = oracle(model, "go", **args)
                expected = (
                    ("impossible", None, None)
                    if count is None
                    else ("feasible", count, (count - 1).bit_length())
                )
                report = retain(model, "go", **args)
                actual = report["status"], report["messages"], report["bits"]
                if actual != expected:
                    raise AssertionError((seed, args, expected, actual))
                totals[count] += 1
    return {
        "tables": 256,
        "comparisons": sum(totals.values()),
        "impossible": totals[None],
        "messages": {str(n): totals[n] for n in range(1, 6)},
    }


if __name__ == "__main__":
    print(json.dumps(study(), indent=2))
