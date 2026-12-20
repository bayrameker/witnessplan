# SPDX-License-Identifier: AGPL-3.0-only
"""Compare fixed and adaptive capture for routed operations before a possible lost reply."""

from itertools import combinations, product
import json

from witnessplan import parse
from witnessplan.preflight import preflight
from witnessplan.preflight_check import verify_preflight


def routed(d, failures):
    early = [f"route{j}" for j in range(d)] + [f"prior{j}" for j in range(2**d)]
    late = [f"current{j}" for j in range(failures + 1)]
    lines = [f"read {k} 1" for k in early + late]
    for i, bits in enumerate(product("01", repeat=len(early) + 1)):
        address = int("".join(bits[:d]) or "0", 2)
        obs = "".join(bits[:-1]) + bits[-1] * len(late)
        verdict = "hold retry" if bits[d + address] == bits[-1] else "hold"
        lines.append(f"case w{i} {obs} -> {verdict}")
    return parse("\n".join(lines)), early


def fixed(model, width, failures, cap):
    # Every late bit is a copy of the same y. Query until a copy succeeds.
    # Enumerate all fixed early subsets, comparing the resulting buckets.
    for n in range(width + 1):
        for chosen in combinations(range(width), n):
            seen = {}
            for row in model.cases:
                key = tuple(row.bits[k] for k in chosen)
                if cap > failures:
                    key += (row.bits[-1],)
                if seen.setdefault(key, row.actions) != row.actions:
                    break
            else:
                return n
    return None


def study():
    records = []
    for d, k in product(range(3), range(2)):
        model, early = routed(d, k)
        for cap in (k, k + 1):
            settings = dict(before=early, budget=cap, failures=k)
            report = preflight(model, "retry", **settings)
            verify_preflight(model, "retry", report, **settings)
            baseline = fixed(model, len(early), k, cap)
            expected = (None, None) if cap <= k else (d + 2**d, d + 1)
            assert (baseline, report["capture_cost"]) == expected
            records.append(
                dict(
                    address_bits=d,
                    failures=k,
                    budget=cap,
                    rows=len(model.cases),
                    fixed=baseline,
                    adaptive=report["capture_cost"],
                )
            )
    return records


if __name__ == "__main__":
    print(json.dumps(study(), indent=2))
