# SPDX-License-Identifier: AGPL-3.0-only
"""Compare old and current SQLite snapshots on every admitted lagged view."""

import json
from itertools import combinations
from pathlib import Path
from witnessplan.incidents import diagnose
from witnessplan.incident_model import overlap_incidents
from witnessplan.incident_check import run_incident
from witnessplan.resilience import resilience

if __package__:
    from .order_lab import MODEL, LABEL, trial
else:
    from order_lab import MODEL, LABEL, trial

SPEC = json.loads(Path(__file__).with_name("order-incidents.json").read_text())
INSTALLED = ("legacy_index", "new_store")


def schedules(spec):
    for row in MODEL.cases:
        yield row, "healthy", None, ()
        for mode, desc in spec["incidents"].items():
            offline = desc.get("down", [])
            assert len(offline) <= 1
            outage = offline[0] if offline else None
            visible = [
                k
                for k, b in zip(MODEL.reads, row.bits)
                if b == "1" and k in desc.get("may_miss", [])
            ]
            for n in range(len(visible) + 1):
                for lost in combinations(visible, n):
                    yield row, mode, outage, lost


def experiment(*, overlap=False):
    cap = 7 if overlap else 6
    old = resilience(MODEL, "retry", failures=1, budget=cap)
    environmental = overlap_incidents(MODEL, "retry", SPEC) if overlap else SPEC

    def guard(spec, keys):
        report = diagnose(MODEL, "retry", spec, installed=keys, budget=cap)["current"]
        assert report["status"] == "feasible"

        def run(observe):
            return run_incident(
                MODEL,
                "retry",
                spec,
                report["policy"],
                observe,
                installed=keys,
                cost=report["cost"],
                snapshot=LABEL,
                budget=cap,
            )

        return run

    strategies = {
        "resilient": None,
        "keyed": None,
        "upgraded": guard(SPEC, INSTALLED),
    }
    if overlap:
        strategies["overlap"] = guard(environmental, (*INSTALLED, "journal"))
    runs = []
    summary = {}
    for name, decide in strategies.items():
        records = []
        for row, mode, outage, lag in schedules(environmental):
            record = trial(
                row, outage, name, old, behind=lag, decide=decide, budget=cap
            )
            records.append(dict(record, mode=mode, behind=list(lag)))
        summary[name] = dict(
            trials=len(records),
            one=sum(r["orders"] == 1 for r in records),
            duplicate=sum(r["orders"] > 1 for r in records),
            missing=sum(r["orders"] == 0 for r in records),
            stopped=sum("stop" in r["decision"] for r in records),
            max_cost=max(r["spent"] for r in records),
        )
        runs.extend(records)
    return dict(budget=cap, summary=summary, runs=runs)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--overlap", action="store_true")
    print(json.dumps(experiment(overlap=parser.parse_args().overlap), indent=2))
