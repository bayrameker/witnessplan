# WitnessPlan

**Test how AI agents recover interrupted work.** Python 3.10+ · Standard library · Runs offline

An order request times out. Two workers take over. Each looks up the order and correctly finds nothing. Each places the order. The customer gets two.

WitnessPlan lets you **replay the race, test your own retry rule and find the evidence a replacement worker will need**. For a local SQLite write, it can also save the request and apply it once across restarts.

## See the failure

From this checkout, run either command. The second builds a self-contained page you can open in a browser.

```sh
python3 -m witnessplan race
python3 -m witnessplan race --html > retry-lab.html
```

| What each worker does | Missing | One order | Duplicate |
| --- | ---: | ---: | ---: |
| Assumes the timeout ended the request | 0 | 16 | 44 |
| Checks that the first attempt ended | 16 | 40 | 4 |
| Also checks again inside the write transaction | 16 | 44 | 0 |
| Also revisits deferred work after the first attempt ends | 0 | 60 | 0 |
| Uses a server-enforced unique intent | 0 | 60 | 0 |
| Applies a saved local intent with `SQLiteEffects` | 0 | 60 | 0 |

**The third rule prevents every duplicate and still loses 16 orders.** Both workers checked too early and nobody went back. Each row covers the same 30 event sequences with two possible outcomes of the first attempt. These counts describe the experiment. [Inspect the assumptions, traces and exit codes](docs/recovery.md).

## Can a new worker finish yesterday’s order?

A checkpoint says to check shard `0`. After a deployment, Hamburg orders live on shard `1`. The checkpoint loads, the lookup succeeds, and the worker can still miss a book that has already shipped.

[Check a deployment before old jobs resume](docs/upgrade.md). The first example shows the missed receipt and exits 1. The second uses an existing archive to resolve the same order within the same one-read budget.

```sh
python3 -m witnessplan upgrade examples/upgrade/saved.json examples/upgrade/reused.json
python3 -m witnessplan upgrade examples/upgrade/saved.json examples/upgrade/repaired.json
```

## Test your rule in Python

```python
from witnessplan import retry_race

report = retry_race(
    observe=lambda receipt: receipt.closed and not receipt.present,
    submit=lambda earlier, now: earlier,
)
assert report["counts"] == {"missing": 16, "one": 40, "duplicate": 4}

duplicate = next(c for c in report["cases"] if len(c["writers"]) > 1)
print(" → ".join(duplicate["events"]))
```

The example trusts an earlier lookup. [Change the rule and add a final check](docs/recovery.md#test-a-rule-you-own) to see which failures disappear. The simulator calls your local functions. Keep them free of external effects.

## Pick the right guarantee

| Your situation | Where to start |
| --- | --- |
| The provider supports safe retries | Reuse the original intent key within the provider's guarantee. |
| You own a local SQLite write | [Save the intent and recover it after a crash](docs/recovery.md#recover-a-local-write). |
| The only evidence is a total or balance | [Plan what to read before the write](docs/preflight.md). |
| A different worker may take over | [Compute what must survive a restart](docs/retention.md). |
| A deployment changes the meaning of a saved tag | [Check the new worker’s lookup plan](docs/upgrade.md). |
| A successful lookup can be stale | [Replay the policy under lag and outages](docs/incidents.md). |

A fresh HTTP request ID cannot tell you whether an earlier order committed. If an earlier request can still finish and the provider cannot suppress duplicates, keep the task unresolved until you can reconcile it. SQLite cannot make a remote tool call atomic.

## Why an earlier read matters

An account shows 18 orders after a timeout. Did the total rise from 17 or stay at 18? A second reading of 18 answers neither question.

![Of 637 first retries in SafeRetry-Bench, 394 were decidable from the logs, 29 needed one lookup and 214 lacked a baseline.](docs/assets/evidence.svg)

In our [offline reanalysis](docs/retry-replay.md) of Boao Dong’s [SafeRetry-Bench run data](https://github.com/markd88/saferetry-bench/tree/0a0a61da5186bad2d0c6d6ca904bf6160d167ee7) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), another lookup left 214 retries ambiguous when starting totals were unknown. Of those, 98 were needed and 116 would duplicate a write. A prior measurement distinguished the two outcomes in the isolated mock service. Another writer can break that inference.

## Check the evidence

```sh
python3 -m unittest -q
python3 -m examples.reproduce
```

<details>
<summary>Expected output of the HTTP and SQLite demonstration</summary>

```text
original  receipt_exists    retry         2 SQLite rows
revised   audit_receipt     use_receipt   1 SQLite row
Current policy passed 4/5 cases. Candidate passed 5/5.
Verified both audits, eight diagrams and the HTTP 503 trace.
```

</details>

[Worked examples](docs/casebook.md) · [CLI](docs/guide.md) · [Rattle and AnTT checks](VERIFICATION.md) · [Architecture](docs/architecture.md) · [Contributing](CONTRIBUTING.md) · [AGPL-3.0-only](LICENSE)
