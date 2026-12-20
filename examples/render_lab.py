# SPDX-License-Identifier: AGPL-3.0-only
"""Render an offline lab from observed results. Run from the repository root."""

import json
import sys
from pathlib import Path

from examples.dispatch_lab import MODEL, REVISED, SCENARIOS, matrix, trial
from examples.figures import GIVEN
from witnessplan import audit, restrict, verify_audit


def availability(model):
    subset = restrict(model, GIVEN)
    report = audit(subset)
    verify_audit(subset, report)
    return dict(
        report=report,
        rows=[
            dict(case=r.name, bits=r.bits, actions=sorted(r.actions))
            for r in subset.cases
        ],
    )


def capture():
    names = [*SCENARIOS, "stale_receipt", "primary_offline"]
    runs = {}
    for case in names:
        scenario = case if case in SCENARIOS else "delayed_index"
        pairs = []
        for budget in range(16):
            pair = []
            for model in (MODEL, REVISED):
                t = trial(
                    scenario,
                    "plan",
                    model=model,
                    budget=budget,
                    stale=case == "stale_receipt",
                    offline=case == "primary_offline",
                )
                trace = t["trace"]
                pair.append(
                    dict(
                        rows=t["rows"],
                        posts=t["posts"],
                        spent=trace["spent"],
                        decision=next(iter(trace["next"].values())),
                        path=[[e["read"], e["value"]] for e in trace["events"]],
                    )
                )
            pairs.append(pair)
        runs[case] = pairs
    return dict(
        runs=runs,
        matrix=matrix(1)["rows_per_trial"],
        availability=[availability(m) for m in (MODEL, REVISED)],
    )


if __name__ == "__main__":
    template = Path(__file__).with_name("lab.html").read_text(encoding="utf-8")
    data = json.dumps(capture(), separators=(",", ":")).replace("<", "\\u003c")
    sys.stdout.buffer.write(template.replace("/*DATA*/null", data).encode("utf-8"))
