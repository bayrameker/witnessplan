# Read sessions

Use `run_session` when an adapter can answer one question at a time. A session is synchronous and starts with an empty set of observations. Run this example from the repository root.

```python
from pathlib import Path
from witnessplan import parse
from witnessplan_session import run_session, verify_trace

model = parse(Path("examples/dispatch.wp").read_text())
scope = {"snapshot": "job-7.v1", "budget": 15}
responses = {
    "attempt_closed": ("job-7.v1", 1),
    "receipt_exists": ("job-7.v1", None),
    "audit_receipt": ("job-7.v1", 1),
}

trace = run_session(model, responses.__getitem__, **scope)
assert trace["spent"] == 15
assert verify_trace(model, trace, **scope) == {"act": "use_receipt"}
```

[The HTTP adapter](../examples/dispatch_lab.py) does the same work with requests. For an asynchronous caller or a process that already has evidence, use [plan and check-plan](guide.md#replan-from-what-is-already-known).

## Adapter contract

- Supply a fixed nonnegative integer budget and a nonblank string label for one operation at one immutable revision. Use opaque, non-sensitive labels. The trace records them.
- `observe(name)` returns a tuple of the observed revision label and an integer `0`, integer `1` or `None`. A Boolean or string is invalid. The adapter must independently check that a response belongs to the right operation and revision. Echoing an expected label cannot establish freshness.
- Use `None` only for an unavailable observation. Its declared cost counts and the column is excluded for the rest of the session. A new search may find a fallback. This optimizes each remaining model and makes no promise of minimizing cost over future outages.
- A different label produces `snapshot_changed` immediately. The attempt counts and its value is discarded from planning. Start over with a consistent revision. A label that never changes cannot reveal a stale source.
- Unexpected adapter exceptions, invalid values and search limits propagate. No terminal decision is returned in those cases. Keep timeouts, authentication and retry rules in the adapter. Use read-only, bounded operations.
- Only a terminal `next.act` supplies a candidate action. `budget_exceeded`, `insufficient_evidence` and `snapshot_changed` are stops. Do not follow a tree embedded in a stopped report. Apply authorization, freshness and concurrency checks before any effect.

## Replay a recorded decision

```sh
python3 witnessplan.py check-trace examples/dispatch.wp docs/results/trace.json \
  --snapshot job-7.v1 --budget 15
```

In [this trace](results/trace.json), a closed attempt costs 2. A failed primary read costs another 4. The fallback costs 9. The terminal report needs no further reads. Changing the external budget to 14 invalidates this recording. A new session with 14 would stop after spending 6.

The `witnessplan/trace-v1` JSON object contains the initial `budget` and `snapshot`, ordered `reports`, ordered `events`, total `spent` and terminal `next`. Each event records `read`, `snapshot` and `value`. Each event has a preceding plan report. One additional report records the terminal decision unless a changed label already stopped collection.

`verify_trace` takes an independently selected contract, snapshot and budget. It validates each plan certificate, matches the requested read, reconstructs the remaining evidence and spend, and requires a complete terminal result. It never invokes the search algorithm. A valid stop also verifies successfully. Check the returned decision.

**Trust boundary.** Replay establishes internal consistency with the supplied model and recorded events. Anyone able to rewrite all the evidence can construct another consistent story. Retain the original contract revision and compare the events against trusted source records. A trace contains neither a signature nor a guarantee that an action took place.
