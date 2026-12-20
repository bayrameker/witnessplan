# WitnessPlan

**Can an agent tell when it is safe to retry?**

A tool submits a job. The caller gets HTTP 504. The attempt has closed, the index is empty, and the receipt endpoint says the job is missing.

In one execution, the server never accepted the job. In another, it committed the job before the timeout and the receipt is late. **The agent sees the same three answers. Retrying is correct in only one execution.**

![Two executions share index, closure and receipt bits 0, 1, 0. Only the audit bit separates retry from use_receipt.](docs/assets/collision.svg)

WitnessPlan is a small language and compiler for reviewing agent tools. Describe what can happen, what the agent can observe and which actions each case permits. It finds a decision tree with the lowest worst-case read cost, or shows which cases make a correct decision impossible.

[Offline lab](https://github.com/bayrameker/witnessplan/releases/download/v0.4.0/dispatch-lab.html) · [CLI](docs/guide.md) · [Python](docs/sessions.md) · [Source map](docs/architecture.md) · [Verification](VERIFICATION.md)

## Reproduce the duplicate

Run one command from the checkout with Python 3.10+. It starts a loopback HTTP server, submits a job and counts committed SQLite rows. No external service, model or package is required.

```sh
python3 -m examples.reproduce
```

```text
original  receipt_exists    retry         2 SQLite rows
revised   audit_receipt     use_receipt   1 SQLite row
Verified both audits, both diagrams and the HTTP 503 trace.
```

The difference is one row in the [contract](examples/dispatch_stale.wp). Each bit answers a read in declaration order. The numbers beside the reads are illustrative costs.

```diff
 read lookup_hit 1
 read attempt_closed 2
 read receipt_exists 4
 read audit_receipt 9

 case acknowledged    1111 -> use_receipt
 case delayed_index   0111 -> use_receipt
 case never_accepted  0100 -> retry
 case still_in_flight 0000 -> wait
+case stale_receipt   0101 -> use_receipt
```

The [original policy](examples/dispatch.wp) checks closure and the primary receipt. Once `0101` is possible, only the audit ledger separates it from `0100`. The revised policy checks closure and then, if needed, the ledger. Its worst-case cost rises from **6 to 11**. An open attempt still costs just 2 to recognize.

## When does a backup become essential?

Suppose the attempt is closed and the index missed. Try switching off the audit ledger in the [offline lab](https://github.com/bayrameker/witnessplan/releases/download/v0.4.0/dispatch-lab.html). Start at the top of either diagram. Each edge down removes one source of evidence. A green node means some policy works for every remaining case.

![When the primary receipt is authoritative, either source suffices. When it may lag, losing the audit ledger blocks the decision even if the primary remains online.](docs/assets/availability.svg)

**Only one node changes.** If the primary can lag, losing the audit ledger alone makes the decision impossible. The service can be up, returning successful responses, and still lack the information the agent needs.

```sh
python3 -m witnessplan audit examples/dispatch_stale.wp \
  --given '{"lookup_hit":0,"attempt_closed":1}'
```

Compare the [original](docs/results/original.json) and [revised](docs/results/revised.json) reports. The audit lists every minimal set of reads that suffices and every minimal outage that blocks a decision. A separate [checker](witnessplan/audit_check.py) verifies the examples and checks that no combination was omitted.

## Why this matters for long-running agents

A worker may resume on another machine after the original request has left the process. Its checkpoint records what the worker saw. The remote service owns the facts about what committed. [A discussion in the OpenAI Agents SDK](https://github.com/openai/openai-agents-python/issues/6735#issuecomment-7874075051) identifies the two guarantees a retry needs here. The original attempt must be unable to commit later, and the lookup must cover everything it could have committed.

That makes the tool interface part of the recovery design. Before deploying a new agent or changing a provider, add the failure mode to the table and replay the old policy. This example exits 1 and names the exact case where the old decision fails.

```sh
python3 -m witnessplan compare examples/dispatch.wp examples/dispatch_stale.wp
```

Use stable operation keys and server-side deduplication wherever possible. WitnessPlan checks a finite model. It cannot authenticate observations, prevent racing writers or guarantee exactly-once execution. A missing case can make an unsafe policy pass.

## Inspect the evidence

| Question | Reproducible result |
| --- | --- |
| What actually reached the database? | [240 local HTTP trials and two stale-receipt controls](docs/experiments.md#reproduce-the-ledger) |
| What happens at a framework boundary? | [12 LangGraph and OpenAI Agents SDK tool trials](docs/experiments.md#exercise-sdk-tool-calls) with no live model |
| Can a failed read be mistaken for a negative result? | [Replay the 503 trace](docs/sessions.md#replay-a-recorded-decision) with the original budget |
| How do we know the diagram is correct? | [Eight AnTT checks](VERIFICATION.md#availability-audits) cover every node. The SVGs are [generated from the contracts](examples/figures.py). |
| Does this apply beyond retries? | [A completed task with missing output](docs/guide.md#a-completed-task-with-missing-output) and a [three-way conflict](docs/guide.md#an-example-that-defeats-pairwise-checks) |

Install with `python3 -m pip install .` or download the [release wheel](https://github.com/bayrameker/witnessplan/releases/tag/v0.4.0). The core has no runtime dependencies. Examples and the proof runner live in the source checkout.

[Related work](docs/experiments.md#related-work) · [Contributing](CONTRIBUTING.md) · [AGPL-3.0-only](LICENSE) · Bayram Eker
