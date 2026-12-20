# SPDX-License-Identifier: AGPL-3.0-only
"""Render an offline lab from observed results. Run from the repository root."""

import json
from pathlib import Path
import sys
from examples.dispatch_lab import MODEL, REVISED, SCENARIOS, matrix, trial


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
    return dict(runs=runs, matrix=matrix(1)["rows_per_trial"])


if __name__ == "__main__":
    template = Path(__file__).with_name("lab.html").read_text(encoding="utf-8")
    data = json.dumps(capture(), separators=(",", ":")).replace("<", "\\u003c")
    sys.stdout.buffer.write(template.replace("/*DATA*/null", data).encode("utf-8"))
