# SPDX-License-Identifier: AGPL-3.0-only
"""Compare one reader per shard plus shared receipts with exact bin packing."""

import json
from itertools import combinations_with_replacement
from witnessplan.model import Case, Model, parse
from witnessplan.retention import retain


def pooled(local, receipts):
    """A receipt can find this intent on any shard, at the indicated price."""
    width = (len(local) - 1).bit_length()
    early = [f"route{j}" for j in range(width)]
    lines = [f"read {key} 1" for key in early]
    lines += [f"read shard{j} {cost}" for j, cost in enumerate(local)]
    lines += [f"read receipt{j} {cost}" for j, cost in enumerate(receipts)]
    for i in range(len(local)):
        for effect in (0, 1):
            bits = format(i, f"0{width}b") if width else ""
            bits += "".join(str(int(effect and i == j)) for j in range(len(local)))
            bits += str(effect) * len(receipts)
            grant = "hold" if effect else "hold retry"
            lines.append(f"case r{i}_{effect} {bits} -> {grant}")
    return parse("\n".join(lines)), early


def packing(prices, capacity):
    """Enumerate bin assignments by placing each price into an existing or fresh bin."""
    if max(prices) > capacity:
        return None

    def place(i, loads):
        if i == len(prices):
            return len(loads)
        best = place(i + 1, loads + [prices[i]])
        for j, value in enumerate(loads):
            if value + prices[i] <= capacity:
                new = loads.copy()
                new[j] += prices[i]
                best = min(best, place(i + 1, new))
        return best

    return place(0, [])


def study():
    checked = 0

    def check(prices, receipts, budgets):
        nonlocal checked
        model, early = pooled(prices, receipts)
        counts = []
        for b in budgets:
            report = retain(
                model, "retry", before=early, budget=b, failures=len(receipts)
            )
            expected = packing(prices, b - sum(receipts))
            if report["messages"] != expected:
                raise AssertionError(
                    (prices, receipts, b, expected, report["messages"])
                )
            counts.append(expected)
            checked += 1
        return counts

    cases = []
    for receipts in ((1,), (2,)):
        counts = check([1] * 6, receipts, range(1, 9))
        cases.append(dict(receipt_cost=receipts[0], messages_by_budget_1_to_8=counts))

    for n in range(2, 5):
        for prices in combinations_with_replacement((1, 2, 3), n):
            for receipts in ((), (1,), (1, 2)):
                check(
                    prices,
                    receipts,
                    range(sum(receipts), sum(receipts) + sum(prices) + 1),
                )

    # Removing any reader permits an outage to erase every remaining
    # distinguishing bit for some route, even with unlimited reads.
    model, early = pooled([1] * 6, [1])
    blocked = {}
    for j in range(len(early), len(model.reads)):

        def omit(seq):
            return seq[:j] + seq[j + 1 :]

        projected = Model(
            omit(model.reads),
            omit(model.costs),
            tuple(Case(row.name, omit(row.bits), row.actions) for row in model.cases),
        )
        report = retain(projected, "retry", before=early, budget=6, failures=1)
        assert report["status"] == "impossible"
        mask = report["blocked"][0]["mask"]
        assert mask.bit_count() == 1
        blocked[model.reads[j]] = report["values"][mask.bit_length() - 1]
    return dict(
        packing_comparisons=checked, six_shards=cases, lost_reader_witnesses=blocked
    )


if __name__ == "__main__":
    print(json.dumps(study(), indent=2))
