# Reading the source

There are two entry points for an agent integration. [Verify a specific proposal](decisions.md) when the agent has already chosen an action. [Plan a next step](sessions.md) when your application can choose any permitted action. Both use the same finite contract.

## Recover a write

[Retry replay](../witnessplan/race.py) enumerates legal orderings and records the actual writers for each rule. [SQLiteEffects](../witnessplan/effects.py) binds one authorized local mutation to a durable intent. The original worker and every replacement use the same transaction protocol. See [the assumptions and public interface](recovery.md).

## Follow a proposal from input to effect

| Boundary | Code | Invariant |
| --- | --- | --- |
| Host → contract | [model.py](../witnessplan/model.py) | Known bits are integer observations. Hidden reads and supplied evidence are disjoint. |
| Proposal → record | [decisions.py](../witnessplan/decisions.py) | A mixed set of cases cannot yield an allow. A conclusive answer carries an explanation. |
| Record → Boolean | [decision_check.py](../witnessplan/decision_check.py) | Recompute membership from the original rows. Recheck each witness and any classifier certificate without search. |
| Boolean → conditional effect | [git_lab.py](../examples/git_lab.py) | Only the host can execute a write. In this example Git verifies the refs inside the write transaction. |

The producer and checker share model parsing, projection and the translation to a binary membership question. The checker recomputes the verdict from original action sets. [AnTT generation](../witnessplan/antt.py) checks a feasible classifier against the original permissions encoded in its module. [Verification scope](../VERIFICATION.md#proposed-actions) details the shared assumptions.

## Follow a planning session

1. [model.py](../witnessplan/model.py) parses names, costs and allowed actions into immutable `Model` and `Case` values. `restrict` filters rows by known bits and projects away known or unavailable columns. Every later step works on that smaller model.
2. [solver.py](../witnessplan/solver.py) groups equal views to find conflicts. If the rows admit a policy, it memoizes the cheapest worst-case decision for each reachable set of rows. A lower-bound witness explains why no cheaper tree works.
3. [check.py](../witnessplan/check.py) walks the supplied tree against the actual rows, recomputes the worst-case cost and checks any lower-bound witness. It has no search dependency. [planning.py](../witnessplan/planning.py) turns that result and the caller's budget into one next step.
4. [session.py](../witnessplan/session.py) calls the supplied read adapter, charges each attempt and replans. Replay reconstructs the remaining budget and evidence after every event. The application owns all writes.

## Review a change to the interface

| Task | Implementation | Start with this test |
| --- | --- | --- |
| Check a [deployment](upgrade.md) | [Lookup coverage and minimum covers](../witnessplan/upgrade.py) | [Exhaustive reader subsets and CLI tests](../tests/test_upgrade.py) |
| Size a [recovery tag](retention.md) | [Partition search](../witnessplan/retention.py) and [checker and runner](../witnessplan/retention_check.py) | [Explicit partitions](../examples/retention_oracle.py) and [restart tests](../tests/test_retention.py) |
| Price [evidence before dispatch](preflight.md) | [Two-stage planner](../witnessplan/preflight.py) and [proof checker](../witnessplan/preflight_check.py) | [Explicit hidden failures](../tests/test_preflight.py) |
| Reanalyze [archived retry attempts](retry-replay.md) | [Two-hypothesis replay](../examples/retry_replay.py) | [Counter controls](../tests/test_retry_replay.py) |
| Define [incident modes](incidents.md) and price a repair | [Reply sets](../witnessplan/incident_model.py) and [design search](../witnessplan/incidents.py) | [Full-view oracle](../examples/incident_oracle.py) |
| Check an installed rule or run a verified tree | [Saved policy audit](../witnessplan/incident_audit.py) and [runtime checks](../witnessplan/incident_check.py) | [Policy matrix](../examples/policy_matrix.py) and [tests](../tests/test_incidents.py) |
| Price unannounced failures | [resilience.py](../witnessplan/resilience.py) and [resilience_check.py](../witnessplan/resilience_check.py) | [Budgets and corrupt trees](../tests/test_resilience.py) |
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
