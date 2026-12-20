# SPDX-License-Identifier: AGPL-3.0-only
"""Replay the README counterexample and verify three diagrams locally."""

import json
from pathlib import Path

from witnessplan import (
    audit,
    compare,
    restrict,
    review,
    verify_audit,
    verify_review,
    verify_trace,
)

from .dispatch_lab import MODEL, REVISED, SNAPSHOT, stale_control, trial
from .figures import ASSETS, GIVEN, figures

RESULTS = Path(__file__).resolve().parents[1] / "docs" / "results"


def reproduce():
    regression = compare(MODEL, REVISED)
    if [r["case"] for r in regression["failures"]] != ["stale_receipt"]:
        raise ValueError("unexpected counterexample")
    results = stale_control()
    expected = json.loads((RESULTS / "matrix.json").read_text())
    if results != expected["stale_receipt"]:
        raise ValueError("ledger results changed")
    for label, model in [("original", MODEL), ("revised", REVISED)]:
        row = results[label]
        print(
            f"{label:8}  {row['reads'][-1]:16}  {row['action']:12}  {row['rows']} SQLite row"
            + ("s" if row["rows"] != 1 else "")
        )
        filtered = restrict(model, GIVEN)
        report = audit(filtered)
        verify_audit(filtered, report)
        saved = json.loads((RESULTS / (label + ".json")).read_text())
        if saved != report:
            raise ValueError("availability audit changed")
    report = review(MODEL, REVISED)
    if verify_review(MODEL, REVISED, report) != "block":
        raise ValueError("the baseline should fail the revised contract")
    rerun = review(REVISED, REVISED, report["candidate"])
    if rerun["gate"] != "pass":
        raise ValueError("the candidate failed replay")
    print(
        f"Current policy passed {len(report['cases']) - report['failed']}/{len(report['cases'])} cases. Candidate passed {len(rerun['cases'])}/{len(rerun['cases'])}."
    )
    for name, svg in figures().items():
        if (ASSETS / name).read_bytes() != svg.encode():
            raise ValueError(f"{name} is out of date")
    trace = trial("delayed_index", "plan", offline=True)["trace"]
    verify_trace(MODEL, trace, snapshot=SNAPSHOT, budget=15)
    if trace != json.loads((RESULTS / "trace.json").read_text()):
        raise ValueError("outage trace changed")
    print("Verified both audits, three diagrams and the HTTP 503 trace.")


if __name__ == "__main__":
    reproduce()
