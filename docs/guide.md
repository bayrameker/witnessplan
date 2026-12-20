# Language and CLI guide

Run these commands from the repository root. [Start with the dispatch lab](../README.md) or go straight to the [command reference](#language-and-commands).

## Which question are you asking?

| Question | Command |
| --- | --- |
| How much early information must survive a restart? | [retain and check-retention](retention.md) |
| Can a new worker locate receipts for old checkpoints? | [upgrade and check_upgrade](upgrade.md) |
| Could two workers duplicate or lose a write? | [race and retry_race](recovery.md) |
| What must be captured before dispatch? | [preflight](preflight.md) |
| Is the action the agent proposed permitted given the current evidence? | [assess](decisions.md) |
| What should the application do next if any allowed action will do? | [plan](#replan-from-what-is-already-known) |
| Would our current policy still work after an API change? | [review](review.md) |
| Can delayed and missing answers jointly mislead our existing tree? | [check-incidents](incidents.md#check-a-saved-rule) |
| Could a different route or a different policy fit our budget? | [diagnose](incidents.md#price-the-repair) |
| Can we verify the action if sources fail mid-plan? | [resilience](resilience.md) |
| Which missing observations would block a decision? | [audit](#audit-the-interface) |

## A completed task with missing output

Suppose an agent must deliver a complete result, reconcile missing artifacts or wait. All it can see is whether the task completed.

```text
read completed 1

case incomplete 0 -> wait
case missing    1 -> reconcile
case intact     1 -> deliver
```

With Python 3.10+ and a checkout, run the following command. No dependencies or API keys are required.

```sh
python3 -m witnessplan compile examples/blind.wp
```

```json
{"status":"impossible","observations":"1","cases":["missing","intact"]}
```

Both completed cases look identical. Returning either action unconditionally violates one row. The [full example](../examples/options.wp) offers three possible extra reads. Which would actually help?

```sh
python3 -m witnessplan extend examples/blind.wp examples/options.wp
```

The compiler selects **markers_match** at cost 2. Knowing that the stream closed costs less but leaves the same ambiguity. Comparing a full replay also resolves it at cost 8. These are illustrative weights. The returned source is equivalent to [subscriber.wp](../examples/subscriber.wp).

```sh
python3 -m witnessplan step examples/subscriber.wp
# {"read": "completed"}
python3 -m witnessplan step examples/subscriber.wp '{"completed":1}'
# {"read": "markers_match"}
python3 -m witnessplan step examples/subscriber.wp '{"completed":1,"markers_match":0}'
# {"act": "reconcile"}
```

The same decision works with a real SDK trace. The [report bridge](../examples/from_a2a.py) consumes one JSON report produced by [a2a-subscribe-gap](https://github.com/bayrameker/a2a-subscribe-gap). On three controlled Python SDK schedules it yielded reconcile, deliver, deliver. It stops on an inconclusive report. Artifact identity is sufficient only in this synthetic immutable-marker contract.

## Can a retry still be justified?

A submitted job disappears from a lookup. The [first contract](../examples/dispatch_before.wp) assumes the index is current. The [second contract](../examples/dispatch.wp) adds one case where a job was accepted but its index entry is late. Compare the old policy against every new row.

```sh
python3 -m witnessplan compare examples/dispatch_before.wp examples/dispatch.wp
```

This exits 1. Only `delayed_index` fails. With a lookup miss and a closed attempt the old policy chooses `retry`. The new case requires `use_receipt`. Both results are visible in [one AnTT module](../examples/dispatch_regression.antt). The policy satisfies the original table and fails on the added case. Generate it with the same command plus `--antt`.

### Replan from what is already known

Here the attempt is closed, the index missed and the normal receipt service is offline. The backup costs nine units.

```sh
python3 -m witnessplan plan examples/dispatch.wp \
  --given '{"lookup_hit":0,"attempt_closed":1}' \
  --without receipt_exists --budget 9 > plan.json

python3 -m witnessplan check-plan examples/dispatch.wp plan.json \
  --given '{"lookup_hit":0,"attempt_closed":1}' \
  --without receipt_exists --budget 9
```

The next request is `{"read":"audit_receipt"}`. The report includes a decision tree and evidence that no cheaper policy works. Supply trusted observations and limits independently when replaying. Read only the top-level `next` to decide how to proceed. A tree inside a stopped report explains the cost of a possible policy.

| Change to the same snapshot | Next result |
| --- | --- |
| Lower the remaining budget to 8 | `budget_exceeded` |
| Also hide the backup with `--without audit_receipt` | `insufficient_evidence` |
| Keep the primary offline, supply `audit_receipt=1` | `use_receipt`, zero remaining cost |
| Replace the evidence with a positive lookup on an open attempt | `outside_model` |

`plan` reoptimizes over cases consistent with the supplied bits. It can decide even when the full contract has no policy. For example, `plan examples/blind.wp --given '{"completed":0}'` returns `wait`. The older `step` command follows the unconditioned tree and requires a globally feasible model.

The [session API](sessions.md) handles this bookkeeping. When using the single-step CLI, pass all accumulated evidence on each call. Exclude an unavailable read with `--without NAME` instead of supplying a fabricated zero. Subtract costs already spent before supplying the remaining budget. If the underlying state changes, discard the snapshot and begin again. All costs and guarantees in this example are synthetic. A live system would need an authoritative receipt and assurance that a closed attempt cannot commit later.

## An example that defeats pairwise checks

[triangle.wp](../examples/triangle.wp) has one observation and three possible worlds. The rows allow the following actions.

| World | Allowed |
| --- | --- |
| first | publish, wait |
| second | wait, reconcile |
| third | publish, reconcile |

Every pair has a way forward. The intersection of all three sets is empty. Dropping any one row makes the problem look solvable. Inspect the [generated AnTT refutation](../proof/src/Lib.antt), a self-contained example with no imports.

## Audit the interface

![When the primary receipt may lag, a working primary alone cannot resolve the job status.](assets/availability.svg)

An audit asks which sets of available reads suffice for some valid policy. Each reported set is inclusion-minimal. Removing even one member makes that set insufficient. Different sets can have different prices or sizes. Use `plan` to enforce a budget.

```sh
python3 -m witnessplan audit examples/dispatch_stale.wp \
  --given '{"lookup_hit":0,"attempt_closed":1}' > audit.json
python3 -m witnessplan check-audit examples/dispatch_stale.wp audit.json \
  --given '{"lookup_hit":0,"attempt_closed":1}'
```

Open the [recorded report](results/revised.json). The remaining reads are the primary receipt and the audit ledger. Only the ledger alone suffices. Losing it leaves the two cases in the conflict with an identical visible zero. To inspect the impossibility theorem for that outage, run the following command.

```sh
python3 -m witnessplan antt examples/dispatch_stale.wp \
  --given '{"lookup_hit":0,"attempt_closed":1}' --without audit_receipt
```

- `sufficient` lists minimal sets of available reads. An empty list means no policy exists even with all remaining reads. A list containing the empty set means an action is already possible without reading anything.
- `cuts` lists minimal sets of lost reads. Each entry contains `without` and an impossibility certificate called `conflict`. An empty outage is possible when the contract already contains a conflict.
- A successful audit exits 0 even if it finds a blocking outage. An empty scope exits 1. Replay with an independently selected contract and the same evidence. The report certifies the availability claims for that scope. It does not record where the observations came from.

The [verification notes](../VERIFICATION.md#availability-audits) explain how the checker detects a report that omits an entire outage.

## Language and commands

Each `read NAME COST` declares a deterministic binary observation of the same stable snapshot. Each `case NAME BITS -> ACTION ...` lists the answers in declaration order and at least one permissible action. Names match `[a-z][a-z0-9_]{0,47}`. Costs are integers from 1 to 999999. A hash starts a comment.

| Command after `python3 -m witnessplan` | Result |
| --- | --- |
| `review OLD NEW [--policy FILE] [--budget N] [--format FORMAT]` | [Gate the current policy and inspect a checked candidate](review.md) |
| `check-review OLD NEW FILE [--policy FILE] [--budget N]` | Replay a JSON review with no search. Use - for stdin |
| `assess MODEL ACTION --snapshot LABEL` | [Assess one proposal](decisions.md) with optional `--given`, `--without` and `--budget` |
| `check-decision MODEL ACTION FILE --snapshot LABEL` | Check a decision record against the same external arguments. Only allow exits zero |
| `preflight MODEL ACTION --budget N [--before KEY] [--failures K]` | [Minimize early read cost under a late budget](preflight.md) |
| `check-preflight MODEL ACTION FILE --budget N [--before KEY] [--failures K]` | Replay a tree and its lower-bound certificate |
| `diagnose MODEL ACTION SPEC [--installed KEY] [--budget N] [--overlap] [--guard-upgrades] [--format FORMAT]` | [Test the installed design and price a repair](incidents.md) |
| `check-incidents MODEL ACTION SPEC FILE [--installed KEY] [--budget N] [--overlap]` | [Find counterexamples for a saved policy](incidents.md#check-a-saved-rule) |
| `resilience MODEL ACTION --failures K [--budget N] [--format FORMAT]` | [Compare decision costs and emit a ternary policy](resilience.md) |
| `audit MODEL [--given JSON]` | Enumerate minimal sufficient read sets and minimal blocking outages |
| `check-audit MODEL FILE [--given JSON]` | Check an audit, its conflict certificates and coverage. Use - for stdin |
| `compile MODEL [--optimal]` | A tree minimizing worst-case read cost, or an inclusion-minimal conflicting group. Add `--optimal` for a lower bound |
| `check MODEL CERTIFICATE [--optimal]` | Replay a JSON certificate independently of search. Use - for stdin |
| `plan MODEL` | Condition on known bits and replan with optional unavailable reads and budget |
| `check-plan MODEL REPORT` | Verify a report using the original planning flags, without running search |
| `check-trace MODEL FILE --snapshot LABEL --budget N` | Check a completed session, including failures and spend. Use - for stdin |
| `compare OLD NEW` | Replay a prior policy on revised cases. Use `--policy FILE` for a saved policy or `--antt` for a counterexample |
| `step MODEL [JSON]` | Next read or action for a feasible contract. Supply accumulated answers as integer bits |
| `extend MODEL PROPOSAL` | Cheapest sufficient extra columns by sum of costs. Existing reads, cases and action sets must be preserved |
| `antt MODEL [--action ACTION]` | A standalone AnTT module for the whole model or a subset selected by `--given` and `--without` |

For an installed CLI, run `python3 -m pip install .` and use `witnessplan`. Examples and the proof runner live in the source checkout.

Exit 0 means success, including verification of a valid impossibility certificate. For `assess` and `check-decision`, exit 1 covers all valid non-allow verdicts. For `preflight` and `check-preflight`, a certified impossibility exits 1. For `diagnose`, only a passing installed design exits zero. For `check-incidents`, a wrong verdict, missing branch or excessive charge exits 1. For `resilience`, exit 1 means impossible or over budget. For other commands, exit 1 indicates an impossible compile, an insufficient extension, a stopped plan, an incompatible comparison or blocked policy review, a requested counterexample that cannot be emitted, or observations outside the model. Exit 2 indicates invalid data or invocation. Exit 3 is a search or size limit. No decision follows from a limit.

## Check the compiler's output

```sh
python3 -m witnessplan compile examples/recovery.wp --optimal | python3 -m witnessplan check examples/recovery.wp - --optimal
python3 -m unittest -v
python3 -m witnessplan antt examples/triangle.wp
```

With `antt` and `antt-core` on PATH, run `python3 check_antt.py`. The optional runner creates a new cache per contract, requires both kernels, and checks that four intentionally altered examples fail type checking. See [verification and limits](../VERIFICATION.md) for toolchain revisions and the trust boundary.
