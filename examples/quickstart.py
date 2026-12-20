# SPDX-License-Identifier: AGPL-3.0-only
"""Walk through one lost response, an unsolvable view, and a working repair."""

from witnessplan import (
    audit_incident_policy,
    diagnose,
    overlap_incidents,
    resilience,
    run_incident,
)
from .incident_lab import INSTALLED, LABEL, MODEL, SPEC, trial


def main():
    spec = overlap_incidents(MODEL, "retry", SPEC)
    report = diagnose(MODEL, "retry", spec, installed=INSTALLED, budget=7)
    conflict = report["current"]["conflict"]
    print("1. Two histories, opposite permissions")
    for outcome in ("permits", "forbids"):
        entry = conflict[outcome]
        fault = spec["incidents"].get(entry["incident"], {})
        conditions = ["offline " + k for k in fault.get("down", [])]
        if fault.get("may_miss"):
            conditions.append("delayed records")
        print(f"   {entry['case']} ({', '.join(conditions)}) {outcome} retry")
    print("   Both histories give the same replies")
    for key, value in conflict["identical_replies"].items():
        print("  ", key, "unavailable" if value is None else value)
    rec = report["recommendation"]
    print("2. Cheapest repair within seven read units")
    print(f"   Add {', '.join(rec['add'])} for {rec['setup']} setup units")
    live = (*INSTALLED, *rec["add"])
    old = resilience(MODEL, "retry", failures=1)["policy"]
    for title, tree in (("Saved tree", old), ("New tree", rec["policy"])):
        check = audit_incident_policy(
            MODEL, "retry", spec, tree, installed=live, budget=7
        )
        print(
            f"   {title} wrongly permits {check['outcomes']['false_allow']} "
            f"of {check['labeled_views']} labeled views on the repaired routes."
        )
    print("3. One lost HTTP reply, a committed order and a stale receipt")
    row = next(r for r in MODEL.cases if r.name == "legacy")

    def decide(observe):
        return run_incident(
            MODEL,
            "retry",
            spec,
            rec["policy"],
            observe,
            installed=live,
            cost=rec["cost"],
            snapshot=LABEL,
            budget=7,
        )

    result = trial(
        row,
        "legacy_index",
        "overlap",
        None,
        behind=("legacy_receipt",),
        decide=decide,
        budget=7,
    )
    for event in result["events"]:
        value = event["value"]
        print("  ", event["read"], "unavailable" if value is None else value)
    if result["decision"] != {"act": "deny"} or result["orders"] != 1:
        raise RuntimeError("Unexpected retry outcome")
    print(f"   Retry denied. One order in SQLite. Cost {result['spent']} of 7.")


if __name__ == "__main__":
    main()
