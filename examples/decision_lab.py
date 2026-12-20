# SPDX-License-Identifier: AGPL-3.0-only
"""Package replayable assessments for the deployment contract in a local HTML file."""

import json
import sys
from itertools import product
from pathlib import Path

from witnessplan import assess, verify_decision

from .git_lab import MODEL

SNAPSHOT = "release-7.rev-b"


def capture():
    records = {}
    for flags in product("01?-", repeat=len(MODEL.reads)):
        given = {k: int(f) for k, f in zip(MODEL.reads, flags) if f in "01"}
        offline = [k for k, f in zip(MODEL.reads, flags) if f == "-"]
        for action, budget in product(("deploy", "hold"), range(sum(MODEL.costs) + 1)):
            scope = dict(snapshot=SNAPSHOT, without=offline, budget=budget)
            record = assess(MODEL, action, given, **scope)
            allowed = verify_decision(MODEL, action, given, record, **scope)
            if allowed != (record["verdict"] == "allow"):
                raise ValueError("unexpected verifier outcome")
            records[f"{action}/{''.join(flags)}/{budget}"] = record
    return dict(
        records=records,
        reads=MODEL.reads,
        rows=[
            dict(name=r.name, bits=r.bits, actions=sorted(r.actions))
            for r in MODEL.cases
        ],
    )


if __name__ == "__main__":
    template = Path(__file__).with_name("decision_lab.html").read_text(encoding="utf-8")
    payload = json.dumps(capture(), separators=(",", ":")).replace("<", "\\u003c")
    sys.stdout.buffer.write(template.replace("/*DATA*/null", payload).encode())
