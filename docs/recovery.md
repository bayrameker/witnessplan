# Retry a write without losing the job

A timeout tells the caller that the reply is missing. The first request might still commit. Before replaying any real request, establish who can prove completion and which system can enforce that the effect happens once.

## Test a rule you own

Install from a checkout with `python3 -m pip install .` or run from the project root. No live model or provider credentials are involved.

```python
from witnessplan import retry_race

def lookup(receipt):
    if not receipt.closed:
        return "wait"
    return "stop" if receipt.present else "retry"

def write(earlier, now):
    return earlier == "retry" and now.closed and not now.present

def reconcile(a, b, now):
    return "wait" in (a, b) and now.closed and not now.present

partial = retry_race(lookup, write)
assert partial["counts"] == {"missing": 16, "one": 44, "duplicate": 0}
full = retry_race(lookup, write, revisit=reconcile)
assert full["passed"]
```

- `observe(receipt)` sees the original attempt's closure and the presence of the order. The returned value belongs to one worker. It may become stale.
- `submit(earlier, now)` returns a Boolean. Reading `now` and conditionally inserting are one indivisible event. Use that information only if the real system can check the same condition at write time.
- `revisit(a, b, now)` is optional. It gets both earlier values and the final receipt. It runs once after all five events. Providing it assumes that another check will actually run.
- Callbacks execute locally. Use pure deterministic functions. Never pass a real tool, write to an external system or share state between trials.

Every case starts from zero orders. The worker events are `a` and `b` for lookups and `A` and `B` for opportunities to write. `F` closes the original attempt with or without a matching effect. We enumerate all 30 permutations respecting both lookup-before-write constraints and both outcomes. The simulator uses an in-memory SQLite database per case. It serializes events explicitly. It does not sample thread timing.

In `FabAB`, both workers can find that the original finished without writing. Trusting that result all the way to the write lets both insert. In `aAbBF`, both can defer before the original closes. If the original leaves no order and no worker returns, the job is lost. For tests, assert `report["passed"]`. Failures remain in `report["cases"]`, including event order and actual writers.

## Compare the six shipped rules

```sh
python3 -m witnessplan race --html > retry-lab.html
python3 -m witnessplan race --json > schedules.json
python3 -m witnessplan race --rule closed
python3 -m witnessplan race --rule revisit
```

The comparison returns zero on successful execution, including the deliberately unsafe controls. In single-rule mode the CLI returns 1 for any omission or duplicate, 0 for one order on every schedule. The `closed` example intentionally exits 1. Use `--rule NAME --json` for all cases under one rule. An invalid invocation exits 2.

| Rule | Assumption |
| --- | --- |
| `timeout` | Treat a timeout as proof of closure and rely on a prior receipt. |
| `closed` | Require actual closure at lookup. The result can age before the write. |
| `atomic` | Also recheck within the write event. Early deferrals still need attention. |
| `revisit` | Add one last conditional attempt for deferred work. |
| `key` | Submit unconditionally to a store enforcing one row per intent. |
| `stored` | All writers share the same staged SQLite intent. Only the first successful application runs the mutation. |

The first four rules use a checked one-read [recovery plan](retention.md). The last two move duplicate suppression to the writer. Lookup slots in these controls do not govern submission. The CLI tests reference rules. To test your own rule in CI use the Python function above. More workers, stale reads, replayed messages and a missing final check require additional cases.

## Recover a local write

This example reserves one unit. A plain repeated update would decrement twice. Use one stable intent per logical reservation, chosen by the trusted application. Stage it durably before any worker applies it.

```python
import sqlite3
from witnessplan import SQLiteEffects

def reservations(db):
    return SQLiteEffects(
        db,
        operation="reserve-stock.v1",
        statement="UPDATE stock SET units=units-1 WHERE sku=:payload AND units>0",
    )

db = sqlite3.connect("shop.db")
db.execute("CREATE TABLE IF NOT EXISTS stock(sku TEXT PRIMARY KEY, units INTEGER)")
with db:
    db.execute("INSERT OR IGNORE INTO stock VALUES ('tea', 10)")
queue = reservations(db)
queue.stage("cart-42/line-1", "tea")
db.close()  # The worker disappears before applying the intent.

db = sqlite3.connect("shop.db")
queue = reservations(db)
for intent in queue.pending():
    queue.apply(intent)
assert queue.apply("cart-42/line-1") is False
assert db.execute("SELECT units FROM stock WHERE sku='tea'").fetchone() == (9,)
db.close()
```

Run in an empty directory. Repeating the complete example with the same database still leaves nine units. The example uses a small dedicated database and a trusted SQL statement. Never execute SQL supplied by a model.

### Operational constraints

1. **One local transaction.** Each worker owns an idle SQLite connection to the same file. Use the default transaction mode or SQLite autocommit. The module issues `BEGIN IMMEDIATE`, tests the stored intent and commits the mutation and receipt together. It rejects nested transactions. SQLite lock errors propagate to the caller. A retry must reuse the intent.
2. **One authorized effect.** Supply a single trusted INSERT, UPDATE or DELETE affecting one row in the main database. Bind text via `:payload` and optionally `:intent`. A zero-row or multiple-row change, statement error or RETURNING result rolls back. Keep authorization checks and business predicates in the write. Keep triggers and functions free of external effects. Other writers must follow the same protocol.
3. **Stable identity.** Stage only fully authorized work. Repeating `stage` with the same arguments returns the existing state. A changed operation, SQL text or payload cannot reuse the intent. Use a new operation version for new semantics. Drain old versions with their original handlers. The binding compares SQL text, not the contents of triggers or schema.
4. **Recovery needs a worker.** Start or schedule an application-owned sweep. `pending(limit=100, after="")` lists unfinished keys in order. Pass the last key to read the next page, restart from the beginning on later sweeps and alert on persistent failures. A different SQL binding with pending work under the same operation raises an error. There is no background daemon.
5. **Keep the receipt.** `apply` returns True for a new commit and False for a previously applied intent. Unknown intents raise KeyError. After success the receipt retains the intent, operation and fingerprints. Its payload column is cleared. Pending payloads are ordinary SQLite text. Clearing a column cannot remove historical copies in logs, backups or database pages. Protect the file and avoid secrets. Deleting receipts allows old work to be replayed.

This module protects mutations inside its own SQLite transaction. It cannot cover a network request, email, payment or separate database. Use the receiving system's idempotency guarantee with the original key when available. If neither a reliable receipt nor a stable key is available, defer the operation for reconciliation.

[Concurrency and crash tests](../tests/test_effects.py) · [Scheduling checks](../tests/test_race.py) · [Other examples](casebook.md)
