# SPDX-License-Identifier: AGPL-3.0-only
"""Read an A2A subscription report, print a decision and perform no actions."""

import json
from pathlib import Path
import sys
from witnessplan import parse, step, synthesize, unique

COMPLETED = "TASK_STATE_COMPLETED"


def decide(report):
    # This bridge applies only to terminal success with unambiguous marker counts.
    # An error/timeout is not evidence that the publisher should repeat its work.
    if (
        not isinstance(report, dict)
        or report.get("end") != "eof"
        or report.get("final_state") != COMPLETED
        or report.get("observed_terminal") != COMPLETED
    ):
        return {"stop": "inconclusive"}
    n = report.get("expected")
    missing = report.get("missing_indexes")
    if (
        type(n) is not int
        or n <= 0
        or not isinstance(missing, list)
        or any(type(i) is not int or not 0 <= i < n for i in missing)
        or len(set(missing)) != len(missing)
    ):
        return {"stop": "inconclusive"}
    if any(
        type(report.get(k)) is not int or report[k] != 0
        for k in ("unexpected", "repeats")
    ) or report.get("outcome") != ("mismatch" if missing else "match"):
        return {"stop": "inconclusive"}
    model = parse(Path(__file__).with_name("subscriber.wp").read_text())
    return step(
        model, synthesize(model), {"completed": 1, "markers_match": int(not missing)}
    )


if __name__ == "__main__":
    try:
        answer = decide(json.load(sys.stdin, object_pairs_hook=unique))
    except (ValueError, RecursionError):
        answer = {"stop": "invalid"}
    print(json.dumps(answer))
    sys.exit(int("stop" in answer))
