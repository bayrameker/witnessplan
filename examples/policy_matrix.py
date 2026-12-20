# SPDX-License-Identifier: AGPL-3.0-only
"""Hold routes fixed while swapping policies. No network or writes."""

from collections import Counter
from itertools import combinations
import json

if __package__:
    from .incident_lab import INSTALLED, MODEL, SPEC, schedules
else:
    from incident_lab import INSTALLED, MODEL, SPEC, schedules

from witnessplan.incident_model import overlap_incidents
from witnessplan.incident_audit import audit_incident_policy
from witnessplan.incidents import diagnose
from witnessplan.resilience import resilience


def matrix():
    both = overlap_incidents(MODEL, "retry", SPEC)
    joint = (*INSTALLED, "journal")
    policies = {
        "resilient": resilience(MODEL, "retry", failures=1)["policy"],
        "upgraded": diagnose(MODEL, "retry", SPEC, installed=INSTALLED)["current"][
            "policy"
        ],
        "overlap": diagnose(MODEL, "retry", both, installed=joint)["current"]["policy"],
    }
    out = []
    for routes in (r for n in range(5) for r in combinations(MODEL.reads, n)):
        for label, tree in policies.items():
            report = audit_incident_policy(
                MODEL, "retry", both, tree, installed=routes, budget=7
            )
            # Directly resolve each scheduled fault on the requested route.
            seen = {}
            totals = Counter()
            for row, mode, down, missed in schedules(both):
                replies = {
                    k: "-"
                    if k == down
                    else "0"
                    if k in missed and k not in routes
                    else b
                    for k, b in zip(MODEL.reads, row.bits, strict=True)
                }
                cost = 0
                branch = tree
                while "read" in branch:
                    key = branch["read"]
                    cost += (
                        SPEC["upgrades"][key]["cost"]
                        if key in routes
                        else MODEL.costs[MODEL.reads.index(key)]
                    )
                    reply = replies[key]
                    branch = branch["unavailable" if reply == "-" else reply]
                allow = branch["verdict"] == "allow"
                assert allow or "retry" not in row.actions
                duplicate = allow and "retry" not in row.actions
                totals["duplicates"] += int(duplicate)
                totals["schedules"] += 1
                seen[row.name, mode, tuple(replies.values())] = duplicate, cost
            assert totals["schedules"] == 183
            assert len(seen) == report["labeled_views"]
            assert sum(b for b, _ in seen.values()) == report["outcomes"]["false_allow"]
            assert (
                not report["outcomes"]["false_deny"]
                and not report["outcomes"]["missing_branch"]
            )
            assert max(c for _, c in seen.values()) == report["max_cost"] <= 7
            out.append(
                dict(
                    policy=label,
                    setup=sum(SPEC["upgrades"][key]["setup"] for key in routes),
                    **totals,
                    audit=report,
                )
            )
    return out


if __name__ == "__main__":
    print(json.dumps(matrix(), indent=2))
