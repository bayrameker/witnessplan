# Reading the source

Start with [the two dispatch contracts](../examples/dispatch_stale.wp) and [the local reproduction](../examples/reproduce.py). The reproduction runs a counterexample against SQLite and compares fresh audits, diagrams and a failed-read trace with their checked-in counterparts. It never writes to the checkout.

## Follow one decision

1. [model.py](../witnessplan/model.py) parses names, costs and allowed actions into immutable `Model` and `Case` values. `restrict` filters rows by known bits and projects away known or unavailable columns. Every later step works on that smaller model.
2. [solver.py](../witnessplan/solver.py) groups equal views to find conflicts. If the rows admit a policy, it memoizes the cheapest worst-case decision for each reachable set of rows. A lower-bound witness explains why no cheaper tree works.
3. [check.py](../witnessplan/check.py) walks the supplied tree against the actual rows, recomputes the worst-case cost and checks any lower-bound witness. It has no search dependency. [planning.py](../witnessplan/planning.py) turns that result and the caller's budget into one next step.
4. [session.py](../witnessplan/session.py) calls the supplied read adapter, charges each attempt and replans. Replay reconstructs the remaining budget and evidence after every event. The application owns all writes.

## Review a change to the interface

| Task | Implementation | Start with this test |
| --- | --- | --- |
| Review the baseline and candidate | [reviews.py](../witnessplan/reviews.py) and [reporting.py](../witnessplan/reporting.py) | [Costs, missing reads and forged reports](../tests/test_review.py) |
| Find every minimal set of required sources | [outages.py](../witnessplan/outages.py) | [Two contracts with different dependencies](../tests/test_audit.py) |
| Check all outage claims without calling the producer | [audit_check.py](../witnessplan/audit_check.py) | [Missing, redundant and forged claims](../tests/test_audit.py) |
| Select added reads or replay an old policy | [revision.py](../witnessplan/revision.py) | [Changed contracts](../tests/test_planning.py) |
| Check a finite policy in AnTT | [antt.py](../witnessplan/antt.py) | [Kernel runner and negative controls](../check_antt.py) |
| Trace application behavior after HTTP 504 | [dispatch_lab.py](../examples/dispatch_lab.py) | [SQLite row counts](../tests/test_lab.py) |

## Package boundaries

Use the [public API](../witnessplan/__init__.py) from Python. The installed `witnessplan` entry point and `python -m witnessplan` share [cli.py](../witnessplan/cli.py). The four root-level `witnessplan*.py` files preserve the original script and module names for 0.3 callers.

The runtime imports only the standard library. The optional [SDK experiment](../examples/sdk_lab.py) owns the framework imports. The [release wheel](https://github.com/bayrameker/witnessplan/releases) contains the Python package and compatibility modules. Check out the repository for contracts, tests, diagrams and the AnTT project.

## Regenerate and review

```sh
python3 -m unittest -v
python3 -m examples.reproduce
python3 -m examples.figures
```

The last command checks the diagrams byte for byte. If the contract changed intentionally, review the new JSON reports and update the dispatch-specific labels before running `python3 -m examples.figures --write`. Inspect the SVG diff. The diagrams illustrate these contracts only. For kernel checks, follow the [pinned build instructions](../VERIFICATION.md#reproduce-the-checks).
